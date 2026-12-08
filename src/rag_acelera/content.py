"""Loads the course content folder (CONTENT_DIR, outside the repo).

The folder's schema is in Portuguese and stays that way: folder names, file names,
frontmatter keys and values, and the keys of `fatos.yaml`. Only the constant names here
are English.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import yaml

BASE_DIR = "base"
INSTRUCTIONS_DIR = "instrucoes"
FACTS_FILE = "fatos.yaml"
PERSONA_FILE = "persona-e-tom.md"

# Frontmatter keys and values of each Markdown file.
VISIBILITY_KEY = "visibilidade"
PUBLIC = "publico"
CAMPAIGN_KEY = "campanha"
MODULE_KEY = "modulo"
LESSON_KEY = "aula"
TITLE_KEY = "titulo"
DURATION_KEY = "duracao"
TYPE_KEY = "tipo"

# Keys of fatos.yaml.
ACTIVE_CAMPAIGN_KEY = "campanha_ativa"
OFFERS_KEY = "ofertas"

# Keys of an offer that only the page uses (button and card text). The model never sees them.
BUTTON_KEY = "botao"
SHORT_BUTTON_KEY = "botao_curto"
CARD_TITLE_KEY = "card_titulo"
CARD_DETAIL_KEY = "card_detalhe"
PAGE_ONLY_OFFER_KEYS = (BUTTON_KEY, SHORT_BUTTON_KEY, CARD_TITLE_KEY, CARD_DETAIL_KEY)
DEFAULT_BUTTON = "Garantir minha vaga"

DEFAULT_SOURCE = "Acelera Dev"


@dataclass(frozen=True)
class Document:
    path: str
    source: str
    text: str
    campaign: str | None = None
    module: str | None = None
    lesson: str | None = None
    title: str | None = None
    duration: str | None = None


@dataclass(frozen=True)
class KnowledgeBase:
    documents: tuple[Document, ...]
    facts: dict[str, Any]
    persona: str

    @property
    def active_campaign(self) -> str:
        return str(self.facts[ACTIVE_CAMPAIGN_KEY])

    @property
    def active_offer(self) -> dict[str, Any]:
        return cast(dict[str, Any], self.facts[OFFERS_KEY][self.active_campaign])

    @property
    def button(self) -> str:
        """Text of the button under the answer, which opens the offer's page."""
        return str(self.active_offer.get(BUTTON_KEY) or DEFAULT_BUTTON)


class InvalidContentError(Exception):
    pass


def load_knowledge_base(root: Path) -> KnowledgeBase:
    """Knowledge base ready for the chat: only public documents of the active campaign."""
    facts = _read_facts(root)
    campaign = str(facts[ACTIVE_CAMPAIGN_KEY])
    documents = tuple(
        doc for doc in load_public_documents(root) if doc.campaign in (None, campaign)
    )
    persona = (root / INSTRUCTIONS_DIR / PERSONA_FILE).read_text(encoding="utf-8")
    return KnowledgeBase(documents=documents, facts=facts, persona=persona)


def load_public_documents(root: Path) -> tuple[Document, ...]:
    """Every public document, from every campaign. Private ones never leave this function.

    RAG ingestion uses this function: each document carries its campaign, and retrieval
    filters by the active campaign at query time.
    """
    base = root / BASE_DIR
    return tuple(
        doc
        for file in sorted(base.rglob("*.md"))
        if (doc := _public_document(file, base)) is not None
    )


def read_active_campaign(root: Path) -> str:
    return str(_read_facts(root)[ACTIVE_CAMPAIGN_KEY])


def _read_facts(root: Path) -> dict[str, Any]:
    facts = _read_yaml(root / BASE_DIR / FACTS_FILE)
    campaign = facts.get(ACTIVE_CAMPAIGN_KEY)
    if campaign not in facts.get(OFFERS_KEY, {}):
        raise InvalidContentError(
            f"{ACTIVE_CAMPAIGN_KEY} '{campaign}' has no offer in {FACTS_FILE}"
        )
    return facts


def _public_document(file: Path, base: Path) -> Document | None:
    frontmatter, body = _split_frontmatter(file)
    if frontmatter.get(VISIBILITY_KEY) != PUBLIC:
        return None
    return Document(
        path=file.relative_to(base).as_posix(),
        source=_source_label(frontmatter),
        text=body.strip(),
        campaign=_optional(frontmatter, CAMPAIGN_KEY),
        module=_optional(frontmatter, MODULE_KEY),
        lesson=_optional(frontmatter, LESSON_KEY),
        title=_optional(frontmatter, TITLE_KEY),
        duration=_optional(frontmatter, DURATION_KEY),
    )


def _optional(frontmatter: dict[str, Any], key: str) -> str | None:
    value = frontmatter.get(key)
    return None if value is None else str(value)


def _source_label(frontmatter: dict[str, Any]) -> str:
    """How the model cites a document. Lessons read "Módulo 06, Aula 03: <title>"."""
    module, lesson = frontmatter.get(MODULE_KEY), frontmatter.get(LESSON_KEY)
    if module is not None and lesson is not None:
        return f"Módulo {module}, Aula {lesson}: {frontmatter[TITLE_KEY]}"
    return str(frontmatter.get(TITLE_KEY) or frontmatter.get(TYPE_KEY) or DEFAULT_SOURCE)


def _split_frontmatter(file: Path) -> tuple[dict[str, Any], str]:
    text = file.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}, text
    _, frontmatter, body = text.split("---", 2)
    data: object = yaml.safe_load(frontmatter) or {}
    if not isinstance(data, dict):
        raise InvalidContentError(f"invalid frontmatter in {file}")
    return cast(dict[str, Any], data), body


def _read_yaml(file: Path) -> dict[str, Any]:
    data: object = yaml.safe_load(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise InvalidContentError(f"{file} is not a YAML mapping")
    return cast(dict[str, Any], data)
