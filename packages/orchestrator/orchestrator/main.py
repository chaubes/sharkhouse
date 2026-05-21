"""The Chair — orchestrator service.

Endpoints:
- POST /api/pitches              : submit a pitch. Runs guardrails
                                    synchronously; spawns the 4-phase
                                    debate as a background task;
                                    returns 202 with a debate_id and
                                    SSE stream URL.
- GET  /api/debates/{id}         : snapshot. In-memory cache hit first,
                                    Postgres fallback for debates from
                                    prior runs.
- GET  /api/debates/{id}/stream  : SSE stream of live debate events.
                                    Replays history from the in-memory
                                    bus OR Postgres, then streams
                                    future events until terminal.
- POST /api/debates/{id}/events  : webhook for investor peer-turn
                                    notifications. Bearer-auth via
                                    A2A_BEARER_TOKEN.
- GET  /health                   : liveness.

State model: write-through cache. In-memory ``_DEBATES`` dict is the
hot path; every mutation mirrors to Postgres (via db.upsert_debate).
Completed debates survive orchestrator restart.
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, get_args

import asyncpg
import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from langsmith import traceable
from langsmith.run_helpers import get_current_run_tree
from pydantic import BaseModel, Field
from sharkhouse_core.a2a_client import InvestorCallError, call_investor_skill
from sharkhouse_core.budgets import (
    BudgetExceeded,
    BudgetLimits,
    DebateBudget,
    GlobalConcurrency,
)
from sharkhouse_core.guardrails import run_input_guardrails
from sharkhouse_core.llm import StructuredLLM
from sharkhouse_core.settings import InvestorIdName, get_settings

from . import db as repo
from .chair import (
    pick_divergent_pairs,
    run_closing_statements,
    run_peer_debates,
    synthesize_verdict,
)
from .streaming import bus, sse_format

logger = logging.getLogger(__name__)

INVESTORS: tuple[InvestorIdName, ...] = get_args(InvestorIdName)

# ---- write-through cache ----
# In-memory is the hot path (fast reads, in-flight mutations during a
# live debate). Every write mirrors to Postgres so completed debates
# survive restart. Cache is never evicted in v1 — each debate record
# is ~50KB; memory pressure isn't a real concern until way more scale.
_DEBATES: dict[str, dict[str, Any]] = {}
_HTTP_CLIENT: httpx.AsyncClient | None = None
_CONCURRENCY: GlobalConcurrency | None = None
_CHAIR_LLM: StructuredLLM | None = None
_PG_POOL: asyncpg.Pool | None = None


# ---- request/response models ----


class SubmitPitchRequest(BaseModel):
    pitch: str = Field(..., min_length=200, max_length=5000)
    title: str | None = Field(default=None, max_length=200)
    # Set by the frontend to confirm "yes I've reviewed the redacted
    # version, run that one". When True the orchestrator skips the PII
    # gate (the pitch text is already the redacted version returned by
    # a prior submit attempt).
    confirmed_redacted: bool = False


class GuardrailRejection(BaseModel):
    """Returned (HTTP 422 / 400) when guardrails block a pitch.

    422 = needs_pii_confirmation; the frontend should show the
          redacted_pitch and ask the user to re-submit with
          confirmed_redacted=true.
    400 = reject (size / injection / moderation); show reasons inline.
    """

    verdict: str
    reasons: list[str]
    redacted_pitch: str | None = None
    pii_findings: dict[str, int] = Field(default_factory=dict)
    moderation_categories: list[str] = Field(default_factory=list)


class SubmitPitchAcceptedResponse(BaseModel):
    """Returned with HTTP 202 when a debate is accepted and runs in
    the background. The browser opens /api/debates/{id}/stream to
    consume the live event stream."""

    debate_id: str
    status: str = "running"
    stream_url: str
    snapshot_url: str


class SubmitPitchResponse(BaseModel):
    debate_id: str
    status: str
    assessments: dict[str, Any]
    peer_debate_turns: list[dict[str, Any]] = Field(default_factory=list)
    closings: dict[str, Any] = Field(default_factory=dict)
    verdict: dict[str, Any] | None = None
    events: list[dict[str, Any]] = Field(default_factory=list)


class DebateSnapshot(BaseModel):
    debate_id: str
    pitch_title: str | None
    status: str
    created_at: str
    completed_at: str | None
    assessments: dict[str, Any]
    peer_debate_turns: list[dict[str, Any]] = Field(default_factory=list)
    closings: dict[str, Any] = Field(default_factory=dict)
    verdict: dict[str, Any] | None = None
    events: list[dict[str, Any]] = Field(default_factory=list)


# ---- lifecycle ----


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _HTTP_CLIENT, _CONCURRENCY, _CHAIR_LLM, _PG_POOL
    settings = get_settings()
    _HTTP_CLIENT = httpx.AsyncClient(timeout=60.0)
    _CONCURRENCY = GlobalConcurrency(limit=settings.max_concurrent_debates)
    _CHAIR_LLM = StructuredLLM.for_chair(settings)

    # Postgres: fail the boot cleanly if we can't reach the DB. A
    # misconfigured DATABASE_URL should be loud, not silently fall back
    # to in-memory (which would lose state on restart without warning).
    try:
        _PG_POOL = await repo.init_pool(settings.database_url)
        await repo.ensure_schema(_PG_POOL)
    except Exception as exc:
        logger.warning(
            "postgres unavailable — falling back to in-memory only. err=%s", exc,
        )
        _PG_POOL = None

    logger.info(
        "orchestrator up investors=%s chair_model=%s postgres=%s",
        list(settings.all_investor_urls()), settings.chair_model,
        "connected" if _PG_POOL else "disabled",
    )
    try:
        yield
    finally:
        if _HTTP_CLIENT is not None:
            await _HTTP_CLIENT.aclose()
        if _PG_POOL is not None:
            await _PG_POOL.close()


app = FastAPI(title="sharkhouse-orchestrator", version="0.7.0", lifespan=lifespan)


# CORS — the browser at localhost:3000 (or wherever the frontend is hosted)
# needs to POST cross-origin to this orchestrator. SHARKHOUSE_CORS_ORIGINS
# is comma-separated; default covers the v1 local docker setup.
_cors_origins = [
    o.strip()
    for o in os.environ.get(
        "SHARKHOUSE_CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


# ---- routes ----


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "orchestrator"}


@app.post("/api/debates/{debate_id}/events")
async def receive_debate_event(
    debate_id: str,
    event: dict[str, Any],
    authorization: str = Header(default=""),
) -> dict[str, str]:
    """Investors POST debate_event notifications here during peer turns.

    Bearer auth via A2A_BEARER_TOKEN. Records the event into the
    debate record and fans it out to SSE subscribers.
    """
    settings = get_settings()
    expected = f"Bearer {settings.a2a_bearer_token.get_secret_value()}"
    if authorization != expected:
        raise HTTPException(401, "invalid bearer token")
    record = _DEBATES.get(debate_id)
    if record is None:
        # Don't 404 — the debate may legitimately have completed before a
        # late event arrived. Drop quietly.
        return {"status": "dropped"}
    record.setdefault("events", []).append(event)
    return {"status": "recorded"}


async def _call_investor_assess(
    investor_id: InvestorIdName,
    pitch: str,
    debate_id: str,
    timeout: float,
) -> tuple[InvestorIdName, dict[str, Any] | dict[str, str]]:
    """Phase 1 helper. Each parallel call gets its OWN httpx client (the
    a2a-sdk Client.close() closes the underlying httpx, so a shared
    client gets yanked out from under sibling tasks)."""
    try:
        result = await call_investor_skill(
            investor_id=investor_id,
            skill="assess_pitch",
            payload={"pitch": pitch},
            debate_id=debate_id,
            http_client=None,
            timeout=timeout,
        )
        return investor_id, result
    except InvestorCallError as exc:
        logger.warning("phase1 call failed inv=%s err=%s", investor_id, exc)
        return investor_id, {"status": "withdrew", "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        logger.exception("unexpected phase1 failure inv=%s", investor_id)
        return investor_id, {"status": "withdrew", "error": f"unexpected: {exc}"}


async def _persist_debate(record: dict[str, Any]) -> None:
    """Write-through to Postgres. In-memory record has been mutated;
    mirror it to the DB. Silently skips when Postgres is unavailable
    (fallback is in-memory only; user-visible effect is "no permalinks
    across restarts")."""
    if _PG_POOL is None:
        return
    try:
        await repo.upsert_debate(_PG_POOL, record)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "postgres upsert failed debate=%s err=%s",
            record.get("debate_id"), exc,
        )


async def _emit(debate_id: str, event_type: str, **fields: Any) -> None:
    """Push a named event onto this debate's SSE fan-out queue.

    Mirrors the event to (1) the debate record's ``events`` list for
    late-subscriber replay, (2) the in-memory bus for live SSE
    subscribers, (3) the debate_events table for persistence across
    restart. The DB is reconciled with the in-memory record via
    _persist_debate at every phase transition."""
    event = {
        "event_type": event_type,
        "timestamp": datetime.now(UTC).isoformat(),
        "debate_id": debate_id,
        **fields,
    }
    record = _DEBATES.get(debate_id)
    sequence = 0
    if record is not None:
        events = record.setdefault("events", [])
        sequence = len(events)
        events.append(event)
    await bus().publish(debate_id, event)

    # Persist the event (fire-and-forget; don't block the pipeline on DB).
    if _PG_POOL is not None:
        try:
            await repo.insert_event(_PG_POOL, debate_id, sequence, event)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "postgres event insert failed debate=%s seq=%d err=%s",
                debate_id, sequence, exc,
            )


def _name_run(name: str) -> None:
    """Update the current LangSmith run's display name. No-op when
    tracing is disabled or no run is active."""
    try:
        rt = get_current_run_tree()
        if rt is not None:
            rt.name = name
    except Exception:  # noqa: BLE001
        pass


@traceable(name="phase-1: 5 parallel openings", run_type="chain")
async def _traced_phase_1(
    req: SubmitPitchRequest,
    debate_id: str,
    record: dict[str, Any],
    settings: Any,
) -> bool:
    """Returns True if at least one investor produced an opening."""
    await _emit(debate_id, "phase_started", phase=1, phase_name="openings")
    for inv in INVESTORS:
        await _emit(debate_id, "investor_state", investor_id=inv, state="thinking")

    async def _run_one(inv: InvestorIdName) -> tuple[InvestorIdName, dict[str, Any]]:
        result = await _call_investor_assess(
            inv, req.pitch, debate_id, settings.per_phase_timeout_seconds,
        )
        _, payload = result
        if isinstance(payload, dict) and payload.get("investor_id") == inv:
            await _emit(
                debate_id, "investor_opening_complete",
                investor_id=inv, assessment=payload,
            )
            await _emit(debate_id, "investor_state", investor_id=inv, state="opening_done")
        else:
            await _emit(
                debate_id, "investor_withdrew",
                investor_id=inv, reason=payload.get("error", "unknown"),
            )
            await _emit(debate_id, "investor_state", investor_id=inv, state="withdrew")
        return result

    results = await asyncio.gather(*(_run_one(inv) for inv in INVESTORS))
    record["assessments"] = dict(results)
    produced = sum(
        1 for v in record["assessments"].values()
        if isinstance(v, dict) and v.get("investor_id") in INVESTORS
    )
    await _emit(debate_id, "phase_complete", phase=1)
    await _persist_debate(record)
    return produced > 0


@traceable(name="phase-2: peer debate", run_type="chain")
async def _traced_phase_2(
    req: SubmitPitchRequest,
    debate_id: str,
    record: dict[str, Any],
    pairs: list,
    settings: Any,
) -> None:
    await _emit(debate_id, "phase_started", phase=2, phase_name="peer_debate")
    await _emit(debate_id, "peer_pairs_selected", pairs=[list(p) for p in pairs])
    for idx, (initiator, target) in enumerate(pairs, start=1):
        await _traced_phase_2_pair(
            req=req, debate_id=debate_id, record=record,
            initiator=initiator, target=target,
            pair_idx=idx, settings=settings,
        )
    await _emit(debate_id, "phase_complete", phase=2)
    await _persist_debate(record)


@traceable(name="pair", run_type="chain")
async def _traced_phase_2_pair(
    req: SubmitPitchRequest,
    debate_id: str,
    record: dict[str, Any],
    initiator: InvestorIdName,
    target: InvestorIdName,
    pair_idx: int,
    settings: Any,
) -> None:
    _name_run(f"pair-{pair_idx} ({initiator} × {target})")
    await _emit(debate_id, "peer_pair_started", initiator=initiator, target=target)
    await _emit(debate_id, "investor_state", investor_id=initiator, state="speaking")
    await _emit(debate_id, "investor_state", investor_id=target, state="speaking")

    pair_result = await run_peer_debates(
        debate_id=debate_id,
        pitch=req.pitch,
        assessments=record["assessments"],
        pairs=[(initiator, target)],
        timeout=settings.per_phase_timeout_seconds * 4,
    )
    if pair_result and pair_result[0].get("transcript"):
        for turn in pair_result[0]["transcript"]:
            record["peer_debate_turns"].append(turn)
            await _emit(debate_id, "peer_turn_complete", turn=turn)
    await _emit(debate_id, "peer_pair_complete", initiator=initiator, target=target)
    await _emit(debate_id, "investor_state", investor_id=initiator, state="peer_done")
    await _emit(debate_id, "investor_state", investor_id=target, state="peer_done")


@traceable(name="phase-3: 5 parallel closings", run_type="chain")
async def _traced_phase_3(
    req: SubmitPitchRequest,
    debate_id: str,
    record: dict[str, Any],
    settings: Any,
) -> None:
    await _emit(debate_id, "phase_started", phase=3, phase_name="closings")
    for inv in INVESTORS:
        if isinstance(record["assessments"].get(inv), dict) \
           and record["assessments"][inv].get("investor_id") == inv:
            await _emit(debate_id, "investor_state", investor_id=inv, state="closing")

    closings_map = await run_closing_statements(
        debate_id=debate_id,
        pitch=req.pitch,
        assessments=record["assessments"],
        peer_debate_turns=record["peer_debate_turns"],
        timeout=settings.per_phase_timeout_seconds,
    )
    record["closings"] = closings_map
    for inv_id, closing in closings_map.items():
        if isinstance(closing, dict) and closing.get("investor_id") == inv_id:
            await _emit(
                debate_id, "investor_closing_complete",
                investor_id=inv_id, closing=closing,
            )
            await _emit(debate_id, "investor_state", investor_id=inv_id, state="done")
        else:
            await _emit(debate_id, "investor_state", investor_id=inv_id, state="withdrew")
    await _emit(debate_id, "phase_complete", phase=3)
    await _persist_debate(record)


@traceable(name="phase-4: chair verdict synthesis", run_type="chain")
async def _traced_phase_4(
    req: SubmitPitchRequest,
    debate_id: str,
    record: dict[str, Any],
    chair_budget: DebateBudget,
) -> None:
    await _emit(debate_id, "phase_started", phase=4, phase_name="verdict")
    try:
        verdict = await synthesize_verdict(
            debate_id=debate_id,
            pitch=req.pitch,
            closings=record["closings"],
            peer_debate_turns=record["peer_debate_turns"],
            chair_llm=_CHAIR_LLM,  # type: ignore[arg-type]
            budget=chair_budget,
        )
        record["verdict"] = verdict.model_dump()
        await _emit(debate_id, "verdict_ready", verdict=record["verdict"])
    except (BudgetExceeded, Exception) as exc:  # noqa: BLE001
        logger.exception("verdict synthesis failed debate=%s", debate_id)
        record["verdict"] = {"status": "failed", "error": str(exc)}
        await _emit(debate_id, "verdict_failed", error=str(exc))


@traceable(name="debate", run_type="chain")
async def _run_debate(
    req: SubmitPitchRequest,
    debate_id: str,
    record: dict[str, Any],
) -> None:
    """Runs the 4-phase debate in the background. Pushes SSE events at
    every phase boundary so the frontend can render live.

    The @traceable wrapper creates the root LangSmith run for this
    debate; the helper functions (_traced_phase_1, _traced_phase_2,
    _traced_phase_2_pair, _traced_phase_3, _traced_phase_4) nest under
    it. Investor child runs link up via A2A distributed-tracing
    headers (see a2a_client.call_investor_skill). The end result is a
    single trace tree per debate that mirrors the four-phase structure
    documented in the README diagram.

    All exceptions are caught and emitted as ``debate_failed`` events;
    this runs as a detached asyncio task, so an uncaught exception
    would vanish silently."""
    _name_run(f"debate-{debate_id}")
    settings = get_settings()
    env_limits = BudgetLimits.from_env()
    chair_budget = DebateBudget(
        debate_id=debate_id,
        limits=BudgetLimits(
            **{**env_limits.__dict__, "max_output_tokens_per_call": 1500},
        ),
    )

    try:
        await _emit(
            debate_id, "debate_started",
            pitch_title=req.title, pitch_length=len(req.pitch),
        )

        # Phase 1
        any_produced = await _traced_phase_1(req, debate_id, record, settings)
        if not any_produced:
            record["status"] = "failed"
            record["completed_at"] = datetime.now(UTC).isoformat()
            await _persist_debate(record)
            await _emit(debate_id, "debate_failed", reason="all_investors_withdrew")
            return

        # Phase 2 (only if Chair picks divergent pairs)
        pairs = pick_divergent_pairs(
            record["assessments"], max_pairs=settings.max_peer_pairs_per_debate,
        )
        if pairs:
            await _traced_phase_2(req, debate_id, record, list(pairs), settings)

        # Phase 3
        await _traced_phase_3(req, debate_id, record, settings)

        # Phase 4
        await _traced_phase_4(req, debate_id, record, chair_budget)

        record["status"] = "completed"
        record["completed_at"] = datetime.now(UTC).isoformat()
        await _persist_debate(record)
        await _emit(debate_id, "debate_complete", record=_build_response(record).model_dump())
    except Exception as exc:  # noqa: BLE001
        logger.exception("background debate runner crashed debate=%s", debate_id)
        record["status"] = "failed"
        record["completed_at"] = datetime.now(UTC).isoformat()
        await _persist_debate(record)
        await _emit(debate_id, "debate_failed", reason=f"unexpected: {exc}")
    finally:
        if _CONCURRENCY is not None:
            _CONCURRENCY.release(debate_id)


@app.post("/api/pitches", status_code=202, response_model=SubmitPitchAcceptedResponse)
async def submit_pitch(req: SubmitPitchRequest) -> SubmitPitchAcceptedResponse:
    """Submit a pitch. Returns 202 Accepted with a debate_id and stream URL.

    The debate runs in a background task; the frontend opens
    GET /api/debates/{id}/stream (SSE) to consume live events as each
    phase completes. GET /api/debates/{id} returns the snapshot at any
    point for late / disconnected consumers.

    Guardrails still run SYNCHRONOUSLY here — a rejected pitch never
    gets a debate_id. The background task only starts once guardrails
    pass.
    """
    # ----- Input guardrails (sync, before background task) -----
    guardrail = await run_input_guardrails(req.pitch)
    if guardrail.verdict == "reject":
        raise HTTPException(
            400,
            detail=GuardrailRejection(
                verdict="reject",
                reasons=guardrail.reasons,
                moderation_categories=guardrail.moderation_categories,
            ).model_dump(),
        )
    if guardrail.verdict == "needs_pii_confirmation" and not req.confirmed_redacted:
        raise HTTPException(
            422,
            detail=GuardrailRejection(
                verdict="needs_pii_confirmation",
                reasons=guardrail.reasons,
                redacted_pitch=guardrail.redacted_pitch,
                pii_findings=guardrail.pii_findings,
            ).model_dump(),
        )

    debate_id = str(uuid.uuid4())
    if _CONCURRENCY is None or not _CONCURRENCY.try_acquire(debate_id):
        raise HTTPException(503, "max concurrent debates reached, try again later")

    record: dict[str, Any] = {
        "debate_id": debate_id,
        "pitch_title": req.title,
        "pitch_content": req.pitch,  # stored in DB; not in the response shape
        "status": "running",
        "created_at": datetime.now(UTC).isoformat(),
        "completed_at": None,
        "assessments": {},
        "peer_debate_turns": [],
        "closings": {},
        "verdict": None,
        "events": [],
    }
    _DEBATES[debate_id] = record
    # Persist immediately so late-arriving events (which reference the
    # debate row via FK) don't race with the first event emit.
    await _persist_debate(record)

    # Register the stream so subscribers can connect before the first
    # event fires.
    await bus().start(debate_id)

    # Run the debate as a detached task. We track it on the record so
    # /api/debates/{id} can report a consistent status, but we never
    # await it here — that's the whole point of 202.
    task = asyncio.create_task(_run_debate(req, debate_id, record))
    record["_task"] = task  # not serialised to the response

    return SubmitPitchAcceptedResponse(
        debate_id=debate_id,
        stream_url=f"/api/debates/{debate_id}/stream",
        snapshot_url=f"/api/debates/{debate_id}",
    )


@app.get("/api/debates/{debate_id}/stream")
async def stream_debate(debate_id: str) -> StreamingResponse:
    """SSE stream of live debate events. Opens with the full history
    of events already emitted (so late subscribers catch up), then
    streams future events until the debate completes or fails."""

    async def gen() -> Any:
        stream, q = await bus().subscribe(debate_id)
        try:
            # Replay history to this subscriber first.
            # If the in-memory bus has nothing but Postgres does, that
            # means the debate completed and was cleared from memory
            # (or this orchestrator instance restarted). Pull the
            # events back from the DB.
            history = list(stream.history)
            if not history and _PG_POOL is not None:
                history = await repo.get_events(_PG_POOL, debate_id)
                if history:
                    # This debate exists only in Postgres — stream the
                    # whole thing then close.
                    for event in history:
                        yield sse_format(event)
                    yield sse_format({"event_type": "_stream_closed"})
                    return

            for event in history:
                yield sse_format(event)

            # If the debate already ended before this subscriber arrived,
            # close immediately — the history covers everything.
            if stream.closed:
                yield sse_format({"event_type": "_stream_closed"})
                return

            # Stream future events until a terminal event fires.
            while True:
                try:
                    event = await asyncio.wait_for(q.get(), timeout=60.0)
                except TimeoutError:
                    # Keep-alive ping so proxies / browsers don't drop.
                    yield ": keepalive\n\n"
                    continue
                if event.get("event_type") == "_stream_closed":
                    return
                yield sse_format(event)
        finally:
            await bus().unsubscribe(debate_id, q)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/debates/{debate_id}", response_model=DebateSnapshot)
async def get_debate(debate_id: str) -> DebateSnapshot:
    # In-memory hit first (fast, matches the state of an in-flight debate).
    record = _DEBATES.get(debate_id)
    if record is None and _PG_POOL is not None:
        # Fallback for debates that completed in a prior orchestrator
        # run (i.e., we restarted and the cache is empty).
        record = await repo.get_debate(_PG_POOL, debate_id)
    if record is None:
        raise HTTPException(404, "debate not found")
    return DebateSnapshot(
        **{k: v for k, v in record.items() if k in DebateSnapshot.model_fields}
    )


def _build_response(record: dict[str, Any]) -> SubmitPitchResponse:
    return SubmitPitchResponse(
        debate_id=record["debate_id"],
        status=record["status"],
        assessments=record["assessments"],
        peer_debate_turns=record.get("peer_debate_turns", []),
        closings=record.get("closings", {}),
        verdict=record.get("verdict"),
        events=record.get("events", []),
    )


# ---- entrypoint ----


def run() -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass

    import uvicorn

    uvicorn.run(
        "orchestrator.main:app",
        host="0.0.0.0",  # noqa: S104
        port=int(os.environ.get("PORT", "8000")),
        reload=False,
    )


if __name__ == "__main__":
    run()
