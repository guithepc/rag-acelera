"""Generator for OpenAI-compatible chat APIs (Groq).

Same retrieval, same prompt and same events as the Claude agent, so the two can be compared
answer for answer. Only the model call changes.

Groq specifics (docs read on 2026-12-03):
- base URL https://api.groq.com/openai/v1, key in GROQ_API_KEY
- prompt caching is automatic and prefix-based on the gpt-oss models, at 50% off; the usage
  object reports it in prompt_tokens_details.cached_tokens
- gpt-oss models reason before answering; reasoning_effort controls how much (like Claude's
  effort). The reasoning comes in a separate field and never reaches the lead.
"""

import time
from collections.abc import AsyncIterator, Mapping
from typing import Any, Literal, cast

from openai import AsyncOpenAI
from openai.types.chat import (
    ChatCompletionAssistantMessageParam,
    ChatCompletionMessageParam,
    ChatCompletionSystemMessageParam,
    ChatCompletionUserMessageParam,
)

from rag_acelera.agent import (
    Done,
    Event,
    Message,
    TextDelta,
    Usage,
    retrieve_for,
    with_retrieval,
)
from rag_acelera.prompt import format_chunks
from rag_acelera.retrieval import Retriever

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
ReasoningEffort = Literal["low", "medium", "high"]

# (input, output, cached input) in USD per million tokens, from Groq's models page.
# Llama prices are "contact sales" on Groq, so their cost is reported as unknown.
GROQ_PRICES_USD_PER_MILLION: dict[str, tuple[float, float, float]] = {
    "openai/gpt-oss-120b": (0.33, 0.71, 0.165),
    "openai/gpt-oss-20b": (0.17, 0.36, 0.085),
}
REASONING_MODELS_PREFIX = "openai/gpt-oss"


class OpenAICompatibleAgent:
    def __init__(
        self,
        client: AsyncOpenAI,
        fixed_prompt: str,
        model: str,
        max_tokens: int,
        retriever: Retriever | None = None,
        reasoning_effort: ReasoningEffort = "low",
    ) -> None:
        self._client = client
        self._fixed_prompt = fixed_prompt
        self._model = model
        self._max_tokens = max_tokens
        self._retriever = retriever
        self._reasoning_effort: ReasoningEffort = reasoning_effort

    async def respond(self, messages: list[Message]) -> AsyncIterator[Event]:
        start = time.perf_counter()
        first_token: float | None = None
        retrieval = await retrieve_for(self._retriever, messages)
        # One system message: the fixed part first, so the cached prefix is the same on
        # every request, then the retrieved chunks.
        system = self._fixed_prompt
        if retrieval is not None:
            system = f"{system}\n\n{format_chunks(retrieval.results)}"
        api_messages: list[ChatCompletionMessageParam] = [
            ChatCompletionSystemMessageParam(role="system", content=system)
        ]
        api_messages += [_to_api(m) for m in messages]

        extra: dict[str, Any] = {}
        if self._model.startswith(REASONING_MODELS_PREFIX):
            extra["reasoning_effort"] = self._reasoning_effort
        stream = await self._client.chat.completions.create(
            model=self._model,
            messages=api_messages,
            max_completion_tokens=self._max_tokens,
            stream=True,
            stream_options={"include_usage": True},
            **extra,
        )
        usage_raw: Mapping[str, object] = {}
        model = self._model
        stop_reason: str | None = None
        async for chunk in stream:
            model = chunk.model or model
            if chunk.usage is not None:
                usage_raw = chunk.usage.model_dump()
            elif groq_usage := _groq_usage(chunk.model_extra):
                usage_raw = groq_usage
            for choice in chunk.choices:
                if choice.finish_reason:
                    stop_reason = choice.finish_reason
                if text := choice.delta.content:
                    if first_token is None:
                        first_token = time.perf_counter() - start
                    yield TextDelta(text)

        usage = usage_from_openai(
            model, usage_raw, time.perf_counter() - start, first_token, stop_reason
        )
        yield Done(with_retrieval(usage, retrieval))


def _to_api(message: Message) -> ChatCompletionMessageParam:
    if message.role == "user":
        return ChatCompletionUserMessageParam(role="user", content=message.content)
    return ChatCompletionAssistantMessageParam(role="assistant", content=message.content)


def usage_from_openai(
    model: str,
    usage_raw: Mapping[str, object],
    latency: float,
    first_token: float | None,
    stop_reason: str | None,
) -> Usage:
    """Maps an OpenAI-style usage dict to our Usage."""
    prompt = _int(usage_raw, "prompt_tokens")
    completion = _int(usage_raw, "completion_tokens")
    details = usage_raw.get("prompt_tokens_details")
    cached = _int(cast(Mapping[str, object], details), "cached_tokens") if details else 0
    uncached = prompt - cached
    return Usage(
        model=model,
        input_tokens=uncached,
        cache_read_tokens=cached,
        cache_write_tokens=0,
        output_tokens=completion,
        cost_usd=groq_cost_usd(model, uncached, cached, completion),
        latency_s=round(latency, 3),
        first_token_s=None if first_token is None else round(first_token, 3),
        stop_reason=stop_reason,
    )


def groq_cost_usd(model: str, uncached: int, cached: int, output: int) -> float | None:
    prices = GROQ_PRICES_USD_PER_MILLION.get(model)
    if prices is None:
        return None
    input_price, output_price, cached_price = prices
    total = uncached * input_price + cached * cached_price + output * output_price
    return round(total / 1_000_000, 6)


def _int(data: Mapping[str, object], key: str) -> int:
    value = data.get(key)
    return value if isinstance(value, int) else 0


def _groq_usage(extra: Mapping[str, object] | None) -> Mapping[str, object] | None:
    """Older Groq responses put the streamed usage under x_groq.usage."""
    groq = (extra or {}).get("x_groq")
    if not isinstance(groq, dict):
        return None
    usage = cast(dict[str, object], groq).get("usage")
    return cast(Mapping[str, object], usage) if isinstance(usage, dict) else None
