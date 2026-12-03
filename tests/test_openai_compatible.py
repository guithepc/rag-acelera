from collections.abc import AsyncIterator
from typing import Any

import pytest
from openai.types.chat import ChatCompletionChunk

from rag_acelera.agent import Done, Event, Message, TextDelta
from rag_acelera.openai_compatible import (
    OpenAICompatibleAgent,
    groq_cost_usd,
    usage_from_openai,
)


def _chunk(
    content: str | None, *, finish: str | None = None, usage: dict[str, object] | None = None
) -> ChatCompletionChunk:
    choices = (
        [] if usage else [{"index": 0, "delta": {"content": content}, "finish_reason": finish}]
    )
    return ChatCompletionChunk.model_validate(
        {
            "id": "c1",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": "openai/gpt-oss-120b",
            "choices": choices,
            "usage": usage,
        }
    )


class FakeCompletions:
    def __init__(self) -> None:
        self.kwargs: dict[str, Any] = {}

    async def create(self, **kwargs: object) -> AsyncIterator[ChatCompletionChunk]:
        self.kwargs = dict(kwargs)

        async def stream() -> AsyncIterator[ChatCompletionChunk]:
            yield _chunk("Olá, ")
            yield _chunk("tudo bem?", finish="stop")
            yield _chunk(
                None,
                usage={
                    "prompt_tokens": 4000,
                    "completion_tokens": 100,
                    "total_tokens": 4100,
                    "prompt_tokens_details": {"cached_tokens": 3000},
                },
            )

        return stream()


class FakeChat:
    def __init__(self) -> None:
        self.completions = FakeCompletions()


class FakeClient:
    def __init__(self) -> None:
        self.chat = FakeChat()


async def _collect(agent: OpenAICompatibleAgent) -> list[Event]:
    return [e async for e in agent.respond([Message("user", "Oi")])]


@pytest.mark.anyio
async def test_streams_text_and_reports_cached_usage() -> None:
    client = FakeClient()
    agent = OpenAICompatibleAgent(
        client=client,  # type: ignore[arg-type]
        fixed_prompt="PROMPT FIXO",
        model="openai/gpt-oss-120b",
        max_tokens=500,
    )

    events = await _collect(agent)

    texts = [e.text for e in events if isinstance(e, TextDelta)]
    assert texts == ["Olá, ", "tudo bem?"]
    done = events[-1]
    assert isinstance(done, Done)
    assert (done.usage.input_tokens, done.usage.cache_read_tokens) == (1000, 3000)
    assert done.usage.output_tokens == 100
    assert done.usage.stop_reason == "stop"
    assert done.usage.cost_usd == groq_cost_usd("openai/gpt-oss-120b", 1000, 3000, 100)


@pytest.mark.anyio
async def test_sends_one_system_message_and_reasoning_effort_for_gpt_oss() -> None:
    client = FakeClient()
    agent = OpenAICompatibleAgent(
        client=client,  # type: ignore[arg-type]
        fixed_prompt="PROMPT FIXO",
        model="openai/gpt-oss-120b",
        max_tokens=500,
    )

    await _collect(agent)

    kwargs = client.chat.completions.kwargs
    assert kwargs["messages"][0] == {"role": "system", "content": "PROMPT FIXO"}
    assert kwargs["messages"][1] == {"role": "user", "content": "Oi"}
    assert kwargs["reasoning_effort"] == "low"
    assert kwargs["stream_options"] == {"include_usage": True}


@pytest.mark.anyio
async def test_llama_does_not_get_reasoning_effort() -> None:
    client = FakeClient()
    agent = OpenAICompatibleAgent(
        client=client,  # type: ignore[arg-type]
        fixed_prompt="P",
        model="llama-3.3-70b-versatile",
        max_tokens=500,
    )

    await _collect(agent)

    assert "reasoning_effort" not in client.chat.completions.kwargs


def test_cached_tokens_cost_half_on_gpt_oss() -> None:
    full = groq_cost_usd("openai/gpt-oss-120b", 1_000_000, 0, 0)
    cached = groq_cost_usd("openai/gpt-oss-120b", 0, 1_000_000, 0)

    assert (full, cached) == (0.33, 0.165)


def test_model_without_public_price_has_unknown_cost() -> None:
    usage = usage_from_openai(
        "llama-3.3-70b-versatile", {"prompt_tokens": 10, "completion_tokens": 5}, 1.0, 0.2, "stop"
    )

    assert usage.cost_usd is None
    assert (usage.input_tokens, usage.cache_read_tokens) == (10, 0)
