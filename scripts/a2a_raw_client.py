#!/usr/bin/env python
"""Raw A2A compliance client.

Talks to a sharkhouse investor agent using only the official a2a-sdk —
no orchestrator, no internal helpers. If this works, the investor is
genuinely A2A-spec-compliant.

Usage:
    uv run python scripts/a2a_raw_client.py http://localhost:8100 \\
        --skill assess_pitch \\
        --pitch-file samples/dentist_crm.txt
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx
from a2a.client import A2ACardResolver, ClientConfig, ClientFactory
from a2a.helpers import display_agent_card, get_artifact_text, new_text_message
from a2a.types import Role, SendMessageRequest


async def run(base_url: str, skill: str, pitch: str) -> int:
    async with httpx.AsyncClient(timeout=60.0) as http:
        # 1) Discover the agent card
        resolver = A2ACardResolver(httpx_client=http, base_url=base_url)
        card = await resolver.get_agent_card()
        print("=" * 60, file=sys.stderr)
        print(f"Discovered agent at {base_url}", file=sys.stderr)
        display_agent_card(card)

        # 2) Confirm the requested skill is declared
        skill_ids = {s.id for s in card.skills}
        if skill not in skill_ids:
            print(
                f"ERROR: skill {skill!r} not found in agent card. "
                f"Available: {sorted(skill_ids)}",
                file=sys.stderr,
            )
            return 2

        # 3) Build a JSON envelope and send
        envelope = {"skill": skill, "pitch": pitch}
        msg = new_text_message(
            text=json.dumps(envelope),
            role=Role.ROLE_USER,
        )
        request = SendMessageRequest(message=msg)

        config = ClientConfig(httpx_client=http, streaming=False)
        factory = ClientFactory(config)
        client = factory.create(card)

        print("\n--- sending message ---", file=sys.stderr)
        try:
            async for response in client.send_message(request):
                # response is a StreamResponse — print artifacts as they land
                _print_response(response)
        except Exception as exc:
            print(f"ERROR: {exc.__class__.__name__}: {exc}", file=sys.stderr)
            return 1

        await client.close()
        return 0


def _print_response(response: object) -> None:
    """Best-effort printer that handles Task / Message / artifact updates."""
    # The SDK returns a tagged union; introspect what we got.
    name = type(response).__name__

    # Task with artifacts
    if hasattr(response, "task") and response.task is not None:
        task = response.task
        if task.artifacts:
            for art in task.artifacts:
                text = get_artifact_text(art) or ""
                if text.strip():
                    print(f"\n--- artifact: {art.name} ---")
                    try:
                        print(json.dumps(json.loads(text), indent=2))
                    except (ValueError, TypeError):
                        print(text)
        if task.status:
            state = task.status.state
            print(f"\nfinal task state: {state}", file=sys.stderr)
            if task.status.message:
                print(
                    f"  message: {task.status.message}",
                    file=sys.stderr,
                )
        return

    # Direct message response
    if hasattr(response, "message") and response.message is not None:
        from a2a.helpers import get_message_text

        print("\n--- message ---")
        print(get_message_text(response.message))
        return

    print(f"(unrecognised response type: {name})", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", help="Investor base URL (e.g., http://localhost:8100)")
    parser.add_argument("--skill", default="assess_pitch")
    grp = parser.add_mutually_exclusive_group(required=True)
    grp.add_argument("--pitch", help="Inline pitch text")
    grp.add_argument("--pitch-file", type=Path, help="Read pitch from file")
    args = parser.parse_args()

    pitch = args.pitch or args.pitch_file.read_text().strip()
    return asyncio.run(run(args.base_url.rstrip("/"), args.skill, pitch))


if __name__ == "__main__":
    sys.exit(main())
