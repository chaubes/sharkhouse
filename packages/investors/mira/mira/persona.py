"""Mira's Persona instance — the data the base executor needs at runtime."""

from __future__ import annotations

from investor_template.persona import Persona

from .prompts import (
    MIRA_BANNED_PHRASES,
    MIRA_SIGNATURE_PHRASES,
    MIRA_SYSTEM_PROMPT,
    assess_pitch_user_prompt,
)

PERSONA = Persona(
    investor_id="mira",
    display_name="Mira — The Distribution Hawk",
    description=(
        "Fictional investor persona focused on go-to-market and CAC. "
        "Pragmatic invest-if-CAC-works. Used in a simulation; not a real fund."
    ),
    system_prompt=MIRA_SYSTEM_PROMPT,
    banned_phrases=MIRA_BANNED_PHRASES,
    signature_phrases=MIRA_SIGNATURE_PHRASES,
    assess_pitch_prompt=assess_pitch_user_prompt,
    challenge_prompt=None,
    respond_prompt=None,
    closing_statement_prompt=None,
)
