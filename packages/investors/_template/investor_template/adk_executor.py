"""Google ADK-backed investor executor.

Showcases A2A's framework-agnostic interop: the Chair's a2a-sdk
Client calls this investor exactly the same way it calls the direct-
OpenAI investors. The only difference is internal — this executor
drives the assess_pitch skill through Google ADK's ``LlmAgent`` +
``LiteLlm`` (for OpenAI), with ``output_schema=InvestorAssessment``
producing structured output.

Only ``assess_pitch`` is rewritten; peer-debate skills inherit the
default OpenAI-direct path. The framework showcase is visible in
Phase 1 openings; Phase 2+ flows through the A2A wire protocol
where framework differences are invisible to peers.

Note: ADK's ``output_schema`` does not combine with ``tools`` — when
the schema is set, the agent produces direct structured output
without tool use. For this investor we accept that tradeoff. The
LangGraph executor (Hiro) shows the tools-integrated path.
"""

from __future__ import annotations

import logging
import os
import uuid
from typing import Any

import litellm
from google.adk.agents import LlmAgent
from google.adk.models.lite_llm import LiteLlm
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai.types import Content, Part
from sharkhouse_core.budgets import BudgetExceeded, DebateBudget
from sharkhouse_core.models import InvestorAssessment
from sharkhouse_core.settings import Settings, get_settings

from .executor import InvestorExecutor

logger = logging.getLogger(__name__)

# Wire LiteLLM's LangSmith success callback once at import time so every
# litellm.acompletion call inside ADK is mirrored as a LangSmith run.
# LiteLLM's LangSmith integration reads metadata from the per-call
# ``metadata`` kwarg (which the LiteLlm constructor forwards) and uses
# ``metadata.thread_id`` as the trace's group key — same convention as
# wrap_openai. We only enable the callback when tracing is actually
# requested so off-by-default behaviour is preserved.
#
# LiteLLM reads the project name from ``LANGCHAIN_PROJECT`` (legacy env
# var name), whereas our settings layer uses ``LANGSMITH_PROJECT``.
# Mirror the value so a single config var works for both code paths.
if os.environ.get("LANGSMITH_TRACING", "").lower() in ("1", "true", "yes"):
    try:
        if os.environ.get("LANGSMITH_PROJECT") and not os.environ.get(
            "LANGCHAIN_PROJECT"
        ):
            os.environ["LANGCHAIN_PROJECT"] = os.environ["LANGSMITH_PROJECT"]
        if "langsmith" not in (litellm.success_callback or []):
            litellm.success_callback = [*(litellm.success_callback or []), "langsmith"]
        if "langsmith" not in (litellm.failure_callback or []):
            litellm.failure_callback = [*(litellm.failure_callback or []), "langsmith"]
        logger.info(
            "litellm langsmith callback enabled for ADK investor traces "
            "(project=%s)",
            os.environ.get("LANGCHAIN_PROJECT", "default"),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("litellm langsmith callback wire failed: %s", exc)


class ADKInvestorExecutor(InvestorExecutor):
    """Google ADK-powered implementation of assess_pitch. Inherits
    peer-debate skills from InvestorExecutor unchanged."""

    async def _handle_assess(
        self,
        envelope: dict[str, Any],
        budget: DebateBudget,
        debate_id: str,
    ) -> dict[str, Any]:
        if "pitch" not in envelope:
            raise ValueError("assess_pitch envelope missing 'pitch'")

        settings = get_settings()
        user_prompt = self.persona.assess_pitch_prompt(envelope["pitch"])

        # ADK's LlmAgent wraps its own LLM call. We count it against the
        # debate budget upfront with the per-call token cap. A cap
        # breach fails fast before the ADK session is set up.
        try:
            budget.check_and_consume_output_tokens(
                settings.max_output_tokens_per_call
            )
        except BudgetExceeded:
            raise

        agent = self._build_agent(settings, debate_id)
        session_service = InMemorySessionService()
        app_name = f"sharkhouse-{self.persona.investor_id}"
        user_id = debate_id
        session_id = f"{debate_id}-assess"

        # ADK requires an explicit session per run.
        await session_service.create_session(
            app_name=app_name,
            user_id=user_id,
            session_id=session_id,
        )

        runner = Runner(
            agent=agent,
            app_name=app_name,
            session_service=session_service,
        )

        message = Content(role="user", parts=[Part(text=user_prompt)])

        # ADK's run_async yields events; the final event for an agent
        # with output_schema carries the structured response in its
        # content as text (ADK serialises the Pydantic object to JSON).
        final_text: str | None = None
        try:
            async for event in runner.run_async(
                user_id=user_id,
                session_id=session_id,
                new_message=message,
                invocation_id=str(uuid.uuid4()),
            ):
                is_final = getattr(event, "is_final_response", None)
                if is_final and callable(is_final) and event.is_final_response():
                    # Pull text from the content parts.
                    content = getattr(event, "content", None)
                    if content and getattr(content, "parts", None):
                        for part in content.parts:
                            if getattr(part, "text", None):
                                final_text = part.text
                                break
        except Exception as exc:
            logger.warning(
                "adk run failed investor=%s err=%s; falling back to openai direct",
                self.persona.investor_id, exc,
            )
            return await super()._handle_assess(envelope, budget, debate_id)

        if not final_text:
            logger.warning(
                "adk produced no final text investor=%s; falling back to openai direct",
                self.persona.investor_id,
            )
            return await super()._handle_assess(envelope, budget, debate_id)

        # Parse into InvestorAssessment. ADK with output_schema returns
        # JSON text matching the schema.
        try:
            return InvestorAssessment.model_validate_json(final_text).model_dump()
        except Exception:
            # ADK occasionally returns Python-dict-like strings; try json5-ish
            # repair by stripping markdown fences and re-validating.
            cleaned = final_text.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[-1]
            if cleaned.endswith("```"):
                cleaned = cleaned.rsplit("\n", 1)[0]
            try:
                return InvestorAssessment.model_validate_json(cleaned).model_dump()
            except Exception:
                logger.exception(
                    "adk output unparseable investor=%s text=%s",
                    self.persona.investor_id, final_text[:200],
                )
                return await super()._handle_assess(envelope, budget, debate_id)

    # ---- helpers ----

    def _build_agent(self, settings: Settings, debate_id: str) -> LlmAgent:
        """Build the ADK LlmAgent with OpenAI (via LiteLLM) + structured
        output. No tools — see module docstring for rationale."""
        # LiteLLM routes ADK's model call to OpenAI. Uses OPENAI_API_KEY
        # from the environment; the settings loader already populated
        # it.
        import os
        os.environ.setdefault(
            "OPENAI_API_KEY", settings.openai_api_key.get_secret_value(),
        )

        # LiteLlm forwards extra kwargs to litellm.acompletion, which
        # passes OpenAI ``metadata`` + ``store`` through unchanged. This
        # tags every Derek call with the same identifiers as the
        # OpenAI-direct and LangGraph investors, so a single debate_id
        # filter in the OpenAI Logs dashboard surfaces all five sharks.
        # LangSmith picks up ``metadata.thread_id`` for trace grouping.
        model = LiteLlm(
            model=f"openai/{settings.investor_model}",
            metadata={
                "thread_id": debate_id,
                "debate_id": debate_id,
                "investor_id": self.persona.investor_id,
                "phase": "opening",
                "framework": "google-adk",
            },
            store=True,
        )

        return LlmAgent(
            name=f"{self.persona.investor_id}_assessor",
            model=model,
            description=self.persona.description,
            instruction=self.persona.system_prompt,
            output_schema=InvestorAssessment,
            # ADK's structured-output mode is incompatible with tool
            # use; we accept the tradeoff for this showcase.
            disallow_transfer_to_parent=True,
            disallow_transfer_to_peers=True,
        )


__all__ = ["ADKInvestorExecutor"]
