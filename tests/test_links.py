from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import yaml

from rag_acelera.content import load_knowledge_base
from rag_acelera.links import sales_link, with_utm
from rag_acelera.page import page_data
from rag_acelera.prompt import build_rag_fixed_prompt


def test_with_utm_adds_the_chatbot_utms_and_keeps_existing_params() -> None:
    url = with_utm("https://vendas.exemplo.com/?ref=x", "resposta")

    parts = urlsplit(url)
    assert parts.netloc == "vendas.exemplo.com"
    assert parse_qs(parts.query) == {
        "ref": ["x"],
        "utm_source": ["Chatbot"],
        "utm_medium": ["AssistenteIA"],
        "utm_campaign": ["Chatbot"],
        "utm_content": ["resposta"],
    }


def test_offer_without_sales_page_has_no_link() -> None:
    assert sales_link({"preco_a_vista": 100.0}, "card") is None


def _with_links(content_dir: Path) -> Path:
    facts_file = content_dir / "base" / "fatos.yaml"
    facts = yaml.safe_load(facts_file.read_text())
    facts["ofertas"]["promo"]["checkout_url"] = "https://pagamento.exemplo.com/abc"
    facts["ofertas"]["promo"]["pagina_vendas"] = "https://vendas.exemplo.com/"
    facts_file.write_text(yaml.safe_dump(facts, allow_unicode=True))
    return content_dir


def test_prompt_has_the_sales_page_with_utm_and_never_the_checkout(content_dir: Path) -> None:
    prompt = build_rag_fixed_prompt(load_knowledge_base(_with_links(content_dir)))

    assert "pagamento.exemplo.com" not in prompt
    assert "https://vendas.exemplo.com/?utm_source=Chatbot" in prompt
    assert "utm_content=resposta" in prompt


def test_page_links_tell_card_and_header_apart(content_dir: Path) -> None:
    offer = page_data(load_knowledge_base(_with_links(content_dir)))["offer"]

    assert "checkout_url" not in offer
    assert offer["sales_url_card"].endswith("utm_content=card")
    assert offer["sales_url_header"].endswith("utm_content=cabecalho")
