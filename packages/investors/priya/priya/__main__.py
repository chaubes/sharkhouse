from __future__ import annotations

from pathlib import Path

from investor_template.placeholder_persona import build_placeholder_persona
from investor_template.server import run_investor

DEFAULT_PORT = 8104
AGENT_CARD = Path(__file__).parent / "agent_card.json"

PERSONA = build_placeholder_persona("priya")


def run() -> None:
    run_investor(PERSONA, default_port=DEFAULT_PORT, card_json_path=AGENT_CARD)


if __name__ == "__main__":
    run()
