"""Índice no Postgres + pgvector: grava os pedaços com o vetor e busca por significado e palavra.

Uma tabela só (`pedacos`), com duas formas de achar um pedaço:

- `embedding` (pgvector): distância de cosseno entre o vetor da pergunta e o do pedaço.
  Acha sinônimos e paráfrases ("ninguém me chama" -> currículo).
- `tsv` (full-text do Postgres, em português e sem acento): acha palavras exatas, nomes
  próprios e siglas ("LaTeX", "Portugal", "ATS"), onde o vetor às vezes erra.

A busca junta os dois rankings com Reciprocal Rank Fusion (RRF): cada pedaço ganha
1 / (60 + posição) em cada lista em que aparece, e a parte do texto é multiplicada por
PESO_TEXTO_PADRAO. Medido no eval (avaliar_busca.py, 24 perguntas): com peso 1 (RRF
clássico) o full-text puxa pedaços errados em perguntas em linguagem natural e o recall@1
cai de 0,79 (só vetor) para 0,67. Com peso 0,1 ele vira desempate e ajuda nos termos exatos
("ATS", nomes): recall@1 0,83.

Sem índice HNSW de propósito: com ~100 vetores a busca exata leva menos de 1 ms.
Índice aproximado só compensa com dezenas de milhares de linhas.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from psycopg import AsyncConnection

from rag_acelera.embeddings import Embedder
from rag_acelera.pedacos import Pedaco

RRF_K = 60
PESO_TEXTO_PADRAO = 0.1

# Literal (sem f-string) para o psycopg aceitar como SQL seguro. 1536 = DIMENSOES.
ESQUEMA = """
CREATE EXTENSION IF NOT EXISTS vector SCHEMA public;
CREATE EXTENSION IF NOT EXISTS unaccent SCHEMA public;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_ts_config WHERE cfgname = 'pt_sem_acento') THEN
        CREATE TEXT SEARCH CONFIGURATION pt_sem_acento (COPY = portuguese);
        ALTER TEXT SEARCH CONFIGURATION pt_sem_acento
            ALTER MAPPING FOR hword, hword_part, word WITH unaccent, portuguese_stem;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS pedacos (
    chave text PRIMARY KEY,
    caminho text NOT NULL,
    fonte text NOT NULL,
    secao text NOT NULL,
    texto text NOT NULL,
    campanha text,
    hash text NOT NULL,
    modelo text NOT NULL,
    embedding vector(1536) NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (
        to_tsvector('pt_sem_acento', fonte || ' ' || secao || ' ' || texto)
    ) STORED,
    atualizado_em timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS pedacos_tsv ON pedacos USING gin (tsv);
"""

BUSCA_HIBRIDA = """
WITH
filtrados AS (
    SELECT * FROM pedacos
    WHERE (campanha IS NULL OR campanha = %(campanha)s) AND modelo = %(modelo)s
),
por_vetor AS (
    SELECT chave,
           embedding <=> %(vetor)s::vector AS distancia,
           row_number() OVER (ORDER BY embedding <=> %(vetor)s::vector) AS posicao
    FROM filtrados
    ORDER BY distancia
    LIMIT %(candidatos)s
),
consulta AS (
    -- plainto_tsquery junta as palavras com E (todas precisam aparecer). Numa pergunta
    -- em linguagem natural isso quase nunca casa, então trocamos por OU.
    SELECT replace(plainto_tsquery('pt_sem_acento', %(pergunta)s)::text, '&', '|')::tsquery AS q
),
por_texto AS (
    SELECT f.chave,
           row_number() OVER (ORDER BY ts_rank_cd(f.tsv, c.q) DESC) AS posicao
    FROM filtrados f, consulta c
    WHERE f.tsv @@ c.q
    ORDER BY ts_rank_cd(f.tsv, c.q) DESC
    LIMIT %(candidatos)s
)
SELECT p.chave, p.caminho, p.fonte, p.secao, p.texto,
       COALESCE(1.0 / (%(rrf_k)s + v.posicao), 0)
         + %(peso_texto)s * COALESCE(1.0 / (%(rrf_k)s + t.posicao), 0) AS pontuacao,
       v.posicao AS posicao_vetor,
       t.posicao AS posicao_texto,
       v.distancia
FROM filtrados p
LEFT JOIN por_vetor v ON v.chave = p.chave
LEFT JOIN por_texto t ON t.chave = p.chave
WHERE v.chave IS NOT NULL OR t.chave IS NOT NULL
ORDER BY pontuacao DESC, p.chave
LIMIT %(k)s
"""


@dataclass(frozen=True)
class ResumoIngestao:
    total: int
    inseridos: int
    atualizados: int
    inalterados: int
    removidos: int
    tokens_embedding: int


@dataclass(frozen=True)
class Resultado:
    chave: str
    caminho: str
    fonte: str
    secao: str
    texto: str
    pontuacao: float
    posicao_vetor: int | None
    posicao_texto: int | None
    distancia: float | None


async def criar_esquema(conn: AsyncConnection) -> None:
    await conn.execute(ESQUEMA)


async def sincronizar(
    conn: AsyncConnection, pedacos: Sequence[Pedaco], embedder: Embedder
) -> ResumoIngestao:
    """Deixa a tabela igual aos pedaços: insere, atualiza, remove. Rodar duas vezes não duplica.

    Só gera embedding do que é novo ou mudou (hash do texto ou modelo diferente).
    """
    cursor = await conn.execute("SELECT chave, hash, modelo FROM pedacos")
    existentes = {chave: (h, modelo) for chave, h, modelo in await cursor.fetchall()}

    mudaram = [p for p in pedacos if existentes.get(p.chave) != (p.hash, embedder.modelo)]
    embeddings = None
    if mudaram:
        embeddings = await embedder.gerar([p.texto_para_embedding for p in mudaram])
    chaves_atuais = {p.chave for p in pedacos}
    removidas = [c for c in existentes if c not in chaves_atuais]

    async with conn.transaction():
        for pedaco, vetor in zip(mudaram, embeddings.vetores if embeddings else [], strict=True):
            await conn.execute(
                """
                INSERT INTO pedacos
                    (chave, caminho, fonte, secao, texto, campanha, hash, modelo, embedding)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector)
                ON CONFLICT (chave) DO UPDATE SET
                    caminho = EXCLUDED.caminho, fonte = EXCLUDED.fonte,
                    secao = EXCLUDED.secao, texto = EXCLUDED.texto,
                    campanha = EXCLUDED.campanha, hash = EXCLUDED.hash,
                    modelo = EXCLUDED.modelo, embedding = EXCLUDED.embedding,
                    atualizado_em = now()
                """,
                (
                    pedaco.chave,
                    pedaco.caminho,
                    pedaco.fonte,
                    pedaco.secao,
                    pedaco.texto,
                    pedaco.campanha,
                    pedaco.hash,
                    embedder.modelo,
                    vetor_sql(vetor),
                ),
            )
        if removidas:
            await conn.execute("DELETE FROM pedacos WHERE chave = ANY(%s)", (removidas,))

    inseridos = sum(1 for p in mudaram if p.chave not in existentes)
    return ResumoIngestao(
        total=len(pedacos),
        inseridos=inseridos,
        atualizados=len(mudaram) - inseridos,
        inalterados=len(pedacos) - len(mudaram),
        removidos=len(removidas),
        tokens_embedding=embeddings.tokens if embeddings else 0,
    )


async def buscar(
    conn: AsyncConnection,
    *,
    vetor: list[float],
    pergunta: str,
    campanha: str,
    modelo: str,
    k: int,
    candidatos: int = 20,
    peso_texto: float = PESO_TEXTO_PADRAO,
) -> list[Resultado]:
    cursor = await conn.execute(
        BUSCA_HIBRIDA,
        {
            "vetor": vetor_sql(vetor),
            "pergunta": pergunta,
            "campanha": campanha,
            "modelo": modelo,
            "k": k,
            "candidatos": candidatos,
            "rrf_k": RRF_K,
            "peso_texto": peso_texto,
        },
    )
    return [
        Resultado(
            chave=chave,
            caminho=caminho,
            fonte=fonte,
            secao=secao,
            texto=texto,
            pontuacao=float(pontuacao),
            posicao_vetor=posicao_vetor,
            posicao_texto=posicao_texto,
            distancia=None if distancia is None else float(distancia),
        )
        for (
            chave,
            caminho,
            fonte,
            secao,
            texto,
            pontuacao,
            posicao_vetor,
            posicao_texto,
            distancia,
        ) in await cursor.fetchall()
    ]


def vetor_sql(vetor: Sequence[float]) -> str:
    """Formato de texto que o pgvector aceita: '[0.1,0.2,...]'."""
    return "[" + ",".join(repr(float(x)) for x in vetor) + "]"
