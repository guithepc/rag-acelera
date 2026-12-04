import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast, get_args

from rag_acelera.agent import Effort, Mode
from rag_acelera.embeddings import DEFAULT_MODEL
from rag_acelera.index import DEFAULT_TEXT_WEIGHT
from rag_acelera.retrieval import DEFAULT_TOP_K

Provider = Literal["anthropic", "groq"]


@dataclass(frozen=True)
class Config:
    content_dir: Path
    provider: Provider
    model: str
    effort: Effort
    max_tokens: int
    usage_log_file: Path
    rag_mode: Mode
    database_url: str
    embedding_model: str
    top_k: int
    text_weight: float
    rate_limit_per_minute: int
    rate_limit_per_day: int
    daily_spend_limit_usd: float
    trust_proxy: bool
    admin_user: str
    admin_password: str
    admin_session_secret: str
    geoip_db: Path | None


def load_config() -> Config:
    effort = os.environ.get("CHAT_EFFORT", "low")
    if effort not in get_args(Effort):
        raise ValueError(f"invalid CHAT_EFFORT: {effort}")
    provider = os.environ.get("CHAT_PROVIDER", "anthropic")
    if provider not in get_args(Provider):
        raise ValueError(f"invalid CHAT_PROVIDER: {provider} (use anthropic or groq)")
    model = os.environ.get("CHAT_MODEL", "claude-sonnet-5-5")
    if (provider == "groq") == model.startswith("claude"):
        raise ValueError(f"CHAT_MODEL {model} does not match CHAT_PROVIDER {provider}")
    mode = os.environ.get("RAG_MODE", "rag")
    if mode not in get_args(Mode):
        raise ValueError(f"invalid RAG_MODE: {mode} (use rag or full_context)")
    return Config(
        content_dir=Path(os.environ.get("CONTENT_DIR", "~/acelera-conteudo")).expanduser(),
        provider=cast(Provider, provider),
        model=model,
        effort=cast(Effort, effort),
        max_tokens=int(os.environ.get("CHAT_MAX_TOKENS", "8000")),
        usage_log_file=Path(os.environ.get("USAGE_LOG_FILE", "logs/usage.jsonl")),
        rag_mode=cast(Mode, mode),
        database_url=os.environ.get(
            "DATABASE_URL", "postgresql://acelera:acelera@localhost:5433/acelera"
        ),
        embedding_model=os.environ.get("EMBEDDING_MODEL", DEFAULT_MODEL),
        top_k=int(os.environ.get("RAG_TOP_K", str(DEFAULT_TOP_K))),
        text_weight=float(os.environ.get("RAG_TEXT_WEIGHT", str(DEFAULT_TEXT_WEIGHT))),
        rate_limit_per_minute=int(os.environ.get("RATE_LIMIT_PER_MINUTE", "5")),
        rate_limit_per_day=int(os.environ.get("RATE_LIMIT_PER_DAY", "50")),
        daily_spend_limit_usd=float(os.environ.get("DAILY_SPEND_LIMIT_USD", "5")),
        trust_proxy=os.environ.get("TRUST_PROXY", "false").lower() in ("1", "true", "yes"),
        admin_user=os.environ.get("ADMIN_USER", ""),
        admin_password=os.environ.get("ADMIN_PASSWORD", ""),
        admin_session_secret=os.environ.get("ADMIN_SESSION_SECRET", ""),
        geoip_db=Path(geoip).expanduser() if (geoip := os.environ.get("GEOIP_DB")) else None,
    )
