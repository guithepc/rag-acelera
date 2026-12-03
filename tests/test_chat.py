import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import httpx2
import pytest
from anthropic import APIConnectionError

from rag_acelera.agent import Done, Event, Message, Responder, TextDelta, Usage, cost_usd
from rag_acelera.main import create_app
from rag_acelera.usage_log import UsageLog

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
        yield TextDelta("Olá, ")
        yield TextDelta("tudo bem?")
        yield Done(USAGE)


class BrokenResponder:
    async def respond(self, messages: list[Message]) -> AsyncIterator[Event]:
        if messages:
            raise APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))
        yield TextDelta("")


def _events(body: str) -> list[dict[str, object]]:
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


async def _post(
    agent: Responder, payload: object, usage_log: UsageLog | None = None
) -> httpx.Response:
    app = create_app(agent, usage_log)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post("/chat", json=payload)


@pytest.mark.anyio
async def test_chat_streams_text_and_logs_usage(tmp_path: Path) -> None:
    responder = FakeResponder()
    file = tmp_path / "log.jsonl"

    response = await _post(
        responder,
        {"messages": [{"role": "user", "content": "Quanto custa?"}]},
        UsageLog(file),
    )

    events = _events(response.text)
    assert [e["type"] for e in events] == ["text", "text", "done"]
    assert "".join(str(e["text"]) for e in events if e["type"] == "text") == "Olá, tudo bem?"
    assert events[-1] == {"type": "done", "model": "claude-haiku-5-5", "cost_usd": 0.000004}
    assert responder.received == [Message("user", "Quanto custa?")]
    line = json.loads(file.read_text())
    assert line["question"] == "Quanto custa?"
    assert line["answer_length"] == len("Olá, tudo bem?")
    assert line["output_tokens"] == 5
    assert line["mode"] == "full_context"


@pytest.mark.anyio
async def test_last_message_must_come_from_the_user() -> None:
    response = await _post(
        FakeResponder(),
        {"messages": [{"role": "assistant", "content": "Oi"}]},
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_message_too_long_is_rejected() -> None:
    response = await _post(
        FakeResponder(),
        {"messages": [{"role": "user", "content": "a" * 2001}]},
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_too_many_messages_are_rejected() -> None:
    messages = [{"role": "user", "content": "Oi"}] * 31

    response = await _post(FakeResponder(), {"messages": messages})

    assert response.status_code == 422


@pytest.mark.anyio
async def test_model_failure_becomes_a_friendly_message() -> None:
    response = await _post(
        BrokenResponder(),
        {"messages": [{"role": "user", "content": "Oi"}]},
    )

    assert _events(response.text) == [
        {
            "type": "error",
            "text": "Tive um problema para responder agora. Tenta de novo em instantes?",
        }
    ]


def test_cost_adds_input_cache_and_output() -> None:
    cost = cost_usd(
        "claude-opus-5-5",
        input_tokens=1000,
        cache_read_tokens=10000,
        cache_write_tokens=0,
        output_tokens=200,
    )

    assert cost == pytest.approx((1000 * 4 + 10000 * 0.20 + 200 * 20) / 1_000_000)


def test_unknown_model_cost_is_none() -> None:
    assert cost_usd("model-x", 1, 1, 1, 1) is None
