"""Ingestion: reads the public knowledge base, splits it into chunks, embeds and stores in Postgres.

Run it whenever the content changes:

    uv run --env-file .env python -m rag_acelera.ingest

Private files are dropped by the loader (`load_public_documents`), before any chunking or
OpenAI call. Running again with no changes generates no embeddings at all.
"""

import asyncio
import os
import sys

from openai import AsyncOpenAI
from psycopg import AsyncConnection

from rag_acelera.chunking import split_into_chunks
from rag_acelera.config import load_config
from rag_acelera.content import load_public_documents
from rag_acelera.embeddings import OpenAIEmbedder, embedding_cost_usd
from rag_acelera.index import IngestSummary, create_schema, sync


async def ingest() -> IngestSummary:
    config = load_config()
    documents = load_public_documents(config.content_dir)
    chunks = [c for doc in documents for c in split_into_chunks(doc)]
    embedder = OpenAIEmbedder(AsyncOpenAI(), config.embedding_model)
    async with await AsyncConnection.connect(config.database_url) as conn:
        await create_schema(conn)
        summary = await sync(conn, chunks, embedder)
    cost = embedding_cost_usd(embedder.model, summary.embedding_tokens)
    print(
        f"{len(documents)} public documents -> {summary.total} chunks\n"
        f"  inserted: {summary.inserted}  updated: {summary.updated}  "
        f"unchanged: {summary.unchanged}  removed: {summary.removed}\n"
        f"  embeddings: {summary.embedding_tokens} tokens ({embedder.model}), "
        f"US$ {cost if cost is not None else '?'}"
    )
    return summary


def main() -> None:
    if not os.environ.get("OPENAI_API_KEY"):
        sys.exit("OPENAI_API_KEY is missing from the environment (put it in .env).")
    asyncio.run(ingest())


if __name__ == "__main__":
    main()
