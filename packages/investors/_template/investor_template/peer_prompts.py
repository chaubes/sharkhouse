"""Shared user-prompt scaffolds for the peer-debate skills.

The system prompt (per persona) carries the voice. These scaffolds give
the model the schema and the available context. Persona prompts.py
modules import these and bind the persona's investor_id.
"""

from __future__ import annotations

import json
from typing import Any


def challenge_user_prompt(
    *,
    investor_id: str,
    pitch: str,
    opponent_id: str,
    opponent_assessment: dict[str, Any],
) -> str:
    """User-message for the `challenge` skill.

    The investor was given another investor's Phase 1 position and asked to
    produce a sharp critique of it.
    """
    return f"""\
Phase 2 — peer debate.

You are challenging {opponent_id}'s opening assessment. Below is the
original pitch they evaluated, then their assessment.

<pitch>
{pitch.strip()}
</pitch>

<opponent_assessment>
{json.dumps(opponent_assessment, indent=2)}
</opponent_assessment>

Produce a JSON object matching EXACTLY this schema (no extra fields,
no markdown fences, no prose outside the JSON):

{{
  "challenger_id": "{investor_id}",
  "target_id": "{opponent_id}",
  "attack_points": [<1 to 3 short attack-point strings, each naming a SPECIFIC weak point in {opponent_id}'s reasoning>],
  "narrative": "<80 to 200 words. In YOUR voice. Direct. Pointed. Quote {opponent_id}'s reasoning back at them when it helps.>"
}}
"""


def respond_user_prompt(
    *,
    investor_id: str,
    responder_id: str,
    pitch: str,
    incoming_turn: dict[str, Any],
    transcript_so_far: list[dict[str, Any]],
    turn_number: int,
) -> str:
    """User-message for the `respond` skill.

    ``incoming_turn`` is the artifact from the OTHER investor's most recent
    move (a challenge or a prior response). ``transcript_so_far`` is the
    ordered list of artifacts in this pair's exchange (excluding the
    incoming turn).
    """
    incoming_role = "challenge" if incoming_turn.get("attack_points") else "response"
    other_id = incoming_turn.get("challenger_id") or incoming_turn.get("responder_id") or "opponent"

    return f"""\
Phase 2 — peer debate, turn {turn_number}.

{other_id} just sent you a {incoming_role}. Below: the pitch under
debate, the prior turns in this pair's exchange, then the incoming
turn you must respond to.

<pitch>
{pitch.strip()}
</pitch>

<transcript_so_far>
{json.dumps(transcript_so_far, indent=2) if transcript_so_far else "(no prior turns)"}
</transcript_so_far>

<incoming_turn from="{other_id}">
{json.dumps(incoming_turn, indent=2)}
</incoming_turn>

Choose a position_change honestly:
- "hold"    : your view is unchanged.
- "soften"  : you are LESS confident in your prior position (e.g. moving
              from invest to revise, or pass to revise).
- "harden"  : you are MORE confident in your prior position.
- "flip"    : you have changed your verdict to the opposite side.
Use "flip" sparingly — only if the incoming turn genuinely surfaced
something you missed. Reviewers will lose interest if every persona
flips at the slightest pressure.

Produce a JSON object matching EXACTLY this schema (no extra fields,
no markdown fences):

{{
  "responder_id": "{responder_id}",
  "responding_to": "{other_id}",
  "turn_number": {turn_number},
  "position_change": "hold" | "soften" | "harden" | "flip",
  "narrative": "<80 to 200 words. In YOUR voice. Engage with their attack point directly; do not deflect.>"
}}
"""


def closing_statement_user_prompt(
    *,
    investor_id: str,
    pitch: str,
    opening_assessment: dict[str, Any],
    peer_debate_turns: list[dict[str, Any]],
) -> str:
    """User-message for the `closing_statement` skill.

    Each investor sees their own opening, every peer-debate turn from
    Phase 2 (whether they participated or watched), and produces their
    final verdict + a confidence delta vs their opening.
    """
    opening_confidence = opening_assessment.get("confidence", 0.5)
    return f"""\
Phase 3 — closing statement.

The pitch:
<pitch>
{pitch.strip()}
</pitch>

Your own opening assessment:
<opening_assessment>
{json.dumps(opening_assessment, indent=2)}
</opening_assessment>

The full peer-debate transcript from Phase 2 (you may or may not have
participated; either way you saw it):
<peer_debate_turns>
{json.dumps(peer_debate_turns, indent=2) if peer_debate_turns else "(no peer turns occurred)"}
</peer_debate_turns>

Produce your final closing statement as a JSON object matching EXACTLY
this schema (no extra fields, no markdown fences):

{{
  "investor_id": "{investor_id}",
  "final_position": "invest" | "pass" | "revise",
  "confidence": <float 0..1>,
  "final_confidence_delta": <float -1..1, signed change vs your opening confidence of {opening_confidence}>,
  "narrative": "<60 to 120 words. In YOUR voice. Brief. Decisive. If you changed your mind during the peer debate, say what changed it.>"
}}
"""


__all__ = [
    "challenge_user_prompt",
    "closing_statement_user_prompt",
    "respond_user_prompt",
]
