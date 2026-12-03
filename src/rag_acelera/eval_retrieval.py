"""Measures RAG retrieval: for each eval question, did the right chunks come back?

    uv run --env-file .env python -m rag_acelera.eval_retrieval [EVAL_FILE]

Reads `<CONTENT_DIR>/eval/retrieval.yaml` by default (it lives outside the repo because it
quotes the lessons), or the file passed as argument, and compares strategies on the same
questions:

- vector: embedding similarity only (meaning)
- text: Postgres full-text only (words)
- rrf 1:1: both with the same weight (classic RRF)
- hybrid: text weighted by RAG_TEXT_WEIGHT (what the chat uses)

Eval file format:

    questions:
      - question: "..."
        expected: ["faq.md#Section", "aulas/05-02"]   # chunk key prefixes

Metrics:
- recall@k: share of questions with at least one expected chunk in the top k
- MRR: mean of 1/rank of the first hit (1.0 = always first)

Cost: only the questions' embeddings (fractions of a cent). It does not call Claude.
"""

import argparse
import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import yaml
from openai import AsyncOpenAI
from psycopg import AsyncConnection

from rag_acelera.config import load_config
from rag_acelera.content import read_active_campaign
from rag_acelera.embeddings import OpenAIEmbedder, embedding_cost_usd
from rag_acelera.index import RRF_K, SearchResult, search

KS = (1, 3, 5)
CANDIDATES = 20
DEFAULT_EVAL_FILE = Path("eval") / "retrieval.yaml"
HYBRID = "hybrid"


@dataclass(frozen=True)
class Case:
    question: str
    expected: list[str]


def load_cases(file: Path) -> list[Case]:
    data = cast(dict[str, Any], yaml.safe_load(file.read_text(encoding="utf-8")))
    return [Case(str(c["question"]), [str(e) for e in c["expected"]]) for c in data["questions"]]


def first_hit_rank(keys: list[str], expected: list[str]) -> int | None:
    for rank, key in enumerate(keys, start=1):
        if any(key.startswith(e) for e in expected):
            return rank
    return None


def metrics(ranks: list[int | None]) -> dict[str, float]:
    n = len(ranks)
    result = {f"recall@{k}": sum(1 for r in ranks if r and r <= k) / n for k in KS}
    result["MRR"] = sum(1 / r for r in ranks if r) / n
    return result


def fuse(results: list[SearchResult], text_weight: float) -> list[str]:
    """Same math as the SQL (RRF with a weight on text), redone here to compare weights."""

    def score(r: SearchResult) -> float:
        vector = 1 / (RRF_K + r.vector_rank) if r.vector_rank else 0.0
        text = 1 / (RRF_K + r.text_rank) if r.text_rank else 0.0
        return vector + text_weight * text

    return [r.key for r in sorted(results, key=score, reverse=True)]


def strategies(text_weight: float) -> dict[str, Callable[[list[SearchResult]], list[str]]]:
    return {
        "vector": lambda rs: [
            r.key for r in sorted(rs, key=lambda r: r.vector_rank or 999) if r.vector_rank
        ],
        "text": lambda rs: [
            r.key for r in sorted(rs, key=lambda r: r.text_rank or 999) if r.text_rank
        ],
        "rrf 1:1": lambda rs: fuse(rs, 1.0),
        HYBRID: lambda rs: fuse(rs, text_weight),
    }


async def evaluate(eval_file: Path | None = None) -> None:
    config = load_config()
    cases = load_cases(eval_file or config.content_dir / DEFAULT_EVAL_FILE)
    campaign = read_active_campaign(config.content_dir)
    embedder = OpenAIEmbedder(AsyncOpenAI(), config.embedding_model)
    embeddings = await embedder.embed([c.question for c in cases])

    by_strategy = strategies(config.text_weight)
    ranks: dict[str, list[int | None]] = {name: [] for name in by_strategy}
    misses: list[tuple[Case, list[str]]] = []
    async with await AsyncConnection.connect(config.database_url) as conn:
        for case, vector in zip(cases, embeddings.vectors, strict=True):
            results = await search(
                conn,
                vector=vector,
                question=case.question,
                campaign=campaign,
                model=embedder.model,
                k=CANDIDATES,
                candidates=CANDIDATES,
            )
            for name, rank_keys in by_strategy.items():
                keys = rank_keys(results)[: max(KS)]
                ranks[name].append(first_hit_rank(keys, case.expected))
                if name == HYBRID and ranks[name][-1] is None:
                    misses.append((case, keys[:3]))

    print(
        f"{len(cases)} questions, embeddings {embedder.model}, "
        f"text weight in hybrid: {config.text_weight}\n"
    )
    print(f"{'strategy':<10}" + "".join(f"{m:>11}" for m in metrics(ranks["vector"])))
    for name, rs in ranks.items():
        print(f"{name:<10}" + "".join(f"{v:>11.2f}" for v in metrics(rs).values()))
    if misses:
        print(f"\nHybrid missed (nothing expected in the top {max(KS)}):")
        for case, got in misses:
            print(f"- {case.question}\n    got: {got}")
    cost = embedding_cost_usd(embedder.model, embeddings.tokens)
    print(f"\nCost: {embeddings.tokens} embedding tokens, US$ {cost}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure retrieval quality (recall@k, MRR).")
    parser.add_argument(
        "eval_file",
        nargs="?",
        type=Path,
        help=f"eval YAML file (default: <CONTENT_DIR>/{DEFAULT_EVAL_FILE.as_posix()})",
    )
    args = parser.parse_args()
    asyncio.run(evaluate(cast(Path | None, args.eval_file)))


if __name__ == "__main__":
    main()
