# RAG Acelera

Chat that answers leads' questions about Acelera Dev and sells with light copy. It is also an AI Engineer portfolio project: quality and cost are measured, not assumed.

## Where things are

- Plan and acceptance criteria: Linear, project "RAG Acelera" (team PCT). Quality and cost decisions and targets in PCT-6.
- Content: `~/acelera-conteudo/` (outside the repo). Read the README there before touching ingestion or the prompt.
  - `base/`: what the chat may know. Only files with `visibilidade: publico`, and those with `campanha:` only while that campaign is active in `base/fatos.yaml`.
  - `privado/` and `original/`: never index, never copy into the repo, never send to the model.
  - `instrucoes/persona-e-tom.md`: sales tone and the chat's red flags.

## Rules

- Price, guarantee, access and offer come only from `fatos.yaml`. Never from the model.
- No course content goes into the repository (not even in tests: use fictitious data).
- Code, comments, docs, logs and commit messages are in English. Everything the lead sees (answers, error and refusal messages) and the prompt text sent to the model stay in Brazilian Portuguese, and so does the content folder schema (`visibilidade`, `campanha`, `fatos.yaml` keys). Changing the prompt text is a behavior change: measure it with the eval and update `tests/test_prompt_snapshot.py` on purpose.
- Every task closes with a live check, not just tests. The scenarios are in the Linear issue. For the chat page, use the `verify-chat` skill (`.claude/skills/verify-chat/`).
- Branch named as Linear suggests (`guilhermepcstore/pct-N-...`). Nothing straight to `main`. No `Co-Authored-By` in commits.

## Commands

```bash
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest
docker compose up -d --wait
uv run --env-file .env uvicorn rag_acelera.main:app --reload   # chat page at http://localhost:8000
.claude/skills/verify-chat/verify.py                             # live check of the chat page
uv run --env-file .env python -m rag_acelera.ingest
uv run --env-file .env python -m rag_acelera.eval_retrieval [EVAL_FILE]
uv run --env-file .env python -m rag_acelera.benchmark_models --models anthropic:claude-opus-5-5 groq:openai/gpt-oss-120b
uv run --env-file .env python -m rag_acelera.check_grounding RESULTS_JSON
```
