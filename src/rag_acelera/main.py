import json
import logging
import os
from collections.abc import AsyncIterator
from typing import Self

from anthropic import APIError, AsyncAnthropic
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI, OpenAIError
from psycopg import Error as PsycopgError
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field, model_validator

from rag_acelera.agent import Agent, Done, Message, Responder, Role, TextDelta
from rag_acelera.config import load_config
from rag_acelera.content import load_knowledge_base
from rag_acelera.embeddings import OpenAIEmbedder
from rag_acelera.openai_compatible import GROQ_BASE_URL, OpenAICompatibleAgent
from rag_acelera.prompt import build_full_context_prompt, build_rag_fixed_prompt
from rag_acelera.retrieval import PostgresRetriever
from rag_acelera.usage_log import UsageLog

logger = logging.getLogger(__name__)

MAX_MESSAGES = 30
MAX_MESSAGE_LENGTH = 2000
# Shown to the lead, so it stays in Portuguese.
ERROR_REPLY = "Tive um problema para responder agora. Tenta de novo em instantes?"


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


def build_default_agent() -> tuple[Responder, UsageLog]:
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
    return agent, UsageLog(config.usage_log_file)


def create_app(agent: Responder | None = None, usage_log: UsageLog | None = None) -> FastAPI:
    app = FastAPI(title="RAG Acelera")
    state: dict[str, tuple[Responder, UsageLog | None]] = {}

    def dependencies() -> tuple[Responder, UsageLog | None]:
        if "agent" not in state:
            state["agent"] = (agent, usage_log) if agent else build_default_agent()
        return state["agent"]

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/chat")
    def chat(request: ChatRequest) -> StreamingResponse:
        responder, log = dependencies()
        messages = [Message(m.role, m.content) for m in request.messages]
        return StreamingResponse(_events(responder, log, messages), media_type="text/event-stream")

    return app


async def _events(
    responder: Responder, usage_log: UsageLog | None, messages: list[Message]
) -> AsyncIterator[str]:
    answer: list[str] = []
    try:
        async for event in responder.respond(messages):
            match event:
                case TextDelta(text=text):
                    answer.append(text)
                    yield _sse({"type": "text", "text": text})
                case Done(usage=usage):
                    if usage_log:
                        usage_log.write(messages[-1].content, "".join(answer), usage)
                    yield _sse({"type": "done", "model": usage.model, "cost_usd": usage.cost_usd})
    except APIError:
        logger.exception("model call failed")
        yield _sse({"type": "error", "text": ERROR_REPLY})
    except (OpenAIError, PsycopgError):
        logger.exception("retrieval failed (embeddings or database)")
        yield _sse({"type": "error", "text": ERROR_REPLY})


def _sse(data: dict[str, object]) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


app = create_app()
