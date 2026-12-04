# Deploy

Production runs on the VPS behind its Traefik: one `app` container (FastAPI on uvicorn, non-root) and one `db` container (Postgres 17 + pgvector). The database sits on an internal network and is never published. Traefik reaches the app over the external `traefik_proxy` network and gets the HTTPS certificate from the `letsencrypt` resolver.

| File | What |
|---|---|
| `../Dockerfile` | Multi-stage image built with uv. No course content inside. |
| `docker-compose.prod.yml` | Production stack, Traefik labels, volumes. |
| `.env.example` | Variables for the server-side `deploy/.env` (names only). |
| `docker-compose.prodtest.yml`, `prodtest.env` | Local check of the production stack, without Traefik. |

## Prerequisites

- The VPS (`root@187.124.48.2`) with Docker, Compose and the `traefik-proxy` stack running (network `traefik_proxy`, entrypoint `websecure`, certresolver `letsencrypt`, middlewares `ratelimit@file` and `secheaders@file`).
- A DNS A record for the chat hostname pointing to the VPS, DNS only (like `hub.aceleradev.com.br`). With the Cloudflare proxy on, the app would see Cloudflare's IP instead of the lead's, which breaks per-IP rate limiting (PCT-103).
- Folders on the server. Suggested: the repository in `/opt/rag-acelera`, the content in `/opt/rag-acelera-content` (outside the git checkout).

The VPS is `x86_64`. The image is built on the server, so no cross-build is needed.

## Content: what goes to the VPS

Only `base/`, `instrucoes/` and `eval/*.yaml`. **Never `privado/` or `original/`.** Name the folders explicitly, never copy the whole content folder. The VPS has no `rsync`, so use `tar` over ssh. `COPYFILE_DISABLE=1` stops macOS from adding `._*` metadata files, which break ingestion:

```bash
cd ~/acelera-conteudo
COPYFILE_DISABLE=1 tar -cf - base instrucoes eval/*.yaml | tar -tf - | grep -c -E '^(privado|original)/'   # must print 0
COPYFILE_DISABLE=1 tar -cf - base instrucoes eval/*.yaml \
  | ssh root@187.124.48.2 'mkdir -p /opt/rag-acelera-content && tar -x -C /opt/rag-acelera-content'
```

`base/_canario-privado.md` goes too, on purpose: it is `visibilidade: privado`, so it is never indexed, and its phrase must never show up in an answer. The compose file mounts only those three folders, read-only, so even a mistaken copy of `privado/` would not reach the container.

## First deploy

The repository is private, so the code goes from your machine with `git archive` (tracked files only, never `.env`). No deploy key needed:

```bash
git archive --format=tar main | ssh root@187.124.48.2 'mkdir -p /opt/rag-acelera && tar -x -C /opt/rag-acelera'
ssh root@187.124.48.2
cd /opt/rag-acelera
cp deploy/.env.example deploy/.env && chmod 600 deploy/.env    # fill in, see below
docker compose -f deploy/docker-compose.prod.yml up -d --build --wait
docker compose -f deploy/docker-compose.prod.yml exec app python -m rag_acelera.ingest
curl -s https://<CHAT_HOST>/health      # {"status":"ok"}
```

`deploy/.env` holds: `CHAT_HOST`, `CONTENT_PATH`, `POSTGRES_PASSWORD` (hex, `openssl rand -hex 24`), `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, and optionally `CHAT_PROVIDER`, `CHAT_MODEL`, `CHAT_EFFORT`, `RAG_MODE`, `EMBEDDING_MODEL`, `RAG_TOP_K`, `RAG_TEXT_WEIGHT`, `GROQ_API_KEY`. The limits go in the same file too: `RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_PER_DAY` and `DAILY_SPEND_LIMIT_USD` (see the root README, section Limits). `DATABASE_URL`, `CONTENT_DIR`, `USAGE_LOG_FILE` and `TRUST_PROXY=true` are fixed by the compose file.

Then a live check: one question through the real hostname, and confirm the answer streams word by word (Traefik and its middlewares must not buffer SSE).

## Content changed

```bash
# from your machine: the tar above, then
ssh root@187.124.48.2 'cd /opt/rag-acelera && docker compose -f deploy/docker-compose.prod.yml exec app python -m rag_acelera.ingest && docker compose -f deploy/docker-compose.prod.yml restart app'
```

Ingestion only embeds what changed. The restart reloads `fatos.yaml` and the prompt, which the app reads once.

## Update the code

```bash
# from your machine
ssh root@187.124.48.2 'docker tag rag-acelera:latest rag-acelera:previous'   # keep the running image for rollback
git archive --format=tar main | ssh root@187.124.48.2 'tar -x -C /opt/rag-acelera'
ssh root@187.124.48.2 'cd /opt/rag-acelera && echo '"$(git rev-parse --short main)"' > REVISION && docker compose -f deploy/docker-compose.prod.yml up -d --build --wait'
```

`REVISION` records which commit is running. A file deleted from the repo stays on the server until you remove it; `git archive` only adds and overwrites.

## Rollback

```bash
docker tag rag-acelera:previous rag-acelera:latest
docker compose -f deploy/docker-compose.prod.yml up -d --no-build --wait
# then deploy the previous commit with git archive, so the next build matches what runs
```

The database needs no backup: everything in it is rebuilt by ingestion.

## Logs

```bash
docker compose -f deploy/docker-compose.prod.yml logs -f app                       # uvicorn and errors
docker compose -f deploy/docker-compose.prod.yml exec app tail -n 20 logs/usage.jsonl   # one line per question
docker compose -f deploy/docker-compose.prod.yml cp app:/app/logs/usage.jsonl ./usage.jsonl
```

`usage.jsonl` lives in the `logs` volume and survives restarts and rebuilds. Container logs rotate at 10 MB x 5.

## Spend limits

Set a monthly limit in each console before going live, ideally on a key used only by this app:

- Anthropic: Console > Settings > Limits (spend limit for the workspace that owns the key). A question costs US$ 0.011 to 0.03, so 1,000 questions a month is about US$ 11 to 30.
- OpenAI: Settings > Limits (project budget). Only embeddings: cents per month.

The app-level daily cap (PCT-103) is the first line of defense. The console limits are the hard stop.

## Local check of the production stack

Uses its own project name and port, so the dev database (project `rag-acelera`, port 5433) is never touched. API keys come from the repository's `.env`.

```bash
alias prodtest='docker compose -p rag-acelera-prodtest --env-file deploy/prodtest.env -f deploy/docker-compose.prod.yml -f deploy/docker-compose.prodtest.yml'
prodtest up -d --build --wait
prodtest exec app python -m rag_acelera.ingest
curl -s localhost:8014/health
curl -N localhost:8014/chat -H 'content-type: application/json' \
  -d '{"messages":[{"role":"user","content":"Quanto custa?"}]}'
prodtest down        # add -v to drop its database and logs volumes
```
