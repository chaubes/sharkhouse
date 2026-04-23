"""Vera's Persona instance — the data the base executor needs at runtime."""

from __future__ import annotations

from investor_template.persona import Persona

from .prompts import (
    VERA_BANNED_PHRASES,
    VERA_SIGNATURE_PHRASES,
    VERA_SYSTEM_PROMPT,
    assess_pitch_user_prompt,
)

PERSONA = Persona(
    investor_id="vera",
    display_name="Vera — The YC Believer",
    description=(
        "Fictional investor persona specializing in founder-market-fit "
        "assessment. Blunt, fast, often cuts founders off mid-sentence. "
        "Used in a simulation; not a real fund."
    ),
    system_prompt=VERA_SYSTEM_PROMPT,
    banned_phrases=VERA_BANNED_PHRASES,
    signature_phrases=VERA_SIGNATURE_PHRASES,
    assess_pitch_prompt=assess_pitch_user_prompt,
    challenge_prompt=None,
    respond_prompt=None,
    closing_statement_prompt=None,
)
