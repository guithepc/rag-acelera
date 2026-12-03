"""Chunking: splits each document into chunks that retrieval can find on their own.

The rule follows structure, not a fixed size: one chunk per Markdown section (## or ###).
The files are already written in short sections (one lesson, one FAQ question), so cutting
by character count would only split an idea in half.

Each chunk carries its source and the heading path down to it ("FAQ > Para quem é >
Preciso de faculdade?"). That context goes into the text that gets embedded, because a
loose paragraph ("Não. O Módulo 05, Aula 02 discute...") does not say what it is about.
"""

import hashlib
import re
from dataclasses import dataclass

from rag_acelera.content import Document

HEADING = re.compile(r"^(#{1,3})\s+(.+?)\s*$")


@dataclass(frozen=True)
class Chunk:
    key: str
    path: str
    source: str
    section: str
    text: str
    campaign: str | None

    @property
    def embedding_text(self) -> str:
        header = self.source if not self.section else f"{self.source} > {self.section}"
        return f"{header}\n\n{self.text}"

    @property
    def hash(self) -> str:
        """Changes when the text or its context changes. Only then does ingestion re-embed."""
        return hashlib.sha256(self.embedding_text.encode()).hexdigest()


def split_into_chunks(doc: Document) -> list[Chunk]:
    chunks: list[Chunk] = []
    headings: dict[int, str] = {}
    lines: list[str] = []
    used_keys: set[str] = set()

    def flush() -> None:
        text = "\n".join(lines).strip()
        lines.clear()
        if not text:
            return
        section = " > ".join(headings[n] for n in sorted(headings) if n > 1)
        key = _unique_key(f"{doc.path}#{section}", used_keys)
        chunks.append(
            Chunk(
                key=key,
                path=doc.path,
                source=doc.source,
                section=section,
                text=text,
                campaign=doc.campaign,
            )
        )

    for line in doc.text.splitlines():
        if (m := HEADING.match(line)) is None:
            lines.append(line)
            continue
        flush()
        level = len(m.group(1))
        headings = {n: t for n, t in headings.items() if n < level}
        headings[level] = m.group(2)
    flush()
    return chunks


def _unique_key(key: str, used: set[str]) -> str:
    candidate, n = key, 2
    while candidate in used:
        candidate, n = f"{key}~{n}", n + 1
    used.add(candidate)
    return candidate
