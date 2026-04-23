from __future__ import annotations

from pathlib import Path

from investor_template.server import run_investor

from . import INVESTOR_ID

DEFAULT_PORT = 8104
AGENT_CARD = Path(__file__).parent / "agent_card.json"


def run() -> None:
    run_investor(INVESTOR_ID, default_port=DEFAULT_PORT, agent_card_path=AGENT_CARD)


if __name__ == "__main__":
    run()
