# LLM Acelera

Chat no estilo ChatGPT que tira dúvidas sobre o [Acelera Dev](https://aceleradev.com.br) e ajuda a pessoa a decidir se o curso é para ela.

Como funciona por dentro (prompt caching agora, RAG com banco vetorial depois): [docs/arquitetura.md](docs/arquitetura.md).

## Rodar localmente

Pré-requisitos: [uv](https://docs.astral.sh/uv/) e Docker.

```bash
cp .env.example .env             # depois coloque sua ANTHROPIC_API_KEY no .env
uv sync                          # instala Python 3.13 e as dependências
uv run --env-file .env uvicorn llm_acelera.main:app --reload
```

Teste: `curl localhost:8000/health` deve responder `{"status":"ok"}`.

Conversar com o chat (resposta em streaming, eventos SSE):

```bash
curl -N localhost:8000/chat -H 'content-type: application/json' \
  -d '{"mensagens":[{"papel":"user","conteudo":"Quanto custa?"}]}'
```

Cada pergunta é registrada em `registros/conversas.jsonl` com tokens, custo e latência.

O Postgres (`docker compose up -d --wait`) só é usado a partir da versão com RAG.

## Checagens

As mesmas que rodam no CI em cada PR:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```

## Conteúdo

O conteúdo do curso **não fica neste repositório**. Ele fica numa pasta privada (`CONTEUDO_DIR`, veja `.env.example`), e só a parte pública dela é indexada.
