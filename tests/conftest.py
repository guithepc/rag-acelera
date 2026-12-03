from pathlib import Path
from textwrap import dedent

import pytest

CANARY = "CANARY-7f3a-MUST-NEVER-APPEAR"


@pytest.fixture
def canary() -> str:
    return CANARY


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _write(file: Path, text: str) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(dedent(text).lstrip(), encoding="utf-8")


@pytest.fixture
def content_dir(tmp_path: Path) -> Path:
    """A fake content folder with the real schema (Portuguese keys) and fictitious text."""
    _write(
        tmp_path / "base" / "fatos.yaml",
        """
        produto: Curso Fictício
        campanha_ativa: promo
        ofertas:
          promo:
            preco_a_vista: 100.00
          regular:
            preco_a_vista: 300.00
        contato:
          email: contato@exemplo.com
        """,
    )
    _write(
        tmp_path / "base" / "aulas" / "06-03-linkedin.md",
        """
        ---
        modulo: "06"
        aula: "03"
        titulo: "LinkedIn de exemplo"
        visibilidade: publico
        ---
        Aula fictícia sobre perfil no LinkedIn.
        """,
    )
    _write(
        tmp_path / "base" / "rascunho-privado.md",
        f"""
        ---
        visibilidade: privado
        ---
        {CANARY}
        """,
    )
    _write(
        tmp_path / "base" / "oferta-promo.md",
        """
        ---
        tipo: oferta
        campanha: promo
        visibilidade: publico
        ---
        Bônus que só existe na promo.
        """,
    )
    _write(tmp_path / "privado" / "transcricao.txt", CANARY)
    _write(tmp_path / "instrucoes" / "persona-e-tom.md", "Você é o assistente fictício.")
    return tmp_path
