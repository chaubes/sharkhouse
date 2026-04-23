"""Tests for Pydantic contracts."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from sharkhouse_core.models import (
    ClosingStatement,
    DebateEvent,
    InvestorAssessment,
    InvestorChallenge,
    InvestorResponse,
    Verdict,
)

REASONING_OK = "x" * 200
NARRATIVE_OK = "x" * 200
SUMMARY_OK = "x" * 200
CLOSING_NARRATIVE_OK = "x" * 100


def _closing(investor_id: str = "vera") -> ClosingStatement:
    return ClosingStatement(
        investor_id=investor_id,  # type: ignore[arg-type]
        final_position="invest",
        confidence=0.7,
        final_confidence_delta=0.1,
        narrative=CLOSING_NARRATIVE_OK,
    )


class TestInvestorAssessment:
    def test_valid_assessment(self) -> None:
        a = InvestorAssessment(
            investor_id="vera",
            position="invest",
            confidence=0.8,
            top_concerns=["weak moat", "vague TAM"],
            top_strengths=["sharp founder", "fast traction"],
            reasoning=REASONING_OK,
        )
        assert a.position == "invest"

    def test_confidence_clamped(self) -> None:
        with pytest.raises(ValidationError):
            InvestorAssessment(
                investor_id="vera",
                position="invest",
                confidence=1.5,
                top_concerns=["a", "b"],
                top_strengths=["a", "b"],
                reasoning=REASONING_OK,
            )

    def test_concerns_min_length(self) -> None:
        with pytest.raises(ValidationError):
            InvestorAssessment(
                investor_id="vera",
                position="invest",
                confidence=0.5,
                top_concerns=["only one"],
                top_strengths=["a", "b"],
                reasoning=REASONING_OK,
            )

    def test_invalid_investor_rejected(self) -> None:
        with pytest.raises(ValidationError):
            InvestorAssessment(
                investor_id="warren",  # type: ignore[arg-type]
                position="invest",
                confidence=0.5,
                top_concerns=["a", "b"],
                top_strengths=["a", "b"],
                reasoning=REASONING_OK,
            )


class TestInvestorChallenge:
    def test_valid(self) -> None:
        c = InvestorChallenge(
            challenger_id="vera",
            target_id="derek",
            attack_points=["TAM is fantasy"],
            narrative=NARRATIVE_OK,
        )
        assert c.target_id == "derek"

    def test_self_challenge_rejected(self) -> None:
        with pytest.raises(ValidationError, match="challenger_id"):
            InvestorChallenge(
                challenger_id="vera",
                target_id="vera",
                attack_points=["self"],
                narrative=NARRATIVE_OK,
            )


class TestInvestorResponse:
    def test_valid(self) -> None:
        r = InvestorResponse(
            responder_id="derek",
            responding_to="vera",
            turn_number=2,
            position_change="hold",
            narrative=NARRATIVE_OK,
        )
        assert r.position_change == "hold"

    def test_turn_capped_at_four(self) -> None:
        with pytest.raises(ValidationError):
            InvestorResponse(
                responder_id="derek",
                responding_to="vera",
                turn_number=5,
                position_change="hold",
                narrative=NARRATIVE_OK,
            )

    def test_self_response_rejected(self) -> None:
        with pytest.raises(ValidationError, match="responder_id"):
            InvestorResponse(
                responder_id="vera",
                responding_to="vera",
                turn_number=1,
                position_change="hold",
                narrative=NARRATIVE_OK,
            )


class TestVerdict:
    def test_valid(self) -> None:
        v = Verdict(
            verdict="revise",
            consensus_strength=0.4,
            summary=SUMMARY_OK,
            per_investor=[_closing("vera"), _closing("derek")],
            notable_moments=["Vera flipped on TAM", "Derek conceded on team"],
            shareable_headline="Three for, two against — call it a draw.",
        )
        assert v.verdict == "revise"

    def test_too_many_notable_moments_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Verdict(
                verdict="invest",
                consensus_strength=0.9,
                summary=SUMMARY_OK,
                per_investor=[_closing()],
                notable_moments=["a", "b", "c", "d", "e"],
                shareable_headline="x" * 30,
            )


class TestDebateEvent:
    def test_default_timestamp(self) -> None:
        e = DebateEvent(
            debate_id="abc",
            sequence=0,
            phase="opening",
            event_type="task_started",
            speaker_id="vera",
        )
        assert e.timestamp.endswith("+00:00")

    def test_turn_number_capped(self) -> None:
        with pytest.raises(ValidationError):
            DebateEvent(
                debate_id="abc",
                sequence=1,
                phase="peer_debate",
                event_type="task_completed",
                speaker_id="vera",
                target_id="derek",
                turn_number=99,
            )
