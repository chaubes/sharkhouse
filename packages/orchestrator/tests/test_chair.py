"""Tests for Chair phase logic that doesn't need the full LLM stack."""

from __future__ import annotations

from orchestrator.chair import pick_divergent_pairs


def _a(inv: str, position: str, confidence: float) -> dict:
    return {
        "investor_id": inv,
        "position": position,
        "confidence": confidence,
        "top_concerns": ["a", "b"],
        "top_strengths": ["a", "b"],
        "reasoning": "x" * 200,
    }


class TestPickDivergentPairs:
    def test_picks_most_divergent(self) -> None:
        assessments = {
            "vera": _a("vera", "invest", 0.9),    # +0.9
            "hiro": _a("hiro", "pass", 0.8),      # -0.8
            "mira": _a("mira", "revise", 0.5),    # 0
            "derek": _a("derek", "pass", 0.9),    # -0.9
            "priya": _a("priya", "invest", 0.6),  # +0.6
        }
        pairs = pick_divergent_pairs(assessments, max_pairs=2)
        # Most divergent = vera(+0.9) vs derek(-0.9) = 1.8
        # Second = priya(+0.6) vs hiro(-0.8) = 1.4
        assert len(pairs) == 2
        flat = {p for pair in pairs for p in pair}
        assert {"vera", "derek"}.issubset(flat) or {"vera", "hiro"}.issubset(flat)
        # No investor in two pairs
        assert sum(p in pairs[0] for p in pairs[1]) == 0

    def test_initiator_is_more_confident(self) -> None:
        # Vera at +0.9, Derek at -0.5 => Vera initiates (higher abs)
        assessments = {
            "vera": _a("vera", "invest", 0.9),
            "derek": _a("derek", "pass", 0.5),
        }
        pairs = pick_divergent_pairs(assessments, max_pairs=1)
        assert pairs == [("vera", "derek")]

    def test_skips_withdrawn(self) -> None:
        assessments = {
            "vera": _a("vera", "invest", 0.9),
            "hiro": {"status": "withdrew", "error": "timeout"},
            "mira": _a("mira", "pass", 0.7),
        }
        pairs = pick_divergent_pairs(assessments, max_pairs=2)
        flat = {p for pair in pairs for p in pair}
        assert "hiro" not in flat
        assert {"vera", "mira"} == flat

    def test_max_pairs_zero(self) -> None:
        assessments = {
            "vera": _a("vera", "invest", 0.9),
            "derek": _a("derek", "pass", 0.9),
        }
        assert pick_divergent_pairs(assessments, max_pairs=0) == []

    def test_too_few_valid_returns_empty(self) -> None:
        assessments = {"vera": _a("vera", "invest", 0.9)}
        assert pick_divergent_pairs(assessments, max_pairs=2) == []
