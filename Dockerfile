# syntax=docker/dockerfile:1
# Production image: the app and its dependencies only. Course content is never baked in;
# it is mounted read-only at /content (see deploy/docker-compose.prod.yml).

FROM ghcr.io/astral-sh/uv:0.11.26 AS uv

FROM python:3.13.14-slim-trixie AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app

# Dependencies first, in their own layer, so code changes do not reinstall them.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-dev --no-install-project

# Non-editable install: the package (with any static files under src/rag_acelera/)
# lands in site-packages, so the runtime stage needs only the virtualenv.
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

FROM python:3.13.14-slim-trixie
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app \
    && mkdir -p /app/logs \
    && chown app:app /app/logs
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    CONTENT_DIR=/content \
    USAGE_LOG_FILE=/app/logs/usage.jsonl \
    FORWARDED_ALLOW_IPS=*
USER app
EXPOSE 8000

# slim has no curl: check /health with the standard library.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]

# Behind Traefik: trust X-Forwarded-* so the client IP is the lead's, not the proxy's.
# FORWARDED_ALLOW_IPS=* is safe only because the port is never published in production.
CMD ["uvicorn", "rag_acelera.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
