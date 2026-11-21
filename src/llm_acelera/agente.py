import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, Protocol

from anthropic import AsyncAnthropic, omit
from anthropic.types.beta import (
    BetaAssistantMessageParam,
    BetaMessage,
    BetaMessageParam,
    BetaUserMessageParam,
)

Papel = Literal["user", "assistant"]
Esforco = Literal["low", "medium", "high", "xhigh", "max"]

BETA_FALLBACK = "server-side-fallback-2026-07-01"
MODELOS_COM_FALLBACK = frozenset({"claude-opus-5-5", "claude-sonnet-5-5"})
RESPOSTA_RECUSA = (
    "Não consigo ajudar com isso por aqui. Posso tirar alguma dúvida sobre o Acelera Dev?"
)

PRECOS_USD_POR_MILHAO: dict[str, tuple[float, float, float]] = {
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}
MULTIPLICADOR_ESCRITA_CACHE = 1.25


@dataclass(frozen=True)
class Mensagem:
    papel: Papel
    conteudo: str


@dataclass(frozen=True)
class Uso:
    modelo: str
    tokens_entrada: int
    tokens_cache_leitura: int
    tokens_cache_escrita: int
    tokens_saida: int
    custo_usd: float | None
    latencia_s: float
    primeira_palavra_s: float | None
    motivo_parada: str | None


@dataclass(frozen=True)
class Trecho:
    texto: str


@dataclass(frozen=True)
class Fim:
    uso: Uso


Evento = Trecho | Fim


class Respondedor(Protocol):
    def responder(self, mensagens: list[Mensagem]) -> AsyncIterator[Evento]: ...


class Agente:
    def __init__(
        self,
        cliente: AsyncAnthropic,
        prompt_sistema: str,
        modelo: str,
        esforco: Esforco,
        max_tokens: int,
    ) -> None:
        self._cliente = cliente
        self._prompt_sistema = prompt_sistema
        self._modelo = modelo
        self._esforco: Esforco = esforco
        self._max_tokens = max_tokens

    async def responder(self, mensagens: list[Mensagem]) -> AsyncIterator[Evento]:
        inicio = time.perf_counter()
        primeira_palavra: float | None = None
        historico = [_para_api(m) for m in mensagens]
        com_fallback = self._modelo in MODELOS_COM_FALLBACK
        async with self._cliente.beta.messages.stream(
            model=self._modelo,
            max_tokens=self._max_tokens,
            system=[
                {
                    "type": "text",
                    "text": self._prompt_sistema,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            output_config={"effort": self._esforco},
            messages=historico,
            betas=[BETA_FALLBACK] if com_fallback else omit,
            fallbacks="default" if com_fallback else omit,
        ) as stream:
            async for texto in stream.text_stream:
                if primeira_palavra is None:
                    primeira_palavra = time.perf_counter() - inicio
                yield Trecho(texto)
            final = await stream.get_final_message()

        if final.stop_reason == "refusal":
            yield Trecho(RESPOSTA_RECUSA)
        yield Fim(_uso(final, time.perf_counter() - inicio, primeira_palavra))


def _para_api(mensagem: Mensagem) -> BetaMessageParam:
    if mensagem.papel == "user":
        return BetaUserMessageParam(role="user", content=mensagem.conteudo)
    return BetaAssistantMessageParam(role="assistant", content=mensagem.conteudo)


def _uso(final: BetaMessage, latencia: float, primeira_palavra: float | None) -> Uso:
    u = final.usage
    leitura = u.cache_read_input_tokens or 0
    escrita = u.cache_creation_input_tokens or 0
    return Uso(
        modelo=final.model,
        tokens_entrada=u.input_tokens,
        tokens_cache_leitura=leitura,
        tokens_cache_escrita=escrita,
        tokens_saida=u.output_tokens,
        custo_usd=custo_usd(final.model, u.input_tokens, leitura, escrita, u.output_tokens),
        latencia_s=round(latencia, 3),
        primeira_palavra_s=None if primeira_palavra is None else round(primeira_palavra, 3),
        motivo_parada=final.stop_reason,
    )


def custo_usd(modelo: str, entrada: int, leitura: int, escrita: int, saida: int) -> float | None:
    precos = PRECOS_USD_POR_MILHAO.get(modelo)
    if precos is None:
        return None
    preco_entrada, preco_saida, preco_leitura = precos
    total = (
        entrada * preco_entrada
        + escrita * preco_entrada * MULTIPLICADOR_ESCRITA_CACHE
        + leitura * preco_leitura
        + saida * preco_saida
    )
    return round(total / 1_000_000, 6)
