from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from rag_acelera.agent import Event, Message, TextDelta
from rag_acelera.content import load_knowledge_base
from rag_acelera.main import create_app
from rag_acelera.page import page_data


class EchoResponder:
    async def respond(self, messages: list[Message]) -> AsyncIterator[Event]:
        for m in messages:
            yield TextDelta(m.content)


async def _get(path: str, page: dict[str, object]) -> httpx.Response:
    app = create_app(EchoResponder(), None, page)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


def test_page_has_only_the_active_offer_and_public_lessons(content_dir: Path) -> None:
    data = page_data(load_knowledge_base(content_dir))

    assert data["campaign"] == "promo"
    assert data["offer"]["price"] == 100.0
    assert data["lessons"] == [
        {"module": "06", "lesson": "03", "title": "LinkedIn de exemplo", "duration": None}
    ]


def test_page_never_exposes_document_text(content_dir: Path, canary: str) -> None:
    data = page_data(load_knowledge_base(content_dir))

    assert "Aula fictícia" not in str(data)
    assert canary not in str(data)


@pytest.mark.anyio
async def test_page_route_returns_the_data(content_dir: Path) -> None:
    data = page_data(load_knowledge_base(content_dir))

    response = await _get("/page", data)

    assert response.json()["offer"]["price"] == 100.0


@pytest.mark.anyio
async def test_root_serves_the_chat_page() -> None:
    response = await _get("/", {})

    assert response.status_code == 200
    assert "Onde a sua carreira está travando hoje?" in response.text
