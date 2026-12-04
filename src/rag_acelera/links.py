"""Links to the sales page, with UTM parameters added by code, never written by the model.

Leads go to the sales page, not straight to checkout. `utm_content` tells apart where the
click came from: the offer card under the answer or the button in the header. The model never
writes purchase links.
"""

from typing import Any, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Keys of an offer in fatos.yaml (the content schema stays in Portuguese).
SALES_PAGE_KEY = "pagina_vendas"
CHECKOUT_KEY = "checkout_url"

# Same shape as the UTMs Guilherme uses on other channels.
UTM = {"utm_source": "Chatbot", "utm_medium": "AssistenteIA", "utm_campaign": "Chatbot"}
Placement = Literal["card", "cabecalho"]


def with_utm(url: str, placement: Placement) -> str:
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query)) | UTM | {"utm_content": placement}
    return urlunsplit(parts._replace(query=urlencode(query)))


def sales_link(offer: dict[str, Any], placement: Placement) -> str | None:
    url = offer.get(SALES_PAGE_KEY)
    return with_utm(str(url), placement) if url else None
