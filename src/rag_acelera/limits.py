"""Abuse and cost protection: per-visitor rate limit and a daily spend cap for the whole app.

State lives in memory, so this assumes a single process (one uvicorn worker, one instance).
Days are UTC days, the same clock as the `at` field of the usage log: the counters reset at
00:00 UTC (21:00 in Brasília).
"""

import json
import logging
import threading
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal, cast

from fastapi import Request

from rag_acelera.agent import Usage

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]
Limited = Literal["rate_minute", "rate_day", "budget"]

MINUTE_S = 60.0
MAX_VISITORS = 10_000
CONTACT_KEY = "contato"  # key of fatos.yaml

# Shown to the lead, so they stay in Portuguese. {contact} is filled from fatos.yaml.
LIMIT_REPLIES: dict[Limited, str] = {
    "rate_minute": "Opa, chegaram muitas mensagens em pouco tempo. Espera um minutinho e me "
    "pergunta de novo?",
    "rate_day": "Por hoje você chegou ao limite de mensagens aqui no chat. Amanhã eu volto a "
    "responder por aqui.",
    "budget": "O chat está pausado por hoje. Amanhã eu volto a responder por aqui.",
}
CONTACT_REPLY = "Se quiser falar com a equipe agora: {contact}."
CONTACT_LABELS = {"whatsapp": "WhatsApp", "email": "e-mail"}


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class _Visitor:
    recent: deque[float]
    day: date
    day_count: int


class RateLimiter:
    """Per-visitor limits: a sliding one-minute window and a per-day count.

    Memory is bounded: at most `max_visitors` entries, the least recently seen is evicted.
    """

    def __init__(
        self,
        per_minute: int,
        per_day: int,
        max_visitors: int = MAX_VISITORS,
        clock: Clock = _utc_now,
    ) -> None:
        self._per_minute = per_minute
        self._per_day = per_day
        self._max_visitors = max_visitors
        self._clock = clock
        self._visitors: OrderedDict[str, _Visitor] = OrderedDict()
        self._lock = threading.Lock()

    def hit(self, visitor: str) -> Limited | None:
        """Counts one question. Returns which limit it broke (and then it is not counted)."""
        now = self._clock()
        with self._lock:
            entry = self._visitors.pop(visitor, None)
            if entry is None or entry.day != now.date():
                entry = _Visitor(recent=deque(), day=now.date(), day_count=0)
            self._visitors[visitor] = entry
            if len(self._visitors) > self._max_visitors:
                self._visitors.popitem(last=False)

            ts = now.timestamp()
            while entry.recent and ts - entry.recent[0] >= MINUTE_S:
                entry.recent.popleft()
            if self._per_day and entry.day_count >= self._per_day:
                return "rate_day"
            if self._per_minute and len(entry.recent) >= self._per_minute:
                return "rate_minute"
            entry.recent.append(ts)
            entry.day_count += 1
            return None

    def __len__(self) -> int:
        return len(self._visitors)


class DailyBudget:
    """Today's spend (model + embeddings, USD) against a cap.

    It starts from today's lines in the usage log, so a restart does not reset it.
    """

    def __init__(self, limit_usd: float, usage_log: Path, clock: Clock = _utc_now) -> None:
        self._limit = limit_usd
        self._clock = clock
        self._lock = threading.Lock()
        self._day = clock().date()
        self._spent = _spent_on(self._day, usage_log)
        logger.info("spend so far on %s (UTC): US$ %.4f", self._day, self._spent)

    @property
    def spent_usd(self) -> float:
        with self._lock:
            self._roll_day()
            return self._spent

    def exceeded(self) -> bool:
        return self.spent_usd >= self._limit

    def add(self, usage: Usage) -> None:
        with self._lock:
            self._roll_day()
            self._spent += total_cost(usage)

    def _roll_day(self) -> None:
        today = self._clock().date()
        if today != self._day:
            self._day, self._spent = today, 0.0


@dataclass(frozen=True)
class Limits:
    """What the /chat endpoint checks before calling the model. A None limit is off."""

    rate: RateLimiter | None = None
    budget: DailyBudget | None = None
    trust_proxy: bool = False
    contact: str = ""

    def check(self, request: Request) -> Limited | None:
        if self.budget is not None and self.budget.exceeded():
            return "budget"
        if self.rate is not None:
            return self.rate.hit(client_ip(request, self.trust_proxy))
        return None

    def record(self, usage: Usage) -> None:
        if self.budget is not None:
            self.budget.add(usage)

    def reply(self, limited: Limited) -> str:
        text = LIMIT_REPLIES[limited]
        return f"{text} {CONTACT_REPLY.format(contact=self.contact)}" if self.contact else text


def client_ip(request: Request, trust_proxy: bool) -> str:
    """The visitor's IP.

    Behind Traefik (trust_proxy), it is the right-most X-Forwarded-For entry: the address
    Traefik saw and appended. Entries to its left come from the client and can be forged.
    Without a proxy in front, X-Forwarded-For is ignored for the same reason.
    """
    if trust_proxy:
        forwarded = request.headers.get("x-forwarded-for", "")
        hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
        if hops:
            return hops[-1]
    return request.client.host if request.client else "unknown"


def contact_text(facts: dict[str, Any]) -> str:
    """The official contact from fatos.yaml, e.g. 'WhatsApp https://... ou e-mail x@y'."""
    contact: object = facts.get(CONTACT_KEY)
    if not isinstance(contact, dict):
        return ""
    parts = [
        f"{CONTACT_LABELS.get(str(key), str(key))} {value}"
        for key, value in cast(dict[object, object], contact).items()
        if value
    ]
    return " ou ".join(parts)


def total_cost(usage: Usage) -> float:
    return (usage.cost_usd or 0.0) + (usage.retrieval_cost_usd or 0.0)


def _spent_on(day: date, usage_log: Path) -> float:
    if not usage_log.exists():
        return 0.0
    spent = 0.0
    with usage_log.open(encoding="utf-8") as f:
        for line in f:
            try:
                record = json.loads(line)
                at = datetime.fromisoformat(record["at"])
            except (ValueError, KeyError, TypeError):
                continue
            if at.astimezone(UTC).date() == day:
                spent += (record.get("cost_usd") or 0.0) + (record.get("retrieval_cost_usd") or 0.0)
    return spent
