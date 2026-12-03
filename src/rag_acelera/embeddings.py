"""Embeddings: turn text into a vector (a list of numbers) that represents its meaning.

Texts with similar meaning become nearby vectors. That is what lets "ninguém me chama pra
entrevista" find the resume lesson without sharing a single word with it.

Ingestion and retrieval must use the SAME model: vectors from different models are not
comparable. That is why the model is stored on every row in the database.
"""

from dataclasses import dataclass
from typing import Protocol

from openai import AsyncOpenAI

DEFAULT_MODEL = "text-embedding-3-small"
DIMENSIONS = 1536
PRICE_USD_PER_MILLION: dict[str, float] = {
    "text-embedding-3-small": 0.02,
    "text-embedding-3-large": 0.13,
}
MAX_BATCH = 512


@dataclass(frozen=True)
class Embeddings:
    vectors: list[list[float]]
    tokens: int


class Embedder(Protocol):
    @property
    def model(self) -> str: ...

    async def embed(self, texts: list[str]) -> Embeddings: ...


class OpenAIEmbedder:
    def __init__(self, client: AsyncOpenAI, model: str = DEFAULT_MODEL) -> None:
        self._client = client
        self._model = model

    @property
    def model(self) -> str:
        return self._model

    async def embed(self, texts: list[str]) -> Embeddings:
        vectors: list[list[float]] = []
        tokens = 0
        for start in range(0, len(texts), MAX_BATCH):
            batch = texts[start : start + MAX_BATCH]
            response = await self._client.embeddings.create(
                model=self._model, input=batch, dimensions=DIMENSIONS
            )
            vectors.extend(item.embedding for item in sorted(response.data, key=lambda d: d.index))
            tokens += response.usage.total_tokens
        return Embeddings(vectors=vectors, tokens=tokens)


def embedding_cost_usd(model: str, tokens: int) -> float | None:
    price = PRICE_USD_PER_MILLION.get(model)
    return None if price is None else round(tokens * price / 1_000_000, 8)
