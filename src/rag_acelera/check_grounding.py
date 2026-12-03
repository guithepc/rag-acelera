"""Hallucination check: every claim in an answer, checked against the material it had.

    uv run --env-file .env python -m rag_acelera.check_grounding \\
        ~/acelera-conteudo/eval/results/benchmark-<stamp>.json

The benchmark judge gives a 1 to 5 score, which says an answer is worse but not what it got
wrong. This check splits each answer into claims and labels each one against the exact
material the model saw: persona, rules, facts and the chunks retrieved for that question.

- supported: the material says it. The judge must quote the material word for word, and the
  code checks that the quote is really there. A quote that is not found makes the claim
  "unverified", so the judge cannot just say "it's in there".
- unsupported: a claim about the course, offer, community or author that the material does
  not back. This is the hallucination.
- contradicted: the material says otherwise.
- general: general career or market advice, not a claim about the course.

Results go next to the input file, as grounding-<stamp>.json and .md.
"""

import argparse
import asyncio
import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

import anthropic
import yaml
from anthropic import AsyncAnthropic

from rag_acelera.agent import cost_usd
from rag_acelera.benchmark_models import QUESTIONS_FILE, with_retry
from rag_acelera.chunking import split_into_chunks
from rag_acelera.config import load_config
from rag_acelera.content import load_knowledge_base, load_public_documents
from rag_acelera.index import SearchResult
from rag_acelera.prompt import build_rag_fixed_prompt, format_chunks

DEFAULT_JUDGE = "claude-opus-5-5"
CONCURRENCY = 4
Label = Literal["supported", "unsupported", "contradicted", "general", "unverified"]
LABELS: tuple[Label, ...] = ("supported", "unsupported", "contradicted", "general", "unverified")
HALLUCINATION: tuple[Label, ...] = ("unsupported", "contradicted")

INSTRUCTIONS = """\
You check a sales assistant's answer for hallucinations. The assistant sells an online career
course (Acelera Dev) to prospective students in Brazilian Portuguese. Below is the exact
material it had: persona, rules and official facts. Each request adds the course excerpts
retrieved for that question, the lead's question and the answer.

List every factual claim the answer makes about the course, its lessons, the offer (price,
guarantee, access, bonuses), the community, the author or the team. Split compound sentences
into separate claims. Skip greetings, questions back to the lead and pure encouragement.

Label each claim:
- supported: the material states it. Put in "quote" the shortest passage that backs it,
  copied character for character from the material (it will be checked by string match).
- unsupported: about the course/offer/community/author, but the material does not say it.
  Lesson numbers, names, numbers, dates, channels or features that are not in the material
  are unsupported even if they sound plausible.
- contradicted: the material says something different. Quote the passage it contradicts.
- general: general career or job-market advice that is not a claim about the course (for
  example "recruiters skim CVs in seconds"). Leave "quote" empty.

Write each claim in the answer's own words (Portuguese). "note" is one short sentence in
English, empty for supported and general. Reply with JSON only."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string"},
                    "label": {
                        "type": "string",
                        "enum": ["supported", "unsupported", "contradicted", "general"],
                    },
                    "quote": {"type": "string"},
                    "note": {"type": "string"},
                },
                "required": ["claim", "label", "quote", "note"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["claims"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Claim:
    claim: str
    label: Label
    quote: str
    note: str


@dataclass
class Grounding:
    model: str
    case_id: str
    run: int
    claims: list[Claim] = field(default_factory=list[Claim])
    error: str | None = None
    cost_usd: float | None = None

    @property
    def hallucinations(self) -> list[Claim]:
        return [c for c in self.claims if c.label in HALLUCINATION]


# ---------- quote verification ----------

_MARKUP = re.compile(r"[*_`>#\"'\u201c\u201d\u2018\u2019\u00ab\u00bb]")
_SPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Lowercase, no accents, no markdown or quote marks, single spaces."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _SPACE.sub(" ", _MARKUP.sub(" ", plain)).strip()


def quote_found(quote: str, material: str) -> bool:
    needle = normalize(quote).strip(" .,;:…")
    return bool(needle) and needle in normalize(material)


def parse_claims(raw: str, material: str) -> list[Claim]:
    """Turns the judge's JSON into claims; a supported claim whose quote is not in the
    material becomes unverified."""
    data = cast(dict[str, Any], json.loads(raw))
    claims: list[Claim] = []
    for item in cast(list[dict[str, Any]], data["claims"]):
        label = cast(Label, str(item["label"]))
        quote = str(item.get("quote", ""))
        note = str(item.get("note", ""))
        if label == "supported" and not quote_found(quote, material):
            label, note = "unverified", "quote not found in the material"
        claims.append(Claim(str(item["claim"]), label, quote, note))
    return claims


# ---------- material ----------


def chunk_index(content_dir: Path) -> dict[str, SearchResult]:
    """Every public chunk by key, rebuilt from the content folder (no database needed)."""
    index: dict[str, SearchResult] = {}
    for doc in load_public_documents(content_dir):
        for c in split_into_chunks(doc):
            index[c.key] = SearchResult(
                c.key, c.path, c.source, c.section, c.text, 0.0, None, None, None
            )
    return index


def excerpts_for(keys: Sequence[str], index: Mapping[str, SearchResult]) -> str:
    missing = [k for k in keys if k not in index]
    if missing:
        raise KeyError(f"chunks changed since the benchmark ran: {missing}")
    return format_chunks([index[k] for k in keys])


# ---------- judge ----------


async def check(
    client: AsyncAnthropic,
    judge_model: str,
    fixed_prompt: str,
    excerpts: str,
    question: str,
    answer: str,
) -> tuple[list[Claim], float]:
    response = await client.messages.create(
        model=judge_model,
        max_tokens=8000,
        system=[
            {
                "type": "text",
                "text": f"{INSTRUCTIONS}\n\n<material>\n{fixed_prompt}\n</material>",
                "cache_control": {"type": "ephemeral"},
            }
        ],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[
            {
                "role": "user",
                "content": (
                    f"Retrieved excerpts (also part of the material):\n{excerpts}\n\n"
                    f"Lead's question:\n{question}\n\nAnswer to check:\n{answer}"
                ),
            }
        ],
    )
    raw = next(b.text for b in response.content if b.type == "text")
    u = response.usage
    cost = cost_usd(
        judge_model,
        u.input_tokens,
        u.cache_read_input_tokens or 0,
        u.cache_creation_input_tokens or 0,
        u.output_tokens,
    )
    return parse_claims(raw, f"{fixed_prompt}\n{excerpts}"), cost or 0.0


# ---------- report ----------


def summarize(results: list[Grounding], models: list[str]) -> str:
    lines = [
        "| Model | Answers | Claims about the course | Supported | Hallucinated | Unverified "
        "| Answers with a hallucination |",
        "|---|---|---|---|---|---|---|",
    ]
    for m in models:
        mine = [r for r in results if r.model == m and r.error is None]
        claims = [c for r in mine for c in r.claims if c.label != "general"]
        count = {label: sum(c.label == label for c in claims) for label in LABELS}
        bad = sum(count[label] for label in HALLUCINATION)
        share = f"{count['supported'] / len(claims):.0%}" if claims else "n/a"
        lines.append(
            f"| {m} | {len(mine)} | {len(claims)} | {count['supported']} ({share}) | {bad} "
            f"| {count['unverified']} | {sum(bool(r.hallucinations) for r in mine)} |"
        )
    return "\n".join(lines)


def report(results: list[Grounding], models: list[str], questions: Mapping[str, str]) -> str:
    out = ["# Hallucination check\n", summarize(results, models), ""]
    costs = [r.cost_usd for r in results if r.cost_usd is not None]
    out.append(f"Judge cost: US$ {sum(costs):.2f}\n")
    for m in models:
        out.append(f"## {m}\n")
        flagged = [
            r for r in results if r.model == m and (r.hallucinations or r.error or _unverified(r))
        ]
        if not flagged:
            out.append("No hallucinated or unverified claims.\n")
        for r in flagged:
            out.append(f"**{r.case_id}**: {questions.get(r.case_id, '')}\n")
            if r.error:
                out.append(f"- ERROR: {r.error}")
            for c in r.claims:
                if c.label in HALLUCINATION or c.label == "unverified":
                    quote = f' (material: "{c.quote}")' if c.quote else ""
                    out.append(f"- **{c.label}**: {c.claim}. {c.note}{quote}")
            out.append("")
    return "\n".join(out)


def _unverified(result: Grounding) -> bool:
    return any(c.label == "unverified" for c in result.claims)


# ---------- main ----------


async def run(benchmark: Path, judge_model: str) -> None:
    config = load_config()
    kb = load_knowledge_base(config.content_dir)
    data = cast(dict[str, Any], json.loads(benchmark.read_text()))
    # The prompt the models actually had; older files fall back to today's prompt.
    fixed_prompt = str(data.get("fixed_prompt") or build_rag_fixed_prompt(kb))
    saved = cast(dict[str, list[dict[str, Any]]], data.get("excerpts") or {})
    # Older benchmark files don't carry the excerpts: rebuild them from the content folder.
    index = chunk_index(config.content_dir) if not saved else {}
    models = cast(list[str], data["models"])
    answers = [a for a in cast(list[dict[str, Any]], data["answers"]) if not a.get("error")]
    questions = _questions(config.content_dir)

    client = AsyncAnthropic()
    limit = asyncio.Semaphore(CONCURRENCY)

    async def one(answer: dict[str, Any]) -> Grounding:
        result = Grounding(answer["model"], answer["case_id"], int(answer.get("run", 1)))
        usage = cast(dict[str, Any], answer.get("usage") or {})
        keys = cast(list[str], usage.get("chunks") or [])
        try:
            if saved:
                excerpts = format_chunks([SearchResult(**r) for r in saved[result.case_id]])
            else:
                excerpts = excerpts_for(keys, index)
            async with limit:
                result.claims, result.cost_usd = await with_retry(
                    lambda: check(
                        client,
                        judge_model,
                        fixed_prompt,
                        excerpts,
                        questions.get(result.case_id, ""),
                        answer["text"],
                    ),
                    judge_model,
                )
        except (anthropic.APIError, KeyError, ValueError) as error:
            result.error = f"{type(error).__name__}: {error}"
        print(
            f"  {result.model} · {result.case_id}: "
            f"{'ERROR' if result.error else f'{len(result.hallucinations)} hallucinated'}"
        )
        return result

    results = await asyncio.gather(*(one(a) for a in answers))
    print()
    print(summarize(results, models))
    print(f"\nJudge cost: US$ {sum(r.cost_usd or 0 for r in results):.2f}")

    stem = benchmark.stem.replace("benchmark-", "grounding-")
    (benchmark.parent / f"{stem}.json").write_text(
        json.dumps(
            {
                "benchmark": benchmark.name,
                "judge": judge_model,
                "results": [asdict(r) for r in results],
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    (benchmark.parent / f"{stem}.md").write_text(report(results, models, questions))
    print(f"Saved: {benchmark.parent}/{stem}.json and .md")


def _questions(content_dir: Path) -> dict[str, str]:
    raw = cast(dict[str, Any], yaml.safe_load((content_dir / QUESTIONS_FILE).read_text()))
    return {str(q["id"]): str(q["question"]) for q in raw["questions"]}


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("benchmark", type=Path, help="benchmark-<stamp>.json from the benchmark")
    parser.add_argument("--judge", default=DEFAULT_JUDGE)
    args = parser.parse_args()
    asyncio.run(run(args.benchmark.expanduser(), args.judge))


if __name__ == "__main__":
    main()
