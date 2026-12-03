import json
import logging
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from anthropic import APIError, AsyncAnthropic
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from openai import AsyncOpenAI, OpenAIError
from psycopg import Error as PsycopgError
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field, model_validator

from rag_acelera.agent import Agent, Done, Message, Responder, Role, TextDelta
from rag_acelera.config import load_config
from rag_acelera.content import load_knowledge_base
from rag_acelera.embeddings import OpenAIEmbedder
from rag_acelera.limits import DailyBudget, Limited, Limits, RateLimiter, contact_text
from rag_acelera.openai_compatible import GROQ_BASE_URL, OpenAICompatibleAgent
from rag_acelera.page import page_data
from rag_acelera.prompt import build_full_context_prompt, build_rag_fixed_prompt
from rag_acelera.retrieval import PostgresRetriever
from rag_acelera.usage_log import UsageLog

logger = logging.getLogger(__name__)

MAX_MESSAGES = 30
MAX_MESSAGE_LENGTH = 2000
# Shown to the lead, so it stays in Portuguese.
ERROR_REPLY = "Tive um problema para responder agora. Tenta de novo em instantes?"
STATIC_DIR = Path(__file__).parent / "static"


class MessageIn(BaseModel):
    role: Role
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)


class ChatRequest(BaseModel):
    messages: list[MessageIn] = Field(min_length=1, max_length=MAX_MESSAGES)

    @model_validator(mode="after")
    def ends_with_user(self) -> Self:
        if self.messages[-1].role != "user":
            raise ValueError("the last message must come from the user")
        return self


@dataclass(frozen=True)
class Services:
    responder: Responder
    usage_log: UsageLog | None
    page: dict[str, Any]
    limits: Limits


def build_default_services() -> Services:
    config = load_config()
    kb = load_knowledge_base(config.content_dir)
    if config.rag_mode == "full_context":
        fixed_prompt, retriever = build_full_context_prompt(kb), None
    else:
        fixed_prompt = build_rag_fixed_prompt(kb)
        retriever = PostgresRetriever(
            pool=AsyncConnectionPool(config.database_url, min_size=1, max_size=5, open=False),
            embedder=OpenAIEmbedder(AsyncOpenAI(), config.embedding_model),
            campaign=kb.active_campaign,
            k=config.top_k,
            text_weight=config.text_weight,
        )
    agent: Responder
    if config.provider == "groq":
        agent = OpenAICompatibleAgent(
            client=AsyncOpenAI(api_key=os.environ["GROQ_API_KEY"], base_url=GROQ_BASE_URL),
            fixed_prompt=fixed_prompt,
            model=config.model,
            max_tokens=config.max_tokens,
            retriever=retriever,
        )
    else:
        agent = Agent(
            client=AsyncAnthropic(),
            fixed_prompt=fixed_prompt,
            model=config.model,
            effort=config.effort,
            max_tokens=config.max_tokens,
            retriever=retriever,
        )
    limits = Limits(
        rate=RateLimiter(config.rate_limit_per_minute, config.rate_limit_per_day)
        if config.rate_limit_per_minute or config.rate_limit_per_day
        else None,
        budget=DailyBudget(config.daily_spend_limit_usd, config.usage_log_file)
        if config.daily_spend_limit_usd
        else None,
        trust_proxy=config.trust_proxy,
        contact=contact_text(kb.facts),
    )
    return Services(agent, UsageLog(config.usage_log_file), page_data(kb), limits)


def create_app(
    agent: Responder | None = None,
    usage_log: UsageLog | None = None,
    page: dict[str, Any] | None = None,
    limits: Limits | None = None,
) -> FastAPI:
    app = FastAPI(title="RAG Acelera")
    loaded: list[Services] = []

    def services() -> Services:
        if not loaded:
            given = Services(agent, usage_log, page or {}, limits or Limits()) if agent else None
            loaded.append(given or build_default_services())
        return loaded[0]

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/page")
    def page_route() -> dict[str, Any]:
        return services().page

    @app.post("/chat")
    def chat(request: ChatRequest, http: Request) -> StreamingResponse:
        s = services()
        if limited := s.limits.check(http):
            logger.warning("chat limited: %s", limited)
            return StreamingResponse(_limited(s.limits, limited), media_type="text/event-stream")
        messages = [Message(m.role, m.content) for m in request.messages]
        return StreamingResponse(
            _events(s.responder, s.usage_log, s.limits, messages),
            media_type="text/event-stream",
        )

    # Mounted last so the API routes above win over the static files.
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


async def _events(
    responder: Responder, usage_log: UsageLog | None, limits: Limits, messages: list[Message]
) -> AsyncIterator[str]:
    answer: list[str] = []
    try:
        async for event in responder.respond(messages):
            match event:
                case TextDelta(text=text):
                    answer.append(text)
                    yield _sse({"type": "text", "text": text})
                case Done(usage=usage):
                    limits.record(usage)
                    if usage_log:
                        usage_log.write(messages[-1].content, "".join(answer), usage)
                    yield _sse({"type": "done", "model": usage.model, "cost_usd": usage.cost_usd})
    except APIError:
        logger.exception("model call failed")
        yield _sse({"type": "error", "text": ERROR_REPLY})
    except (OpenAIError, PsycopgError):
        logger.exception("retrieval failed (embeddings or database)")
        yield _sse({"type": "error", "text": ERROR_REPLY})


async def _limited(limits: Limits, limited: Limited) -> AsyncIterator[str]:
    """A limit is not an error for the lead: a normal reply, flagged in the done event."""
    yield _sse({"type": "text", "text": limits.reply(limited)})
    yield _sse({"type": "done", "limited": "budget" if limited == "budget" else "rate"})


def _sse(data: dict[str, object]) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


app = create_app()
