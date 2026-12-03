import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, Protocol

from anthropic import AsyncAnthropic, omit
from anthropic.types.beta import (
    BetaAssistantMessageParam,
    BetaMessage,
    BetaMessageParam,
    BetaTextBlockParam,
    BetaUserMessageParam,
)

from rag_acelera.busca import Recuperacao, Recuperador
from rag_acelera.embeddings import custo_embedding_usd
from rag_acelera.prompt import formatar_pedacos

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
    modo: str = "contexto"
    busca_s: float | None = None
    tokens_embedding: int = 0
    custo_busca_usd: float | None = None
    pedacos: tuple[str, ...] = ()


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
    """Responde em streaming.

    Sem recuperador (modo contexto), o prompt fixo já traz a base inteira.
    Com recuperador (modo RAG), o prompt fixo traz só persona, regras e fatos, e os pedaços
    recuperados para a pergunta entram num segundo bloco, depois do ponto de cache.
    """

    def __init__(
        self,
        cliente: AsyncAnthropic,
        prompt_fixo: str,
        modelo: str,
        esforco: Esforco,
        max_tokens: int,
        recuperador: Recuperador | None = None,
    ) -> None:
        self._cliente = cliente
        self._prompt_fixo = prompt_fixo
        self._modelo = modelo
        self._esforco: Esforco = esforco
        self._max_tokens = max_tokens
        self._recuperador = recuperador

    async def responder(self, mensagens: list[Mensagem]) -> AsyncIterator[Evento]:
        inicio = time.perf_counter()
        primeira_palavra: float | None = None
        recuperacao = await self._recuperar(mensagens)
        historico = [_para_api(m) for m in mensagens]
        com_fallback = self._modelo in MODELOS_COM_FALLBACK
        async with self._cliente.beta.messages.stream(
            model=self._modelo,
            max_tokens=self._max_tokens,
            system=self._sistema(recuperacao),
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
        yield Fim(_uso(final, time.perf_counter() - inicio, primeira_palavra, recuperacao))

    async def _recuperar(self, mensagens: list[Mensagem]) -> Recuperacao | None:
        if self._recuperador is None:
            return None
        perguntas = [m.conteudo for m in mensagens if m.papel == "user"]
        return await self._recuperador.recuperar(perguntas)

    def _sistema(self, recuperacao: Recuperacao | None) -> list[BetaTextBlockParam]:
        fixo: BetaTextBlockParam = {
            "type": "text",
            "text": self._prompt_fixo,
            "cache_control": {"type": "ephemeral"},
        }
        if recuperacao is None:
            return [fixo]
        return [fixo, {"type": "text", "text": formatar_pedacos(recuperacao.resultados)}]


def _para_api(mensagem: Mensagem) -> BetaMessageParam:
    if mensagem.papel == "user":
        return BetaUserMessageParam(role="user", content=mensagem.conteudo)
    return BetaAssistantMessageParam(role="assistant", content=mensagem.conteudo)


def _uso(
    final: BetaMessage,
    latencia: float,
    primeira_palavra: float | None,
    recuperacao: Recuperacao | None,
) -> Uso:
    u = final.usage
    leitura = u.cache_read_input_tokens or 0
    escrita = u.cache_creation_input_tokens or 0
    custo_modelo = custo_usd(final.model, u.input_tokens, leitura, escrita, u.output_tokens)
    custo_busca = None
    if recuperacao is not None:
        custo_busca = custo_embedding_usd(
            recuperacao.modelo_embedding, recuperacao.tokens_embedding
        )
    total = custo_modelo
    if custo_modelo is not None and custo_busca is not None:
        total = round(custo_modelo + custo_busca, 6)
    return Uso(
        modelo=final.model,
        tokens_entrada=u.input_tokens,
        tokens_cache_leitura=leitura,
        tokens_cache_escrita=escrita,
        tokens_saida=u.output_tokens,
        custo_usd=total,
        latencia_s=round(latencia, 3),
        primeira_palavra_s=None if primeira_palavra is None else round(primeira_palavra, 3),
        motivo_parada=final.stop_reason,
        modo="contexto" if recuperacao is None else "rag",
        busca_s=None if recuperacao is None else recuperacao.latencia_s,
        tokens_embedding=0 if recuperacao is None else recuperacao.tokens_embedding,
        custo_busca_usd=custo_busca,
        pedacos=() if recuperacao is None else tuple(r.chave for r in recuperacao.resultados),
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
