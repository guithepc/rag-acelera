"""Retrieval: from the conversation to the chunks that go to the model."""

import asyncio
import time
from dataclasses import dataclass
from typing import Protocol

from psycopg_pool import AsyncConnectionPool

from rag_acelera.embeddings import Embedder
from rag_acelera.index import DEFAULT_TEXT_WEIGHT, SearchResult, search

DEFAULT_TOP_K = 5
QUESTIONS_IN_QUERY = 2


@dataclass(frozen=True)
class Retrieval:
    query: str
    results: list[SearchResult]
    embedding_model: str
    embedding_tokens: int
    latency_s: float


class Retriever(Protocol):
    async def retrieve(self, user_questions: list[str]) -> Retrieval: ...


def build_query(user_questions: list[str]) -> str:
    """Text used for search: the user's latest questions, oldest to newest.

    In a conversation, "e quanto tempo leva?" on its own finds nothing. Joining it with the
    previous question solves most cases without an extra model call. The full version
    (rewriting the question with an LLM) waits until the eval shows it is needed.
    """
    return "\n".join(user_questions[-QUESTIONS_IN_QUERY:])


class PostgresRetriever:
    def __init__(
        self,
        pool: AsyncConnectionPool,
        embedder: Embedder,
        campaign: str,
        k: int = DEFAULT_TOP_K,
        text_weight: float = DEFAULT_TEXT_WEIGHT,
    ) -> None:
        self._pool = pool
        self._embedder = embedder
        self._campaign = campaign
        self._k = k
        self._text_weight = text_weight
        self._opened = False
        self._lock = asyncio.Lock()

    async def retrieve(self, user_questions: list[str]) -> Retrieval:
        start = time.perf_counter()
        await self._open()
        query = build_query(user_questions)
        embeddings = await self._embedder.embed([query])
        async with self._pool.connection() as conn:
            results = await search(
                conn,
                vector=embeddings.vectors[0],
                question=query,
                campaign=self._campaign,
                model=self._embedder.model,
                k=self._k,
                text_weight=self._text_weight,
            )
        return Retrieval(
            query=query,
            results=results,
            embedding_model=self._embedder.model,
            embedding_tokens=embeddings.tokens,
            latency_s=round(time.perf_counter() - start, 3),
        )

    async def _open(self) -> None:
        async with self._lock:
            if not self._opened:
                await self._pool.open(wait=True)
                self._opened = True
