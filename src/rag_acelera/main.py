import json
import logging
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from anthropic import APIError, AsyncAnthropic
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from openai import AsyncOpenAI, OpenAIError
from psycopg import Error as PsycopgError
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field, model_validator

from rag_acelera.admin_auth import SESSION_COOKIE, SESSION_SECONDS, AdminAuth
from rag_acelera.agent import Agent, Done, Message, Responder, Role, TextDelta
from rag_acelera.analytics import (
    EventStore,
    Kind,
    Placement,
    PostgresEventStore,
    answer_data,
    device_of,
    question_data,
    referrer_host,
    source_of,
)
from rag_acelera.config import load_config
from rag_acelera.content import load_knowledge_base
from rag_acelera.embeddings import OpenAIEmbedder
from rag_acelera.geo import GeoLookup
from rag_acelera.limits import (
    DailyBudget,
    Limited,
    Limits,
    RateLimiter,
    client_ip,
    contact_text,
)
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
ADMIN_PAGE = Path(__file__).parent / "admin.html"
LOGIN_PAGE = Path(__file__).parent / "login.html"
NO_STORE = {"cache-control": "no-store"}
# Login attempts per IP: enough for typos, far too few to guess a password.
LOGINS_PER_MINUTE = 5
LOGINS_PER_DAY = 30
# Random IDs made up by the browser (crypto.randomUUID or a fallback).
ID_PATTERN = r"^[A-Za-z0-9-]{8,64}$"
# Per IP, for POST /events: a page sends a visit and a few clicks, far below this.
EVENTS_PER_MINUTE = 60
EVENTS_PER_DAY = 2000
PERIODS = (1, 7, 30, 90)


class MessageIn(BaseModel):
    role: Role
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)


class Tracking(BaseModel):
    visitor: str | None = Field(default=None, pattern=ID_PATTERN)
    session: str | None = Field(default=None, pattern=ID_PATTERN)


class ChatRequest(Tracking):
    messages: list[MessageIn] = Field(min_length=1, max_length=MAX_MESSAGES)

    @model_validator(mode="after")
    def ends_with_user(self) -> Self:
        if self.messages[-1].role != "user":
            raise ValueError("the last message must come from the user")
        return self


class EventIn(BaseModel):
    visitor: str = Field(pattern=ID_PATTERN)
    session: str = Field(pattern=ID_PATTERN)
    kind: Literal["visit", "click"]
    # visit
    utm_source: str | None = Field(default=None, max_length=200)
    utm_medium: str | None = Field(default=None, max_length=200)
    utm_campaign: str | None = Field(default=None, max_length=200)
    utm_content: str | None = Field(default=None, max_length=200)
    referrer: str | None = Field(default=None, max_length=2000)
    # click
    placement: Placement | None = None
    url: str | None = Field(default=None, max_length=2000)


class LoginIn(BaseModel):
    user: str = Field(max_length=200)
    password: str = Field(max_length=200)


@dataclass(frozen=True)
class Services:
    responder: Responder
    usage_log: UsageLog | None
    page: dict[str, Any]
    limits: Limits
    events: EventStore | None = None
    geo: GeoLookup = field(default_factory=lambda: GeoLookup(None))
    admin: AdminAuth = field(default_factory=lambda: AdminAuth("", ""))
    events_rate: RateLimiter = field(
        default_factory=lambda: RateLimiter(EVENTS_PER_MINUTE, EVENTS_PER_DAY)
    )
    login_rate: RateLimiter = field(
        default_factory=lambda: RateLimiter(LOGINS_PER_MINUTE, LOGINS_PER_DAY)
    )


@dataclass(frozen=True)
class Tracker:
    """Records the /chat events of one session, when the page sent its IDs."""

    store: EventStore
    visitor: str
    session: str

    async def record(self, kind: Kind, data: dict[str, Any]) -> None:
        await self.store.record(self.visitor, self.session, kind, data)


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
    events = PostgresEventStore(
        AsyncConnectionPool(config.database_url, min_size=1, max_size=3, open=False)
    )
    return Services(
        agent,
        UsageLog(config.usage_log_file),
        page_data(kb),
        limits,
        events=events,
        geo=GeoLookup(config.geoip_db),
        admin=AdminAuth(config.admin_user, config.admin_password, config.admin_session_secret),
    )


def create_app(
    agent: Responder | None = None,
    usage_log: UsageLog | None = None,
    page: dict[str, Any] | None = None,
    limits: Limits | None = None,
    events: EventStore | None = None,
    admin: AdminAuth | None = None,
    geo: GeoLookup | None = None,
) -> FastAPI:
    app = FastAPI(title="RAG Acelera")
    loaded: list[Services] = []

    def services() -> Services:
        if not loaded:
            given = (
                Services(
                    agent,
                    usage_log,
                    page or {},
                    limits or Limits(),
                    events=events,
                    geo=geo or GeoLookup(None),
                    admin=admin or AdminAuth("", ""),
                )
                if agent
                else None
            )
            loaded.append(given or build_default_services())
        return loaded[0]

    def admin_session(request: Request) -> bool:
        """Whether the request is logged in. Without ADMIN_USER/ADMIN_PASSWORD: 404."""
        auth = services().admin
        if not auth.enabled:
            raise HTTPException(status_code=404)
        return auth.session_valid(request.cookies.get(SESSION_COOKIE))

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/page")
    def page_route() -> dict[str, Any]:
        return services().page

    @app.post("/chat")
    def chat(request: ChatRequest, http: Request) -> StreamingResponse:
        s = services()
        tracker = (
            Tracker(s.events, request.visitor, request.session)
            if s.events and request.visitor and request.session
            else None
        )
        if limited := s.limits.check(http):
            logger.warning("chat limited: %s", limited)
            return StreamingResponse(
                _limited(s.limits, limited, tracker), media_type="text/event-stream"
            )
        messages = [Message(m.role, m.content) for m in request.messages]
        return StreamingResponse(
            _events(s.responder, s.usage_log, s.limits, messages, tracker),
            media_type="text/event-stream",
        )

    @app.post("/events", status_code=204)
    async def events_route(event: EventIn, http: Request) -> Response:
        s = services()
        ip = client_ip(http, s.limits.trust_proxy)
        if s.events_rate.hit(ip):
            raise HTTPException(status_code=429)
        if s.events:
            data = _visit_data(event, http, s.geo.locate(ip)) if event.kind == "visit" else {}
            if event.kind == "click":
                data = {"placement": event.placement or "outro", "host": referrer_host(event.url)}
            await s.events.record(event.visitor, event.session, event.kind, data)
        return Response(status_code=204)

    @app.get("/admin", include_in_schema=False, response_model=None)
    def admin_page(request: Request) -> FileResponse | RedirectResponse:
        if not admin_session(request):
            return RedirectResponse("/admin/login", status_code=303)
        return FileResponse(ADMIN_PAGE, headers=NO_STORE)

    @app.get("/admin/login", include_in_schema=False, response_model=None)
    def login_page(request: Request) -> FileResponse | RedirectResponse:
        if admin_session(request):
            return RedirectResponse("/admin", status_code=303)
        return FileResponse(LOGIN_PAGE, headers=NO_STORE)

    @app.post("/admin/login", include_in_schema=False, status_code=204)
    def login(credentials: LoginIn, request: Request) -> Response:
        s = services()
        admin_session(request)
        if s.login_rate.hit(client_ip(request, s.limits.trust_proxy)):
            raise HTTPException(status_code=429)
        if not s.admin.credentials_match(credentials.user, credentials.password):
            logger.warning("admin login failed")
            raise HTTPException(status_code=401)
        response = Response(status_code=204)
        response.set_cookie(
            SESSION_COOKIE,
            s.admin.new_session(),
            max_age=SESSION_SECONDS,
            path="/admin",
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="strict",
        )
        return response

    @app.post("/admin/logout", include_in_schema=False, status_code=204)
    def logout() -> Response:
        response = Response(status_code=204)
        response.delete_cookie(SESSION_COOKIE, path="/admin")
        return response

    @app.get("/admin/data", include_in_schema=False)
    async def admin_data(
        request: Request, days: Annotated[int, Query(ge=1, le=365)] = 7
    ) -> dict[str, Any]:
        if not admin_session(request):
            raise HTTPException(status_code=401)
        s = services()
        if s.events is None:
            raise HTTPException(status_code=503, detail="analytics is off")
        return await s.events.dashboard(days)

    # Mounted last so the API routes above win over the static files.
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


async def _events(
    responder: Responder,
    usage_log: UsageLog | None,
    limits: Limits,
    messages: list[Message],
    tracker: Tracker | None = None,
) -> AsyncIterator[str]:
    question = messages[-1].content
    if tracker:
        asked = sum(1 for m in messages if m.role == "user")
        await tracker.record("question", question_data(question, asked))
    answer: list[str] = []
    failure: str | None = None
    try:
        async for event in responder.respond(messages):
            match event:
                case TextDelta(text=text):
                    answer.append(text)
                    yield _sse({"type": "text", "text": text})
                case Done(usage=usage):
                    limits.record(usage)
                    if usage_log:
                        usage_log.write(question, "".join(answer), usage)
                    if tracker:
                        await tracker.record("answer", answer_data("".join(answer), usage))
                    yield _sse({"type": "done", "model": usage.model, "cost_usd": usage.cost_usd})
    except APIError:
        logger.exception("model call failed")
        failure = "model"
        yield _sse({"type": "error", "text": ERROR_REPLY})
    except (OpenAIError, PsycopgError):
        logger.exception("retrieval failed (embeddings or database)")
        failure = "retrieval"
        yield _sse({"type": "error", "text": ERROR_REPLY})
    if failure and tracker:
        await tracker.record("error", {"where": failure})


async def _limited(
    limits: Limits, limited: Limited, tracker: Tracker | None = None
) -> AsyncIterator[str]:
    """A limit is not an error for the lead: a normal reply, flagged in the done event."""
    if tracker:
        await tracker.record("limited", {"limit": limited})
    yield _sse({"type": "text", "text": limits.reply(limited)})
    yield _sse({"type": "done", "limited": "budget" if limited == "budget" else "rate"})


def _visit_data(event: EventIn, request: Request, place: dict[str, str]) -> dict[str, Any]:
    """Where the visit came from. The IP only feeds `place` and is not kept."""
    data: dict[str, Any] = {
        "source": source_of(event.utm_source, event.referrer, request.url.hostname or ""),
        "referrer": referrer_host(event.referrer),
        "device": device_of(request.headers.get("user-agent", "")),
        **place,
    }
    for key in ("utm_source", "utm_medium", "utm_campaign", "utm_content"):
        if value := getattr(event, key):
            data[key] = value
    return {key: value for key, value in data.items() if value}


def _sse(data: dict[str, object]) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


app = create_app()
