"""Embeddings: transforma texto em vetor (lista de números) que representa o significado.

Textos com significado parecido viram vetores próximos. É isso que faz "ninguém me chama
pra entrevista" achar a aula de currículo sem ter nenhuma palavra em comum com ela.

A ingestão e a busca precisam usar o MESMO modelo: vetores de modelos diferentes não são
comparáveis. Por isso o modelo fica gravado em cada linha do banco.
"""

from dataclasses import dataclass
from typing import Protocol

from openai import AsyncOpenAI

MODELO_PADRAO = "text-embedding-3-small"
DIMENSOES = 1536
PRECO_USD_POR_MILHAO: dict[str, float] = {
    "text-embedding-3-small": 0.02,
    "text-embedding-3-large": 0.13,
}
LOTE_MAXIMO = 512


@dataclass(frozen=True)
class Embeddings:
    vetores: list[list[float]]
    tokens: int


class Embedder(Protocol):
    @property
    def modelo(self) -> str: ...

    async def gerar(self, textos: list[str]) -> Embeddings: ...


class EmbedderOpenAI:
    def __init__(self, cliente: AsyncOpenAI, modelo: str = MODELO_PADRAO) -> None:
        self._cliente = cliente
        self._modelo = modelo

    @property
    def modelo(self) -> str:
        return self._modelo

    async def gerar(self, textos: list[str]) -> Embeddings:
        vetores: list[list[float]] = []
        tokens = 0
        for inicio in range(0, len(textos), LOTE_MAXIMO):
            lote = textos[inicio : inicio + LOTE_MAXIMO]
            resposta = await self._cliente.embeddings.create(
                model=self._modelo, input=lote, dimensions=DIMENSOES
            )
            vetores.extend(item.embedding for item in sorted(resposta.data, key=lambda d: d.index))
            tokens += resposta.usage.total_tokens
        return Embeddings(vetores=vetores, tokens=tokens)


def custo_embedding_usd(modelo: str, tokens: int) -> float | None:
    preco = PRECO_USD_POR_MILHAO.get(modelo)
    return None if preco is None else round(tokens * preco / 1_000_000, 8)
