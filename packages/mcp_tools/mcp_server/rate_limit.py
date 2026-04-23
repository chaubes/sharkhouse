"""Server-side rate limiting per (debate_id, investor_id, tool_name).

Enforced inside the MCP server, never via prompts (spec §5.2). Limits live
in env vars sourced from sharkhouse_core.settings.

Hard ceilings per spec §5:
- web_search           : 2 calls per investor per debate
- unit_economics_check : 3 calls per investor per debate
- tam_sanity_check     : 2 calls per investor per debate
- comparables_lookup   : 2 calls per investor per debate

In v1 storage is in-memory in the MCP server process. Phase 5 swaps for
Redis if we ever scale past one MCP server replica.
"""

from __future__ import annotations

import logging
from threading import RLock

logger = logging.getLogger(__name__)

# Per spec §5 — fixed ceilings, NOT env-overridable except via the
# debate-wide max_tool_calls_per_investor cap which is a separate ceiling.
TOOL_LIMITS: dict[str, int] = {
    "web_search": 2,
    "unit_economics_check": 3,
    "tam_sanity_check": 2,
    "comparables_lookup": 2,
}


class ToolRateLimitExceeded(Exception):  # noqa: N818 — name reads better than ToolRateLimitExceededError
    """Raised when a tool call would exceed the per-debate-per-investor limit."""

    def __init__(self, tool: str, investor_id: str, limit: int, attempted: int) -> None:
        self.tool = tool
        self.investor_id = investor_id
        self.limit = limit
        self.attempted = attempted
        super().__init__(
            f"rate_limit_exceeded: tool={tool} investor={investor_id} "
            f"attempted={attempted} limit={limit}"
        )


class _RateLimiter:
    """In-memory counter keyed on (debate_id, investor_id, tool_name)."""

    def __init__(self) -> None:
        self._counts: dict[tuple[str, str, str], int] = {}
        self._lock = RLock()

    def check_and_consume(self, debate_id: str, investor_id: str, tool: str) -> None:
        limit = TOOL_LIMITS.get(tool)
        if limit is None:
            # Unknown tool — let the call through; the registry will catch it.
            return
        key = (debate_id, investor_id, tool)
        with self._lock:
            current = self._counts.get(key, 0)
            attempted = current + 1
            if attempted > limit:
                raise ToolRateLimitExceeded(tool, investor_id, limit, attempted)
            self._counts[key] = attempted

    def reset_debate(self, debate_id: str) -> None:
        """Phase 3+ orchestrator can call this when a debate completes to free
        memory. v1 in-memory storage trims on its own when the process restarts."""
        with self._lock:
            for key in [k for k in self._counts if k[0] == debate_id]:
                del self._counts[key]

    def usage(self, debate_id: str) -> dict[tuple[str, str], int]:
        with self._lock:
            return {(inv, tool): count for (d, inv, tool), count in self._counts.items() if d == debate_id}


limiter = _RateLimiter()


__all__ = ["TOOL_LIMITS", "ToolRateLimitExceeded", "limiter"]
