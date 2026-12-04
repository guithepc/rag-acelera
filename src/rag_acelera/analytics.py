"""Usage analytics: anonymous events from the chat page and /chat, and the numbers /admin shows.

Privacy: the visitor and session IDs are random values made up by the browser. The IP is used
only to look up an approximate city and is never stored. Questions are stored (cut at
MAX_QUESTION_LENGTH, like the usage log); answers are not, only their size and cost.

Funnel, per session: visit -> asked at least one question -> engaged (ENGAGED_QUESTIONS or more)
-> clicked a sales page link (the answer link, the offer card or the header button). The sale
itself is in Kiwify, attributed by the `utm_source` the links carry.
"""

import asyncio
import logging
from datetime import date, datetime, time, timedelta
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from psycopg import AsyncConnection, sql
from psycopg import Error as PsycopgError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from rag_acelera.agent import Usage
from rag_acelera.limits import total_cost

logger = logging.getLogger(__name__)

Kind = Literal["visit", "question", "answer", "click", "limited", "error"]
Placement = Literal["resposta", "card", "cabecalho", "outro"]
SALES_PLACEMENTS = ["resposta", "card", "cabecalho"]
ENGAGED_QUESTIONS = 3
MAX_QUESTION_LENGTH = 500
TOP_ROWS = 20
RECENT_SESSIONS = 50
# Days in the panel are Brazilian days, the leads' clock.
TIMEZONE = ZoneInfo("America/Sao_Paulo")

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id bigserial PRIMARY KEY,
    at timestamptz NOT NULL DEFAULT now(),
    visitor text NOT NULL,
    session text NOT NULL,
    kind text NOT NULL,
    data jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS events_at ON events (at);
CREATE INDEX IF NOT EXISTS events_session ON events (session);
"""

# One row per session that started in the period. `visit` is the first visit event: where the
# session came from. Bot sessions (the user agent says so) are left out of `sessions` and only
# counted. Plain literals (no f-strings) so psycopg accepts them as safe SQL.
SESSIONS = """
WITH started AS (
    SELECT session FROM events GROUP BY session HAVING min(at) >= %(since)s
),
s AS (
    SELECT
        e.session,
        min(e.visitor) AS visitor,
        min(e.at) AS started_at,
        max(e.at) AS last_at,
        count(*) FILTER (WHERE e.kind = 'question')::int AS questions,
        count(*) FILTER (
            WHERE e.kind = 'click' AND e.data->>'placement' = ANY(%(sales)s)
        )::int AS sales_clicks,
        count(*) FILTER (WHERE e.kind = 'limited')::int AS limited,
        count(*) FILTER (WHERE e.kind = 'error')::int AS errors,
        coalesce(sum((e.data->>'cost_usd')::float8) FILTER (WHERE e.kind = 'answer'), 0)
            AS cost_usd,
        array_agg(e.data->>'text' ORDER BY e.at) FILTER (WHERE e.kind = 'question') AS texts,
        (array_agg(e.data ORDER BY e.at) FILTER (WHERE e.kind = 'visit'))[1] AS visit
    FROM events e JOIN started USING (session)
    GROUP BY e.session
),
all_sessions AS (
    SELECT
        *,
        coalesce(visit->>'source', 'desconhecido') AS source,
        coalesce(visit->>'device', 'desconhecido') AS device,
        coalesce(
            nullif(
                concat_ws(
                    ', ',
                    visit->>'city',
                    nullif(visit->>'region', visit->>'city'),
                    visit->>'country'
                ),
                ''
            ),
            'desconhecida'
        ) AS place,
        (started_at AT TIME ZONE %(tz)s)::date AS day
    FROM s
),
sessions AS (
    SELECT * FROM all_sessions WHERE device <> 'bot'
)
"""

TOTALS = (
    SESSIONS
    + """
SELECT
    (SELECT count(*)::int FROM all_sessions WHERE device = 'bot') AS bot_sessions,
    count(DISTINCT visitor)::int AS visitors,
    count(*)::int AS sessions,
    count(*) FILTER (WHERE questions > 0)::int AS asked,
    count(*) FILTER (WHERE questions >= %(engaged)s)::int AS engaged,
    count(*) FILTER (WHERE sales_clicks > 0)::int AS clicked,
    coalesce(sum(questions), 0)::int AS questions,
    coalesce(sum(sales_clicks), 0)::int AS sales_clicks,
    coalesce(sum(limited), 0)::int AS limited,
    coalesce(sum(errors), 0)::int AS errors,
    coalesce(sum(cost_usd), 0) AS cost_usd,
    coalesce(avg(questions) FILTER (WHERE questions > 0), 0)::float8 AS questions_per_active_session
FROM sessions
"""
)

BY_DAY = (
    SESSIONS
    + """
SELECT
    day,
    count(*)::int AS sessions,
    count(*) FILTER (WHERE questions > 0)::int AS asked,
    count(*) FILTER (WHERE sales_clicks > 0)::int AS clicked,
    coalesce(sum(questions), 0)::int AS questions,
    coalesce(sum(cost_usd), 0) AS cost_usd
FROM sessions GROUP BY day ORDER BY day
"""
)

# {dimension} is one of the fixed column names in BREAKDOWNS, quoted as an identifier.
BREAKDOWN = """
SELECT
    {dimension} AS name,
    count(*)::int AS sessions,
    count(*) FILTER (WHERE questions > 0)::int AS asked,
    count(*) FILTER (WHERE sales_clicks > 0)::int AS clicked
FROM sessions GROUP BY 1 ORDER BY sessions DESC, name LIMIT %(top)s
"""
BREAKDOWNS = {"by_source": "source", "by_place": "place", "by_device": "device"}

CLICKS = (
    SESSIONS
    + """
SELECT coalesce(e.data->>'placement', 'outro') AS placement, count(*)::int AS clicks
FROM events e JOIN sessions USING (session)
WHERE e.kind = 'click' GROUP BY 1 ORDER BY clicks DESC
"""
)

RECENT = (
    SESSIONS
    + """
SELECT started_at, last_at, source, place, device, questions, sales_clicks, limited, errors,
       cost_usd, coalesce(texts, '{}') AS texts
FROM sessions ORDER BY started_at DESC LIMIT %(recent)s
"""
)

TOP_QUESTIONS = (
    SESSIONS
    + """
SELECT lower(btrim(e.data->>'text')) AS text, count(*)::int AS times
FROM events e JOIN sessions USING (session)
WHERE e.kind = 'question' GROUP BY 1 ORDER BY times DESC, text LIMIT %(top)s
"""
)


async def create_schema(conn: AsyncConnection) -> None:
    await conn.execute(SCHEMA)


async def insert(
    conn: AsyncConnection, visitor: str, session: str, kind: Kind, data: dict[str, Any]
) -> None:
    await conn.execute(
        "INSERT INTO events (visitor, session, kind, data) VALUES (%s, %s, %s, %s)",
        (visitor, session, kind, Jsonb(data)),
    )


def period_start(days: int, now: datetime) -> datetime:
    """Midnight (Brazil) of the first day: days=1 is today, days=7 is today and the 6 before."""
    first = now.astimezone(TIMEZONE).date() - timedelta(days=days - 1)
    return datetime.combine(first, time(), tzinfo=TIMEZONE)


async def dashboard(conn: AsyncConnection, days: int, now: datetime) -> dict[str, Any]:
    since = period_start(days, now)
    params: dict[str, Any] = {
        "since": since,
        "sales": SALES_PLACEMENTS,
        "tz": TIMEZONE.key,
        "engaged": ENGAGED_QUESTIONS,
        "top": TOP_ROWS,
        "recent": RECENT_SESSIONS,
    }
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(TOTALS, params)
        totals = await cur.fetchone() or {}
        await cur.execute(BY_DAY, params)
        by_day = {row["day"]: row for row in await cur.fetchall()}
        result: dict[str, Any] = {
            "days": days,
            "since": since.isoformat(),
            "engaged_questions": ENGAGED_QUESTIONS,
            "totals": totals,
            "by_day": _every_day(by_day, since.date(), now.astimezone(TIMEZONE).date()),
        }
        for key, dimension in BREAKDOWNS.items():
            breakdown = sql.SQL(BREAKDOWN).format(dimension=sql.Identifier(dimension))
            query = sql.SQL(SESSIONS) + breakdown
            await cur.execute(query, params)
            result[key] = await cur.fetchall()
        await cur.execute(CLICKS, params)
        result["clicks"] = await cur.fetchall()
        await cur.execute(RECENT, params)
        result["recent"] = await cur.fetchall()
        await cur.execute(TOP_QUESTIONS, params)
        result["top_questions"] = await cur.fetchall()
    return result


def _every_day(rows: dict[date, dict[str, Any]], first: date, last: date) -> list[dict[str, Any]]:
    """Days without sessions show up as zeros, so the daily chart has no gaps."""
    empty = {"sessions": 0, "asked": 0, "clicked": 0, "questions": 0, "cost_usd": 0.0}
    out: list[dict[str, Any]] = []
    day = first
    while day <= last:
        out.append(rows.get(day, {"day": day, **empty}))
        day += timedelta(days=1)
    return out


class EventStore(Protocol):
    async def record(self, visitor: str, session: str, kind: Kind, data: dict[str, Any]) -> None:
        """Never raises: analytics must not break the chat."""
        ...

    async def dashboard(self, days: int) -> dict[str, Any]: ...


class PostgresEventStore:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool
        self._ready = False
        self._lock = asyncio.Lock()

    async def record(self, visitor: str, session: str, kind: Kind, data: dict[str, Any]) -> None:
        try:
            await self._open()
            async with self._pool.connection() as conn:
                await insert(conn, visitor, session, kind, data)
        except PsycopgError:
            logger.warning("could not record %s event", kind, exc_info=True)

    async def dashboard(self, days: int) -> dict[str, Any]:
        await self._open()
        async with self._pool.connection() as conn:
            return await dashboard(conn, days, datetime.now(TIMEZONE))

    async def _open(self) -> None:
        if self._ready:
            return
        async with self._lock:
            if self._ready:
                return
            await self._pool.open()
            async with self._pool.connection() as conn:
                await create_schema(conn)
            self._ready = True


def question_data(question: str, messages_so_far: int) -> dict[str, Any]:
    return {"text": question[:MAX_QUESTION_LENGTH], "n": messages_so_far}


def answer_data(answer: str, usage: Usage) -> dict[str, Any]:
    return {
        "answer_length": len(answer),
        "model": usage.model,
        "cost_usd": total_cost(usage),
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "latency_s": usage.latency_s,
        "first_token_s": usage.first_token_s,
        "stop_reason": usage.stop_reason,
    }


# Referrer host fragment -> source name, for visits that arrive without a utm_source.
KNOWN_REFERRERS = {
    "instagram": "instagram",
    "youtube": "youtube",
    "youtu.be": "youtube",
    "linkedin": "linkedin",
    "lnkd.in": "linkedin",
    "facebook": "facebook",
    "fb.": "facebook",
    "t.co": "x",
    "twitter": "x",
    "x.com": "x",
    "tiktok": "tiktok",
    "whatsapp": "whatsapp",
    "wa.me": "whatsapp",
    "google": "google",
    "bing": "bing",
    "kiwify": "kiwify",
    "aceleradev": "site",
}


def source_of(utm_source: str | None, referrer: str | None, own_host: str) -> str:
    if utm_source and utm_source.strip():
        return utm_source.strip().lower()[:60]
    host = referrer_host(referrer)
    if not host or host == own_host:
        return "direto"
    for fragment, name in KNOWN_REFERRERS.items():
        if fragment in host:
            return name
    return host


def referrer_host(referrer: str | None) -> str | None:
    if not referrer:
        return None
    host = urlsplit(referrer).hostname
    return host.removeprefix("www.") if host else None


def device_of(user_agent: str) -> str:
    ua = user_agent.lower()
    if any(word in ua for word in ("bot", "crawler", "spider", "preview", "headless")):
        return "bot"
    if "ipad" in ua or "tablet" in ua:
        return "tablet"
    if any(word in ua for word in ("mobi", "android", "iphone")):
        return "celular"
    return "desktop"
