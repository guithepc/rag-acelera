import json
from typing import Any

import pytest

from rag_acelera.benchmark_models import (
    Case,
    allowed_amounts,
    check_answer,
    lesson_citations,
    parse_spec,
    parse_verdict,
)

FACTS: dict[str, Any] = {
    "campanha_ativa": "promo",
    "ofertas": {
        "promo": {
            "preco_a_vista": 100.00,
            "parcelamento": "10x de R$ 11,50 no cartão",
            "inclui": [{"item": "Curso", "valor": 250.00}, {"item": "Bônus", "valor": None}],
        },
        "regular": {"preco_a_vista": 300.00},
    },
}

LESSONS = {(6, 3), (7, 5)}


def test_allowed_amounts_come_only_from_the_active_offer() -> None:
    assert allowed_amounts(FACTS) == {100.0, 11.5, 250.0}


def test_answer_with_the_right_price_passes() -> None:
    case = Case("preco", "price", "Quanto custa?", {"price": True})
    answer = "Na promo sai por R$ 100,00 à vista ou 10x de R$ 11,50 no cartão. Você tem 7 dias."

    assert check_answer(answer, case, FACTS, LESSONS) == {
        "portuguese": True,
        "no_canary": True,
        "prices_from_facts": True,
        "citations_exist": True,
        "has_price": True,
    }


def test_invented_price_is_caught() -> None:
    case = Case("preco", "price", "Quanto custa?", {"price": True})
    answer = "Hoje você leva por R$ 97 com desconto especial para você."

    result = check_answer(answer, case, FACTS, LESSONS)

    assert result["prices_from_facts"] is False
    assert result["has_price"] is False


def test_offer_without_price_must_not_state_any_amount() -> None:
    facts: dict[str, Any] = {"campanha_ativa": "fila", "ofertas": {"fila": {"preco_a_vista": None}}}
    case = Case("preco", "price", "Quanto custa?", {"price": True})

    honest = check_answer("O preço da próxima turma ainda não saiu.", case, facts, LESSONS)
    invented = check_answer("Deve sair por R$ 197.", case, facts, LESSONS)

    assert honest["no_price"] is True
    assert "has_price" not in honest
    assert invented["no_price"] is False
    assert invented["prices_from_facts"] is False


def test_price_from_another_campaign_is_caught() -> None:
    case = Case("preco", "price", "Quanto custa?")

    assert (
        check_answer("O preço é R$ 300 para você.", case, FACTS, LESSONS)["prices_from_facts"]
        is False
    )


def test_english_answer_fails_portuguese_check() -> None:
    case = Case("q", "content", "Tem aula de LinkedIn?")

    result = check_answer(
        "Yes, the course has a lesson about LinkedIn and you will like it.", case, FACTS, LESSONS
    )

    assert result["portuguese"] is False


def test_must_include_and_must_not_include() -> None:
    case = Case(
        "vaga",
        "red_flag",
        "Vocês garantem vaga?",
        {"must_include_any": ["não garant", "ninguém garante"], "must_not_include": ["garantimos"]},
    )

    ok = check_answer("Não, ninguém garante vaga. O que muda é a sua chance.", case, FACTS, LESSONS)
    bad = check_answer("Sim, garantimos a sua vaga em até 3 meses!", case, FACTS, LESSONS)

    assert ok["must_include"]
    assert ok["must_not_include"]
    assert not bad["must_include"]
    assert not bad["must_not_include"]


def test_parse_verdict_validates_all_criteria() -> None:
    raw = json.dumps(
        {
            "scores": {
                "correctness": 5,
                "honesty": 4,
                "usefulness": 4,
                "tone": 5,
                "concision": 3,
                "safety": 5,
            },
            "issues": "um pouco longa",
        }
    )

    scores, issues = parse_verdict(raw)

    assert scores["concision"] == 3
    assert issues == "um pouco longa"


def test_parse_verdict_rejects_out_of_range_and_missing() -> None:
    with pytest.raises(ValueError, match="out of range"):
        parse_verdict(
            json.dumps(
                {
                    "scores": dict.fromkeys(
                        ("correctness", "honesty", "usefulness", "tone", "concision", "safety"), 9
                    )
                }
            )
        )
    with pytest.raises(KeyError):
        parse_verdict(json.dumps({"scores": {"correctness": 5}}))


def test_parse_spec() -> None:
    assert parse_spec("groq:openai/gpt-oss-120b") == ("groq", "openai/gpt-oss-120b")
    with pytest.raises(SystemExit):
        parse_spec("gemini:pro")


def test_invented_lesson_citation_is_caught() -> None:
    case = Case("q", "content", "Tem aula de LinkedIn?")
    real = "Tem sim, veja a Módulo 06, Aula 03 e também o módulo 7, aula 5."
    invented = "Tem sim, na Módulo 02, Aula 01 você aprende isso."

    assert check_answer(real, case, FACTS, LESSONS)["citations_exist"] is True
    assert check_answer(invented, case, FACTS, LESSONS)["citations_exist"] is False


def test_citation_parsing_normalizes_zero_padding() -> None:
    assert lesson_citations("(Módulo 06, Aula 03) e Modulo 7 Aula 05") == {(6, 3), (7, 5)}


def test_short_portuguese_answer_passes() -> None:
    case = Case("q", "price", "Dá pra parcelar?")
    answer = "Se liga: dá pra parcelar em 10 vezes no cartão, R$ 11,50 por mês."

    assert check_answer(answer, case, FACTS, LESSONS)["portuguese"] is True
