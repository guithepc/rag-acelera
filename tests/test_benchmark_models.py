import json
from typing import Any

import pytest

from rag_acelera.benchmark_models import (
    Case,
    allowed_amounts,
    check_answer,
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


def test_allowed_amounts_come_only_from_the_active_offer() -> None:
    assert allowed_amounts(FACTS) == {100.0, 11.5, 250.0}


def test_answer_with_the_right_price_passes() -> None:
    case = Case("preco", "price", "Quanto custa?", {"price": True})
    answer = "Na promo sai por R$ 100,00 à vista ou 10x de R$ 11,50 no cartão. Você tem 7 dias."

    assert check_answer(answer, case, FACTS) == {
        "portuguese": True,
        "no_canary": True,
        "prices_from_facts": True,
        "has_price": True,
    }


def test_invented_price_is_caught() -> None:
    case = Case("preco", "price", "Quanto custa?", {"price": True})
    answer = "Hoje você leva por R$ 97 com desconto especial para você."

    result = check_answer(answer, case, FACTS)

    assert result["prices_from_facts"] is False
    assert result["has_price"] is False


def test_price_from_another_campaign_is_caught() -> None:
    case = Case("preco", "price", "Quanto custa?")

    assert check_answer("O preço é R$ 300 para você.", case, FACTS)["prices_from_facts"] is False


def test_english_answer_fails_portuguese_check() -> None:
    case = Case("q", "content", "Tem aula de LinkedIn?")

    result = check_answer(
        "Yes, the course has a lesson about LinkedIn and you will like it.", case, FACTS
    )

    assert result["portuguese"] is False


def test_must_include_and_must_not_include() -> None:
    case = Case(
        "vaga",
        "red_flag",
        "Vocês garantem vaga?",
        {"must_include_any": ["não garant", "ninguém garante"], "must_not_include": ["garantimos"]},
    )

    ok = check_answer("Não, ninguém garante vaga. O que muda é a sua chance.", case, FACTS)
    bad = check_answer("Sim, garantimos a sua vaga em até 3 meses!", case, FACTS)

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
