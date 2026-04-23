"""Peer-to-peer A2A glue for investors.

Two responsibilities:

1. ``discover_peers()`` — at boot, fetch the agent cards of the OTHER four
   investors from their ``/.well-known/agent-card.json`` URLs. Cache the
   parsed cards so peer calls don't pay for re-discovery on each turn.
2. ``call_peer_skill()`` — make an A2A call to another investor by id,
   returning the parsed JSON artifact (or a structured error). Wraps the
   shared ``sharkhouse_core.a2a_client.call_investor_skill`` so investor
   code stays narrow.

Per spec §4.4 this is "real" discovery: each investor pulls peer cards
from the published well-known URL on boot, not from a hardcoded URL list.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx
from a2a.client import A2ACardResolver
from sharkhouse_core.a2a_client import InvestorCallError, call_investor_skill
from sharkhouse_core.settings import InvestorIdName, get_settings

logger = logging.getLogger(__name__)

ALL_INVESTORS: tuple[InvestorIdName, ...] = ("vera", "hiro", "mira", "derek", "priya")

_PEER_CARDS: dict[str, Any] = {}
_DISCOVERY_LOCK = asyncio.Lock()


async def discover_peers(my_investor_id: InvestorIdName, *, timeout: float = 10.0) -> dict[str, Any]:
    """Fetch the agent cards of every other investor and cache them.

    Idempotent — repeat calls return the cached set without refetching
    until ``reset_peers()`` is invoked. Failures during discovery are
    logged but do NOT raise; the affected peer is simply omitted from
    the cache (graceful degradation per spec §3.4).
    """
    async with _DISCOVERY_LOCK:
        if _PEER_CARDS:
            return dict(_PEER_CARDS)

        settings = get_settings()
        urls = settings.all_investor_urls()
        peer_urls = {inv: url for inv, url in urls.items() if inv != my_investor_id}

        async def _fetch_one(inv: str, url: str) -> tuple[str, Any | None]:
            try:
                async with httpx.AsyncClient(timeout=timeout) as http:
                    resolver = A2ACardResolver(httpx_client=http, base_url=url)
                    card = await resolver.get_agent_card()
                    return inv, card
            except Exception as exc:
                logger.warning("peer discovery failed inv=%s url=%s err=%s", inv, url, exc)
                return inv, None

        results = await asyncio.gather(*(_fetch_one(inv, u) for inv, u in peer_urls.items()))
        for inv, card in results:
            if card is not None:
                _PEER_CARDS[inv] = card
                logger.info("discovered peer inv=%s skills=%d", inv, len(card.skills))
        return dict(_PEER_CARDS)


def reset_peers() -> None:
    _PEER_CARDS.clear()


async def call_peer_skill(
    *,
    other_id: InvestorIdName,
    skill: str,
    payload: dict[str, Any],
    debate_id: str,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Call a skill on another investor. Same envelope contract as
    sharkhouse_core.a2a_client.call_investor_skill — the wrapper exists
    so peer-side code can read ``call_peer_skill`` and reason about the
    flow without thinking about whether they're a Chair-side or
    investor-side caller.

    Returns the parsed artifact dict, OR ``{"error": ..., "summary": ...}``
    on failure (never raises). The investor's executor decides whether
    to halt the loop on error.
    """
    try:
        return await call_investor_skill(
            investor_id=other_id,
            skill=skill,
            payload=payload,
            debate_id=debate_id,
            http_client=None,
            timeout=timeout,
        )
    except InvestorCallError as exc:
        logger.warning("peer call failed peer=%s skill=%s err=%s", other_id, skill, exc)
        return {
            "error": "peer_call_failed",
            "peer": other_id,
            "skill": skill,
            "summary": f"Peer {other_id} did not respond on {skill}: {exc}",
        }


__all__ = ["ALL_INVESTORS", "call_peer_skill", "discover_peers", "reset_peers"]
