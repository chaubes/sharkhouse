"""Priya's Persona instance — the data the base executor needs at runtime."""

from __future__ import annotations

from investor_template.persona import Persona

from .prompts import (
    PRIYA_BANNED_PHRASES,
    PRIYA_SIGNATURE_PHRASES,
    PRIYA_SYSTEM_PROMPT,
    assess_pitch_user_prompt,
)

PERSONA = Persona(
    investor_id="priya",
    display_name="Priya — The Mission Investor",
    description=(
        "Fictional investor persona that pushes on founder integrity and "
        "second-order effects. Leans invest when others lean pass. "
        "Used in a simulation; not a real fund."
    ),
    system_prompt=PRIYA_SYSTEM_PROMPT,
    banned_phrases=PRIYA_BANNED_PHRASES,
    signature_phrases=PRIYA_SIGNATURE_PHRASES,
    assess_pitch_prompt=assess_pitch_user_prompt,
    challenge_prompt=None,
    respond_prompt=None,
    closing_statement_prompt=None,
)
