"""Every budget in spec §6.2 must trigger correctly. These tests are load-bearing."""

from __future__ import annotations

import time

import pytest
from sharkhouse_core.budgets import (
    BudgetExceeded,
    BudgetLimits,
    DebateBudget,
    GlobalConcurrency,
)


def _budget(**overrides: int) -> DebateBudget:
    limits = BudgetLimits(**{**BudgetLimits().__dict__, **overrides})
    return DebateBudget("test-debate", limits=limits)


class TestA2ACallCap:
    def test_within_limit_passes(self) -> None:
        b = _budget(max_a2a_calls_per_debate=3)
        for _ in range(3):
            b.check_and_consume_a2a_call()
        assert b.snapshot()["usage"]["a2a_calls_used"] == 3

    def test_breach_raises(self) -> None:
        b = _budget(max_a2a_calls_per_debate=2)
        b.check_and_consume_a2a_call()
        b.check_and_consume_a2a_call()
        with pytest.raises(BudgetExceeded) as exc:
            b.check_and_consume_a2a_call()
        assert exc.value.kind == "a2a_calls_per_debate"
        assert exc.value.attempted == 3


class TestPeerTurnCap:
    def test_four_turns_one_pair_ok(self) -> None:
        b = _budget(max_peer_turns_per_pair=4, max_peer_pairs_per_debate=1)
        for _ in range(4):
            b.check_and_consume_peer_turn("vera", "derek")
        snap = b.snapshot()
        assert snap["usage"]["peer_turns_per_pair"]["derek|vera"] == 4

    def test_fifth_turn_rejected(self) -> None:
        b = _budget(max_peer_turns_per_pair=4)
        for _ in range(4):
            b.check_and_consume_peer_turn("vera", "derek")
        with pytest.raises(BudgetExceeded) as exc:
            b.check_and_consume_peer_turn("vera", "derek")
        assert exc.value.kind == "peer_turns_per_pair"

    def test_pair_order_normalized(self) -> None:
        b = _budget(max_peer_turns_per_pair=2)
        b.check_and_consume_peer_turn("vera", "derek")
        b.check_and_consume_peer_turn("derek", "vera")
        with pytest.raises(BudgetExceeded):
            b.check_and_consume_peer_turn("vera", "derek")


class TestPeerPairCap:
    def test_third_pair_rejected(self) -> None:
        b = _budget(max_peer_pairs_per_debate=2, max_peer_turns_per_pair=4)
        b.check_and_consume_peer_turn("vera", "derek")
        b.check_and_consume_peer_turn("priya", "hiro")
        with pytest.raises(BudgetExceeded) as exc:
            b.check_and_consume_peer_turn("vera", "mira")
        assert exc.value.kind == "peer_pairs_per_debate"


class TestOutputTokenCaps:
    def test_per_call_cap(self) -> None:
        b = _budget(max_output_tokens_per_call=500)
        b.check_and_consume_output_tokens(500)
        with pytest.raises(BudgetExceeded) as exc:
            b.check_and_consume_output_tokens(501)
        assert exc.value.kind == "output_tokens_per_call"

    def test_per_debate_cap(self) -> None:
        b = _budget(max_output_tokens_per_call=500, max_output_tokens_per_debate=1000)
        b.check_and_consume_output_tokens(400)
        b.check_and_consume_output_tokens(500)
        with pytest.raises(BudgetExceeded) as exc:
            b.check_and_consume_output_tokens(200)
        assert exc.value.kind == "output_tokens_per_debate"

    def test_negative_tokens_rejected(self) -> None:
        b = _budget()
        with pytest.raises(ValueError):
            b.check_and_consume_output_tokens(-1)


class TestToolCallCap:
    def test_per_investor_isolated(self) -> None:
        b = _budget(max_tool_calls_per_investor=2)
        b.check_and_consume_tool_call("vera")
        b.check_and_consume_tool_call("vera")
        b.check_and_consume_tool_call("derek")  # different investor — own bucket
        with pytest.raises(BudgetExceeded) as exc:
            b.check_and_consume_tool_call("vera")
        assert exc.value.kind == "tool_calls_per_investor"
        assert "vera" in exc.value.detail


class TestWallClock:
    def test_breach_raises(self) -> None:
        b = _budget(max_debate_duration_seconds=0)
        # Force elapsed > 0
        time.sleep(0.01)
        with pytest.raises(BudgetExceeded) as exc:
            b.check_and_consume_a2a_call()
        assert exc.value.kind == "wall_clock_seconds"

    def test_remaining_decreases(self) -> None:
        b = _budget(max_debate_duration_seconds=1000)
        first = b.remaining_wall_clock_seconds()
        time.sleep(0.05)
        second = b.remaining_wall_clock_seconds()
        assert second < first


class TestSnapshot:
    def test_round_trip_shape(self) -> None:
        b = _budget()
        b.check_and_consume_a2a_call()
        b.check_and_consume_output_tokens(100)
        b.check_and_consume_tool_call("vera")
        b.check_and_consume_peer_turn("vera", "derek")
        snap = b.snapshot()
        assert snap["debate_id"] == "test-debate"
        assert snap["usage"]["a2a_calls_used"] == 1
        assert snap["usage"]["output_tokens_used"] == 100
        assert snap["usage"]["tool_calls_per_investor"]["vera"] == 1
        assert snap["usage"]["peer_turns_per_pair"]["derek|vera"] == 1


class TestGlobalConcurrency:
    def test_caps_at_limit(self) -> None:
        gc = GlobalConcurrency(limit=2)
        assert gc.try_acquire("a") is True
        assert gc.try_acquire("b") is True
        assert gc.try_acquire("c") is False
        gc.release("a")
        assert gc.try_acquire("c") is True

    def test_release_idempotent(self) -> None:
        gc = GlobalConcurrency(limit=1)
        gc.try_acquire("x")
        gc.release("x")
        gc.release("x")  # no-op
        assert gc.active_count == 0


class TestEnvOverrides:
    def test_from_env_reads(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SHARKHOUSE_MAX_PEER_TURNS_PER_PAIR", "1")
        monkeypatch.setenv("SHARKHOUSE_MAX_A2A_CALLS_PER_DEBATE", "3")
        limits = BudgetLimits.from_env()
        assert limits.max_peer_turns_per_pair == 1
        assert limits.max_a2a_calls_per_debate == 3

    def test_invalid_env_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SHARKHOUSE_MAX_A2A_CALLS_PER_DEBATE", "not-a-number")
        with pytest.raises(ValueError):
            BudgetLimits.from_env()
