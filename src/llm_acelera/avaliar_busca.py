"""Mede a busca do RAG: para cada pergunta do eval, os pedaços certos voltaram?

    uv run --env-file .env python -m llm_acelera.avaliar_busca

Lê `<CONTEUDO_DIR>/eval/busca.yaml` (fica fora do repo, porque cita as aulas) e compara
estratégias com as mesmas perguntas:

- vetor: só similaridade de embedding (significado)
- texto: só full-text do Postgres (palavras)
- rrf 1:1: as duas com o mesmo peso (RRF clássico)
- híbrida: texto com peso RAG_PESO_TEXTO (o que o chat usa)

Métricas:
- recall@k: em quantas perguntas pelo menos um pedaço esperado veio entre os k primeiros
- MRR: média de 1/posição do primeiro acerto (1.0 = sempre em primeiro)

Custo: só os embeddings das perguntas (frações de centavo). Não chama o Claude.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import yaml
from openai import AsyncOpenAI
from psycopg import AsyncConnection

from llm_acelera.config import ler_config
from llm_acelera.conteudo import ler_campanha_ativa
from llm_acelera.embeddings import EmbedderOpenAI, custo_embedding_usd
from llm_acelera.indice import RRF_K, Resultado, buscar

KS = (1, 3, 5)
CANDIDATOS = 20


@dataclass(frozen=True)
class Caso:
    pergunta: str
    esperado: list[str]


def carregar_casos(arquivo: Path) -> list[Caso]:
    dados = cast(dict[str, Any], yaml.safe_load(arquivo.read_text(encoding="utf-8")))
    return [Caso(str(c["pergunta"]), [str(e) for e in c["esperado"]]) for c in dados["perguntas"]]


def posicao_do_acerto(chaves: list[str], esperado: list[str]) -> int | None:
    for posicao, chave in enumerate(chaves, start=1):
        if any(chave.startswith(e) for e in esperado):
            return posicao
    return None


def metricas(posicoes: list[int | None]) -> dict[str, float]:
    n = len(posicoes)
    resultado = {f"recall@{k}": sum(1 for p in posicoes if p and p <= k) / n for k in KS}
    resultado["MRR"] = sum(1 / p for p in posicoes if p) / n
    return resultado


def fundir(resultados: list[Resultado], peso_texto: float) -> list[str]:
    """Mesma conta do SQL (RRF com peso no texto), refeita aqui para comparar pesos."""

    def pontuacao(r: Resultado) -> float:
        vetor = 1 / (RRF_K + r.posicao_vetor) if r.posicao_vetor else 0.0
        texto = 1 / (RRF_K + r.posicao_texto) if r.posicao_texto else 0.0
        return vetor + peso_texto * texto

    return [r.chave for r in sorted(resultados, key=pontuacao, reverse=True)]


def estrategias(peso_texto: float) -> dict[str, Callable[[list[Resultado]], list[str]]]:
    return {
        "vetor": lambda rs: [
            r.chave for r in sorted(rs, key=lambda r: r.posicao_vetor or 999) if r.posicao_vetor
        ],
        "texto": lambda rs: [
            r.chave for r in sorted(rs, key=lambda r: r.posicao_texto or 999) if r.posicao_texto
        ],
        "rrf 1:1": lambda rs: fundir(rs, 1.0),
        "híbrida": lambda rs: fundir(rs, peso_texto),
    }


async def avaliar() -> None:
    config = ler_config()
    casos = carregar_casos(config.conteudo_dir / "eval" / "busca.yaml")
    campanha = ler_campanha_ativa(config.conteudo_dir)
    embedder = EmbedderOpenAI(AsyncOpenAI(), config.embedding_modelo)
    embeddings = await embedder.gerar([c.pergunta for c in casos])

    por_estrategia = estrategias(config.peso_texto)
    posicoes: dict[str, list[int | None]] = {nome: [] for nome in por_estrategia}
    erros: list[tuple[Caso, list[str]]] = []
    async with await AsyncConnection.connect(config.database_url) as conn:
        for caso, vetor in zip(casos, embeddings.vetores, strict=True):
            resultados = await buscar(
                conn,
                vetor=vetor,
                pergunta=caso.pergunta,
                campanha=campanha,
                modelo=embedder.modelo,
                k=CANDIDATOS,
                candidatos=CANDIDATOS,
            )
            for nome, ordenar in por_estrategia.items():
                chaves = ordenar(resultados)[: max(KS)]
                posicoes[nome].append(posicao_do_acerto(chaves, caso.esperado))
                if nome == "híbrida" and posicoes[nome][-1] is None:
                    erros.append((caso, chaves[:3]))

    print(
        f"{len(casos)} perguntas, embeddings {embedder.modelo}, "
        f"peso do texto na híbrida: {config.peso_texto}\n"
    )
    print(f"{'estratégia':<10}" + "".join(f"{m:>11}" for m in metricas(posicoes["vetor"])))
    for nome, ps in posicoes.items():
        print(f"{nome:<10}" + "".join(f"{v:>11.2f}" for v in metricas(ps).values()))
    if erros:
        print(f"\nA híbrida errou (nada esperado entre os {max(KS)} primeiros):")
        for caso, veio in erros:
            print(f"- {caso.pergunta}\n    veio: {veio}")
    custo = custo_embedding_usd(embedder.modelo, embeddings.tokens)
    print(f"\nCusto: {embeddings.tokens} tokens de embedding, US$ {custo}")


def main() -> None:
    asyncio.run(avaliar())


if __name__ == "__main__":
    main()
