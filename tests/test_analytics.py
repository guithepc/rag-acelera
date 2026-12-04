"""Analytics: the dashboard queries against a real Postgres, and the helpers that shape a visit.

Each DB test runs in its own schema, dropped at the end. Without a database those tests are
skipped, except when REQUIRE_DB=1 (in CI).
"""

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import AsyncConnection, sql

from rag_acelera.analytics import (
    TIMEZONE,
    create_schema,
    dashboard,
    device_of,
    insert,
    period_start,
    source_of,
)
from rag_acelera.geo import place_of

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://acelera:acelera@localhost:5433/acelera")
NOW = datetime(2026, 12, 4, 15, 0, tzinfo=TIMEZONE)


@pytest.fixture
async def conn() -> AsyncIterator[AsyncConnection]:
    try:
        connection = await AsyncConnection.connect(DATABASE_URL, autocommit=True)
    except psycopg.OperationalError:
        if os.environ.get("REQUIRE_DB") == "1":
            raise
        pytest.skip("Postgres is down (run docker compose up -d --wait)")
    schema = sql.Identifier(f"test_{uuid.uuid4().hex[:8]}")
    await connection.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
    await connection.execute(sql.SQL("SET search_path TO {}, public").format(schema))
    await create_schema(connection)
    try:
        yield connection
    finally:
        await connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        await connection.close()


async def _session(
    conn: AsyncConnection,
    session: str,
    *,
    visitor: str = "visitor-1",
    at: datetime = NOW - timedelta(hours=1),
    visit: dict[str, Any] | None = None,
    questions: tuple[str, ...] = (),
    clicks: tuple[str, ...] = (),
) -> None:
    """One session: a visit, then each question with its answer, then the clicks."""
    events: list[tuple[str, dict[str, Any]]] = [("visit", visit or {"source": "direto"})]
    for n, question in enumerate(questions, start=1):
        events.append(("question", {"text": question, "n": n}))
        events.append(("answer", {"cost_usd": 0.01, "answer_length": 100}))
    events += [("click", {"placement": placement}) for placement in clicks]
    for i, (kind, data) in enumerate(events):
        await insert(conn, visitor, session, kind, data)  # pyright: ignore[reportArgumentType]
        await conn.execute(
            "UPDATE events SET at = %s WHERE id = (SELECT max(id) FROM events)",
            (at + timedelta(seconds=i),),
        )


@pytest.mark.anyio
async def test_dashboard_counts_the_funnel_per_session(conn: AsyncConnection) -> None:
    instagram = {"source": "instagram", "device": "celular", "city": "Recife", "country": "BR"}
    await _session(
        conn, "s-engaged", visit=instagram, questions=("a", "b", "c"), clicks=("resposta", "card")
    )
    await _session(conn, "s-asked", visitor="visitor-2", questions=("Quanto custa?",))
    await _session(conn, "s-bounce", visitor="visitor-2")
    await _session(conn, "s-whatsapp", visitor="visitor-3", questions=("x",), clicks=("outro",))

    data = await dashboard(conn, days=7, now=NOW)

    totals = data["totals"]
    assert totals["visitors"] == 3
    funnel = [totals[step] for step in ("sessions", "asked", "engaged", "clicked")]
    assert funnel == [4, 3, 1, 1]
    assert totals["questions"] == 5
    assert totals["sales_clicks"] == 2
    assert totals["cost_usd"] == pytest.approx(0.05)
    assert totals["questions_per_active_session"] == pytest.approx(5 / 3)
    assert {r["placement"]: r["clicks"] for r in data["clicks"]} == {
        "resposta": 1,
        "card": 1,
        "outro": 1,
    }
    assert data["by_source"][0] == {"name": "direto", "sessions": 3, "asked": 2, "clicked": 0}
    assert {"name": "Recife, BR", "sessions": 1, "asked": 1, "clicked": 1} in data["by_place"]


@pytest.mark.anyio
async def test_recent_sessions_list_questions_in_order(conn: AsyncConnection) -> None:
    await _session(conn, "s-old", at=NOW - timedelta(hours=3), questions=("primeira",))
    await _session(conn, "s-new", questions=("Tem garantia?", "E certificado?"), clicks=("card",))

    recent = (await dashboard(conn, days=1, now=NOW))["recent"]

    assert [s["texts"] for s in recent] == [["Tem garantia?", "E certificado?"], ["primeira"]]
    assert recent[0]["sales_clicks"] == 1
    assert recent[0]["cost_usd"] == pytest.approx(0.02)


@pytest.mark.anyio
async def test_top_questions_ignore_case_and_spaces(conn: AsyncConnection) -> None:
    await _session(conn, "s1", questions=("Quanto custa?",))
    await _session(conn, "s2", questions=("  quanto custa?",))
    await _session(conn, "s3", questions=("Tem garantia?",))

    top = (await dashboard(conn, days=1, now=NOW))["top_questions"]

    assert top[0] == {"text": "quanto custa?", "times": 2}


@pytest.mark.anyio
async def test_sessions_that_started_before_the_period_are_left_out(
    conn: AsyncConnection,
) -> None:
    await _session(conn, "s-yesterday", at=NOW - timedelta(days=1), questions=("ontem",))
    await _session(conn, "s-today", questions=("hoje",))

    data = await dashboard(conn, days=1, now=NOW)

    assert data["totals"]["sessions"] == 1
    assert [d["day"] for d in data["by_day"]] == [NOW.date()]


@pytest.mark.anyio
async def test_every_day_of_the_period_is_listed(conn: AsyncConnection) -> None:
    await _session(conn, "s1", at=NOW - timedelta(days=2), questions=("a",))

    by_day = (await dashboard(conn, days=7, now=NOW))["by_day"]

    assert len(by_day) == 7
    assert [d["sessions"] for d in by_day] == [0, 0, 0, 0, 1, 0, 0]


@pytest.mark.anyio
async def test_bot_sessions_are_only_counted(conn: AsyncConnection) -> None:
    bot = {"source": "direto", "device": "bot"}
    await _session(conn, "s-bot", visitor="bot", visit=bot, questions=("teste",), clicks=("card",))
    await _session(conn, "s-person", questions=("Quanto custa?",))

    data = await dashboard(conn, days=1, now=NOW)

    assert data["totals"]["bot_sessions"] == 1
    assert data["totals"]["sessions"] == 1
    assert data["clicks"] == []
    assert [q["text"] for q in data["top_questions"]] == ["quanto custa?"]


@pytest.mark.anyio
async def test_place_skips_a_state_named_like_the_city(conn: AsyncConnection) -> None:
    rio = {"city": "Rio de Janeiro", "region": "Rio de Janeiro", "country": "BR"}
    await _session(conn, "s-rio", visit=rio)
    await _session(conn, "s-nowhere", visit={"source": "direto"})

    places = {r["name"] for r in (await dashboard(conn, days=1, now=NOW))["by_place"]}

    assert places == {"Rio de Janeiro, BR", "desconhecida"}


@pytest.mark.anyio
async def test_events_table_has_no_ip_column(conn: AsyncConnection) -> None:
    cursor = await conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'events' AND table_schema = current_schema()"
    )
    columns = {row[0] for row in await cursor.fetchall()}

    assert columns == {"id", "at", "visitor", "session", "kind", "data"}


def test_period_starts_at_midnight_in_brazil() -> None:
    late_utc = datetime(2026, 12, 5, 1, 30, tzinfo=UTC)  # still Dec 4 in Brazil

    start = period_start(1, late_utc)

    assert start == datetime(2026, 12, 4, tzinfo=TIMEZONE)
    assert period_start(7, late_utc) == datetime(2026, 11, 28, tzinfo=TIMEZONE)


@pytest.mark.parametrize(
    ("utm_source", "referrer", "expected"),
    [
        ("Instagram ", "https://l.instagram.com/", "instagram"),
        (None, "https://l.instagram.com/?u=x", "instagram"),
        (None, "https://www.youtube.com/watch?v=1", "youtube"),
        (None, "https://chat.exemplo.com/", "direto"),
        (None, "", "direto"),
        (None, "https://blog.exemplo.org/post", "blog.exemplo.org"),
    ],
)
def test_source_prefers_utm_then_referrer(
    utm_source: str | None, referrer: str, expected: str
) -> None:
    assert source_of(utm_source, referrer, own_host="chat.exemplo.com") == expected


@pytest.mark.parametrize(
    ("user_agent", "expected"),
    [
        ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148", "celular"),
        ("Mozilla/5.0 (Linux; Android 15; Pixel 9) Mobile Safari/537.36", "celular"),
        ("Mozilla/5.0 (iPad; CPU OS 18_0 like Mac OS X)", "tablet"),
        ("Mozilla/5.0 (Macintosh; Intel Mac OS X 15_0) Safari/605.1.15", "desktop"),
        ("WhatsApp/2.24 link preview bot", "bot"),
    ],
)
def test_device_from_user_agent(user_agent: str, expected: str) -> None:
    assert device_of(user_agent) == expected


def test_place_reads_city_state_and_country() -> None:
    record = {
        "city": {"names": {"en": "Campinas"}},
        "subdivisions": [{"names": {"en": "São Paulo"}}],
        "country": {"iso_code": "BR", "names": {"en": "Brazil"}},
        "location": {"latitude": -22.9, "longitude": -47.1},
    }

    assert place_of(record) == {"city": "Campinas", "region": "São Paulo", "country": "BR"}
    assert place_of({}) == {}
