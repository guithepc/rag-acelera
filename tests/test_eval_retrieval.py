from pathlib import Path

import pytest

from rag_acelera.eval_retrieval import first_hit_rank, load_cases, metrics


def test_hit_is_the_rank_of_the_first_expected_key() -> None:
    keys = ["sobre.md#O que é", "faq.md#Para quem é > Preciso de faculdade?", "aulas/05-02.md#"]

    assert first_hit_rank(keys, ["aulas/05-02", "faq.md#Para quem é > Preciso"]) == 2
    assert first_hit_rank(keys, ["aulas/07"]) is None


def test_recall_and_mrr() -> None:
    result = metrics([1, 3, None, 5])

    assert result["recall@1"] == 0.25
    assert result["recall@3"] == 0.5
    assert result["recall@5"] == 0.75
    assert result["MRR"] == pytest.approx((1 + 1 / 3 + 1 / 5) / 4)


def test_eval_file_uses_english_keys(tmp_path: Path) -> None:
    file = tmp_path / "retrieval.yaml"
    file.write_text(
        'questions:\n  - question: "tem aula de LinkedIn?"\n    expected: ["aulas/06-03"]\n',
        encoding="utf-8",
    )

    cases = load_cases(file)

    assert [(c.question, c.expected) for c in cases] == [("tem aula de LinkedIn?", ["aulas/06-03"])]
