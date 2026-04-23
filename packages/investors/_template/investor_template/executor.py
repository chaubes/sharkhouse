"""Generic A2A AgentExecutor for an investor persona.

Wire model:
- A client sends a Message whose text part is a JSON envelope:
    {"skill": "assess_pitch", "pitch": "...", "debate_id": "..."}
- The executor parses the envelope, dispatches to the named skill, calls
  the persona's prompt builder, runs the LLM with structured output, and
  publishes the resulting artifact (also JSON-encoded text) on the event
  queue.
- Unknown / unimplemented skills produce a TASK_STATE_FAILED with a clear
  reason — never a Python exception bubbling out of execute().

This file contains NO persona-specific logic. Persona = data, injected.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from a2a.helpers import (
    get_message_text,
    new_task_from_user_message,
    new_text_artifact,
)
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import TaskUpdater
from sharkhouse_core.budgets import BudgetExceeded, BudgetLimits, DebateBudget
from sharkhouse_core.llm import StructuredLLM, StructuredOutputError
from sharkhouse_core.models import (
    ClosingStatement,
    InvestorAssessment,
    InvestorChallenge,
    InvestorResponse,
)
from sharkhouse_core.settings import get_settings

from .persona import Persona

logger = logging.getLogger(__name__)

SKILL_ASSESS = "assess_pitch"
SKILL_CHALLENGE = "challenge"
SKILL_RESPOND = "respond"
SKILL_CLOSING = "closing_statement"

_SCHEMA_BY_SKILL = {
    SKILL_ASSESS: InvestorAssessment,
    SKILL_CHALLENGE: InvestorChallenge,
    SKILL_RESPOND: InvestorResponse,
    SKILL_CLOSING: ClosingStatement,
}


class InvestorExecutor(AgentExecutor):
    """Persona-driven implementation of the A2A AgentExecutor contract."""

    def __init__(self, persona: Persona, llm: StructuredLLM | None = None) -> None:
        self.persona = persona
        self._llm = llm or StructuredLLM.for_investor()

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        # Per the A2A SDK contract, the framework requires a Task event to be
        # enqueued before any TaskStatusUpdateEvent. If the request hasn't
        # already attached a Task, build one from the user message and enqueue
        # it first.
        if context.current_task is None and context.message is not None:
            task = new_task_from_user_message(context.message)
            await event_queue.enqueue_event(task)
            task_id = task.id
            context_id = task.context_id
        else:
            task_id = context.task_id
            context_id = context.context_id

        updater = TaskUpdater(event_queue, task_id=task_id, context_id=context_id)
        await updater.start_work()

        try:
            envelope = self._parse_envelope(context)
        except ValueError as exc:
            logger.warning("invalid envelope investor=%s err=%s", self.persona.investor_id, exc)
            await updater.failed(message=f"invalid envelope: {exc}")
            return

        skill = envelope.get("skill")
        if skill not in _SCHEMA_BY_SKILL:
            await updater.failed(message=f"unknown skill: {skill!r}")
            return

        # In Phase 1 we only run assess_pitch. Other skills return a
        # placeholder so the API surface is real but the persona loop is
        # bounded until Phase 4 implements them properly.
        if skill != SKILL_ASSESS:
            await updater.failed(
                message=f"skill {skill!r} not implemented in this build"
            )
            return

        prompt = self.persona.assess_pitch_prompt(envelope["pitch"])
        budget = self._budget_for(envelope)

        try:
            artifact_obj = await self._llm.complete(
                messages=[
                    {"role": "system", "content": self.persona.system_prompt},
                    {"role": "user", "content": prompt},
                ],
                schema=InvestorAssessment,
                budget=budget,
            )
        except BudgetExceeded as exc:
            logger.warning("budget exceeded investor=%s kind=%s", self.persona.investor_id, exc.kind)
            await updater.failed(message=f"budget_exceeded:{exc.kind}")
            return
        except StructuredOutputError as exc:
            logger.exception("structured output failed investor=%s", self.persona.investor_id)
            await updater.failed(message=f"structured_output_failed: {exc}")
            return

        artifact = new_text_artifact(
            name=f"{self.persona.investor_id}.{skill}",
            text=artifact_obj.model_dump_json(),
            description=f"{self.persona.display_name} — {skill} result",
        )
        await updater.add_artifact(artifact.parts, name=artifact.name)
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        # Stateless executor — nothing to roll back. Framework handles task
        # state transition.
        return None

    # ----- helpers -----

    def _parse_envelope(self, context: RequestContext) -> dict[str, Any]:
        if context.message is None:
            raise ValueError("no message in request context")
        text = get_message_text(context.message)
        if not text.strip():
            raise ValueError("empty message text")
        try:
            envelope = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"message is not valid JSON: {exc}") from exc
        if not isinstance(envelope, dict):
            raise ValueError("envelope must be a JSON object")
        if "skill" not in envelope:
            raise ValueError("envelope missing 'skill' field")
        if envelope.get("skill") == SKILL_ASSESS and "pitch" not in envelope:
            raise ValueError("assess_pitch envelope missing 'pitch' field")
        return envelope

    def _budget_for(self, envelope: dict[str, Any]) -> DebateBudget:
        """Build a DebateBudget for this single call.

        Phase 1: each A2A call gets its own ad-hoc budget. Phase 5 will plumb
        the orchestrator's per-debate budget through so multi-call totals are
        actually shared. For now, the per-CALL caps still bite correctly.
        """
        s = get_settings()
        return DebateBudget(
            debate_id=str(envelope.get("debate_id") or context_id_fallback(envelope)),
            limits=BudgetLimits(
                max_output_tokens_per_call=s.max_output_tokens_per_call,
                max_output_tokens_per_debate=s.max_output_tokens_per_debate,
                max_tool_calls_per_investor=s.max_tool_calls_per_investor,
                max_debate_duration_seconds=s.max_debate_duration_seconds,
                max_a2a_calls_per_debate=s.max_a2a_calls_per_debate,
                max_peer_pairs_per_debate=s.max_peer_pairs_per_debate,
                max_peer_turns_per_pair=s.max_peer_turns_per_pair,
                per_phase_timeout_seconds=s.per_phase_timeout_seconds,
            ),
        )


def context_id_fallback(envelope: dict[str, Any]) -> str:
    return f"adhoc-{envelope.get('skill', 'unknown')}"


__all__ = [
    "SKILL_ASSESS",
    "SKILL_CHALLENGE",
    "SKILL_CLOSING",
    "SKILL_RESPOND",
    "InvestorExecutor",
]
