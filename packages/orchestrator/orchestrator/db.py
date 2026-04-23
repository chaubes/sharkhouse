"""Postgres persistence for the orchestrator.

Thin asyncpg-based repository. No ORM — SQL is short, the schema is
small, and avoiding SQLAlchemy keeps the dependency surface tight.

Two tables (see ``infra/sql/schema.sql``):
- ``debates``       : one row per debate, full state as JSONB
- ``debate_events`` : append-only event log, sequenced per debate

Usage pattern:
- Orchestrator lifespan creates a pool via ``init_pool()`` and calls
  ``ensure_schema()`` once.
- Every in-memory mutation to a debate record also calls
  ``upsert_debate()``. Writes are synchronous-on-the-pool but won't
  block the async event loop.
- ``get_debate()`` is the cache-miss fallback for ``/api/debates/{id}``
  (the in-memory ``_DEBATES`` dict hits first).
- ``insert_event()`` is called inside the streaming bus on every
  publish. Permits SSE history replay from Postgres when the
  in-memory bus is cold.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

import asyncpg

logger = logging.getLogger(__name__)

_SCHEMA_PATH = Path(__file__).parent.parent.parent.parent / "infra" / "sql" / "schema.sql"


async def init_pool(dsn: str, *, min_size: int = 2, max_size: int = 10) -> asyncpg.Pool:
    """Create a connection pool. Caller is responsible for closing it."""
    pool = await asyncpg.create_pool(
        dsn=dsn,
        min_size=min_size,
        max_size=max_size,
        command_timeout=10.0,
    )
    logger.info("pg pool ready dsn=%s size=[%d..%d]", _redact_dsn(dsn), min_size, max_size)
    return pool


async def ensure_schema(pool: asyncpg.Pool) -> None:
    """Apply schema.sql. Uses CREATE TABLE IF NOT EXISTS so repeat runs
    are no-ops."""
    if not _SCHEMA_PATH.exists():
        logger.warning("schema.sql missing at %s; skipping init", _SCHEMA_PATH)
        return
    sql = _SCHEMA_PATH.read_text()
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute(sql)
    logger.info("pg schema applied")


# ---------- debates ----------


async def upsert_debate(pool: asyncpg.Pool, record: dict[str, Any]) -> None:
    """Insert-or-update the debate row. Called on every phase transition
    so the DB row tracks the in-memory record."""
    serialisable = _strip_non_serialisable(record)
    created_at = _parse_iso(record.get("created_at")) or datetime.utcnow()
    completed_at = _parse_iso(record.get("completed_at"))

    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO debates
              (id, created_at, completed_at, status, pitch_title,
               pitch_content, state)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (id) DO UPDATE SET
              completed_at = EXCLUDED.completed_at,
              status       = EXCLUDED.status,
              state        = EXCLUDED.state
            """,
            record["debate_id"],
            created_at,
            completed_at,
            record.get("status", "running"),
            record.get("pitch_title"),
            record.get("pitch_content", ""),
            json.dumps(serialisable),
        )


async def get_debate(pool: asyncpg.Pool, debate_id: str) -> dict[str, Any] | None:
    """Fetch a debate by id. Returns the full in-memory-shaped record
    (debate_id, status, assessments, peer_debate_turns, closings,
    verdict, events, created_at, completed_at, pitch_title) — or None
    if the debate_id is unknown."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT id, created_at, completed_at, status, pitch_title,
                   pitch_content, state
            FROM debates
            WHERE id = $1
            """,
            debate_id,
        )
    if row is None:
        return None

    state = row["state"]
    if isinstance(state, str):
        state = json.loads(state)

    record: dict[str, Any] = {
        "debate_id": str(row["id"]),
        "pitch_title": row["pitch_title"],
        "pitch_content": row["pitch_content"],
        "status": row["status"],
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
        "completed_at": (
            row["completed_at"].isoformat() if row["completed_at"] else None
        ),
        "assessments": state.get("assessments", {}),
        "peer_debate_turns": state.get("peer_debate_turns", []),
        "closings": state.get("closings", {}),
        "verdict": state.get("verdict"),
        "events": state.get("events", []),
    }
    return record


# ---------- events ----------


async def insert_event(
    pool: asyncpg.Pool,
    debate_id: str,
    sequence: int,
    event: dict[str, Any],
) -> None:
    """Append an event to the log. Sequence is the 0-based position
    in the debate's event history.

    Fails silently on conflict (same debate_id + sequence already
    inserted) — SSE publishers can race with one another on restart,
    and the event is already persisted by whichever call got there
    first."""
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO debate_events
                  (debate_id, sequence, event_type, payload)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (debate_id, sequence) DO NOTHING
                """,
                debate_id,
                sequence,
                event.get("event_type", "unknown"),
                json.dumps(event),
            )
    except asyncpg.ForeignKeyViolationError:
        # Debate row not yet persisted. Skip silently; the event will
        # still be in the in-memory bus for any live subscribers, and
        # subsequent publishes (after the debates row lands) succeed.
        logger.debug(
            "insert_event dropped — debate row not present yet debate=%s seq=%d",
            debate_id, sequence,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("insert_event failed debate=%s seq=%d err=%s", debate_id, sequence, exc)


async def get_events(
    pool: asyncpg.Pool,
    debate_id: str,
    *,
    since: int = 0,
) -> list[dict[str, Any]]:
    """Fetch all events for a debate in sequence order, starting from
    ``since`` (inclusive). Used by the SSE stream endpoint as the
    replay source when a late subscriber arrives after the debate has
    already completed and been evicted from the in-memory bus."""
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT sequence, event_type, payload
            FROM debate_events
            WHERE debate_id = $1 AND sequence >= $2
            ORDER BY sequence ASC
            """,
            debate_id,
            since,
        )
    out: list[dict[str, Any]] = []
    for r in rows:
        payload = r["payload"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        out.append(payload)
    return out


# ---------- helpers ----------


def _strip_non_serialisable(record: dict[str, Any]) -> dict[str, Any]:
    """Remove keys that can't be JSON-encoded (primarily the asyncio.Task
    attached to each in-flight debate)."""
    return {
        k: v for k, v in record.items()
        if not k.startswith("_") and k not in ("pitch_content",)
    }


def _parse_iso(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _redact_dsn(dsn: str) -> str:
    """Strip the password from a connection string for logging."""
    # postgresql://user:pass@host:port/db -> postgresql://user:***@host:port/db
    import re
    return re.sub(r"://([^:]+):[^@]+@", r"://\1:***@", dsn)


__all__ = [
    "ensure_schema",
    "get_debate",
    "get_events",
    "init_pool",
    "insert_event",
    "upsert_debate",
]
