"""The Chair — orchestrator service.

Phase 4 capability:
- POST /api/pitches            : run a full debate (Phases 1-4) and return
                                  a snapshot.
- GET  /api/debates/{id}       : in-memory snapshot.
- POST /api/debates/{id}/events : webhook investors POST debate_event
                                   notifications to during peer turns.
                                   Bearer-auth via A2A_BEARER_TOKEN.
- GET  /health                 : liveness.

Phase 5 will replace the in-memory store with Postgres and add the SSE
event stream.
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, get_args

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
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

from .chair import (
    pick_divergent_pairs,
    run_closing_statements,
    run_peer_debates,
    synthesize_verdict,
)

logger = logging.getLogger(__name__)

INVESTORS: tuple[InvestorIdName, ...] = get_args(InvestorIdName)

# ---- in-memory store (Phase 5 swaps for Postgres) ----
_DEBATES: dict[str, dict[str, Any]] = {}
_HTTP_CLIENT: httpx.AsyncClient | None = None
_CONCURRENCY: GlobalConcurrency | None = None
_CHAIR_LLM: StructuredLLM | None = None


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
    global _HTTP_CLIENT, _CONCURRENCY, _CHAIR_LLM
    settings = get_settings()
    _HTTP_CLIENT = httpx.AsyncClient(timeout=60.0)
    _CONCURRENCY = GlobalConcurrency(limit=settings.max_concurrent_debates)
    _CHAIR_LLM = StructuredLLM.for_chair(settings)
    logger.info(
        "orchestrator up investors=%s chair_model=%s",
        list(settings.all_investor_urls()), settings.chair_model,
    )
    try:
        yield
    finally:
        if _HTTP_CLIENT is not None:
            await _HTTP_CLIENT.aclose()


app = FastAPI(title="sharkhouse-orchestrator", version="0.6.0", lifespan=lifespan)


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

    Bearer auth via A2A_BEARER_TOKEN. Records the event into the in-memory
    debate record. Phase 5 will fan these out via SSE to a connected UI.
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


@app.post("/api/pitches", response_model=SubmitPitchResponse)
async def submit_pitch(req: SubmitPitchRequest) -> SubmitPitchResponse:
    """Run a full 4-phase debate.

    Two-phase submit flow (spec §6.3 PII handling):
    - First call runs input guardrails. If PII is detected, returns 422
      with the redacted version + a `needs_pii_confirmation` payload.
      The frontend shows the redaction and asks the user to re-submit
      with confirmed_redacted=true.
    - Injection / size / moderation rejections return 400 with reasons.

    Phase 1: parallel opening assessments from all 5 investors.
    Phase 2: pick most-divergent pairs, sequentially run initiate_debate
             on each. Investors talk peer-to-peer; Chair only observes
             via the debate_event webhook.
    Phase 3: parallel closing statements with full transcript injected.
    Phase 4: Chair-internal LLM synthesis -> Verdict.
    """
    settings = get_settings()

    # ----- Input guardrails (run BEFORE allocating a debate_id) -----
    # If the user already confirmed a redacted version we still re-run
    # everything except the PII gate (defence-in-depth in case the
    # confirmed text gained new PII or injection markers via edits).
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

    # The Chair's verdict synthesis call needs a bigger per-call cap than
    # investors do (it summarises 5 closings + peer turns). Per-debate
    # cap and peer/turn caps stay the same.
    env_limits = BudgetLimits.from_env()
    chair_budget = DebateBudget(
        debate_id=debate_id,
        limits=BudgetLimits(
            **{**env_limits.__dict__, "max_output_tokens_per_call": 1500},
        ),
    )

    try:
        # ----- Phase 1: opening assessments (parallel) -----
        logger.info("phase1 start debate=%s", debate_id)
        results = await asyncio.gather(
            *(
                _call_investor_assess(inv, req.pitch, debate_id, settings.per_phase_timeout_seconds)
                for inv in INVESTORS
            )
        )
        record["assessments"] = dict(results)
        produced = sum(
            1 for v in record["assessments"].values()
            if isinstance(v, dict) and v.get("investor_id") in INVESTORS
        )
        if produced == 0:
            record["status"] = "failed"
            record["completed_at"] = datetime.now(UTC).isoformat()
            return _build_response(record)

        # ----- Phase 2: peer debates (sequential pairs) -----
        pairs = pick_divergent_pairs(
            record["assessments"], max_pairs=settings.max_peer_pairs_per_debate,
        )
        logger.info("phase2 pairs=%s", pairs)
        if pairs:
            pair_results = await run_peer_debates(
                debate_id=debate_id,
                pitch=req.pitch,
                assessments=record["assessments"],
                pairs=pairs,
                timeout=settings.per_phase_timeout_seconds * 4,
            )
            # Flatten transcripts across pairs into a single ordered list
            # (each turn already has its own metadata so they're self-describing).
            for pair_result in pair_results:
                if isinstance(pair_result, dict) and pair_result.get("transcript"):
                    record["peer_debate_turns"].extend(pair_result["transcript"])
            record["pair_results"] = pair_results

        # ----- Phase 3: closing statements (parallel) -----
        logger.info("phase3 start debate=%s", debate_id)
        record["closings"] = await run_closing_statements(
            debate_id=debate_id,
            pitch=req.pitch,
            assessments=record["assessments"],
            peer_debate_turns=record["peer_debate_turns"],
            timeout=settings.per_phase_timeout_seconds,
        )

        # ----- Phase 4: Chair verdict synthesis -----
        logger.info("phase4 start debate=%s", debate_id)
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
        except (BudgetExceeded, Exception) as exc:  # noqa: BLE001
            logger.exception("verdict synthesis failed debate=%s", debate_id)
            record["verdict"] = {"status": "failed", "error": str(exc)}

        record["status"] = "completed"
        record["completed_at"] = datetime.now(UTC).isoformat()
        return _build_response(record)
    finally:
        if _CONCURRENCY is not None:
            _CONCURRENCY.release(debate_id)


@app.get("/api/debates/{debate_id}", response_model=DebateSnapshot)
def get_debate(debate_id: str) -> DebateSnapshot:
    record = _DEBATES.get(debate_id)
    if record is None:
        raise HTTPException(404, "debate not found")
    return DebateSnapshot(**{k: v for k, v in record.items() if k in DebateSnapshot.model_fields})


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
