from pathlib import Path

import pytest
import yaml

from llm_acelera.conteudo import ConteudoInvalidoError, carregar_base
from llm_acelera.prompt import montar_prompt_sistema


def _trocar_campanha(conteudo: Path, campanha: str) -> None:
    arquivo = conteudo / "base" / "fatos.yaml"
    fatos = yaml.safe_load(arquivo.read_text())
    fatos["campanha_ativa"] = campanha
    arquivo.write_text(yaml.safe_dump(fatos))


def test_carrega_so_documentos_publicos(conteudo: Path) -> None:
    base = carregar_base(conteudo)

    caminhos = {doc.caminho for doc in base.documentos}

    assert caminhos == {"aulas/06-03-linkedin.md", "oferta-promo.md"}


def test_canario_privado_nunca_chega_ao_prompt(conteudo: Path, canario: str) -> None:
    prompt = montar_prompt_sistema(carregar_base(conteudo))

    assert canario not in prompt


def test_documento_de_campanha_some_quando_campanha_muda(conteudo: Path) -> None:
    _trocar_campanha(conteudo, "regular")

    prompt = montar_prompt_sistema(carregar_base(conteudo))

    assert "Bônus que só existe na promo" not in prompt
    assert "300.0" in prompt
    assert "100.0" not in prompt


def test_prompt_traz_so_a_oferta_vigente(conteudo: Path) -> None:
    prompt = montar_prompt_sistema(carregar_base(conteudo))

    assert "100.0" in prompt
    assert "300.0" not in prompt


def test_fonte_da_aula_no_formato_de_citacao(conteudo: Path) -> None:
    prompt = montar_prompt_sistema(carregar_base(conteudo))

    assert 'fonte="Módulo 06, Aula 03: LinkedIn de exemplo"' in prompt


def test_prompt_e_identico_entre_carregamentos(conteudo: Path) -> None:
    assert montar_prompt_sistema(carregar_base(conteudo)) == montar_prompt_sistema(
        carregar_base(conteudo)
    )


def test_campanha_sem_oferta_falha(conteudo: Path) -> None:
    _trocar_campanha(conteudo, "inexistente")

    with pytest.raises(ConteudoInvalidoError):
        carregar_base(conteudo)
