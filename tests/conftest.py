from pathlib import Path
from textwrap import dedent

import pytest

CANARIO = "CANARIO-7f3a-NUNCA-PODE-APARECER"


@pytest.fixture
def canario() -> str:
    return CANARIO


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _escrever(arquivo: Path, texto: str) -> None:
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text(dedent(texto).lstrip(), encoding="utf-8")


@pytest.fixture
def conteudo(tmp_path: Path) -> Path:
    _escrever(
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
    _escrever(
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
    _escrever(
        tmp_path / "base" / "rascunho-privado.md",
        f"""
        ---
        visibilidade: privado
        ---
        {CANARIO}
        """,
    )
    _escrever(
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
    _escrever(tmp_path / "privado" / "transcricao.txt", CANARIO)
    _escrever(tmp_path / "instrucoes" / "persona-e-tom.md", "Você é o assistente fictício.")
    return tmp_path
