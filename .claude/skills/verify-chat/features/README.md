# Chat page verification map

Maintained list of the journeys that prove the RAG Acelera chat page. Read it before driving the page and use each feature file as the recipe.

## Preconditions

- Server started by `verify.py` (free port on `127.0.0.1`), with a valid `.env` and `CONTENT_DIR`.
- `verify.py --doctor` shows the active campaign and more than zero lessons.
- Browser: system Chrome, headless, a fresh context per journey (no history, no saved theme).

## Conventions

- Each journey starts from a freshly opened home page.
- Prefer role and accessible name (`get_by_role`, `get_by_label`) over CSS selectors. The `.source`, `.offer`, `.error` and `.citation` classes are the exception documented in SKILL.md.
- At phone width, reload the page after resizing the window. A person opens the site already on the phone, and resizing an already-painted page leaves stale layers in the screenshot.

## Features

| File | `verify.py` journeys |
| --- | --- |
| [conversation.md](conversation.md) | `home`, `streaming`, `backend-down` |
| [citations-and-offer.md](citations-and-offer.md) | `citation`, `offer` |
| [mobile-and-theme.md](mobile-and-theme.md) | `mobile`, `dark` |
