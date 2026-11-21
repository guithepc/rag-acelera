import os
from dataclasses import dataclass
from pathlib import Path
from typing import cast, get_args

from llm_acelera.agente import Esforco


@dataclass(frozen=True)
class Config:
    conteudo_dir: Path
    modelo: str
    esforco: Esforco
    max_tokens: int
    registro_arquivo: Path


def ler_config() -> Config:
    esforco = os.environ.get("CHAT_ESFORCO", "low")
    if esforco not in get_args(Esforco):
        raise ValueError(f"CHAT_ESFORCO inválido: {esforco}")
    return Config(
        conteudo_dir=Path(os.environ.get("CONTEUDO_DIR", "~/acelera-conteudo")).expanduser(),
        modelo=os.environ.get("CHAT_MODELO", "claude-opus-5-5"),
        esforco=cast(Esforco, esforco),
        max_tokens=int(os.environ.get("CHAT_MAX_TOKENS", "8000")),
        registro_arquivo=Path(os.environ.get("REGISTRO_ARQUIVO", "registros/conversas.jsonl")),
    )
