"""Ingestão: lê a base pública, quebra em pedaços, gera embeddings e grava no Postgres.

Rode sempre que o conteúdo mudar:

    uv run --env-file .env python -m llm_acelera.ingestao

O que é privado é descartado no carregador (`carregar_documentos_publicos`), antes de
qualquer chunking ou chamada à OpenAI. Rodar de novo sem mudanças não gera embedding nenhum.
"""

import asyncio
import os
import sys

from openai import AsyncOpenAI
from psycopg import AsyncConnection

from llm_acelera.config import ler_config
from llm_acelera.conteudo import carregar_documentos_publicos
from llm_acelera.embeddings import EmbedderOpenAI, custo_embedding_usd
from llm_acelera.indice import ResumoIngestao, criar_esquema, sincronizar
from llm_acelera.pedacos import quebrar_em_pedacos


async def ingerir() -> ResumoIngestao:
    config = ler_config()
    documentos = carregar_documentos_publicos(config.conteudo_dir)
    pedacos = [p for doc in documentos for p in quebrar_em_pedacos(doc)]
    embedder = EmbedderOpenAI(AsyncOpenAI(), config.embedding_modelo)
    async with await AsyncConnection.connect(config.database_url) as conn:
        await criar_esquema(conn)
        resumo = await sincronizar(conn, pedacos, embedder)
    custo = custo_embedding_usd(embedder.modelo, resumo.tokens_embedding)
    print(
        f"{len(documentos)} documentos públicos -> {resumo.total} pedaços\n"
        f"  inseridos: {resumo.inseridos}  atualizados: {resumo.atualizados}  "
        f"inalterados: {resumo.inalterados}  removidos: {resumo.removidos}\n"
        f"  embeddings: {resumo.tokens_embedding} tokens ({embedder.modelo}), "
        f"US$ {custo if custo is not None else '?'}"
    )
    return resumo


def main() -> None:
    if not os.environ.get("OPENAI_API_KEY"):
        sys.exit("Falta OPENAI_API_KEY no ambiente (coloque no .env).")
    asyncio.run(ingerir())


if __name__ == "__main__":
    main()
