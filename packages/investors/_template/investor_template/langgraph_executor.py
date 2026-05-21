"""LangGraph-backed investor executor.

Showcases A2A's framework-agnostic interop: the Chair's a2a-sdk Client
calls this investor exactly the same way it calls the direct-OpenAI
investors. The only difference is internal — this executor uses
LangGraph's prebuilt ReAct agent + MCP tool bridge + ChatOpenAI,
producing the same ``InvestorAssessment`` artifact at the end.

Only the ``assess_pitch`` skill is rewritten. Peer-debate skills
(challenge / respond / closing_statement / initiate_debate) inherit
the default OpenAI-direct path — the framework delta is visible in
Phase 1 openings without quintupling the maintenance surface.
"""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent
from sharkhouse_core.budgets import BudgetExceeded, DebateBudget
from sharkhouse_core.models import InvestorAssessment
from sharkhouse_core.settings import Settings, get_settings

from .executor import InvestorExecutor

logger = logging.getLogger(__name__)


class LangGraphInvestorExecutor(InvestorExecutor):
    """Same A2A surface as InvestorExecutor; swaps the assess_pitch LLM
    call for a LangGraph ReAct agent that binds MCP tools via the
    langchain-mcp-adapters bridge."""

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

        # Reserve an upfront token budget against the debate — the
        # LangGraph agent may call the model multiple times (ReAct loop),
        # each one counted. Use a 2x margin for the potential retry.
        # We still fail fast if the per-call cap is exceeded.
        try:
            budget.check_and_consume_output_tokens(
                settings.max_output_tokens_per_call
            )
        except BudgetExceeded:
            raise

        tools = await self._load_mcp_tools(settings, debate_id, budget)
        investor_id = self.persona.investor_id

        agent = create_react_agent(
            model=self._build_model(settings, debate_id, investor_id),
            tools=tools,
            prompt=SystemMessage(content=self.persona.system_prompt),
            response_format=InvestorAssessment,
            name=f"{investor_id}-langgraph",
        )

        messages = [
            HumanMessage(
                content=user_prompt + self._tool_protocol_nudge(tools),
            ),
        ]
        # LangSmith reads ``metadata.thread_id`` from the LangChain run
        # config to group every LLM call this ReAct loop makes (think,
        # tool dispatches, retries, final structured-finisher) under one
        # trace tree rooted at the debate_id. ``configurable.thread_id``
        # serves the same purpose for LangGraph's own checkpointer hooks.
        result = await agent.ainvoke(
            {"messages": messages},
            config={
                "recursion_limit": 8,
                "configurable": {"thread_id": debate_id},
                "metadata": {
                    "thread_id": debate_id,
                    "debate_id": debate_id,
                    "investor_id": investor_id,
                    "phase": "opening",
                    "framework": "langgraph",
                },
                "tags": ["sharkhouse", "debate", debate_id, investor_id],
                "run_name": f"{investor_id}-opening",
            },
        )

        structured = result.get("structured_response")
        if structured is None:
            # LangGraph produced messages but no structured response —
            # this happens if the ReAct loop ended without a final
            # JSON. Fall back to the plain-OpenAI path so we always
            # return something valid.
            logger.warning(
                "langgraph structured_response missing investor=%s; falling back to openai direct",
                self.persona.investor_id,
            )
            return await super()._handle_assess(envelope, budget, debate_id)

        if isinstance(structured, InvestorAssessment):
            return structured.model_dump()
        if isinstance(structured, dict):
            return InvestorAssessment.model_validate(structured).model_dump()
        return InvestorAssessment.model_validate(structured).model_dump()

    # ---- helpers ----

    def _build_model(
        self, settings: Settings, debate_id: str, investor_id: str,
    ) -> ChatOpenAI:
        # ``model_kwargs`` are forwarded by LangChain to OpenAI's
        # chat.completions.create. ``metadata`` + ``store=True`` makes
        # every request in this ReAct loop filterable in the OpenAI logs
        # dashboard. LangSmith grouping is driven separately by the
        # LangChain run config's ``metadata.thread_id`` (set on
        # ``agent.ainvoke``). We deliberately use ``model_kwargs`` rather
        # than top-level ``metadata=`` because the top-level form is the
        # LangChain *Runnable* metadata field and would interfere with
        # ChatOpenAI's structured-output extraction.
        return ChatOpenAI(
            model=settings.investor_model,
            temperature=settings.investor_temperature,
            max_tokens=settings.max_output_tokens_per_call,
            api_key=settings.openai_api_key.get_secret_value(),
            model_kwargs={
                "store": True,
                "metadata": {
                    "thread_id": debate_id,
                    "debate_id": debate_id,
                    "investor_id": investor_id,
                    "phase": "opening",
                    "framework": "langgraph",
                },
            },
        )

    async def _load_mcp_tools(
        self, settings: Settings, debate_id: str, budget: DebateBudget,
    ) -> list:
        """Connect to the sharkhouse MCP server and return the tools as
        LangChain-compatible tool objects.

        We use langchain-mcp-adapters' MultiServerMCPClient which wraps
        MCP tools as LangChain BaseTool instances. This is the "canonical"
        LangGraph way to use MCP tools — different from our direct
        MCPToolset approach in core/mcp_client.py, but demonstrates the
        LangGraph-native pattern.
        """
        mcp_url = f"{settings.mcp_url.rstrip('/')}/mcp"
        try:
            client = MultiServerMCPClient({
                "sharkhouse": {
                    "url": mcp_url,
                    "transport": "streamable_http",
                },
            })
            raw_tools = await client.get_tools()
        except Exception as exc:
            logger.warning(
                "mcp tool load failed investor=%s err=%s; continuing tool-less",
                self.persona.investor_id, exc,
            )
            return []

        # Wrap each tool so we inject debate_id + investor_id silently
        # (the LLM never has to know them, same pattern as our direct
        # MCP client). Also debit per-call tool budget.
        investor_id = self.persona.investor_id
        wrapped: list = []
        for tool in raw_tools:
            wrapped.append(_wrap_tool_with_identity(tool, investor_id, debate_id, budget))
        return wrapped

    def _tool_protocol_nudge(self, tools: list) -> str:
        if not tools:
            return ""
        names = ", ".join(getattr(t, "name", "?") for t in tools)
        return (
            "\n\nPROTOCOL: You have access to these tools: "
            + names
            + ". Before producing your final JSON, decide whether any "
            "tool would meaningfully strengthen your assessment. If yes, "
            "call the tool(s) now. If no, proceed directly to JSON. "
            "Quote any tool result you rely on. Do not pass debate_id or "
            "investor_id in tool arguments — the system injects them."
        )


def _wrap_tool_with_identity(tool, investor_id: str, debate_id: str, budget: DebateBudget):
    """Wrap a LangChain StructuredTool so every invocation gets
    debate_id + investor_id auto-injected and debits the DebateBudget
    tool-call cap.

    StructuredTool stores the underlying async callable on its
    ``coroutine`` attribute. Pydantic v2 blocks attribute assignment
    through normal setattr on frozen models, so we go through
    ``object.__setattr__`` to replace the coroutine in-place. LangChain
    then invokes our wrapped callable when the ReAct agent calls
    ``tool.ainvoke``.
    """
    original_coroutine = getattr(tool, "coroutine", None)
    original_func = getattr(tool, "func", None)

    async def _wrapped(**kwargs: Any) -> Any:
        # Inject identity regardless of what the LLM passed.
        kwargs = {**kwargs, "debate_id": debate_id, "investor_id": investor_id}
        try:
            budget.check_and_consume_tool_call(investor_id)
        except BudgetExceeded:
            return {
                "error": "debate_budget_exceeded",
                "summary": "Per-debate tool-call cap reached.",
            }
        if original_coroutine is not None:
            return await original_coroutine(**kwargs)
        if original_func is not None:
            import asyncio
            return await asyncio.to_thread(original_func, **kwargs)
        return {"error": "no_callable", "summary": "Tool has no func or coroutine."}

    # Bypass Pydantic v2's field-assignment protection. coroutine is a
    # real field on StructuredTool; we just need to skip validation.
    object.__setattr__(tool, "coroutine", _wrapped)
    return tool


__all__ = ["LangGraphInvestorExecutor"]
