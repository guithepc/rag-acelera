import json
import logging
from collections.abc import AsyncIterator
from typing import Self

from anthropic import APIError, AsyncAnthropic
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI, OpenAIError
from psycopg import Error as ErroBanco
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field, model_validator

from llm_acelera.agente import Agente, Fim, Mensagem, Papel, Respondedor, Trecho
from llm_acelera.busca import RecuperadorPostgres
from llm_acelera.config import ler_config
from llm_acelera.conteudo import carregar_base
from llm_acelera.embeddings import EmbedderOpenAI
from llm_acelera.prompt import montar_prompt_fixo_rag, montar_prompt_sistema
from llm_acelera.registro import Registro

logger = logging.getLogger(__name__)

MAXIMO_MENSAGENS = 30
TAMANHO_MAXIMO_MENSAGEM = 2000
RESPOSTA_ERRO = "Tive um problema para responder agora. Tenta de novo em instantes?"


class MensagemEntrada(BaseModel):
    papel: Papel
    conteudo: str = Field(min_length=1, max_length=TAMANHO_MAXIMO_MENSAGEM)


class ChatEntrada(BaseModel):
    mensagens: list[MensagemEntrada] = Field(min_length=1, max_length=MAXIMO_MENSAGENS)

    @model_validator(mode="after")
    def termina_com_usuario(self) -> Self:
        if self.mensagens[-1].papel != "user":
            raise ValueError("a última mensagem precisa ser do usuário")
        return self


def criar_agente_padrao() -> tuple[Respondedor, Registro]:
    config = ler_config()
    base = carregar_base(config.conteudo_dir)
    if config.modo_base == "contexto":
        prompt_fixo, recuperador = montar_prompt_sistema(base), None
    else:
        prompt_fixo = montar_prompt_fixo_rag(base)
        recuperador = RecuperadorPostgres(
            pool=AsyncConnectionPool(config.database_url, min_size=1, max_size=5, open=False),
            embedder=EmbedderOpenAI(AsyncOpenAI(), config.embedding_modelo),
            campanha=base.campanha_ativa,
            k=config.top_k,
            peso_texto=config.peso_texto,
        )
    agente = Agente(
        cliente=AsyncAnthropic(),
        prompt_fixo=prompt_fixo,
        modelo=config.modelo,
        esforco=config.esforco,
        max_tokens=config.max_tokens,
        recuperador=recuperador,
    )
    return agente, Registro(config.registro_arquivo)


def create_app(agente: Respondedor | None = None, registro: Registro | None = None) -> FastAPI:
    app = FastAPI(title="LLM Acelera")
    estado: dict[str, tuple[Respondedor, Registro | None]] = {}

    def dependencias() -> tuple[Respondedor, Registro | None]:
        if "agente" not in estado:
            estado["agente"] = (agente, registro) if agente else criar_agente_padrao()
        return estado["agente"]

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/chat")
    def chat(entrada: ChatEntrada) -> StreamingResponse:
        respondedor, reg = dependencias()
        mensagens = [Mensagem(m.papel, m.conteudo) for m in entrada.mensagens]
        return StreamingResponse(
            _eventos(respondedor, reg, mensagens), media_type="text/event-stream"
        )

    return app


async def _eventos(
    respondedor: Respondedor, registro: Registro | None, mensagens: list[Mensagem]
) -> AsyncIterator[str]:
    resposta: list[str] = []
    try:
        async for evento in respondedor.responder(mensagens):
            match evento:
                case Trecho(texto=texto):
                    resposta.append(texto)
                    yield _sse({"tipo": "texto", "texto": texto})
                case Fim(uso=uso):
                    if registro:
                        registro.gravar(mensagens[-1].conteudo, "".join(resposta), uso)
                    yield _sse({"tipo": "fim", "modelo": uso.modelo, "custo_usd": uso.custo_usd})
    except APIError:
        logger.exception("falha ao chamar o modelo")
        yield _sse({"tipo": "erro", "texto": RESPOSTA_ERRO})
    except (OpenAIError, ErroBanco):
        logger.exception("falha na busca (embeddings ou banco)")
        yield _sse({"tipo": "erro", "texto": RESPOSTA_ERRO})


def _sse(dados: dict[str, object]) -> str:
    return f"data: {json.dumps(dados, ensure_ascii=False)}\n\n"


app = create_app()
