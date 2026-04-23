"""Derek — the Google ADK-backed investor.

Showcase: A2A is framework-agnostic. Derek exposes the same agent
card + skills as the other investors, but runs assess_pitch through
Google's Agent Development Kit (LlmAgent + LiteLlm bridge to
OpenAI) with output_schema=InvestorAssessment. The Chair and peer
investors call Derek identically whether he's on OpenAI direct,
LangGraph, or Google ADK — that's the A2A protocol's interop value.
"""

from __future__ import annotations

from pathlib import Path

from investor_template.adk_executor import ADKInvestorExecutor
from investor_template.server import run_investor

from .persona import PERSONA

DEFAULT_PORT = 8103
AGENT_CARD = Path(__file__).parent / "agent_card.json"


def run() -> None:
    run_investor(
        PERSONA,
        default_port=DEFAULT_PORT,
        card_json_path=AGENT_CARD,
        executor=ADKInvestorExecutor(PERSONA),
    )


if __name__ == "__main__":
    run()
