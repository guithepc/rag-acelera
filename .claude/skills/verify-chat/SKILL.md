---
name: verify-chat
description: Live check of the RAG Acelera chat page (FastAPI + static page at /). Starts the server on its own port, drives the page in Chrome with Playwright and saves screenshots and a report. Use when changing the page, /chat, /page, the prompt or the content, and to close any Linear task that has a live scenario on the page.
---

# verify-chat

Proves how the chat page behaves the way a lead uses it: open the page, click, type, wait for the real model's answer and check what shows up. The page text is Brazilian Portuguese, so the selectors below match Portuguese labels.

## Launch

From the repository root:

```bash
.claude/skills/verify-chat/verify.py                  # every journey
.claude/skills/verify-chat/verify.py citation mobile  # only some
```

The script starts `uvicorn rag_acelera.main:app` on `127.0.0.1` on a free port (a fresh instance per journey), with the root `.env` if it exists. Ready means: `/health` answers `{"status":"ok"}` and `/page` lists lessons, which only happens after the content in `CONTENT_DIR` has loaded. It stops the instance it started at the end of each journey.

Requirements: `uv`, Google Chrome installed (Playwright uses `channel="chrome"`, no browser download), `ANTHROPIC_API_KEY` and `OPENAI_API_KEY` in `.env`, Postgres running with the index built (`python -m rag_acelera.ingest`) for `RAG_MODE=rag`, and the content in `CONTENT_DIR` (default `~/acelera-conteudo`).

Cost: the `streaming`, `citation`, `offer` and `mobile` journeys call the real model. A full run cost about US$ 0.10 with Opus 5.5 and should cost about half that with Sonnet 5.5, the default (the first question of each instance writes the cache). Run only the journeys your change touches.

## Doctor

```bash
.claude/skills/verify-chat/verify.py --doctor                               # start, check, stop
.claude/skills/verify-chat/verify.py --doctor --url http://127.0.0.1:8000   # check a running instance
```

Prints the URL, the active campaign and the number of public lessons. Fails if `/health` does not answer or `/page` has no lessons (content did not load).

To drive an instance that is already running (for example the human's on port 8000): `--url http://127.0.0.1:8000`. In this mode the script starts and stops nothing, and the `backend-down` journey is refused, because stopping someone else's server is not acceptable.

## Drive

Stable selectors used by the script (keep them when changing the page):

- question field: `get_by_label("Sua pergunta")`; send: `get_by_role("button", name="Enviar")`
- suggestions: `get_by_role("button", name="É pra mim?")`, `"O que tem em cada módulo?"`, `"Quanto custa?"`
- theme: `get_by_role("button", name="Alternar tema claro e escuro")`
- checkout: `get_by_role("link", name="Garantir vaga")`
- messages: `.msg-user`, `.msg-assistant`; while answering, `.msg-assistant.typing`
- citations: `.citation` in the text, `.sources` table with `.source` rows; price card `.offer`; error `.error`

Each journey is described in [features/](features/README.md).

## Evidence

Everything goes to `logs/verify-chat/<YYYYMMDD-HHMMSS>/` (git-ignored):

- `<journey>-<step>.png`: viewport screenshot at the moment of proof
- `<journey>-failure.png`: screenshot when the journey breaks
- `<journey>-server.log`: uvicorn log for that journey
- `report.json`: result and numbers for each journey

Proof standards:

- Real user path: clicks and typing on the page, real model. No calling internal functions or test endpoints.
- Streaming is proven by the text lengths seen during the answer (`lengths_seen`, `max_jump`), not just the final text. Sound is proven by counting `AudioBufferSourceNode.start` calls (`sounds_played`).
- A citation is proven by the table built from `/page` (lessons that exist in the content), not by the model's text.
- Any `console.error` or page exception (`pageerror`) fails the journey.

## Cleanup

The script kills the process group it started itself (`killpg` on its PID), never by name. If it dies midway, look only at the port shown in the journey's log: `lsof -nP -iTCP:<port> -sTCP:LISTEN` and kill that PID. Evidence in `logs/verify-chat/` stays; delete it by hand when no longer needed.

## Helpers

- `verify.py`: executable, runs with `uv run --no-project --with playwright` via the shebang. Output: one `PASS|FAIL <journey>: {...}` line per journey, the evidence folder, and exit code 0 only if everything passed.
