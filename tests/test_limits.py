import json
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from rag_acelera.agent import Done, Event, Message, TextDelta, Usage
from rag_acelera.limits import DailyBudget, Limits, RateLimiter, contact_text
from rag_acelera.main import create_app
from rag_acelera.usage_log import UsageLog

USAGE = Usage(
    model="claude-haiku-5-5",
    input_tokens=10,
    cache_read_tokens=0,
    cache_write_tokens=0,
    output_tokens=5,
    cost_usd=0.40,
    latency_s=0.1,
    first_token_s=0.05,
    stop_reason="end_turn",
    retrieval_cost_usd=0.10,
)
QUESTION = {"messages": [{"role": "user", "content": "Oi"}]}
CONTACT = "e-mail contato@exemplo.com"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class CountingResponder:
    def __init__(self, usage: Usage = USAGE) -> None:
        self.calls = 0
        self.received: list[Message] = []
        self._usage = usage

    async def respond(self, messages: list[Message]) -> AsyncIterator[Event]:
        self.calls += 1
        self.received = messages
        yield TextDelta("Olá!")
        yield Done(self._usage)


def _events(body: str) -> list[dict[str, object]]:
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


def _client(
    responder: CountingResponder, limits: Limits, usage_log: UsageLog | None = None
) -> httpx.AsyncClient:
    app = create_app(responder, usage_log, limits=limits)
    transport = httpx.ASGITransport(app=app, client=("10.0.0.9", 1234))
    return httpx.AsyncClient(transport=transport, base_url="http://test")


@pytest.mark.anyio
async def test_over_the_minute_limit_gets_a_friendly_reply_without_the_model() -> None:
    clock = Clock()
    responder = CountingResponder()
    limits = Limits(rate=RateLimiter(per_minute=2, per_day=100, clock=clock), contact=CONTACT)

    async with _client(responder, limits) as client:
        first = [await client.post("/chat", json=QUESTION) for _ in range(2)]
        limited = await client.post("/chat", json=QUESTION)
        clock.now += timedelta(seconds=61)
        after_a_minute = await client.post("/chat", json=QUESTION)

    assert all(_events(r.text)[-1].get("limited") is None for r in first)
    assert limited.status_code == 200
    events = _events(limited.text)
    assert [e["type"] for e in events] == ["text", "done"]
    assert "minutinho" in str(events[0]["text"])
    assert CONTACT in str(events[0]["text"])
    assert events[1] == {"type": "done", "limited": "rate"}
    assert _events(after_a_minute.text)[-1].get("limited") is None
    assert responder.calls == 3


@pytest.mark.anyio
async def test_over_the_day_limit_waits_for_the_next_utc_day() -> None:
    clock = Clock()
    responder = CountingResponder()
    limits = Limits(rate=RateLimiter(per_minute=100, per_day=3, clock=clock))

    async with _client(responder, limits) as client:
        for _ in range(3):
            await client.post("/chat", json=QUESTION)
        limited = await client.post("/chat", json=QUESTION)
        clock.now = datetime(2026, 1, 11, 0, 0, 1, tzinfo=UTC)
        next_day = await client.post("/chat", json=QUESTION)

    events = _events(limited.text)
    assert "limite de mensagens" in str(events[0]["text"])
    assert events[1] == {"type": "done", "limited": "rate"}
    assert _events(next_day.text)[-1].get("limited") is None
    assert responder.calls == 4


@pytest.mark.anyio
async def test_budget_cap_stops_calling_the_model(tmp_path: Path) -> None:
    clock = Clock()
    responder = CountingResponder()
    log_file = tmp_path / "usage.jsonl"
    budget = DailyBudget(limit_usd=1.0, usage_log=log_file, clock=clock)
    limits = Limits(budget=budget, contact=CONTACT)

    async with _client(responder, limits, UsageLog(log_file)) as client:
        answered = [await client.post("/chat", json=QUESTION) for _ in range(2)]
        paused = await client.post("/chat", json=QUESTION)

    assert all(_events(r.text)[-1].get("limited") is None for r in answered)
    assert budget.spent_usd == pytest.approx(1.0)  # model + embeddings, twice
    events = _events(paused.text)
    assert "pausado" in str(events[0]["text"])
    assert CONTACT in str(events[0]["text"])
    assert events[1] == {"type": "done", "limited": "budget"}
    assert responder.calls == 2
    assert len(log_file.read_text().splitlines()) == 2


def test_restart_picks_up_todays_spend_from_the_usage_log(tmp_path: Path) -> None:
    clock = Clock()
    log_file = tmp_path / "usage.jsonl"
    UsageLog(log_file).write("Oi", "Olá!", USAGE)  # written now, by the real clock
    today = datetime.now(UTC)
    lines = [
        {"at": today.isoformat(), "cost_usd": 0.25, "retrieval_cost_usd": None},
        {"at": (today - timedelta(days=1)).isoformat(), "cost_usd": 9.0},
        {"at": today.isoformat(), "cost_usd": None},
        {"cost_usd": 9.0},
    ]
    with log_file.open("a") as f:
        f.writelines(json.dumps(line) + "\n" for line in lines)
        f.write("not json\n")

    clock.now = today
    budget = DailyBudget(limit_usd=0.75, usage_log=log_file, clock=clock)

    assert budget.spent_usd == pytest.approx(0.75)
    assert budget.exceeded()
    clock.now = today + timedelta(days=1)
    assert budget.spent_usd == 0
    assert not budget.exceeded()


def test_missing_usage_log_starts_at_zero(tmp_path: Path) -> None:
    budget = DailyBudget(limit_usd=1.0, usage_log=tmp_path / "none.jsonl")

    budget.add(replace(USAGE, cost_usd=None, retrieval_cost_usd=None))

    assert budget.spent_usd == 0


@pytest.mark.anyio
async def test_behind_the_proxy_the_visitor_is_the_ip_traefik_appended() -> None:
    responder = CountingResponder()
    limits = Limits(rate=RateLimiter(per_minute=1, per_day=100), trust_proxy=True)

    async with _client(responder, limits) as client:
        a = await client.post("/chat", json=QUESTION, headers={"x-forwarded-for": "1.1.1.1"})
        b = await client.post("/chat", json=QUESTION, headers={"x-forwarded-for": "2.2.2.2"})
        # A forged left-most entry does not give a new identity.
        forged = await client.post(
            "/chat", json=QUESTION, headers={"x-forwarded-for": "9.9.9.9, 2.2.2.2"}
        )

    assert _events(a.text)[-1].get("limited") is None
    assert _events(b.text)[-1].get("limited") is None
    assert _events(forged.text)[-1] == {"type": "done", "limited": "rate"}


@pytest.mark.anyio
async def test_without_the_proxy_x_forwarded_for_is_ignored() -> None:
    responder = CountingResponder()
    limits = Limits(rate=RateLimiter(per_minute=1, per_day=100), trust_proxy=False)

    async with _client(responder, limits) as client:
        await client.post("/chat", json=QUESTION, headers={"x-forwarded-for": "1.1.1.1"})
        second = await client.post("/chat", json=QUESTION, headers={"x-forwarded-for": "2.2.2.2"})

    assert _events(second.text)[-1] == {"type": "done", "limited": "rate"}


def test_rate_limiter_memory_is_bounded() -> None:
    limiter = RateLimiter(per_minute=1, per_day=1, max_visitors=3)

    for n in range(10):
        assert limiter.hit(f"10.0.0.{n}") is None

    assert len(limiter) == 3


def test_contact_comes_from_the_facts() -> None:
    facts = {"contato": {"whatsapp": "https://wa.me/550000", "email": "x@exemplo.com"}}

    assert contact_text(facts) == "WhatsApp https://wa.me/550000 ou e-mail x@exemplo.com"
    assert contact_text({}) == ""


def test_reply_without_contact_has_no_contact_sentence() -> None:
    assert "equipe agora" not in Limits().reply("rate_minute")
