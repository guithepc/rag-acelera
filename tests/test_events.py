"""Routes of the analytics: /events, the events /chat records, and the password on /admin."""

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from rag_acelera.admin_auth import SESSION_COOKIE, AdminAuth
from rag_acelera.agent import Done, Event, Message, TextDelta, Usage
from rag_acelera.analytics import Kind
from rag_acelera.geo import GeoLookup
from rag_acelera.main import create_app

VISITOR = "visitor-0001"
SESSION = "session-0001"
USER = "dono"
PASSWORD = "senha-de-teste"
ANSWER = "Olá, tudo bem?"
USAGE = Usage(
    model="claude-haiku-5-5",
    input_tokens=10,
    cache_read_tokens=0,
    cache_write_tokens=0,
    output_tokens=5,
    cost_usd=0.000004,
    latency_s=0.1,
    first_token_s=0.05,
    stop_reason="end_turn",
)


class FakeResponder:
    def __init__(self) -> None:
        self.received: list[Message] = []

    async def respond(self, messages: list[Message]) -> AsyncIterator[Event]:
        self.received = messages
        yield TextDelta(ANSWER)
        yield Done(USAGE)


class FakeEventStore:
    def __init__(self) -> None:
        self.events: list[tuple[str, str, Kind, dict[str, Any]]] = []

    async def record(self, visitor: str, session: str, kind: Kind, data: dict[str, Any]) -> None:
        self.events.append((visitor, session, kind, data))

    async def dashboard(self, days: int) -> dict[str, Any]:
        return {"days": days}


class FakeGeo(GeoLookup):
    def __init__(self) -> None:
        super().__init__(None)
        self.asked: list[str] = []

    def locate(self, ip: str) -> dict[str, str]:
        self.asked.append(ip)
        return {"city": "Recife", "region": "Pernambuco", "country": "BR"}


def _client(
    store: FakeEventStore, password: str = "", geo: GeoLookup | None = None
) -> httpx.AsyncClient:
    admin = AdminAuth(USER, password, secret="segredo-de-teste")
    app = create_app(FakeResponder(), events=store, admin=admin, geo=geo)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def _login(client: httpx.AsyncClient, user: str = USER, password: str = PASSWORD) -> int:
    response = await client.post("/admin/login", json={"user": user, "password": password})
    return response.status_code


@pytest.mark.anyio
async def test_chat_records_the_question_and_the_answer_cost() -> None:
    store = FakeEventStore()
    messages = [
        {"role": "user", "content": "Oi"},
        {"role": "assistant", "content": "Olá!"},
        {"role": "user", "content": "Quanto custa?"},
    ]

    async with _client(store) as client:
        await client.post(
            "/chat", json={"messages": messages, "visitor": VISITOR, "session": SESSION}
        )

    kinds = [(e[0], e[1], e[2]) for e in store.events]
    assert kinds == [(VISITOR, SESSION, "question"), (VISITOR, SESSION, "answer")]
    assert store.events[0][3] == {"text": "Quanto custa?", "n": 2}
    answer = store.events[1][3]
    assert answer["answer_length"] == len(ANSWER)
    assert answer["cost_usd"] == pytest.approx(0.000004)
    assert "text" not in answer


@pytest.mark.anyio
async def test_chat_without_ids_records_nothing() -> None:
    store = FakeEventStore()

    async with _client(store) as client:
        response = await client.post(
            "/chat", json={"messages": [{"role": "user", "content": "Oi"}]}
        )

    assert response.status_code == 200
    assert store.events == []


@pytest.mark.anyio
async def test_visit_keeps_source_device_and_city_but_not_the_ip() -> None:
    store, geo = FakeEventStore(), FakeGeo()
    payload = {
        "visitor": VISITOR,
        "session": SESSION,
        "kind": "visit",
        "utm_source": "instagram",
        "utm_campaign": "stories",
        "referrer": "https://l.instagram.com/?u=abc",
    }

    async with _client(store, geo=geo) as client:
        response = await client.post(
            "/events", json=payload, headers={"user-agent": "Mozilla/5.0 (iPhone) Mobile"}
        )

    assert response.status_code == 204
    assert geo.asked == ["127.0.0.1"]
    (_, _, kind, data) = store.events[0]
    assert kind == "visit"
    assert data == {
        "source": "instagram",
        "referrer": "l.instagram.com",
        "device": "celular",
        "city": "Recife",
        "region": "Pernambuco",
        "country": "BR",
        "utm_source": "instagram",
        "utm_campaign": "stories",
    }
    assert "127.0.0.1" not in str(store.events)


@pytest.mark.anyio
async def test_click_keeps_only_the_placement_and_host() -> None:
    store = FakeEventStore()
    payload = {
        "visitor": VISITOR,
        "session": SESSION,
        "kind": "click",
        "placement": "card",
        "url": "https://vendas.exemplo.com/oferta",
    }

    async with _client(store) as client:
        await client.post("/events", json=payload)

    assert store.events[0][2:] == ("click", {"placement": "card", "host": "vendas.exemplo.com"})


@pytest.mark.anyio
@pytest.mark.parametrize(
    "payload",
    [
        {"visitor": "x", "session": SESSION, "kind": "visit"},
        {"visitor": VISITOR, "session": SESSION, "kind": "question"},
        {"visitor": VISITOR, "session": "<script>alert(1)</script>", "kind": "visit"},
        {"visitor": VISITOR, "session": SESSION, "kind": "click", "placement": "rodape"},
    ],
)
async def test_invalid_events_are_rejected(payload: dict[str, str]) -> None:
    store = FakeEventStore()

    async with _client(store) as client:
        response = await client.post("/events", json=payload)

    assert response.status_code == 422
    assert store.events == []


@pytest.mark.anyio
async def test_admin_does_not_exist_without_a_password() -> None:
    async with _client(FakeEventStore()) as client:
        page = await client.get("/admin")
        login = await client.get("/admin/login")
        status = await _login(client, password="")
        data = await client.get("/admin/data")

    assert [page.status_code, login.status_code, status, data.status_code] == [404, 404, 404, 404]


@pytest.mark.anyio
async def test_admin_sends_strangers_to_the_login_page() -> None:
    async with _client(FakeEventStore(), password=PASSWORD) as client:
        page = await client.get("/admin")
        login = await client.get("/admin/login")
        data = await client.get("/admin/data")

    assert (page.status_code, page.headers["location"]) == (303, "/admin/login")
    assert login.status_code == 200
    assert "Painel do chat" in login.text
    assert data.status_code == 401


@pytest.mark.anyio
async def test_wrong_user_or_password_is_refused() -> None:
    async with _client(FakeEventStore(), password=PASSWORD) as client:
        wrong_password = await _login(client, password="errada")
        wrong_user = await _login(client, user="outro")
        data = await client.get("/admin/data")

    assert (wrong_password, wrong_user) == (401, 401)
    assert data.status_code == 401
    assert SESSION_COOKIE not in client.cookies


@pytest.mark.anyio
async def test_login_shows_the_panel_and_the_data_until_logout() -> None:
    async with _client(FakeEventStore(), password=PASSWORD) as client:
        status = await _login(client)
        page = await client.get("/admin")
        data = await client.get("/admin/data?days=30")
        login_again = await client.get("/admin/login")
        await client.post("/admin/logout")
        after_logout = await client.get("/admin/data")

    assert status == 204
    assert page.status_code == 200
    assert 'id="logout"' in page.text
    assert page.headers["cache-control"] == "no-store"
    assert data.json() == {"days": 30}
    assert login_again.headers["location"] == "/admin"
    assert after_logout.status_code == 401


@pytest.mark.anyio
async def test_session_cookie_is_http_only_and_strict() -> None:
    async with _client(FakeEventStore(), password=PASSWORD) as client:
        response = await client.post("/admin/login", json={"user": USER, "password": PASSWORD})

    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "path=/admin" in cookie


@pytest.mark.anyio
async def test_too_many_login_attempts_are_blocked() -> None:
    async with _client(FakeEventStore(), password=PASSWORD) as client:
        statuses = [await _login(client, password="errada") for _ in range(6)]
        right_password = await _login(client)

    assert statuses == [401] * 5 + [429]
    assert right_password == 429
