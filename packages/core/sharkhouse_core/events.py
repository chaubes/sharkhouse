"""Investor-side helper for posting debate_event notifications back to
the orchestrator's webhook.

Per spec §4.5, every peer-debate A2A call emits a debate_event after
completion so the Chair can fan it out via SSE. The post is best-effort:
failures are logged but never crash the investor (spec §3.4 graceful
degradation).
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from .settings import get_settings

logger = logging.getLogger(__name__)

EVENTS_PATH = "/api/debates/{debate_id}/events"


async def post_debate_event(
    *,
    debate_id: str,
    event: dict[str, Any],
    timeout: float = 5.0,
) -> bool:
    """Post one debate_event to the orchestrator. Returns True on success.

    The bearer token (A2A_BEARER_TOKEN) is sent in the Authorization
    header; the orchestrator validates it against its own setting.
    """
    settings = get_settings()
    url = settings.orchestrator_url.rstrip("/") + EVENTS_PATH.format(debate_id=debate_id)
    headers = {
        "Authorization": f"Bearer {settings.a2a_bearer_token.get_secret_value()}",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as http:
            r = await http.post(url, json=event, headers=headers)
            if r.status_code >= 400:
                logger.warning(
                    "debate_event rejected status=%d body=%s",
                    r.status_code,
                    r.text[:200],
                )
                return False
            return True
    except httpx.HTTPError as exc:
        logger.warning("debate_event post failed debate=%s err=%s", debate_id, exc)
        return False


__all__ = ["post_debate_event"]
