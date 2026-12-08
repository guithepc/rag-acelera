from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import yaml

from rag_acelera.content import load_knowledge_base
from rag_acelera.links import sales_link, with_utm
from rag_acelera.page import page_data
from rag_acelera.prompt import build_rag_fixed_prompt


def test_with_utm_adds_the_chatbot_utms_and_keeps_existing_params() -> None:
    url = with_utm("https://vendas.exemplo.com/?ref=x", "card")

    parts = urlsplit(url)
    assert parts.netloc == "vendas.exemplo.com"
    assert parse_qs(parts.query) == {
        "ref": ["x"],
        "utm_source": ["Chatbot"],
        "utm_medium": ["AssistenteIA"],
        "utm_campaign": ["Chatbot"],
        "utm_content": ["card"],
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


def test_prompt_has_no_purchase_link(content_dir: Path) -> None:
    prompt = build_rag_fixed_prompt(load_knowledge_base(_with_links(content_dir)))

    assert "pagamento.exemplo.com" not in prompt
    assert "vendas.exemplo.com" not in prompt
    assert "Garantir minha vaga" in prompt


def test_page_links_tell_card_and_header_apart(content_dir: Path) -> None:
    offer = page_data(load_knowledge_base(_with_links(content_dir)))["offer"]

    assert "checkout_url" not in offer
    assert offer["sales_url_card"].endswith("utm_content=card")
    assert offer["sales_url_header"].endswith("utm_content=cabecalho")


def _waitlist(content_dir: Path) -> Path:
    """Offer with no price whose button opens a waitlist: the button and card text come from
    fatos.yaml and never reach the model."""
    facts_file = content_dir / "base" / "fatos.yaml"
    facts = yaml.safe_load(facts_file.read_text())
    facts["ofertas"]["promo"] = {
        "preco_a_vista": None,
        "situacao": "Vagas fechadas.",
        "pagina_vendas": "https://lista.exemplo.com/espera/",
        "botao": "Entrar na fila fictícia",
        "botao_curto": "Fila",
        "card_titulo": "Abre em breve",
        "card_detalhe": "sem compromisso",
    }
    facts_file.write_text(yaml.safe_dump(facts, allow_unicode=True))
    return content_dir


def test_prompt_names_the_offer_button_and_hides_page_text(content_dir: Path) -> None:
    prompt = build_rag_fixed_prompt(load_knowledge_base(_waitlist(content_dir)))

    assert 'o botão "Entrar na fila fictícia"' in prompt
    assert "Garantir minha vaga" not in prompt
    assert "lista.exemplo.com" not in prompt
    for page_only in ("botao", "card_titulo", "card_detalhe", "Abre em breve"):
        assert page_only not in prompt
    assert "Vagas fechadas." in prompt


def test_page_gets_the_button_and_card_text_of_the_active_offer(content_dir: Path) -> None:
    offer = page_data(load_knowledge_base(_waitlist(content_dir)))["offer"]

    assert offer["price"] is None
    assert offer["button"] == "Entrar na fila fictícia"
    assert offer["button_short"] == "Fila"
    assert offer["card_title"] == "Abre em breve"
    assert offer["card_detail"] == "sem compromisso"
    assert offer["sales_url_card"].startswith(
        "https://lista.exemplo.com/espera/?utm_source=Chatbot"
    )
