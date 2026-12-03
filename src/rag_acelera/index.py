"""Index in Postgres + pgvector: stores chunks with their vector and searches by meaning and word.

A single table (`chunks`), with two ways to find a chunk:

- `embedding` (pgvector): cosine distance between the question's vector and the chunk's.
  Finds synonyms and paraphrases ("ninguém me chama" -> resume lesson).
- `tsv` (Postgres full-text, Portuguese stemming without accents): finds exact words, proper
  names and acronyms ("LaTeX", "Portugal", "ATS"), where the vector sometimes misses.

Retrieval merges both rankings with Reciprocal Rank Fusion (RRF): each chunk earns
1 / (60 + rank) in every list it appears in, and the text part is multiplied by
DEFAULT_TEXT_WEIGHT. Measured with the eval (eval_retrieval.py, 24 questions): with weight 1
(classic RRF) full-text pulls wrong chunks on natural-language questions and recall@1 drops
from 0.79 (vector only) to 0.67. With weight 0.1 it becomes a tie-breaker and helps on exact
terms ("ATS", names): recall@1 0.83.

No HNSW index on purpose: with ~100 vectors exact search takes under 1 ms. An approximate
index only pays off with tens of thousands of rows.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from psycopg import AsyncConnection

from rag_acelera.chunking import Chunk
from rag_acelera.embeddings import Embedder

RRF_K = 60
DEFAULT_TEXT_WEIGHT = 0.1
DEFAULT_CANDIDATES = 20

# A plain literal (no f-string) so psycopg accepts it as safe SQL. 1536 = DIMENSIONS.
SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector SCHEMA public;
CREATE EXTENSION IF NOT EXISTS unaccent SCHEMA public;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_ts_config WHERE cfgname = 'pt_unaccent') THEN
        CREATE TEXT SEARCH CONFIGURATION pt_unaccent (COPY = portuguese);
        ALTER TEXT SEARCH CONFIGURATION pt_unaccent
            ALTER MAPPING FOR hword, hword_part, word WITH unaccent, portuguese_stem;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS chunks (
    key text PRIMARY KEY,
    path text NOT NULL,
    source text NOT NULL,
    section text NOT NULL,
    text text NOT NULL,
    campaign text,
    hash text NOT NULL,
    model text NOT NULL,
    embedding vector(1536) NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (
        to_tsvector('pt_unaccent', source || ' ' || section || ' ' || text)
    ) STORED,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
"""

HYBRID_SEARCH = """
WITH
filtered AS (
    SELECT * FROM chunks
    WHERE (campaign IS NULL OR campaign = %(campaign)s) AND model = %(model)s
),
by_vector AS (
    SELECT key,
           embedding <=> %(vector)s::vector AS distance,
           row_number() OVER (ORDER BY embedding <=> %(vector)s::vector) AS rank
    FROM filtered
    ORDER BY distance
    LIMIT %(candidates)s
),
query AS (
    -- plainto_tsquery joins the words with AND (all of them must appear). On a
    -- natural-language question that almost never matches, so we switch to OR.
    SELECT replace(plainto_tsquery('pt_unaccent', %(question)s)::text, '&', '|')::tsquery AS q
),
by_text AS (
    SELECT f.key,
           row_number() OVER (ORDER BY ts_rank_cd(f.tsv, q.q) DESC) AS rank
    FROM filtered f, query q
    WHERE f.tsv @@ q.q
    ORDER BY ts_rank_cd(f.tsv, q.q) DESC
    LIMIT %(candidates)s
)
SELECT c.key, c.path, c.source, c.section, c.text,
       COALESCE(1.0 / (%(rrf_k)s + v.rank), 0)
         + %(text_weight)s * COALESCE(1.0 / (%(rrf_k)s + t.rank), 0) AS score,
       v.rank AS vector_rank,
       t.rank AS text_rank,
       v.distance
FROM filtered c
LEFT JOIN by_vector v ON v.key = c.key
LEFT JOIN by_text t ON t.key = c.key
WHERE v.key IS NOT NULL OR t.key IS NOT NULL
ORDER BY score DESC, c.key
LIMIT %(k)s
"""


@dataclass(frozen=True)
class IngestSummary:
    total: int
    inserted: int
    updated: int
    unchanged: int
    removed: int
    embedding_tokens: int


@dataclass(frozen=True)
class SearchResult:
    key: str
    path: str
    source: str
    section: str
    text: str
    score: float
    vector_rank: int | None
    text_rank: int | None
    distance: float | None


async def create_schema(conn: AsyncConnection) -> None:
    await conn.execute(SCHEMA)


async def sync(conn: AsyncConnection, chunks: Sequence[Chunk], embedder: Embedder) -> IngestSummary:
    """Makes the table match the chunks: insert, update, delete. Running twice never duplicates.

    Only embeds what is new or changed (different text hash or model).
    """
    cursor = await conn.execute("SELECT key, hash, model FROM chunks")
    existing = {key: (h, model) for key, h, model in await cursor.fetchall()}

    changed = [c for c in chunks if existing.get(c.key) != (c.hash, embedder.model)]
    embeddings = None
    if changed:
        embeddings = await embedder.embed([c.embedding_text for c in changed])
    current_keys = {c.key for c in chunks}
    removed = [k for k in existing if k not in current_keys]

    async with conn.transaction():
        for chunk, vector in zip(changed, embeddings.vectors if embeddings else [], strict=True):
            await conn.execute(
                """
                INSERT INTO chunks
                    (key, path, source, section, text, campaign, hash, model, embedding)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector)
                ON CONFLICT (key) DO UPDATE SET
                    path = EXCLUDED.path, source = EXCLUDED.source,
                    section = EXCLUDED.section, text = EXCLUDED.text,
                    campaign = EXCLUDED.campaign, hash = EXCLUDED.hash,
                    model = EXCLUDED.model, embedding = EXCLUDED.embedding,
                    updated_at = now()
                """,
                (
                    chunk.key,
                    chunk.path,
                    chunk.source,
                    chunk.section,
                    chunk.text,
                    chunk.campaign,
                    chunk.hash,
                    embedder.model,
                    vector_literal(vector),
                ),
            )
        if removed:
            await conn.execute("DELETE FROM chunks WHERE key = ANY(%s)", (removed,))

    inserted = sum(1 for c in changed if c.key not in existing)
    return IngestSummary(
        total=len(chunks),
        inserted=inserted,
        updated=len(changed) - inserted,
        unchanged=len(chunks) - len(changed),
        removed=len(removed),
        embedding_tokens=embeddings.tokens if embeddings else 0,
    )


async def search(
    conn: AsyncConnection,
    *,
    vector: list[float],
    question: str,
    campaign: str,
    model: str,
    k: int,
    candidates: int = DEFAULT_CANDIDATES,
    text_weight: float = DEFAULT_TEXT_WEIGHT,
) -> list[SearchResult]:
    cursor = await conn.execute(
        HYBRID_SEARCH,
        {
            "vector": vector_literal(vector),
            "question": question,
            "campaign": campaign,
            "model": model,
            "k": k,
            "candidates": candidates,
            "rrf_k": RRF_K,
            "text_weight": text_weight,
        },
    )
    return [
        SearchResult(
            key=key,
            path=path,
            source=source,
            section=section,
            text=text,
            score=float(score),
            vector_rank=vector_rank,
            text_rank=text_rank,
            distance=None if distance is None else float(distance),
        )
        for (
            key,
            path,
            source,
            section,
            text,
            score,
            vector_rank,
            text_rank,
            distance,
        ) in await cursor.fetchall()
    ]


def vector_literal(vector: Sequence[float]) -> str:
    """Text format pgvector accepts: '[0.1,0.2,...]'."""
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"
