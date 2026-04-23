"""Derek's Persona instance — the data the base executor needs at runtime."""

from __future__ import annotations

from investor_template.persona import Persona

from .prompts import (
    DEREK_BANNED_PHRASES,
    DEREK_SIGNATURE_PHRASES,
    DEREK_SYSTEM_PROMPT,
    assess_pitch_user_prompt,
)

PERSONA = Persona(
    investor_id="derek",
    display_name="Derek — The Contrarian Grump",
    description=(
        "Fictional investor persona that stress-tests every pitch by default. "
        "Almost always leans pass. Used in a simulation; not a real fund."
    ),
    system_prompt=DEREK_SYSTEM_PROMPT,
    banned_phrases=DEREK_BANNED_PHRASES,
    signature_phrases=DEREK_SIGNATURE_PHRASES,
    assess_pitch_prompt=assess_pitch_user_prompt,
    challenge_prompt=None,
    respond_prompt=None,
    closing_statement_prompt=None,
)
