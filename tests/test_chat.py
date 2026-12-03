import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import httpx2
import pytest
from anthropic import APIConnectionError

from rag_acelera.agente import Evento, Fim, Mensagem, Respondedor, Trecho, Uso, custo_usd
from rag_acelera.main import create_app
from rag_acelera.registro import Registro

USO = Uso(
    modelo="claude-haiku-5-5",
    tokens_entrada=10,
    tokens_cache_leitura=0,
    tokens_cache_escrita=0,
    tokens_saida=5,
    custo_usd=0.000004,
    latencia_s=0.1,
    primeira_palavra_s=0.05,
    motivo_parada="end_turn",
)


class RespondedorFalso:
    def __init__(self) -> None:
        self.recebido: list[Mensagem] = []

    async def responder(self, mensagens: list[Mensagem]) -> AsyncIterator[Evento]:
        self.recebido = mensagens
        yield Trecho("Olá, ")
        yield Trecho("tudo bem?")
        yield Fim(USO)


class RespondedorQuebrado:
    async def responder(self, mensagens: list[Mensagem]) -> AsyncIterator[Evento]:
        if mensagens:
            raise APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))
        yield Trecho("")


def _eventos(corpo: str) -> list[dict[str, object]]:
    return [json.loads(linha[6:]) for linha in corpo.splitlines() if linha.startswith("data: ")]


async def _post(
    agente: Respondedor, payload: object, registro: Registro | None = None
) -> httpx.Response:
    app = create_app(agente, registro)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post("/chat", json=payload)


@pytest.mark.anyio
async def test_chat_transmite_texto_e_registra_uso(tmp_path: Path) -> None:
    respondedor = RespondedorFalso()
    arquivo = tmp_path / "log.jsonl"

    resposta = await _post(
        respondedor,
        {"mensagens": [{"papel": "user", "conteudo": "Quanto custa?"}]},
        Registro(arquivo),
    )

    eventos = _eventos(resposta.text)
    assert [e["tipo"] for e in eventos] == ["texto", "texto", "fim"]
    assert "".join(str(e["texto"]) for e in eventos if e["tipo"] == "texto") == "Olá, tudo bem?"
    assert respondedor.recebido == [Mensagem("user", "Quanto custa?")]
    linha = json.loads(arquivo.read_text())
    assert linha["pergunta"] == "Quanto custa?"
    assert linha["tokens_saida"] == 5


@pytest.mark.anyio
async def test_ultima_mensagem_precisa_ser_do_usuario() -> None:
    resposta = await _post(
        RespondedorFalso(),
        {"mensagens": [{"papel": "assistant", "conteudo": "Oi"}]},
    )

    assert resposta.status_code == 422


@pytest.mark.anyio
async def test_mensagem_longa_demais_e_recusada() -> None:
    resposta = await _post(
        RespondedorFalso(),
        {"mensagens": [{"papel": "user", "conteudo": "a" * 2001}]},
    )

    assert resposta.status_code == 422


@pytest.mark.anyio
async def test_falha_do_modelo_vira_mensagem_amigavel() -> None:
    resposta = await _post(
        RespondedorQuebrado(),
        {"mensagens": [{"papel": "user", "conteudo": "Oi"}]},
    )

    assert _eventos(resposta.text) == [
        {
            "tipo": "erro",
            "texto": "Tive um problema para responder agora. Tenta de novo em instantes?",
        }
    ]


def test_custo_soma_entrada_cache_e_saida() -> None:
    custo = custo_usd("claude-opus-5-5", entrada=1000, leitura=10000, escrita=0, saida=200)

    assert custo == pytest.approx((1000 * 4 + 10000 * 0.20 + 200 * 20) / 1_000_000)


def test_custo_de_modelo_desconhecido_e_nulo() -> None:
    assert custo_usd("modelo-x", 1, 1, 1, 1) is None
