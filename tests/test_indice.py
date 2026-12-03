"""Testes do índice contra um Postgres + pgvector de verdade (docker compose up -d).

Cada teste roda num schema próprio, apagado no fim, para não mexer no índice real.
Sem banco, os testes são pulados, exceto quando EXIGIR_BANCO=1 (no CI).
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

from llm_acelera.conteudo import Documento
from llm_acelera.embeddings import DIMENSOES, Embeddings
from llm_acelera.indice import buscar, criar_esquema, sincronizar
from llm_acelera.pedacos import Pedaco, quebrar_em_pedacos

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://acelera:acelera@localhost:5433/acelera")
MODELO = "falso-bag-of-words"


class EmbedderFalso:
    """Vetor = contagem de palavras espalhada em 1536 posições. Sem API, determinístico.

    Não entende significado, mas textos com palavras em comum ficam próximos, o que basta
    para testar a busca e a ingestão.
    """

    def __init__(self) -> None:
        self.textos_recebidos: list[str] = []

    @property
    def modelo(self) -> str:
        return MODELO

    async def gerar(self, textos: list[str]) -> Embeddings:
        self.textos_recebidos.extend(textos)
        return Embeddings(vetores=[_vetor(t) for t in textos], tokens=len(textos))


def _vetor(texto: str) -> list[float]:
    sem_acento = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
    vetor = [0.0] * DIMENSOES
    for palavra in re.findall(r"\w{3,}", sem_acento):
        vetor[int(hashlib.md5(palavra.encode()).hexdigest(), 16) % DIMENSOES] += 1.0
    norma = math.sqrt(sum(x * x for x in vetor)) or 1.0
    return [x / norma for x in vetor]


def _pedacos(*docs: tuple[str, str, str | None]) -> list[Pedaco]:
    return [
        p
        for caminho, texto, campanha in docs
        for p in quebrar_em_pedacos(
            Documento(caminho=caminho, fonte=caminho, texto=texto, campanha=campanha)
        )
    ]


BASE = (
    ("aulas/linkedin.md", "Como montar um perfil no LinkedIn que recrutadores encontram.", None),
    ("aulas/curriculo.md", "Como fazer um currículo estratégico com resultados em números.", None),
    ("aulas/portugal.md", "Como migrar para Portugal trabalhando com tecnologia.", None),
    ("oferta-promo.md", "Bônus exclusivo da promoção: mentoria em grupo.", "promo"),
)


@pytest.fixture
async def conn() -> AsyncIterator[AsyncConnection]:
    try:
        conexao = await AsyncConnection.connect(DATABASE_URL, autocommit=True)
    except psycopg.OperationalError:
        if os.environ.get("EXIGIR_BANCO") == "1":
            raise
        pytest.skip("Postgres fora do ar (rode docker compose up -d --wait)")
    schema = sql.Identifier(f"teste_{uuid.uuid4().hex[:8]}")
    await conexao.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
    await conexao.execute(sql.SQL("SET search_path TO {}, public").format(schema))
    await criar_esquema(conexao)
    try:
        yield conexao
    finally:
        await conexao.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        await conexao.close()


async def _buscar(conn: AsyncConnection, pergunta: str, campanha: str = "promo") -> list[str]:
    resultados = await buscar(
        conn, vetor=_vetor(pergunta), pergunta=pergunta, campanha=campanha, modelo=MODELO, k=3
    )
    return [r.caminho for r in resultados]


@pytest.mark.anyio
async def test_ingestao_grava_todos_os_pedacos(conn: AsyncConnection) -> None:
    resumo = await sincronizar(conn, _pedacos(*BASE), EmbedderFalso())

    assert (resumo.total, resumo.inseridos) == (4, 4)


@pytest.mark.anyio
async def test_rodar_de_novo_nao_duplica_nem_gera_embedding(conn: AsyncConnection) -> None:
    await sincronizar(conn, _pedacos(*BASE), EmbedderFalso())
    embedder = EmbedderFalso()

    resumo = await sincronizar(conn, _pedacos(*BASE), embedder)

    assert (resumo.total, resumo.inalterados, resumo.inseridos) == (4, 4, 0)
    assert embedder.textos_recebidos == []
    cursor = await conn.execute("SELECT count(*) FROM pedacos")
    assert await cursor.fetchone() == (4,)


@pytest.mark.anyio
async def test_editar_uma_aula_refaz_so_o_pedaco_dela(conn: AsyncConnection) -> None:
    await sincronizar(conn, _pedacos(*BASE), EmbedderFalso())
    editada = [(c, t + " Atualizada." if c == "aulas/portugal.md" else t, k) for c, t, k in BASE]
    embedder = EmbedderFalso()

    resumo = await sincronizar(conn, _pedacos(*editada), embedder)

    assert (resumo.atualizados, resumo.inalterados) == (1, 3)
    assert len(embedder.textos_recebidos) == 1
    assert "Portugal" in embedder.textos_recebidos[0]


@pytest.mark.anyio
async def test_arquivo_apagado_sai_do_indice(conn: AsyncConnection) -> None:
    await sincronizar(conn, _pedacos(*BASE), EmbedderFalso())

    resumo = await sincronizar(conn, _pedacos(*BASE[:3]), EmbedderFalso())

    assert resumo.removidos == 1


@pytest.mark.anyio
async def test_busca_traz_o_pedaco_relevante_primeiro(conn: AsyncConnection) -> None:
    await sincronizar(conn, _pedacos(*BASE), EmbedderFalso())

    assert (await _buscar(conn, "como melhorar meu perfil do LinkedIn"))[0] == "aulas/linkedin.md"


@pytest.mark.anyio
async def test_busca_por_palavra_ignora_acento(conn: AsyncConnection) -> None:
    await sincronizar(conn, _pedacos(*BASE), EmbedderFalso())

    resultados = await buscar(
        conn, vetor=[0.0] * DIMENSOES, pergunta="curriculo", campanha="promo", modelo=MODELO, k=3
    )

    assert resultados[0].caminho == "aulas/curriculo.md"
    assert resultados[0].posicao_texto == 1


@pytest.mark.anyio
async def test_pedaco_de_outra_campanha_nao_aparece(conn: AsyncConnection) -> None:
    await sincronizar(conn, _pedacos(*BASE), EmbedderFalso())

    assert "oferta-promo.md" in await _buscar(conn, "bônus mentoria", campanha="promo")
    assert "oferta-promo.md" not in await _buscar(conn, "bônus mentoria", campanha="regular")
