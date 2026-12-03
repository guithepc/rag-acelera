"""Recuperação: da conversa até os pedaços que vão para o modelo."""

import asyncio
import time
from dataclasses import dataclass
from typing import Protocol

from psycopg_pool import AsyncConnectionPool

from rag_acelera.embeddings import Embedder
from rag_acelera.indice import PESO_TEXTO_PADRAO, Resultado, buscar

TOP_K_PADRAO = 5
MENSAGENS_NA_CONSULTA = 2


@dataclass(frozen=True)
class Recuperacao:
    consulta: str
    resultados: list[Resultado]
    modelo_embedding: str
    tokens_embedding: int
    latencia_s: float


class Recuperador(Protocol):
    async def recuperar(self, perguntas_do_usuario: list[str]) -> Recuperacao: ...


def montar_consulta(perguntas_do_usuario: list[str]) -> str:
    """Texto usado na busca: as últimas perguntas do usuário, da mais antiga para a mais nova.

    Numa conversa, "e quanto tempo leva?" sozinha não acha nada. Juntar com a pergunta
    anterior resolve a maioria dos casos sem uma chamada extra ao modelo. A versão
    completa (reescrever a pergunta com um LLM) fica para quando o eval mostrar que precisa.
    """
    return "\n".join(perguntas_do_usuario[-MENSAGENS_NA_CONSULTA:])


class RecuperadorPostgres:
    def __init__(
        self,
        pool: AsyncConnectionPool,
        embedder: Embedder,
        campanha: str,
        k: int = TOP_K_PADRAO,
        peso_texto: float = PESO_TEXTO_PADRAO,
    ) -> None:
        self._pool = pool
        self._embedder = embedder
        self._campanha = campanha
        self._k = k
        self._peso_texto = peso_texto
        self._aberto = False
        self._trava = asyncio.Lock()

    async def recuperar(self, perguntas_do_usuario: list[str]) -> Recuperacao:
        inicio = time.perf_counter()
        await self._abrir()
        consulta = montar_consulta(perguntas_do_usuario)
        embeddings = await self._embedder.gerar([consulta])
        async with self._pool.connection() as conn:
            resultados = await buscar(
                conn,
                vetor=embeddings.vetores[0],
                pergunta=consulta,
                campanha=self._campanha,
                modelo=self._embedder.modelo,
                k=self._k,
                peso_texto=self._peso_texto,
            )
        return Recuperacao(
            consulta=consulta,
            resultados=resultados,
            modelo_embedding=self._embedder.modelo,
            tokens_embedding=embeddings.tokens,
            latencia_s=round(time.perf_counter() - inicio, 3),
        )

    async def _abrir(self) -> None:
        async with self._trava:
            if not self._aberto:
                await self._pool.open(wait=True)
                self._aberto = True
