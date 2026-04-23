from __future__ import annotations

from pathlib import Path

from investor_template.server import run_investor

from .persona import PERSONA

DEFAULT_PORT = 8101
AGENT_CARD = Path(__file__).parent / "agent_card.json"


def run() -> None:
    run_investor(PERSONA, default_port=DEFAULT_PORT, card_json_path=AGENT_CARD)


if __name__ == "__main__":
    run()
