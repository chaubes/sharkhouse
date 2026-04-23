"""Hiro — the LangGraph-backed investor.

Showcase: A2A is framework-agnostic. Hiro exposes the same agent card
+ skills as the other investors, but runs assess_pitch through a
LangGraph ReAct agent + MCP tools via langchain-mcp-adapters. The
Chair and peer investors call Hiro identically whether he's on
OpenAI direct, LangGraph, or Google ADK — that's the A2A protocol's
interop value in one codebase.
"""

from __future__ import annotations

from pathlib import Path

from investor_template.langgraph_executor import LangGraphInvestorExecutor
from investor_template.server import run_investor

from .persona import PERSONA

DEFAULT_PORT = 8101
AGENT_CARD = Path(__file__).parent / "agent_card.json"


def run() -> None:
    run_investor(
        PERSONA,
        default_port=DEFAULT_PORT,
        card_json_path=AGENT_CARD,
        executor=LangGraphInvestorExecutor(PERSONA),
    )


if __name__ == "__main__":
    run()
