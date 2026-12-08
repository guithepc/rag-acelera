"""Data the chat page needs: the active offer and the list of public lessons.

The page shows price, guarantee and the sales page link from `fatos.yaml`, never from the model's
text, and looks up the lessons the answer cites. Lesson text never leaves the server.
"""

from typing import Any

from rag_acelera.content import (
    CARD_DETAIL_KEY,
    CARD_TITLE_KEY,
    SHORT_BUTTON_KEY,
    KnowledgeBase,
)
from rag_acelera.links import sales_link

# Page field -> key of the offer in fatos.yaml (the content schema stays in Portuguese).
OFFER_FIELDS = {
    "name": "nome",
    "price": "preco_a_vista",
    "installments": "parcelamento",
    "access": "acesso",
    "ends_on": "termina_em",
    "button_short": SHORT_BUTTON_KEY,
    "card_title": CARD_TITLE_KEY,
    "card_detail": CARD_DETAIL_KEY,
}
GUARANTEE_DAYS_KEY = "garantia_dias"


def page_data(kb: KnowledgeBase) -> dict[str, Any]:
    offer = kb.active_offer
    return {
        "campaign": kb.active_campaign,
        "offer": {field: _json(offer.get(key)) for field, key in OFFER_FIELDS.items()}
        | {
            "sales_url_card": sales_link(offer, "card"),
            "sales_url_header": sales_link(offer, "cabecalho"),
            "button": kb.button,
        },
        "guarantee_days": kb.facts.get(GUARANTEE_DAYS_KEY),
        "lessons": [
            {
                "module": doc.module,
                "lesson": doc.lesson,
                "title": doc.title,
                "duration": doc.duration,
            }
            for doc in kb.documents
            if doc.module is not None and doc.lesson is not None
        ],
    }


def _json(value: object) -> object:
    """YAML gives dates for `termina_em`; the page gets plain JSON values."""
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return str(value)
