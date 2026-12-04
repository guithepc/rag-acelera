# RAG Acelera

<p align="center"><img alt="Python" src="https://img.shields.io/badge/Python-3.13-3767A8?style=flat-square&labelColor=1B2632&logo=python&logoColor=white"> <img alt="Claude" src="https://img.shields.io/badge/LLM-Claude_Sonnet_5.5-D97757?style=flat-square&labelColor=1B2632&logo=anthropic&logoColor=white"> <img alt="pgvector" src="https://img.shields.io/badge/vectors-pgvector-336791?style=flat-square&labelColor=1B2632&logo=postgresql&logoColor=white"> <img alt="RAG" src="https://img.shields.io/badge/search-hybrid_(RRF)-5B5BD6?style=flat-square&labelColor=1B2632"> <img alt="pyright strict" src="https://img.shields.io/badge/pyright-strict-2F8A5B?style=flat-square&labelColor=1B2632"></p>

A ChatGPT-style chat that answers questions from people considering [Acelera Dev](https://aceleradev.com.br) and helps them decide whether the course is right for them. The chat talks to leads in Brazilian Portuguese.

**Try it live: [chat.aceleradev.com.br](https://chat.aceleradev.com.br)** (in Portuguese; ask something like "Quanto custa?" or "Não sei programar, vale a pena?").

<p align="center"><a href="https://chat.aceleradev.com.br"><img alt="RAG Acelera chat: Onde a sua carreira está travando hoje?" src="src/rag_acelera/static/og.jpg" width="720"></a></p>

Under the hood it is **RAG** (Retrieval-Augmented Generation): each question retrieves the right passages from a vector database, and only those go to Claude. Quality and cost were **measured, not assumed**: the retrieval strategy was chosen with an eval, and RAG was compared side by side with the simplest alternative (putting the whole knowledge base in the prompt).

| | |
|---|---|
| **Retrieval** | recall@5 of 96% and MRR of 0.88 on 24 lead questions |
| **Cost per question** | about US$ 0.005 on Claude Sonnet 5.5 (the production model, chosen by a benchmark); the RAG vs. whole-base comparison below was measured on Opus 5.5 |
| **First word on screen** | ~1.4 s, of which ~0.2 s is retrieval |
| **Paid content** | never enters the index, by construction |

## Architecture

### Overview

![RAG Acelera architecture](docs/architecture/overview.png)

**Ingest.** Reads only the files marked as public. Lesson transcripts are never read, so they have no way to reach OpenAI, the database or Claude. Each Markdown section becomes a chunk, together with its heading path ("FAQ > Para quem é > Preciso de faculdade?"), because a loose paragraph does not say what it is about. Only what changed gets a new embedding: running it again costs nothing and never duplicates.

**Each question.** Retrieval searches two ways at once. By **meaning** (vector): "ninguém me chama" ("nobody calls me back") finds the resume lesson without sharing a single word with it. By **word** (Postgres full-text, accent-insensitive): finds exact terms like "ATS" and "LaTeX". Both lists are fused, and the top 5 chunks go to Claude together with the fixed part of the prompt.

### 1. Ingest

<p align="center"><img src="docs/architecture/1-ingest.png" alt="Flow 1: ingest" width="860"></p>

### 2. One question

<p align="center"><img src="docs/architecture/2-question.png" alt="Flow 2: one question" width="860"></p>

### 3. Hybrid search

<p align="center"><img src="docs/architecture/3-retrieval.png" alt="Flow 3: hybrid search" width="860"></p>

### 4. Prompt caching

<p align="center"><img src="docs/architecture/4-cache.png" alt="Flow 4: prompt caching" width="860"></p>

### Why these choices (with the numbers)

**Hybrid search, but with text weighted low.** The industry default (fusing vector and text with equal weight) came out *worse* than vector alone: on natural-language questions, full-text matches stray words and pushes wrong chunks up. With weight 0.1, it becomes a tie-breaker.

| Strategy | recall@1 | recall@5 | MRR |
|---|---|---|---|
| vector only | 0.79 | 0.96 | 0.85 |
| vector + text, equal weights | 0.67 | 0.92 | 0.76 |
| **vector + text weighted 0.1** | **0.83** | **0.96** | **0.88** |

**RAG instead of the whole base in the prompt.** The public knowledge base is only ~13k tokens and would fit in the context. That is why both versions stay in the code (`RAG_MODE=rag|full_context`) and were compared on the same questions:

| | Whole base in the prompt | RAG |
|---|---|---|
| Cold cache | US$ 0.076 | **US$ 0.030** |
| Warm cache | US$ 0.011 | US$ 0.011 |
| First word | **1.2 s** | 1.4 s |
| If the base grows 10x | cost and latency grow with it | still sends 5 chunks |

With a warm cache both tie, because ~70% of the cost is the generated answer, not the context. RAG wins when the cache is cold (low traffic) and when the base grows. What it loses: with the whole base, the model cross-references more lessons.

**Claude instead of a cheaper open model.** The same 20 lead questions (prices, red flags, objections, prompt injection, off-topic) went through three generators with the same retrieved chunks and the same prompt. Each answer was then split into claims, and each claim was checked against the exact material the model had. A claim marked "supported" must quote the material word for word, and the code checks the quote exists, so the judge cannot just say "it's in there".

| | Claude Opus 5.5 | gpt-oss-120b (Groq) | gpt-oss-20b (Groq) |
|---|---|---|---|
| Claims about the course backed by the material | **98%** (175/179) | 84% (155/185) | 77% (69/90) |
| Answers with at least one hallucination | **4/20** | 14/20 | 10/20 |
| Judge score, 1 to 5 | **4.59** | 3.67 | 3.71 |
| Cost per answer | US$ 0.012 | US$ 0.0008 | **US$ 0.0004** |

Claude's four slips were soft ("a lot of people do X"). The open models invented lesson numbers, attributed a guest lesson to the wrong module and promised individual support the course does not offer. At ~1,000 questions a month the cheaper model saves about US$ 11, which is not worth a sales chat that makes things up. Groq stays one setting away (`CHAT_PROVIDER=groq`).

**Which Claude.** Same 20 questions, same retrieval, same prompt, `effort=low`, judged by Opus 5.5:

| | Opus 5.5 | Sonnet 5.5 | Haiku 5.5 |
|---|---|---|---|
| Claims about the course backed by the material | 99% (168/170) | **99%** (184/185) | 94% (135/143) |
| Answers with at least one hallucination | 2/20 | **1/20** | 7/20 |
| Judge score, 1 to 5 | 4.66 | 4.61 | 4.50 |
| Cost per answer | US$ 0.0109 | US$ 0.0051 | **US$ 0.0003** |
| First word (p50) | 1.10 s | 0.55 s | **0.41 s** |

Sonnet matches Opus at half the cost and twice the speed. Haiku is 36x cheaper than Opus but misplaces lessons and states things the facts leave open (for example "no certificate" when the facts say nothing).

### Cache

The fixed part of the prompt (persona, rules and facts) comes first and is marked for caching; the chunks and the conversation come after. Price, guarantee and offer live in the fixed part and **never come from retrieval**, so a bad retrieval cannot bring back a wrong price.

Details and the decisions behind each step: [docs/architecture.md](docs/architecture.md).

## Stack

Python 3.13 · FastAPI (SSE streaming) · Claude Sonnet 5.5 · OpenAI embeddings · Postgres 17 + pgvector · psycopg 3 · uv · ruff · pyright strict · pytest · GitHub Actions (with Postgres in CI)

## Run locally

Requirements: [uv](https://docs.astral.sh/uv/) and Docker.

```bash
cp .env.example .env             # then put ANTHROPIC_API_KEY and OPENAI_API_KEY in .env
uv sync                          # installs Python 3.13 and the dependencies
docker compose up -d --wait      # Postgres + pgvector on port 5433
uv run --env-file .env python -m rag_acelera.ingest   # indexes the knowledge base (run when content changes)
uv run --env-file .env uvicorn rag_acelera.main:app --reload
```

Open **http://localhost:8000** to use the chat. `curl localhost:8000/health` should answer `{"status":"ok"}`.

Talk to the chat (streamed answer, SSE events):

```bash
curl -N localhost:8000/chat -H 'content-type: application/json' \
  -d '{"messages":[{"role":"user","content":"Quanto custa?"}]}'
```

The request takes up to 30 messages (`role` is `user` or `assistant`, `content` up to 2,000 characters), and the last one must come from the user. The response is a stream of events:

```
data: {"type": "text", "text": "..."}                           # one per piece of the answer
data: {"type": "done", "model": "claude-sonnet-5-5", "cost_usd": 0.005}
data: {"type": "error", "text": "..."}                          # instead of done, if something fails
data: {"type": "done", "limited": "rate"}                      # after the limit message (see Limits below)
```

Every question is logged to `logs/usage.jsonl` (`USAGE_LOG_FILE`) with tokens, cost, latency, mode and the chunks used.

To compare with the whole base in the prompt (no database), use `RAG_MODE=full_context`.

Measure retrieval (recall@k and MRR per strategy; reads `CONTENT_DIR/eval/retrieval.yaml`, or the file passed as argument):

```bash
uv run --env-file .env python -m rag_acelera.eval_retrieval [path/to/retrieval.yaml]
```

Compare generators and check every answer for hallucinations (reads `CONTENT_DIR/eval/benchmark.yaml`, writes to `CONTENT_DIR/eval/results/`):

```bash
uv run --env-file .env python -m rag_acelera.benchmark_models \
  --models anthropic:claude-opus-5-5 groq:openai/gpt-oss-120b
uv run --env-file .env python -m rag_acelera.check_grounding \
  ~/acelera-conteudo/eval/results/benchmark-<stamp>.json
```

The diagrams are generated by code (`docs/architecture/draw.py`). To change them, edit the script and run `uv run python docs/architecture/draw.py`.

## Live check

`.claude/skills/verify-chat/verify.py` starts the server on its own port, uses the page in Chrome (Playwright, headless) and saves screenshots and a report to `logs/verify-chat/`. Details and journeys in [.claude/skills/verify-chat/SKILL.md](.claude/skills/verify-chat/SKILL.md).

## Limits

Each visitor (client IP) gets `RATE_LIMIT_PER_MINUTE` questions per sliding minute (default 5) and `RATE_LIMIT_PER_DAY` per day (default 50). The whole app stops calling the model and embeddings once today's spend reaches `DAILY_SPEND_LIMIT_USD` (default 5). Days are UTC (they reset at 21:00 in Brasília). Today's spend is summed from the usage log on startup, so a restart does not reset it. The cap is checked before each question, so answers already running can pass it by a few cents. `0` turns a limit off.

A limited request is not an error: it answers HTTP 200 with one `text` event (a friendly message in Portuguese with the contact from `fatos.yaml`) and `{"type": "done", "limited": "rate"}` or `"budget"`.

The counters live in memory, so run one worker. Behind Traefik set `TRUST_PROXY=true`: the visitor is then the right-most `X-Forwarded-For` entry, the one Traefik appends (entries to its left come from the client). Without a proxy, keep it `false` and the socket address is used.

## Usage panel

`/admin` shows who uses the chat and how far they go: visitors, sessions, questions, clicks on the sales page links, AI cost, and the funnel per session (opened the chat → asked → engaged, 3+ questions → clicked the sales page). Also per day, per source (`utm_source` or referrer), per city, per device, the most frequent questions and the recent sessions with their questions. The sale itself shows up in Kiwify, attributed by the `utm_source=Chatbot` on the links.

- Set `ADMIN_USER` and `ADMIN_PASSWORD` to turn it on. `/admin` sends you to a login page (`/admin/login`), which sets a signed session cookie (HttpOnly, SameSite=Strict, Secure over HTTPS) for 7 days. 5 attempts per minute and 30 per day per IP. Without both variables, `/admin` answers 404. `ADMIN_SESSION_SECRET` signs the cookie; without it a restart logs you out.
- The page sends a `visit` and each outgoing `click` to `POST /events`, and `/chat` records `question`, `answer`, `limited` and `error`. Everything goes to the `events` table in Postgres. If the database is down, the chat keeps working and the events are lost.
- Anonymous: the visitor ID (localStorage) and the session ID (sessionStorage, one per tab) are random. The IP feeds only the approximate city lookup and is never stored. Questions are kept (up to 500 characters), answers are not.
- City: from a local [DB-IP Lite](https://db-ip.com/db/download/ip-to-city-lite) file (CC BY 4.0) at `GEOIP_DB`. No file, no city. The IP never goes to a third party.
- Bot sessions (by user agent, including headless Chrome) are left out of every number and only counted.

```bash
mkdir -p ~/acelera-geo && curl -s https://download.db-ip.com/free/dbip-city-lite-$(date +%Y-%m).mmdb.gz \
  | gunzip > ~/acelera-geo/dbip-city-lite.mmdb
ADMIN_USER=dev ADMIN_PASSWORD=dev GEOIP_DB=~/acelera-geo/dbip-city-lite.mmdb uv run --env-file .env uvicorn rag_acelera.main:app --reload
# http://localhost:8000/admin
```

## Deploy

Production runs in Docker behind Traefik on a VPS: a multi-stage image built with uv (non-root, no course content inside) and a compose file with the app and Postgres. Steps, content sync, rollback and spend limits: [deploy/README.md](deploy/README.md).

## Checks

The same ones CI runs on every PR. The index tests need Postgres running (without it they are skipped; `REQUIRE_DB=1` makes them fail instead):

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```

## Content

The course content **is not in this repository**. It lives in a private folder (`CONTENT_DIR`, see `.env.example`), and only its public part is indexed. Tests use fictitious content.

## License

Code under the [MIT License](LICENSE). The Acelera Dev name, logo and course content are not covered by this license.
