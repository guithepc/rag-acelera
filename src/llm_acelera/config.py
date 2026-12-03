import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast, get_args

from llm_acelera.agente import Esforco
from llm_acelera.busca import TOP_K_PADRAO
from llm_acelera.embeddings import MODELO_PADRAO
from llm_acelera.indice import PESO_TEXTO_PADRAO

ModoBase = Literal["rag", "contexto"]


@dataclass(frozen=True)
class Config:
    conteudo_dir: Path
    modelo: str
    esforco: Esforco
    max_tokens: int
    registro_arquivo: Path
    modo_base: ModoBase
    database_url: str
    embedding_modelo: str
    top_k: int
    peso_texto: float


def ler_config() -> Config:
    esforco = os.environ.get("CHAT_ESFORCO", "low")
    if esforco not in get_args(Esforco):
        raise ValueError(f"CHAT_ESFORCO inválido: {esforco}")
    modo = os.environ.get("MODO_BASE", "rag")
    if modo not in get_args(ModoBase):
        raise ValueError(f"MODO_BASE inválido: {modo} (use rag ou contexto)")
    return Config(
        conteudo_dir=Path(os.environ.get("CONTEUDO_DIR", "~/acelera-conteudo")).expanduser(),
        modelo=os.environ.get("CHAT_MODELO", "claude-opus-5-5"),
        esforco=cast(Esforco, esforco),
        max_tokens=int(os.environ.get("CHAT_MAX_TOKENS", "8000")),
        registro_arquivo=Path(os.environ.get("REGISTRO_ARQUIVO", "registros/conversas.jsonl")),
        modo_base=cast(ModoBase, modo),
        database_url=os.environ.get(
            "DATABASE_URL", "postgresql://acelera:acelera@localhost:5433/acelera"
        ),
        embedding_modelo=os.environ.get("EMBEDDING_MODELO", MODELO_PADRAO),
        top_k=int(os.environ.get("RAG_TOP_K", str(TOP_K_PADRAO))),
        peso_texto=float(os.environ.get("RAG_PESO_TEXTO", str(PESO_TEXTO_PADRAO))),
    )
