"""Hard-cap budget enforcement for a single debate.

Every limit listed in spec §6.2 lives here. The orchestrator constructs one
``DebateBudget`` per debate and calls ``check_and_consume`` (or one of the
typed helpers) before every A2A call, tool call, or token-spending operation.

Breach raises ``BudgetExceeded`` — callers translate that into a graceful
debate termination, never an exception bubbling to the user.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from threading import RLock
from typing import Any, Literal

BudgetKind = Literal[
    "peer_turns_per_pair",
    "peer_pairs_per_debate",
    "a2a_calls_per_debate",
    "output_tokens_per_call",
    "output_tokens_per_debate",
    "tool_calls_per_investor",
    "wall_clock_seconds",
    "phase_timeout_seconds",
]


class BudgetExceeded(Exception):  # noqa: N818 — name reads better than BudgetExceededError
    """Raised when a debate-scoped budget would be breached."""

    def __init__(self, kind: BudgetKind, limit: int | float, attempted: int | float, detail: str = "") -> None:
        self.kind = kind
        self.limit = limit
        self.attempted = attempted
        self.detail = detail
        msg = f"budget '{kind}' exceeded: attempted={attempted}, limit={limit}"
        if detail:
            msg = f"{msg} ({detail})"
        super().__init__(msg)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"env var {name} must be an int, got {raw!r}") from exc


@dataclass(frozen=True)
class BudgetLimits:
    """Immutable per-debate limits. Loaded from env or constructed in tests."""

    max_peer_turns_per_pair: int = 4
    max_peer_pairs_per_debate: int = 2
    max_a2a_calls_per_debate: int = 20
    max_output_tokens_per_call: int = 500
    max_output_tokens_per_debate: int = 15_000
    max_tool_calls_per_investor: int = 5
    max_debate_duration_seconds: int = 180
    per_phase_timeout_seconds: int = 30

    @classmethod
    def from_env(cls) -> BudgetLimits:
        return cls(
            max_peer_turns_per_pair=_env_int("SHARKHOUSE_MAX_PEER_TURNS_PER_PAIR", 4),
            max_peer_pairs_per_debate=_env_int("SHARKHOUSE_MAX_PEER_PAIRS_PER_DEBATE", 2),
            max_a2a_calls_per_debate=_env_int("SHARKHOUSE_MAX_A2A_CALLS_PER_DEBATE", 20),
            max_output_tokens_per_call=_env_int("SHARKHOUSE_MAX_OUTPUT_TOKENS_PER_CALL", 500),
            max_output_tokens_per_debate=_env_int("SHARKHOUSE_MAX_OUTPUT_TOKENS_PER_DEBATE", 15_000),
            max_tool_calls_per_investor=_env_int("SHARKHOUSE_MAX_TOOL_CALLS_PER_INVESTOR", 5),
            max_debate_duration_seconds=_env_int("SHARKHOUSE_MAX_DEBATE_DURATION_SECONDS", 180),
            per_phase_timeout_seconds=_env_int("SHARKHOUSE_PER_PHASE_TIMEOUT_SECONDS", 30),
        )


@dataclass
class _Usage:
    """Mutable counters mirroring BudgetLimits."""

    peer_turns_per_pair: dict[tuple[str, str], int] = field(default_factory=dict)
    peer_pairs_used: int = 0
    a2a_calls_used: int = 0
    output_tokens_used: int = 0
    tool_calls_per_investor: dict[str, int] = field(default_factory=dict)
    started_monotonic: float = field(default_factory=time.monotonic)


class DebateBudget:
    """Single-debate budget tracker. Thread-safe (uses an RLock).

    Construct one per debate; pass through every call path that consumes a
    budgeted resource. Each ``check_and_consume_*`` method atomically validates
    the request and increments the counter on success.
    """

    def __init__(self, debate_id: str, limits: BudgetLimits | None = None) -> None:
        self.debate_id = debate_id
        self.limits = limits or BudgetLimits.from_env()
        self._usage = _Usage()
        self._lock = RLock()

    def check_and_consume_a2a_call(self) -> None:
        """Reserve one A2A call (any phase, any caller)."""
        with self._lock:
            self._guard_wall_clock()
            attempted = self._usage.a2a_calls_used + 1
            if attempted > self.limits.max_a2a_calls_per_debate:
                raise BudgetExceeded(
                    "a2a_calls_per_debate",
                    self.limits.max_a2a_calls_per_debate,
                    attempted,
                )
            self._usage.a2a_calls_used = attempted

    def check_and_consume_peer_turn(self, initiator: str, target: str) -> None:
        """Reserve one peer-debate turn for a directed (initiator, target) pair.

        Pair is order-insensitive: (vera, derek) and (derek, vera) share counters.
        Also implicitly registers the pair if it's new and validates the per-debate
        pair cap.
        """
        with self._lock:
            self._guard_wall_clock()
            pair = self._normalize_pair(initiator, target)
            if pair not in self._usage.peer_turns_per_pair:
                if self._usage.peer_pairs_used + 1 > self.limits.max_peer_pairs_per_debate:
                    raise BudgetExceeded(
                        "peer_pairs_per_debate",
                        self.limits.max_peer_pairs_per_debate,
                        self._usage.peer_pairs_used + 1,
                        detail=f"new pair={pair}",
                    )
                self._usage.peer_pairs_used += 1
                self._usage.peer_turns_per_pair[pair] = 0

            attempted_turn = self._usage.peer_turns_per_pair[pair] + 1
            if attempted_turn > self.limits.max_peer_turns_per_pair:
                raise BudgetExceeded(
                    "peer_turns_per_pair",
                    self.limits.max_peer_turns_per_pair,
                    attempted_turn,
                    detail=f"pair={pair}",
                )
            self._usage.peer_turns_per_pair[pair] = attempted_turn

    def check_and_consume_output_tokens(self, tokens: int) -> None:
        """Reserve ``tokens`` of output budget. Validates per-call AND per-debate.

        Per-call cap should also be passed as ``max_tokens`` to the LLM provider
        as defence-in-depth — this check protects against drift in that param.
        """
        if tokens < 0:
            raise ValueError("tokens must be non-negative")
        with self._lock:
            self._guard_wall_clock()
            if tokens > self.limits.max_output_tokens_per_call:
                raise BudgetExceeded(
                    "output_tokens_per_call",
                    self.limits.max_output_tokens_per_call,
                    tokens,
                )
            attempted_total = self._usage.output_tokens_used + tokens
            if attempted_total > self.limits.max_output_tokens_per_debate:
                raise BudgetExceeded(
                    "output_tokens_per_debate",
                    self.limits.max_output_tokens_per_debate,
                    attempted_total,
                )
            self._usage.output_tokens_used = attempted_total

    def check_and_consume_tool_call(self, investor_id: str) -> None:
        """Reserve one MCP tool call for ``investor_id``."""
        with self._lock:
            self._guard_wall_clock()
            current = self._usage.tool_calls_per_investor.get(investor_id, 0)
            attempted = current + 1
            if attempted > self.limits.max_tool_calls_per_investor:
                raise BudgetExceeded(
                    "tool_calls_per_investor",
                    self.limits.max_tool_calls_per_investor,
                    attempted,
                    detail=f"investor={investor_id}",
                )
            self._usage.tool_calls_per_investor[investor_id] = attempted

    def remaining_wall_clock_seconds(self) -> float:
        with self._lock:
            elapsed = time.monotonic() - self._usage.started_monotonic
            return max(0.0, self.limits.max_debate_duration_seconds - elapsed)

    def snapshot(self) -> dict[str, Any]:
        """Serializable snapshot for persistence/UI display."""
        with self._lock:
            elapsed = time.monotonic() - self._usage.started_monotonic
            return {
                "debate_id": self.debate_id,
                "limits": {
                    "max_peer_turns_per_pair": self.limits.max_peer_turns_per_pair,
                    "max_peer_pairs_per_debate": self.limits.max_peer_pairs_per_debate,
                    "max_a2a_calls_per_debate": self.limits.max_a2a_calls_per_debate,
                    "max_output_tokens_per_call": self.limits.max_output_tokens_per_call,
                    "max_output_tokens_per_debate": self.limits.max_output_tokens_per_debate,
                    "max_tool_calls_per_investor": self.limits.max_tool_calls_per_investor,
                    "max_debate_duration_seconds": self.limits.max_debate_duration_seconds,
                    "per_phase_timeout_seconds": self.limits.per_phase_timeout_seconds,
                },
                "usage": {
                    "a2a_calls_used": self._usage.a2a_calls_used,
                    "peer_pairs_used": self._usage.peer_pairs_used,
                    "peer_turns_per_pair": {
                        f"{a}|{b}": v for (a, b), v in self._usage.peer_turns_per_pair.items()
                    },
                    "output_tokens_used": self._usage.output_tokens_used,
                    "tool_calls_per_investor": dict(self._usage.tool_calls_per_investor),
                    "wall_clock_elapsed_seconds": round(elapsed, 3),
                },
            }

    def _guard_wall_clock(self) -> None:
        elapsed = time.monotonic() - self._usage.started_monotonic
        if elapsed > self.limits.max_debate_duration_seconds:
            raise BudgetExceeded(
                "wall_clock_seconds",
                self.limits.max_debate_duration_seconds,
                round(elapsed, 3),
            )

    @staticmethod
    def _normalize_pair(a: str, b: str) -> tuple[str, str]:
        return (a, b) if a <= b else (b, a)


class GlobalConcurrency:
    """Process-wide cap on concurrent active debates (spec §6.2)."""

    def __init__(self, limit: int | None = None) -> None:
        self._limit = limit if limit is not None else _env_int("SHARKHOUSE_MAX_CONCURRENT_DEBATES", 8)
        self._active: set[str] = set()
        self._lock = RLock()

    def try_acquire(self, debate_id: str) -> bool:
        with self._lock:
            if len(self._active) >= self._limit:
                return False
            self._active.add(debate_id)
            return True

    def release(self, debate_id: str) -> None:
        with self._lock:
            self._active.discard(debate_id)

    @property
    def active_count(self) -> int:
        with self._lock:
            return len(self._active)

    @property
    def limit(self) -> int:
        return self._limit


__all__ = [
    "BudgetExceeded",
    "BudgetKind",
    "BudgetLimits",
    "DebateBudget",
    "GlobalConcurrency",
]
