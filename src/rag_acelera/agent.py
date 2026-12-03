import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from typing import Literal, Protocol

from anthropic import AsyncAnthropic, omit
from anthropic.types.beta import (
    BetaAssistantMessageParam,
    BetaMessage,
    BetaMessageParam,
    BetaTextBlockParam,
    BetaUserMessageParam,
)

from rag_acelera.embeddings import embedding_cost_usd
from rag_acelera.prompt import format_chunks
from rag_acelera.retrieval import Retrieval, Retriever

Role = Literal["user", "assistant"]
Effort = Literal["low", "medium", "high", "xhigh", "max"]
Mode = Literal["rag", "full_context"]

FALLBACK_BETA = "server-side-fallback-2026-07-01"
MODELS_WITH_FALLBACK = frozenset({"claude-opus-5-5", "claude-sonnet-5-5"})
# Shown to the lead, so it stays in Portuguese.
REFUSAL_REPLY = (
    "Não consigo ajudar com isso por aqui. Posso tirar alguma dúvida sobre o Acelera Dev?"
)

# (input, output, cache read) in USD per million tokens.
PRICES_USD_PER_MILLION: dict[str, tuple[float, float, float]] = {
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}
CACHE_WRITE_MULTIPLIER = 1.25


@dataclass(frozen=True)
class Message:
    role: Role
    content: str


@dataclass(frozen=True)
class Usage:
    model: str
    input_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    output_tokens: int
    cost_usd: float | None
    latency_s: float
    first_token_s: float | None
    stop_reason: str | None
    mode: Mode = "full_context"
    retrieval_s: float | None = None
    embedding_tokens: int = 0
    retrieval_cost_usd: float | None = None
    chunks: tuple[str, ...] = ()


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class Done:
    usage: Usage


Event = TextDelta | Done


class Responder(Protocol):
    def respond(self, messages: list[Message]) -> AsyncIterator[Event]: ...


class Agent:
    """Answers with streaming.

    Without a retriever (full-context mode), the fixed prompt already holds the whole
    knowledge base. With a retriever (RAG mode), the fixed prompt holds only persona, rules
    and facts, and the chunks retrieved for the question go into a second block, after the
    cache breakpoint.
    """

    def __init__(
        self,
        client: AsyncAnthropic,
        fixed_prompt: str,
        model: str,
        effort: Effort,
        max_tokens: int,
        retriever: Retriever | None = None,
    ) -> None:
        self._client = client
        self._fixed_prompt = fixed_prompt
        self._model = model
        self._effort: Effort = effort
        self._max_tokens = max_tokens
        self._retriever = retriever

    async def respond(self, messages: list[Message]) -> AsyncIterator[Event]:
        start = time.perf_counter()
        first_token: float | None = None
        retrieval = await self._retrieve(messages)
        history = [_to_api(m) for m in messages]
        with_fallback = self._model in MODELS_WITH_FALLBACK
        async with self._client.beta.messages.stream(
            model=self._model,
            max_tokens=self._max_tokens,
            system=self._system(retrieval),
            output_config={"effort": self._effort},
            messages=history,
            betas=[FALLBACK_BETA] if with_fallback else omit,
            fallbacks="default" if with_fallback else omit,
        ) as stream:
            async for text in stream.text_stream:
                if first_token is None:
                    first_token = time.perf_counter() - start
                yield TextDelta(text)
            final = await stream.get_final_message()

        if final.stop_reason == "refusal":
            yield TextDelta(REFUSAL_REPLY)
        yield Done(_usage(final, time.perf_counter() - start, first_token, retrieval))

    async def _retrieve(self, messages: list[Message]) -> Retrieval | None:
        return await retrieve_for(self._retriever, messages)

    def _system(self, retrieval: Retrieval | None) -> list[BetaTextBlockParam]:
        fixed: BetaTextBlockParam = {
            "type": "text",
            "text": self._fixed_prompt,
            "cache_control": {"type": "ephemeral"},
        }
        if retrieval is None:
            return [fixed]
        return [fixed, {"type": "text", "text": format_chunks(retrieval.results)}]


def _to_api(message: Message) -> BetaMessageParam:
    if message.role == "user":
        return BetaUserMessageParam(role="user", content=message.content)
    return BetaAssistantMessageParam(role="assistant", content=message.content)


def _usage(
    final: BetaMessage,
    latency: float,
    first_token: float | None,
    retrieval: Retrieval | None,
) -> Usage:
    u = final.usage
    cache_read = u.cache_read_input_tokens or 0
    cache_write = u.cache_creation_input_tokens or 0
    usage = Usage(
        model=final.model,
        input_tokens=u.input_tokens,
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
        output_tokens=u.output_tokens,
        cost_usd=cost_usd(final.model, u.input_tokens, cache_read, cache_write, u.output_tokens),
        latency_s=round(latency, 3),
        first_token_s=None if first_token is None else round(first_token, 3),
        stop_reason=final.stop_reason,
    )
    return with_retrieval(usage, retrieval)


async def retrieve_for(retriever: Retriever | None, messages: list[Message]) -> Retrieval | None:
    """Runs retrieval on the user's questions, or returns None in full-context mode."""
    if retriever is None:
        return None
    return await retriever.retrieve([m.content for m in messages if m.role == "user"])


def with_retrieval(usage: Usage, retrieval: Retrieval | None) -> Usage:
    """Adds the retrieval fields and the embedding cost to a generator's usage."""
    if retrieval is None:
        return usage
    retrieval_cost = embedding_cost_usd(retrieval.embedding_model, retrieval.embedding_tokens)
    total = usage.cost_usd
    if total is not None and retrieval_cost is not None:
        total = round(total + retrieval_cost, 6)
    return replace(
        usage,
        cost_usd=total,
        mode="rag",
        retrieval_s=retrieval.latency_s,
        embedding_tokens=retrieval.embedding_tokens,
        retrieval_cost_usd=retrieval_cost,
        chunks=tuple(r.key for r in retrieval.results),
    )


def cost_usd(
    model: str,
    input_tokens: int,
    cache_read_tokens: int,
    cache_write_tokens: int,
    output_tokens: int,
) -> float | None:
    prices = PRICES_USD_PER_MILLION.get(model)
    if prices is None:
        return None
    input_price, output_price, cache_read_price = prices
    total = (
        input_tokens * input_price
        + cache_write_tokens * input_price * CACHE_WRITE_MULTIPLIER
        + cache_read_tokens * cache_read_price
        + output_tokens * output_price
    )
    return round(total / 1_000_000, 6)
