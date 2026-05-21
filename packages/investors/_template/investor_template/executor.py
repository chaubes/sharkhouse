"""Generic A2A AgentExecutor for an investor persona.

Five skills are dispatched here. The first four are the public agent-card
skills; ``initiate_debate`` is the Chair-driven Phase 2 entrypoint that
each investor uses to drive a peer pair when chosen as initiator.

Wire model:
- A client (Chair or peer) sends a Message whose text part is a JSON
  envelope containing ``skill`` plus the skill-specific fields.
- The executor parses, dispatches, calls the persona's prompt builder,
  invokes the LLM (with MCP tools if reachable), publishes the artifact.
- For ``initiate_debate``, the executor itself drives the back-and-forth
  with the target peer; each turn is a real A2A task with its own taskId,
  and a debate_event is POSTed back to the Chair after every turn.
"""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import nullcontext
from typing import Any

from a2a.helpers import (
    get_message_text,
    new_task_from_user_message,
    new_text_artifact,
    new_text_message,
)
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import TaskUpdater
from a2a.types import Role
from langsmith.run_helpers import tracing_context
from sharkhouse_core.budgets import BudgetExceeded, BudgetLimits, DebateBudget
from sharkhouse_core.events import post_debate_event
from sharkhouse_core.llm import StructuredLLM, StructuredOutputError
from sharkhouse_core.mcp_client import MCPToolset
from sharkhouse_core.models import (
    ClosingStatement,
    InvestorAssessment,
    InvestorChallenge,
    InvestorResponse,
)
from sharkhouse_core.settings import InvestorIdName, get_settings

from .peer import call_peer_skill
from .peer_prompts import (
    challenge_user_prompt,
    closing_statement_user_prompt,
    respond_user_prompt,
)
from .persona import Persona

logger = logging.getLogger(__name__)

SKILL_ASSESS = "assess_pitch"
SKILL_CHALLENGE = "challenge"
SKILL_RESPOND = "respond"
SKILL_CLOSING = "closing_statement"
SKILL_INITIATE = "initiate_debate"

_SCHEMA_BY_SKILL: dict[str, type] = {
    SKILL_ASSESS: InvestorAssessment,
    SKILL_CHALLENGE: InvestorChallenge,
    SKILL_RESPOND: InvestorResponse,
    SKILL_CLOSING: ClosingStatement,
}

# Trace metadata: derive the debate phase from the response schema.
# Used to tag every LLM call so the OpenAI Logs dashboard and LangSmith
# can filter by phase within a single debate trace tree.
_PHASE_FROM_SCHEMA: dict[str, str] = {
    "InvestorAssessment": "opening",
    "InvestorChallenge": "peer_challenge",
    "InvestorResponse": "peer_response",
    "ClosingStatement": "closing",
}


class InvestorExecutor(AgentExecutor):
    """Persona-driven implementation of the A2A AgentExecutor contract."""

    def __init__(self, persona: Persona, llm: StructuredLLM | None = None) -> None:
        self.persona = persona
        self._llm = llm or StructuredLLM.for_investor()

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        # Per the A2A SDK contract, Task event before any TaskStatusUpdateEvent.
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

        def _fail_msg(text: str) -> Any:
            # TaskUpdater.failed expects an a2a Message proto, not a
            # raw string — hit by the LangGraph executor's first
            # failure path otherwise.
            return new_text_message(text=text, role=Role.ROLE_AGENT)

        try:
            envelope = self._parse_envelope(context)
        except ValueError as exc:
            logger.warning("invalid envelope investor=%s err=%s", self.persona.investor_id, exc)
            await updater.failed(message=_fail_msg(f"invalid envelope: {exc}"))
            return

        skill = envelope.get("skill")
        debate_id = str(envelope.get("debate_id") or _context_id_fallback(envelope))
        budget = self._budget_for(debate_id)

        # Pull the LangSmith distributed-tracing headers the orchestrator
        # injected into the envelope. Wrapping the entire skill dispatch
        # in tracing_context(parent=headers) makes every LangSmith run
        # produced downstream — wrap_openai, ChatOpenAI, LiteLLM
        # langsmith callback — link up as a child of the orchestrator's
        # phase/pair parent run, so the full debate tree renders the
        # way the blog promises rather than as disconnected siblings.
        raw_headers = envelope.pop("_trace_headers", None)
        trace_headers = (
            raw_headers if isinstance(raw_headers, dict) and raw_headers else None
        )
        trace_ctx = (
            tracing_context(parent=trace_headers) if trace_headers else nullcontext()
        )

        try:
            with trace_ctx:
                if skill == SKILL_ASSESS:
                    artifact = await self._handle_assess(envelope, budget, debate_id)
                elif skill == SKILL_CHALLENGE:
                    artifact = await self._handle_challenge(envelope, budget, debate_id)
                elif skill == SKILL_RESPOND:
                    artifact = await self._handle_respond(envelope, budget, debate_id)
                elif skill == SKILL_CLOSING:
                    artifact = await self._handle_closing(envelope, budget, debate_id)
                elif skill == SKILL_INITIATE:
                    artifact = await self._handle_initiate(envelope, budget, debate_id)
                else:
                    await updater.failed(message=_fail_msg(f"unknown skill: {skill!r}"))
                    return
        except BudgetExceeded as exc:
            logger.warning("budget exceeded investor=%s kind=%s", self.persona.investor_id, exc.kind)
            await updater.failed(message=_fail_msg(f"budget_exceeded:{exc.kind}"))
            return
        except StructuredOutputError as exc:
            logger.exception("structured output failed investor=%s skill=%s", self.persona.investor_id, skill)
            await updater.failed(message=_fail_msg(f"structured_output_failed: {exc}"))
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("executor crashed investor=%s skill=%s", self.persona.investor_id, skill)
            await updater.failed(message=_fail_msg(f"unexpected: {exc}"))
            return

        await self._publish_artifact(updater, skill, artifact)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        return None

    # ----- skill handlers -----

    async def _handle_assess(
        self,
        envelope: dict[str, Any],
        budget: DebateBudget,
        debate_id: str,
    ) -> dict[str, Any]:
        if "pitch" not in envelope:
            raise ValueError("assess_pitch envelope missing 'pitch'")
        prompt = self.persona.assess_pitch_prompt(envelope["pitch"])
        result = await self._run_llm_with_tools(
            user_prompt=prompt,
            schema=InvestorAssessment,
            budget=budget,
            debate_id=debate_id,
        )
        return result.model_dump()

    async def _handle_challenge(
        self,
        envelope: dict[str, Any],
        budget: DebateBudget,
        debate_id: str,
    ) -> dict[str, Any]:
        opp_id = envelope.get("opponent_id")
        opp_assessment = envelope.get("opponent_assessment")
        pitch = envelope.get("pitch", "")
        if not opp_id or not isinstance(opp_assessment, dict):
            raise ValueError("challenge envelope needs opponent_id + opponent_assessment")
        prompt = challenge_user_prompt(
            investor_id=self.persona.investor_id,
            pitch=pitch,
            opponent_id=opp_id,
            opponent_assessment=opp_assessment,
        )
        result = await self._run_llm_with_tools(
            user_prompt=prompt,
            schema=InvestorChallenge,
            budget=budget,
            debate_id=debate_id,
        )
        return result.model_dump()

    async def _handle_respond(
        self,
        envelope: dict[str, Any],
        budget: DebateBudget,
        debate_id: str,
    ) -> dict[str, Any]:
        incoming_turn = envelope.get("incoming_turn")
        transcript = envelope.get("transcript_so_far") or []
        turn_number = int(envelope.get("turn_number", 1))
        pitch = envelope.get("pitch", "")
        if not isinstance(incoming_turn, dict):
            raise ValueError("respond envelope needs incoming_turn dict")
        prompt = respond_user_prompt(
            investor_id=self.persona.investor_id,
            responder_id=self.persona.investor_id,
            pitch=pitch,
            incoming_turn=incoming_turn,
            transcript_so_far=transcript,
            turn_number=turn_number,
        )
        result = await self._run_llm_with_tools(
            user_prompt=prompt,
            schema=InvestorResponse,
            budget=budget,
            debate_id=debate_id,
        )
        return result.model_dump()

    async def _handle_closing(
        self,
        envelope: dict[str, Any],
        budget: DebateBudget,
        debate_id: str,
    ) -> dict[str, Any]:
        opening = envelope.get("opening_assessment")
        peer_turns = envelope.get("peer_debate_turns") or []
        pitch = envelope.get("pitch", "")
        if not isinstance(opening, dict):
            raise ValueError("closing_statement envelope needs opening_assessment")
        prompt = closing_statement_user_prompt(
            investor_id=self.persona.investor_id,
            pitch=pitch,
            opening_assessment=opening,
            peer_debate_turns=peer_turns,
        )
        result = await self._run_llm_with_tools(
            user_prompt=prompt,
            schema=ClosingStatement,
            budget=budget,
            debate_id=debate_id,
        )
        return result.model_dump()

    async def _handle_initiate(
        self,
        envelope: dict[str, Any],
        budget: DebateBudget,
        debate_id: str,
    ) -> dict[str, Any]:
        """Drive a peer-debate pair. Initiator-driven: this investor makes
        every outbound A2A call; the target only responds. Each turn is a
        real A2A task; each turn fires a debate_event back to the Chair.
        Hard turn cap enforced inside the loop body, not just at entry.
        """
        target_id = envelope.get("target_id")
        max_turns = int(envelope.get("max_turns", 4))
        opp_assessment = envelope.get("opponent_assessment")
        my_assessment = envelope.get("own_assessment")
        pitch = envelope.get("pitch", "")
        if not target_id or not isinstance(opp_assessment, dict):
            raise ValueError("initiate_debate envelope needs target_id + opponent_assessment")

        my_id: InvestorIdName = self.persona.investor_id
        peer_id: InvestorIdName = target_id  # type: ignore[assignment]

        transcript: list[dict[str, Any]] = []
        turn_number = 0

        # Turn 1: my opening challenge to target
        turn_number += 1
        budget.check_and_consume_peer_turn(my_id, peer_id)
        challenge_prompt = challenge_user_prompt(
            investor_id=my_id,
            pitch=pitch,
            opponent_id=peer_id,
            opponent_assessment=opp_assessment,
        )
        my_challenge = await self._run_llm_with_tools(
            user_prompt=challenge_prompt,
            schema=InvestorChallenge,
            budget=budget,
            debate_id=debate_id,
        )
        my_challenge_dict = my_challenge.model_dump()
        transcript.append(my_challenge_dict)
        await self._emit_event(
            debate_id, sequence=turn_number, phase="peer_debate",
            event_type="task_completed", speaker_id=my_id,
            target_id=peer_id, turn_number=turn_number, artifact=my_challenge_dict,
        )

        # Turns 2..max: alternate target.respond / my self-response
        last_outgoing = my_challenge_dict
        for next_turn in range(2, max_turns + 1):
            if next_turn > max_turns:
                break
            budget.check_and_consume_peer_turn(my_id, peer_id)

            if next_turn % 2 == 0:
                # Even turn: target responds to my prior turn
                peer_envelope = {
                    "pitch": pitch,
                    "incoming_turn": last_outgoing,
                    "transcript_so_far": transcript[:-1],
                    "turn_number": next_turn,
                }
                peer_result = await call_peer_skill(
                    other_id=peer_id,
                    skill=SKILL_RESPOND,
                    payload=peer_envelope,
                    debate_id=debate_id,
                )
                if "error" in peer_result:
                    logger.warning("peer turn aborted at turn=%d err=%s", next_turn, peer_result.get("summary"))
                    await self._emit_event(
                        debate_id, sequence=next_turn, phase="peer_debate",
                        event_type="task_failed", speaker_id=peer_id,
                        target_id=my_id, turn_number=next_turn, artifact=peer_result,
                    )
                    break
                transcript.append(peer_result)
                await self._emit_event(
                    debate_id, sequence=next_turn, phase="peer_debate",
                    event_type="task_completed", speaker_id=peer_id,
                    target_id=my_id, turn_number=next_turn, artifact=peer_result,
                )
                last_outgoing = peer_result
            else:
                # Odd turn (3rd or higher): I respond to peer's prior response
                respond_prompt = respond_user_prompt(
                    investor_id=my_id,
                    responder_id=my_id,
                    pitch=pitch,
                    incoming_turn=last_outgoing,
                    transcript_so_far=transcript[:-1],
                    turn_number=next_turn,
                )
                my_resp = await self._run_llm_with_tools(
                    user_prompt=respond_prompt,
                    schema=InvestorResponse,
                    budget=budget,
                    debate_id=debate_id,
                )
                my_resp_dict = my_resp.model_dump()
                transcript.append(my_resp_dict)
                await self._emit_event(
                    debate_id, sequence=next_turn, phase="peer_debate",
                    event_type="task_completed", speaker_id=my_id,
                    target_id=peer_id, turn_number=next_turn, artifact=my_resp_dict,
                )
                last_outgoing = my_resp_dict

        return {
            "pair": [my_id, peer_id],
            "initiator": my_id,
            "turns_completed": len(transcript),
            "transcript": transcript,
            "own_assessment": my_assessment,
            "opponent_assessment": opp_assessment,
        }

    # ----- LLM call (tool-aware) -----

    async def _run_llm_with_tools(
        self,
        *,
        user_prompt: str,
        schema: type,
        budget: DebateBudget,
        debate_id: str,
    ) -> Any:
        settings = get_settings()
        mcp_url = f"{settings.mcp_url.rstrip('/')}/mcp"
        investor_id = self.persona.investor_id
        # Trace identifiers propagated to every LLM call so LangSmith
        # groups the whole debate under metadata.thread_id, and the OpenAI
        # dashboard Logs view stays filterable by debate_id / investor_id
        # / phase. ``phase`` is derived from the response schema name.
        # ``run_name`` replaces the default "ChatOpenAI" trace label with
        # something readable like "vera-opening" or "derek-peer_response".
        phase = _PHASE_FROM_SCHEMA.get(schema.__name__, "unknown")
        trace_meta = {
            "debate_id": debate_id,
            "investor_id": investor_id,
            "phase": phase,
            "framework": "openai-direct",
        }
        run_name = f"{investor_id}-{phase}"
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.persona.system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        try:
            async with MCPToolset(mcp_url) as toolset:
                tool_defs = toolset.openai_tool_definitions()
                if not tool_defs:
                    return await self._llm.complete(
                        messages=messages,
                        schema=schema,
                        budget=budget,
                        thread_id=debate_id,
                        metadata=trace_meta,
                        run_name=run_name,
                    )

                tool_names = [t["function"]["name"] for t in tool_defs]
                messages = [
                    *messages,
                    {
                        "role": "system",
                        "content": (
                            "PROTOCOL: You have access to these tools: "
                            + ", ".join(tool_names)
                            + ". Before producing your final JSON, decide "
                            "whether any tool would meaningfully strengthen "
                            "your assessment. If yes, call the tool(s) now. "
                            "If no, proceed directly to JSON. Quote any tool "
                            "result you rely on. Do not pass debate_id or "
                            "investor_id in tool arguments — the system "
                            "injects them."
                        ),
                    },
                ]

                async def tool_executor(name: str, args: dict[str, Any]) -> dict[str, Any]:
                    args = {**args, "debate_id": debate_id, "investor_id": investor_id}
                    try:
                        budget.check_and_consume_tool_call(investor_id)
                    except BudgetExceeded as exc:
                        return {
                            "error": "debate_budget_exceeded",
                            "kind": exc.kind,
                            "summary": "Per-debate tool-call cap reached.",
                        }
                    return await toolset.call_tool(name, args)

                return await self._llm.complete_with_tools(
                    messages=messages,
                    schema=schema,
                    budget=budget,
                    tools=tool_defs,
                    tool_executor=tool_executor,
                    thread_id=debate_id,
                    metadata=trace_meta,
                    run_name=run_name,
                )
        except Exception as exc:
            logger.warning(
                "mcp toolset unavailable investor=%s err=%s; tool-less fallback",
                self.persona.investor_id, exc,
            )
            return await self._llm.complete(
                messages=messages,
                schema=schema,
                budget=budget,
                thread_id=debate_id,
                metadata=trace_meta,
                run_name=run_name,
            )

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
        return envelope

    def _budget_for(self, debate_id: str) -> DebateBudget:
        s = get_settings()
        return DebateBudget(
            debate_id=debate_id,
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

    async def _publish_artifact(
        self,
        updater: TaskUpdater,
        skill: str,
        artifact: dict[str, Any],
    ) -> None:
        text_artifact = new_text_artifact(
            name=f"{self.persona.investor_id}.{skill}",
            text=json.dumps(artifact),
            description=f"{self.persona.display_name} — {skill} result",
        )
        await updater.add_artifact(text_artifact.parts, name=text_artifact.name)
        await updater.complete()

    async def _emit_event(
        self,
        debate_id: str,
        *,
        sequence: int,
        phase: str,
        event_type: str,
        speaker_id: str,
        target_id: str | None = None,
        turn_number: int | None = None,
        artifact: dict[str, Any] | None = None,
    ) -> None:
        """Best-effort fire-and-forget debate_event POST. Wrapped in
        create_task so a slow webhook doesn't stall the peer loop."""
        event = {
            "debate_id": debate_id,
            "sequence": sequence,
            "phase": phase,
            "event_type": event_type,
            "speaker_id": speaker_id,
            "target_id": target_id,
            "turn_number": turn_number,
            "artifact": artifact,
        }
        asyncio.create_task(post_debate_event(debate_id=debate_id, event=event))


def _context_id_fallback(envelope: dict[str, Any]) -> str:
    return f"adhoc-{envelope.get('skill', 'unknown')}"


__all__ = [
    "SKILL_ASSESS",
    "SKILL_CHALLENGE",
    "SKILL_CLOSING",
    "SKILL_INITIATE",
    "SKILL_RESPOND",
    "InvestorExecutor",
]
