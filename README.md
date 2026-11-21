# LLM Acelera

Chat no estilo ChatGPT que tira dúvidas sobre o [Acelera Dev](https://aceleradev.com.br) e ajuda a pessoa a decidir se o curso é para ela.

## Rodar localmente

Pré-requisitos: [uv](https://docs.astral.sh/uv/) e Docker.

```bash
uv sync                          # instala Python 3.13 e as dependências
docker compose up -d --wait      # Postgres com pgvector em localhost:5432
uv run uvicorn llm_acelera.main:app --reload
```

Teste: `curl localhost:8000/health` deve responder `{"status":"ok"}`.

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
