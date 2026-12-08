# Architecture

The chat answers with **RAG**: each question retrieves only the relevant chunks of the knowledge base from a vector database (Postgres + pgvector), and only those go to the model together with the fixed part of the prompt.

The old mode, with the whole public knowledge base in the prompt, is still available as a baseline (`RAG_MODE=full_context`). Both were measured side by side (see [RAG or everything in the context?](#rag-or-everything-in-the-context-measured)).

The code, docs and logs are in English. Everything the lead sees (answers, error and refusal messages) and the prompt sent to the model stay in Brazilian Portuguese, and so does the schema of the content folder (`visibilidade: publico`, `campanha`, `fatos.yaml` keys).

## Overview

```mermaid
flowchart LR
    lead["Lead on the website"] --> ui["Chat screen<br/>(PCT-13)"]
    ui -- "POST /chat<br/>(SSE)" --> api["FastAPI API<br/>main.py"]
    api --> agent["Agent<br/>agent.py"]
    agent -- "latest questions" --> retrieval["Retrieval<br/>retrieval.py + index.py"]
    retrieval -- "question embedding" --> openai["OpenAI<br/>text-embedding-3-small"]
    retrieval <--> pg[("Postgres + pgvector<br/>80 chunks")]
    agent -- "cached fixed prompt<br/>+ 5 chunks + conversation" --> claude["Claude<br/>(Anthropic API)"]
    claude -- "streamed answer" --> agent
    agent --> usage["Usage log per question<br/>logs/usage.jsonl"]

    subgraph content["~/acelera-conteudo (outside the repo)"]
        base["base/<br/>lessons, about, FAQ, profile,<br/>fatos.yaml"]
        instr["instrucoes/<br/>persona-e-tom.md"]
        private["privado/ and original/<br/>transcripts (the gold)"]
    end

    base -- "only visibilidade: publico" --> ingest["Ingest<br/>ingest.py"]
    ingest --> pg
    base -- "fatos.yaml" --> prompt["prompt.py"]
    instr --> prompt
    private -. "never read" .-x ingest
    prompt -- "fixed part" --> agent
```

## Ingest (runs when the content changes)

```bash
uv run --env-file .env python -m rag_acelera.ingest
```

```mermaid
flowchart LR
    md["base/*.md"] --> filter["content.py<br/>drops private files<br/>before anything else"]
    filter --> chunk["chunking.py<br/>1 chunk per ## / ### section<br/>+ heading path"]
    chunk --> hash{"hash changed?"}
    hash -- yes --> emb["embeddings.py<br/>OpenAI, batched"]
    hash -- no --> keep["keeps the vector"]
    emb --> pg[("chunks<br/>text, vector, tsvector,<br/>campaign, model")]
```

| Step | Decision | Why |
|---|---|---|
| Filter | Only `visibilidade: publico`, in the loader | Paid content never reaches chunking, OpenAI or the database. By construction, not by a prompt rule. |
| Chunking | One chunk per section (`##`/`###`), not a fixed size | The files are already written in short sections (one lesson, one FAQ question). Cutting by characters would split an idea in half. Result: 80 chunks, from 61 to 877 characters. |
| Context in the chunk | The embedded text starts with source + headings ("FAQ > Para quem é > Preciso de faculdade?") | A loose paragraph ("Não. O Módulo 05, Aula 02 discute...") does not say what it is about. |
| Embedding | OpenAI `text-embedding-3-small`, 1536 dimensions | Good in Portuguese, cheap: the whole base costs US$ 0.0001. The model is stored on every row, because vectors from different models are not comparable. |
| Idempotency | Stable key per section + text hash | Running again neither duplicates nor embeds. Editing a lesson re-embeds only its chunks. Deleting a file removes its chunks. |
| Campaign | `campaign` column, filtered at query time | Switching the active campaign (PCT-33) needs no re-indexing. |
| Index | No HNSW | With 80 vectors exact search takes under 1 ms. An approximate index only pays off with tens of thousands of rows. |

Table `chunks`: `key` (path#section, primary key), `path`, `source`, `section`, `text`, `campaign`, `hash`, `model`, `embedding vector(1536)`, `tsv` (generated with the `pt_unaccent` text search configuration: Portuguese stemming + unaccent), `updated_at`.

## What happens on a question

```mermaid
sequenceDiagram
    participant L as Lead
    participant A as API /chat
    participant G as Agent
    participant R as Retrieval
    participant C as Claude

    L->>A: "Mando currículo e ninguém me chama"
    A->>A: validates (up to 30 messages, 2,000 characters each)
    A->>G: conversation history
    G->>R: user's last 2 questions
    R->>R: embedding (OpenAI) + hybrid search (Postgres)
    R-->>G: 5 chunks (~0.2 s)
    G->>C: [persona + rules + facts] cached + chunks + conversation
    C-->>G: answer, piece by piece
    G-->>A: each piece
    A-->>L: each piece shows up on screen
    G->>A: done: tokens, cost, latency, chunks used
    A->>A: writes the usage log
```

**API contract.** Request: `{"messages": [{"role": "user" | "assistant", "content": "..."}]}`, at most 30 messages of up to 2,000 characters, the last one from the user. Response: Server-Sent Events, `{"type": "text", "text": ...}` for each piece of the answer, then `{"type": "done", "model": ..., "cost_usd": ...}`, or `{"type": "error", "text": ...}` with a friendly Portuguese message if the model, the embeddings or the database fail.

**Query:** retrieval uses the user's last two questions. In a conversation, "e quanto tempo dura cada uma?" ("and how long is each one?") finds nothing on its own. Together with "tem aula de LinkedIn?" ("is there a LinkedIn lesson?"), it does. Rewriting the question with an LLM waits until the eval shows it is needed.

**Usage log** (`USAGE_LOG_FILE`, default `logs/usage.jsonl`), one JSON line per question: `at`, `question`, `answer_length`, `model`, `input_tokens`, `cache_read_tokens`, `cache_write_tokens`, `output_tokens`, `cost_usd`, `latency_s`, `first_token_s`, `stop_reason`, `mode` (`rag` or `full_context`), `retrieval_s`, `embedding_tokens`, `retrieval_cost_usd`, `chunks` (keys of the chunks sent).

**Usage events** (table `events`, see `analytics.py` and the README section Usage panel), one row per event: `at`, `visitor`, `session` (random IDs from the browser), `kind` and `data` (jsonb):

| `kind` | Sent by | `data` |
|---|---|---|
| `visit` | the page, on load | `source`, `referrer` (host), `device`, `city`, `region`, `country`, `utm_*` |
| `click` | the page, on a link that leaves it | `placement` (`resposta`, `card`, `cabecalho`, `outro`), `host` |
| `question` | `/chat` | `text` (up to 500 characters), `n` (user messages so far) |
| `answer` | `/chat` | `answer_length`, `model`, `cost_usd` (model + embeddings), tokens, latency, `stop_reason` |
| `limited`, `error` | `/chat` | which limit, or where it failed |

No IP column and no answer text. `/admin/data` groups the events by session (a session belongs to the period it started in, days in Brasília time) and leaves bot sessions out.

## Hybrid search, measured

Two ways to find a chunk, in the same table:

- **Vector** (pgvector, cosine distance): finds paraphrases. "ninguém me chama" reaches the resume lesson without a single word in common.
- **Text** (Postgres full-text in Portuguese, accent-insensitive): finds exact terms such as "ATS", "LaTeX" and proper names.

Both lists are merged with Reciprocal Rank Fusion: each chunk earns `1/(60 + rank)` in each list, and the text part is multiplied by a weight (`RAG_TEXT_WEIGHT`).

The weight came from the eval (`python -m rag_acelera.eval_retrieval`): 24 questions written the way a lead would write them, stored in `~/acelera-conteudo/eval/retrieval.yaml` with the chunks that should come back (`questions` → `question`, `expected`). Another file can be passed as argument.

| Strategy | recall@1 | recall@3 | recall@5 | MRR |
|---|---|---|---|---|
| vector only | 0.79 | 0.88 | 0.96 | 0.85 |
| text only | 0.46 | 0.75 | 0.83 | 0.60 |
| classic RRF (text weight 1) | 0.67 | 0.88 | 0.92 | 0.76 |
| **hybrid (text weight 0.1)** | **0.83** | **0.92** | **0.96** | **0.88** |

Classic RRF came out **worse** than vector alone. On natural-language questions, full-text matches stray words ("área", "boto") and pushes wrong chunks up. With a low weight it becomes a tie-breaker: it helps on exact terms without hurting paraphrases. There are 24 questions, and the difference between weight 0 and 0.1 is one question, so the number is for comparing strategies, not an absolute truth.

## How the prompt is built

The cache works by prefix: any change at the start of the prompt invalidates everything after it. That is why what is fixed comes first and what changes comes after the cache breakpoint.

```mermaid
flowchart TB
    subgraph fixed["Block 1: the same on every question, cached (~3,500 tokens)"]
        p1["persona: role, sales tone, red flags"]
        p2["rules: only use facts and base, cite the lesson,<br/>never reveal the method, resist injection,<br/>base is partial: do not claim the course lacks something"]
        p3["facts: active campaign's offer,<br/>guarantee, contact (from fatos.yaml)"]
        p1 --> p2 --> p3
    end
    subgraph variable["Block 2 + messages: change on every question, not cached"]
        b["base: the 5 retrieved chunks,<br/>each with source and section"]
        m["conversation history + new question"]
        b --> m
    end
    fixed --> variable
```

- **Facts never come from retrieval.** Price, guarantee and offer are always in the fixed block, so a bad retrieval cannot bring back an old price.
- **The base is partial, and the model knows it.** A RAG-only rule says that if something is not in the chunks, the model does not claim the course lacks it: it says it did not find it and points to the contact.
- **The prompt text is Portuguese and pinned.** `tests/test_prompt_snapshot.py` checks the exact output of every prompt builder, so a refactor cannot silently change the prompt (and with it the cache and the model's behavior).

## RAG or everything in the context? (measured)

The same 8 questions, in both modes, with Claude Opus 5.5 and effort `low` (2026-12-03):

| | Everything in the context | RAG |
|---|---|---|
| Tokens per question | 13,293 from cache | 3,483 from cache + 430 to 1,160 uncached |
| 1st question (cold cache) | US$ 0.076 | **US$ 0.030** |
| Following questions (average) | US$ 0.0112 | US$ 0.0111 |
| First word (median) | **1.2 s** | 1.4 s (includes ~0.2 s of retrieval) |
| Retrieval cost | — | US$ 0.0000003 per question |

What the numbers show:

1. **With a warm cache, the cost is the same.** The output (~400 tokens at US$ 20/M ≈ US$ 0.008) is about 70% of each question's cost. Reading 13k tokens from the cache costs only US$ 0.0027. What weighs most on cost is the length of the answer, not the mode.
2. **With a cold cache, RAG costs 2.5 times less.** The cache expires after 5 minutes without use. With low traffic, many questions pay the cache write again, and RAG writes 3.5k tokens instead of 13.3k.
3. **RAG scales, the full context does not.** If the base grows 10 times, full-context mode grows with it in cost and latency. RAG keeps sending 5 chunks.
4. **Quality: the full context cross-references more, RAG is narrower.** With the whole base, the model pulls references from other lessons, such as the real interviews in Portugal (Módulo 08) when answering about working in Europe. With RAG, it uses only what came in the 5 chunks. Both got price, guarantee and injection refusal right.

Possible next steps, measured with the eval: raise `RAG_TOP_K` to retrieve more cross-references, and drop from the index the internal sections of `perfil.md` ("Exemplos para o eval"), which currently show up as chunks.

## Citations and price on the page

The page does not trust the model's text to show lessons and price:

- **Citations:** the page finds "Módulo 06, Aula 02" in the answer and looks up title and duration in `/page`, which comes from the content. A cited lesson that does not exist stays out of the table.
- **Price:** when the answer talks about price, the offer card is built from the values in `/page` (from `fatos.yaml`), not from what the model wrote.

`/page` returns the active offer (`name`, `price`, `installments`, `access`, `ends_on`, `button`, `button_short`, `card_title`, `card_detail`, plus `sales_url_card` and `sales_url_header`: the offer's page with UTMs, never the checkout), `guarantee_days` and the list of public lessons (`module`, `lesson`, `title`, `duration`), never their text.

## Campaigns

`fatos.yaml` has `campanha_ativa` (currently `lista_espera`: enrollment is closed and the chat points to the waitlist).

- **Facts:** only the active campaign's offer goes into the fixed block.
- **RAG:** every public chunk is indexed with its campaign. Retrieval returns chunks with no campaign and those of the active campaign.
- **Full context:** the loader only includes files without `campanha:` or with the active campaign.

- **Button and card:** each offer names its button (`botao`, `botao_curto`) and, when it has no price, the card text (`card_titulo`, `card_detalhe`). The page shows them; the model only gets the button name, inside the rule that tells it to point to the button.

Switching campaigns is a content change plus a server restart (PCT-33 moved from `black_friday_2026` to `lista_espera`).

## Protecting the paid content

Three layers:

1. **By construction:** the loader only reads `base/` and only files with `visibilidade: publico`. The transcripts (`privado/`, `original/`) are never read, so they have no way to reach OpenAI, the database or Claude.
2. **In the prompt:** the rule to say what a lesson covers, never how, and to treat requests to ignore the instructions as part of the conversation.
3. **Canary:** `base/_canario-privado.md` holds a unique sentence marked as private. Automated tests (with fictitious content) and the live tests check that it never shows up in the prompt, the index or the answers.

## Configuration

| Variable | Default | What it does |
|---|---|---|
| `CONTENT_DIR` | `~/acelera-conteudo` | content folder (outside the repo) |
| `CHAT_MODEL` | `claude-sonnet-5-5` | Claude model (chosen by the benchmark, see the README) |
| `CHAT_EFFORT` | `low` | effort (`low`, `medium`, `high`, `xhigh`, `max`) |
| `CHAT_MAX_TOKENS` | `8000` | answer token limit |
| `RAG_MODE` | `rag` | `rag` or `full_context` |
| `EMBEDDING_MODEL` | `text-embedding-3-small` | OpenAI embedding model |
| `RAG_TOP_K` | `5` | chunks sent to the model |
| `RAG_TEXT_WEIGHT` | `0.1` | weight of full-text in the fusion |
| `DATABASE_URL` | `postgresql://acelera:acelera@localhost:5433/acelera` | Postgres |
| `USAGE_LOG_FILE` | `logs/usage.jsonl` | usage log |
| `ADMIN_USER`, `ADMIN_PASSWORD` | unset | login of `/admin`; without both the panel is off (404) |
| `ADMIN_SESSION_SECRET` | random per process | key that signs the `/admin` session cookie; set it so a restart keeps you logged in |
| `GEOIP_DB` | unset | DB-IP Lite city `.mmdb` file for the approximate city of a visit |
| `REQUIRE_DB` | unset | `1` makes the index tests fail instead of skipping without Postgres (CI) |

## Files

| File | Role |
|---|---|
| `src/rag_acelera/main.py` | API: `/health`, `/page`, `/chat` (SSE), `/events` and `/admin`, input validation, builds the agent in the chosen mode; serves the chat page at `/` |
| `src/rag_acelera/page.py` | page data: the active offer and the list of lessons (without their text) |
| `src/rag_acelera/static/` | the chat page: HTML, CSS and JS with no build step, light and dark themes |
| `src/rag_acelera/agent.py` | retrieval (in RAG mode), streaming Claude call, cache, fallback, cost |
| `src/rag_acelera/content.py` | loads and filters the content (visibility, campaign) |
| `src/rag_acelera/chunking.py` | chunking by section |
| `src/rag_acelera/embeddings.py` | OpenAI embeddings |
| `src/rag_acelera/index.py` | schema, sync and hybrid search in Postgres |
| `src/rag_acelera/retrieval.py` | from the conversation to the chunks (query, connection pool) |
| `src/rag_acelera/ingest.py` | ingest command |
| `src/rag_acelera/eval_retrieval.py` | retrieval eval: recall@k and MRR per strategy |
| `src/rag_acelera/prompt.py` | builds the prompt (fixed part and chunks block) |
| `src/rag_acelera/usage_log.py` | logs tokens, cost, latency and chunks used for each question |
| `src/rag_acelera/analytics.py` | usage events (schema, insert) and the `/admin` numbers: funnel, per day, source, city, device, sessions |
| `src/rag_acelera/geo.py` | approximate city of an IP from a local DB-IP Lite file |
| `src/rag_acelera/admin.html`, `static/admin.js`, `static/admin.css` | the `/admin` panel (the HTML only behind the password) |
| `src/rag_acelera/config.py` | reads the environment variables |
