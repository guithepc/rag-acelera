import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from llm_acelera.agente import Uso

TAMANHO_MAXIMO_PERGUNTA = 500


class Registro:
    def __init__(self, arquivo: Path) -> None:
        self._arquivo = arquivo

    def gravar(self, pergunta: str, resposta: str, uso: Uso) -> None:
        self._arquivo.parent.mkdir(parents=True, exist_ok=True)
        linha = {
            "em": datetime.now(UTC).isoformat(timespec="seconds"),
            "pergunta": pergunta[:TAMANHO_MAXIMO_PERGUNTA],
            "tamanho_resposta": len(resposta),
            **asdict(uso),
        }
        with self._arquivo.open("a", encoding="utf-8") as f:
            f.write(json.dumps(linha, ensure_ascii=False) + "\n")
