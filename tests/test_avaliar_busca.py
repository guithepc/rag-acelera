import pytest

from rag_acelera.avaliar_busca import metricas, posicao_do_acerto


def test_acerto_e_a_posicao_do_primeiro_esperado() -> None:
    chaves = ["sobre.md#O que é", "faq.md#Para quem é > Preciso de faculdade?", "aulas/05-02.md#"]

    assert posicao_do_acerto(chaves, ["aulas/05-02", "faq.md#Para quem é > Preciso"]) == 2
    assert posicao_do_acerto(chaves, ["aulas/07"]) is None


def test_recall_e_mrr() -> None:
    resultado = metricas([1, 3, None, 5])

    assert resultado["recall@1"] == 0.25
    assert resultado["recall@3"] == 0.5
    assert resultado["recall@5"] == 0.75
    assert resultado["MRR"] == pytest.approx((1 + 1 / 3 + 1 / 5) / 4)
