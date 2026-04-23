"""Pydantic contracts for debate artifacts and events.

These are the wire types exchanged between The Chair, the five investor agents,
and the frontend. Versioned implicitly via the parent package version.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, model_validator

InvestorId = Literal["vera", "hiro", "mira", "derek", "priya"]
Position = Literal["invest", "pass", "revise"]
Phase = Literal["opening", "peer_debate", "closing", "verdict"]
EventType = Literal["task_started", "task_completed", "task_failed"]
PositionChange = Literal["hold", "soften", "harden", "flip"]


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


class InvestorAssessment(BaseModel):
    """Phase 1 opening assessment from a single investor."""

    investor_id: InvestorId
    position: Position
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    top_concerns: Annotated[list[str], Field(min_length=2, max_length=5)]
    top_strengths: Annotated[list[str], Field(min_length=2, max_length=5)]
    reasoning: Annotated[str, Field(min_length=150, max_length=2500)]


class InvestorChallenge(BaseModel):
    """A direct attack on another investor's stated position (Phase 2)."""

    challenger_id: InvestorId
    target_id: InvestorId
    attack_points: Annotated[list[str], Field(min_length=1, max_length=3)]
    narrative: Annotated[str, Field(min_length=80, max_length=1500)]

    @model_validator(mode="after")
    def _no_self_challenge(self) -> InvestorChallenge:
        if self.challenger_id == self.target_id:
            raise ValueError("challenger_id must differ from target_id")
        return self


class InvestorResponse(BaseModel):
    """Reply to an incoming challenge or response (Phase 2)."""

    responder_id: InvestorId
    responding_to: InvestorId
    turn_number: Annotated[int, Field(ge=1, le=4)]
    position_change: PositionChange
    narrative: Annotated[str, Field(min_length=80, max_length=1500)]

    @model_validator(mode="after")
    def _no_self_response(self) -> InvestorResponse:
        if self.responder_id == self.responding_to:
            raise ValueError("responder_id must differ from responding_to")
        return self


class ClosingStatement(BaseModel):
    """Phase 3 final position from a single investor."""

    investor_id: InvestorId
    final_position: Position
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    final_confidence_delta: Annotated[float, Field(ge=-1.0, le=1.0)]
    narrative: Annotated[str, Field(min_length=60, max_length=1000)]


class Verdict(BaseModel):
    """Phase 4 synthesis from The Chair."""

    verdict: Position
    consensus_strength: Annotated[float, Field(ge=0.0, le=1.0)]
    summary: Annotated[str, Field(min_length=150, max_length=2500)]
    per_investor: Annotated[list[ClosingStatement], Field(min_length=1, max_length=5)]
    notable_moments: Annotated[list[str], Field(min_length=2, max_length=4)]
    shareable_headline: Annotated[str, Field(min_length=10, max_length=120)]


class DebateEvent(BaseModel):
    """Notification emitted by an investor (or the Chair) to the orchestrator's
    /api/debates/{id}/events webhook.
    """

    debate_id: str
    sequence: Annotated[int, Field(ge=0)]
    phase: Phase
    event_type: EventType
    speaker_id: str
    target_id: str | None = None
    artifact: dict[str, Any] | None = None
    turn_number: int | None = Field(default=None, ge=1, le=4)
    timestamp: str = Field(default_factory=_utcnow_iso)


__all__ = [
    "ClosingStatement",
    "DebateEvent",
    "EventType",
    "InvestorAssessment",
    "InvestorChallenge",
    "InvestorId",
    "InvestorResponse",
    "Phase",
    "Position",
    "PositionChange",
    "Verdict",
]
