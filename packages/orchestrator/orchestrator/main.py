"""The Chair — orchestrator service (Phase 1 MVP).

Phase 1 capability:
- POST /api/pitches : accept pitch text, call Vera's assess_pitch over A2A,
  return the assessment + debate metadata.
- GET  /api/debates/{id} : in-memory snapshot.
- GET  /health : liveness.

Phases 3+ replace the in-memory store with Postgres, fan out to all 5
investors, and add the SSE event stream. The route surface is shaped to
absorb those additions without changes to existing endpoints.
"""

from __future__ import annotations

import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from sharkhouse_core.a2a_client import InvestorCallError, call_investor_skill
from sharkhouse_core.budgets import GlobalConcurrency
from sharkhouse_core.settings import get_settings

logger = logging.getLogger(__name__)

# ------------ in-memory store (Phase 3 swaps this for Postgres) ------------

_DEBATES: dict[str, dict[str, Any]] = {}
_HTTP_CLIENT: httpx.AsyncClient | None = None
_CONCURRENCY: GlobalConcurrency | None = None


# ------------ models ------------


class SubmitPitchRequest(BaseModel):
    pitch: str = Field(..., min_length=200, max_length=5000)
    title: str | None = Field(default=None, max_length=200)


class SubmitPitchResponse(BaseModel):
    debate_id: str
    status: str
    assessments: dict[str, Any]


class DebateSnapshot(BaseModel):
    debate_id: str
    pitch_title: str | None
    status: str
    created_at: str
    completed_at: str | None
    assessments: dict[str, Any]


# ------------ lifecycle ------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _HTTP_CLIENT, _CONCURRENCY
    settings = get_settings()
    _HTTP_CLIENT = httpx.AsyncClient(timeout=60.0)
    _CONCURRENCY = GlobalConcurrency(limit=settings.max_concurrent_debates)
    logger.info(
        "orchestrator up investors=%s",
        list(settings.all_investor_urls()),
    )
    try:
        yield
    finally:
        if _HTTP_CLIENT is not None:
            await _HTTP_CLIENT.aclose()


app = FastAPI(title="sharkhouse-orchestrator", version="0.1.0", lifespan=lifespan)


# ------------ routes ------------


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "orchestrator"}


@app.post("/api/pitches", response_model=SubmitPitchResponse)
async def submit_pitch(req: SubmitPitchRequest) -> SubmitPitchResponse:
    """Phase 1: call Vera only. Phases 3+ fan out to all 5 investors."""
    settings = get_settings()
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
    }
    _DEBATES[debate_id] = record

    try:
        try:
            assessment = await call_investor_skill(
                investor_id="vera",
                skill="assess_pitch",
                payload={"pitch": req.pitch},
                debate_id=debate_id,
                http_client=_HTTP_CLIENT,
                timeout=settings.per_phase_timeout_seconds,
            )
        except InvestorCallError as exc:
            logger.warning("vera call failed debate=%s err=%s", debate_id, exc)
            record["status"] = "failed"
            record["completed_at"] = datetime.now(UTC).isoformat()
            record["error"] = str(exc)
            raise HTTPException(502, f"investor call failed: {exc}") from exc

        record["assessments"]["vera"] = assessment
        record["status"] = "completed"
        record["completed_at"] = datetime.now(UTC).isoformat()
        return SubmitPitchResponse(
            debate_id=debate_id,
            status=record["status"],
            assessments=record["assessments"],
        )
    finally:
        if _CONCURRENCY is not None:
            _CONCURRENCY.release(debate_id)


@app.get("/api/debates/{debate_id}", response_model=DebateSnapshot)
def get_debate(debate_id: str) -> DebateSnapshot:
    record = _DEBATES.get(debate_id)
    if record is None:
        raise HTTPException(404, "debate not found")
    return DebateSnapshot(**record)


# ------------ entrypoint ------------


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
