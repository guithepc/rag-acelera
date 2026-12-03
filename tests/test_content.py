from pathlib import Path

import pytest
import yaml

from rag_acelera.content import InvalidContentError, load_knowledge_base
from rag_acelera.index import SearchResult
from rag_acelera.prompt import build_full_context_prompt, build_rag_fixed_prompt, format_chunks


def _switch_campaign(content_dir: Path, campaign: str) -> None:
    file = content_dir / "base" / "fatos.yaml"
    facts = yaml.safe_load(file.read_text())
    facts["campanha_ativa"] = campaign
    file.write_text(yaml.safe_dump(facts))


def test_loads_only_public_documents(content_dir: Path) -> None:
    kb = load_knowledge_base(content_dir)

    paths = {doc.path for doc in kb.documents}

    assert paths == {"aulas/06-03-linkedin.md", "oferta-promo.md"}


def test_private_canary_never_reaches_the_prompt(content_dir: Path, canary: str) -> None:
    prompt = build_full_context_prompt(load_knowledge_base(content_dir))

    assert canary not in prompt


def test_campaign_document_disappears_when_campaign_changes(content_dir: Path) -> None:
    _switch_campaign(content_dir, "regular")

    prompt = build_full_context_prompt(load_knowledge_base(content_dir))

    assert "Bônus que só existe na promo" not in prompt
    assert "300.0" in prompt
    assert "100.0" not in prompt


def test_prompt_has_only_the_current_offer(content_dir: Path) -> None:
    prompt = build_full_context_prompt(load_knowledge_base(content_dir))

    assert "100.0" in prompt
    assert "300.0" not in prompt


def test_lesson_source_uses_the_citation_format(content_dir: Path) -> None:
    prompt = build_full_context_prompt(load_knowledge_base(content_dir))

    assert 'fonte="Módulo 06, Aula 03: LinkedIn de exemplo"' in prompt


def test_prompt_is_identical_across_loads(content_dir: Path) -> None:
    assert build_full_context_prompt(load_knowledge_base(content_dir)) == (
        build_full_context_prompt(load_knowledge_base(content_dir))
    )


def test_campaign_without_offer_fails(content_dir: Path) -> None:
    _switch_campaign(content_dir, "inexistente")

    with pytest.raises(InvalidContentError):
        load_knowledge_base(content_dir)


def test_rag_fixed_prompt_leaves_out_the_knowledge_base(content_dir: Path) -> None:
    kb = load_knowledge_base(content_dir)

    prompt = build_rag_fixed_prompt(kb)

    assert "Aula fictícia sobre perfil no LinkedIn" not in prompt
    assert "<base>" in prompt  # in the rules, which explain the block that comes next
    assert "não o curso inteiro" in prompt


def test_retrieved_chunks_carry_source_and_section() -> None:
    result = SearchResult(
        key="faq.md#Para quem é",
        path="faq.md",
        source="FAQ",
        section="Para quem é",
        text="Para todo mundo.",
        score=0.03,
        vector_rank=1,
        text_rank=None,
        distance=0.2,
    )

    block = format_chunks([result])

    assert block == (
        '<base>\n<documento fonte="FAQ" secao="Para quem é">\n'
        "Para todo mundo.\n</documento>\n</base>"
    )


def test_without_chunks_the_model_is_told() -> None:
    assert "nenhum trecho encontrado" in format_chunks([])
