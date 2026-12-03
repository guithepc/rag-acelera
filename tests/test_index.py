"""Index tests against a real Postgres + pgvector (docker compose up -d).

Each test runs in its own schema, dropped at the end, so the real index is never touched.
Without a database the tests are skipped, except when REQUIRE_DB=1 (in CI).
"""

import hashlib
import math
import os
import re
import unicodedata
import uuid
from collections.abc import AsyncIterator

import psycopg
import pytest
from psycopg import AsyncConnection, sql

from rag_acelera.chunking import Chunk, split_into_chunks
from rag_acelera.content import Document
from rag_acelera.embeddings import DIMENSIONS, Embeddings
from rag_acelera.index import create_schema, search, sync

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://acelera:acelera@localhost:5433/acelera")
MODEL = "fake-bag-of-words"


class FakeEmbedder:
    """Vector = word counts hashed into 1536 positions. No API, deterministic.

    It does not understand meaning, but texts that share words end up close, which is
    enough to test retrieval and ingestion.
    """

    def __init__(self) -> None:
        self.received_texts: list[str] = []

    @property
    def model(self) -> str:
        return MODEL

    async def embed(self, texts: list[str]) -> Embeddings:
        self.received_texts.extend(texts)
        return Embeddings(vectors=[_vector(t) for t in texts], tokens=len(texts))


def _vector(text: str) -> list[float]:
    unaccented = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    vector = [0.0] * DIMENSIONS
    for word in re.findall(r"\w{3,}", unaccented):
        vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % DIMENSIONS] += 1.0
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / norm for x in vector]


def _chunks(*docs: tuple[str, str, str | None]) -> list[Chunk]:
    return [
        c
        for path, text, campaign in docs
        for c in split_into_chunks(Document(path=path, source=path, text=text, campaign=campaign))
    ]


KNOWLEDGE_BASE = (
    ("aulas/linkedin.md", "Como montar um perfil no LinkedIn que recrutadores encontram.", None),
    ("aulas/curriculo.md", "Como fazer um currículo estratégico com resultados em números.", None),
    ("aulas/portugal.md", "Como migrar para Portugal trabalhando com tecnologia.", None),
    ("oferta-promo.md", "Bônus exclusivo da promoção: mentoria em grupo.", "promo"),
)


@pytest.fixture
async def conn() -> AsyncIterator[AsyncConnection]:
    try:
        connection = await AsyncConnection.connect(DATABASE_URL, autocommit=True)
    except psycopg.OperationalError:
        if os.environ.get("REQUIRE_DB") == "1":
            raise
        pytest.skip("Postgres is down (run docker compose up -d --wait)")
    schema = sql.Identifier(f"test_{uuid.uuid4().hex[:8]}")
    await connection.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
    await connection.execute(sql.SQL("SET search_path TO {}, public").format(schema))
    await create_schema(connection)
    try:
        yield connection
    finally:
        await connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        await connection.close()


async def _search(conn: AsyncConnection, question: str, campaign: str = "promo") -> list[str]:
    results = await search(
        conn, vector=_vector(question), question=question, campaign=campaign, model=MODEL, k=3
    )
    return [r.path for r in results]


@pytest.mark.anyio
async def test_ingest_stores_every_chunk(conn: AsyncConnection) -> None:
    summary = await sync(conn, _chunks(*KNOWLEDGE_BASE), FakeEmbedder())

    assert (summary.total, summary.inserted) == (4, 4)


@pytest.mark.anyio
async def test_running_again_neither_duplicates_nor_embeds(conn: AsyncConnection) -> None:
    await sync(conn, _chunks(*KNOWLEDGE_BASE), FakeEmbedder())
    embedder = FakeEmbedder()

    summary = await sync(conn, _chunks(*KNOWLEDGE_BASE), embedder)

    assert (summary.total, summary.unchanged, summary.inserted) == (4, 4, 0)
    assert embedder.received_texts == []
    cursor = await conn.execute("SELECT count(*) FROM chunks")
    assert await cursor.fetchone() == (4,)


@pytest.mark.anyio
async def test_editing_a_lesson_re_embeds_only_its_chunk(conn: AsyncConnection) -> None:
    await sync(conn, _chunks(*KNOWLEDGE_BASE), FakeEmbedder())
    edited = [
        (p, t + " Atualizada." if p == "aulas/portugal.md" else t, c) for p, t, c in KNOWLEDGE_BASE
    ]
    embedder = FakeEmbedder()

    summary = await sync(conn, _chunks(*edited), embedder)

    assert (summary.updated, summary.unchanged) == (1, 3)
    assert len(embedder.received_texts) == 1
    assert "Portugal" in embedder.received_texts[0]


@pytest.mark.anyio
async def test_deleted_file_leaves_the_index(conn: AsyncConnection) -> None:
    await sync(conn, _chunks(*KNOWLEDGE_BASE), FakeEmbedder())

    summary = await sync(conn, _chunks(*KNOWLEDGE_BASE[:3]), FakeEmbedder())

    assert summary.removed == 1


@pytest.mark.anyio
async def test_search_returns_the_relevant_chunk_first(conn: AsyncConnection) -> None:
    await sync(conn, _chunks(*KNOWLEDGE_BASE), FakeEmbedder())

    assert (await _search(conn, "como melhorar meu perfil do LinkedIn"))[0] == "aulas/linkedin.md"


@pytest.mark.anyio
async def test_word_search_ignores_accents(conn: AsyncConnection) -> None:
    await sync(conn, _chunks(*KNOWLEDGE_BASE), FakeEmbedder())

    results = await search(
        conn, vector=[0.0] * DIMENSIONS, question="curriculo", campaign="promo", model=MODEL, k=3
    )

    assert results[0].path == "aulas/curriculo.md"
    assert results[0].text_rank == 1


@pytest.mark.anyio
async def test_chunk_from_another_campaign_is_hidden(conn: AsyncConnection) -> None:
    await sync(conn, _chunks(*KNOWLEDGE_BASE), FakeEmbedder())

    assert "oferta-promo.md" in await _search(conn, "bônus mentoria", campaign="promo")
    assert "oferta-promo.md" not in await _search(conn, "bônus mentoria", campaign="regular")
