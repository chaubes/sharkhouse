"""Thin internal wrapper around a2a-sdk's client surface.

Two reasons this lives here rather than at the call site:

1. **API stability.** The a2a-sdk public client API is young; if it churns,
   we update one file. Persona code just calls ``call_investor_skill``.
2. **Identity ergonomics.** Translates the ``InvestorIdName`` → URL lookup
   from settings, so callers pass ``"vera"`` not a raw URL.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
from a2a.client import A2ACardResolver, ClientConfig, ClientFactory
from a2a.helpers import get_artifact_text, new_text_message
from a2a.types import Role, SendMessageRequest

from .settings import InvestorIdName, get_settings

logger = logging.getLogger(__name__)


class InvestorCallError(Exception):
    """Raised when an investor A2A call fails (transport or remote error)."""


async def call_investor_skill(
    *,
    investor_id: InvestorIdName,
    skill: str,
    payload: dict[str, Any],
    debate_id: str,
    http_client: httpx.AsyncClient | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Call a skill on an investor agent and return the parsed artifact JSON.

    Args:
        investor_id: which investor to call (resolves URL from settings)
        skill: skill ID as declared in the agent card (e.g. "assess_pitch")
        payload: skill-specific payload (e.g. {"pitch": "..."}); merged with
            ``skill`` and ``debate_id`` to form the wire envelope.
        debate_id: shared across every call in a debate — propagated so the
            investor can tag its budget/event correctly.
        http_client: optional shared httpx client (lets the orchestrator
            reuse connections across many investor calls).
        timeout: per-call timeout in seconds.

    Returns:
        The decoded JSON artifact, e.g. an InvestorAssessment dict.
    """
    settings = get_settings()
    base_url = settings.investor_url(investor_id)
    envelope = {**payload, "skill": skill, "debate_id": debate_id}

    # Distributed tracing: if the caller is inside a LangSmith @traceable
    # block, attach the current run's headers so the investor's executor
    # can link its trace as a child. The headers look like
    # {"langsmith-trace": "...", "baggage": "..."}. Skipped when tracing
    # is disabled or no parent run is active.
    try:
        from langsmith.run_helpers import get_current_run_tree

        rt = get_current_run_tree()
        if rt is not None:
            headers = rt.to_headers()
            if headers:
                envelope["_trace_headers"] = headers
    except Exception:  # noqa: BLE001
        # Tracing is best-effort. Never let a tracing failure break A2A.
        pass

    own_client = http_client is None
    http = http_client or httpx.AsyncClient(timeout=timeout)

    try:
        resolver = A2ACardResolver(httpx_client=http, base_url=base_url)
        card = await resolver.get_agent_card()

        skill_ids = {s.id for s in card.skills}
        if skill not in skill_ids:
            raise InvestorCallError(
                f"investor {investor_id!r} does not declare skill {skill!r} "
                f"(declared: {sorted(skill_ids)})"
            )

        msg = new_text_message(text=json.dumps(envelope), role=Role.ROLE_USER)
        request = SendMessageRequest(message=msg)
        config = ClientConfig(httpx_client=http, streaming=False)
        client = factory_create(config, card)

        try:
            async for response in client.send_message(request):
                artifact = _extract_first_artifact_json(response)
                if artifact is not None:
                    logger.info(
                        "investor call ok investor=%s skill=%s debate=%s",
                        investor_id, skill, debate_id,
                    )
                    return artifact

                # task may have failed; check state
                task = getattr(response, "task", None)
                if task is not None and task.status:
                    state = task.status.state
                    # 5 = TASK_STATE_FAILED in a2a_pb2; check via name
                    state_name = _state_name(state)
                    if state_name in {"TASK_STATE_FAILED", "TASK_STATE_REJECTED"}:
                        msg_text = (
                            getattr(task.status, "message", None) or "no detail"
                        )
                        raise InvestorCallError(
                            f"investor {investor_id} task ended {state_name}: {msg_text}"
                        )
        finally:
            await client.close()

        raise InvestorCallError(
            f"investor {investor_id} returned no artifact for skill {skill}"
        )
    finally:
        if own_client:
            await http.aclose()


def factory_create(config: ClientConfig, card: object) -> Any:
    """Indirection point for the SDK's client factory — kept callable so
    tests can monkey-patch a fake."""
    factory = ClientFactory(config)
    return factory.create(card)  # type: ignore[arg-type]


def _extract_first_artifact_json(response: object) -> dict[str, Any] | None:
    task = getattr(response, "task", None)
    if task is None or not getattr(task, "artifacts", None):
        return None
    for art in task.artifacts:
        text = get_artifact_text(art) or ""
        if text.strip():
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed
    return None


def _state_name(state: object) -> str:
    """TaskState is a protobuf enum — turn the int into a readable name."""
    try:
        from a2a.types.a2a_pb2 import TaskState

        return TaskState.Name(state)  # type: ignore[no-any-return]
    except Exception:  # pragma: no cover — fallback for stub environments
        return str(state)


__all__ = ["InvestorCallError", "call_investor_skill"]
