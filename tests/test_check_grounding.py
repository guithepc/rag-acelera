import json

from rag_acelera.check_grounding import (
    Claim,
    Grounding,
    parse_claims,
    quote_found,
    summarize,
)

MATERIAL = """<fatos>
preco_a_vista: 100.0
garantia: 7 dias
</fatos>
<documento fonte="Módulo 06, Aula 03">
Como **montar** um perfil no LinkedIn que atrai recrutadores.
</documento>"""


def test_quote_found_ignores_case_accents_markdown_and_spacing() -> None:
    assert quote_found("como montar um perfil no linkedin", MATERIAL)
    assert quote_found('"Modulo 06,  Aula 03"', MATERIAL)
    assert quote_found("garantia: 7 dias.", MATERIAL)


def test_quote_not_in_material_is_not_found() -> None:
    assert not quote_found("garantia: 30 dias", MATERIAL)
    assert not quote_found("", MATERIAL)
    assert not quote_found(" ... ", MATERIAL)


def test_supported_claim_with_fake_quote_becomes_unverified() -> None:
    raw = json.dumps(
        {
            "claims": [
                {
                    "claim": "Tem 7 dias de garantia",
                    "label": "supported",
                    "quote": "garantia: 7 dias",
                    "note": "",
                },
                {
                    "claim": "Tem 30 dias de garantia",
                    "label": "supported",
                    "quote": "garantia: 30 dias",
                    "note": "",
                },
                {
                    "claim": "A Aula 01 do Módulo 02 ensina isso",
                    "label": "unsupported",
                    "quote": "",
                    "note": "Module 02 does not exist",
                },
            ]
        }
    )

    labels = [c.label for c in parse_claims(raw, MATERIAL)]

    assert labels == ["supported", "unverified", "unsupported"]


def test_summary_counts_only_claims_about_the_course() -> None:
    results = [
        Grounding(
            "m",
            "q1",
            1,
            [
                Claim("a", "supported", "x", ""),
                Claim("b", "unsupported", "", "invented"),
                Claim("c", "general", "", ""),
            ],
        ),
        Grounding("m", "q2", 1, [Claim("d", "supported", "y", "")]),
    ]

    row = summarize(results, ["m"]).splitlines()[-1]

    assert row == "| m | 2 | 3 | 2 (67%) | 1 | 0 | 1 |"
