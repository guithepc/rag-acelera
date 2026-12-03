import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from rag_acelera.agent import Usage

MAX_QUESTION_LENGTH = 500


class UsageLog:
    """Appends one JSON line per question: tokens, cost, latency and the chunks used."""

    def __init__(self, file: Path) -> None:
        self._file = file

    def write(self, question: str, answer: str, usage: Usage) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        line = {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "question": question[:MAX_QUESTION_LENGTH],
            "answer_length": len(answer),
            **asdict(usage),
        }
        with self._file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
