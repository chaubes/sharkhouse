"""Persona descriptor — the per-investor data the base executor needs.

A persona = system prompt + skill-specific user-prompt builders + banned
phrase list + identity fields. Each investor package builds one Persona
instance and hands it to ``run_investor_app``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

InvestorIdName = Literal["vera", "hiro", "mira", "derek", "priya"]


@dataclass(frozen=True)
class Persona:
    """All persona-specific data the base executor needs to run an investor."""

    investor_id: InvestorIdName
    display_name: str            # "Vera — The YC Believer"
    description: str             # appears in agent card
    system_prompt: str           # the §6.5 persona contract
    banned_phrases: tuple[str, ...]
    signature_phrases: tuple[str, ...]

    # Per-skill user-prompt builders. Phase 1 only exercises assess_pitch;
    # Phase 4 wires the rest. Builders missing here yield a clean "not yet
    # implemented" response from the executor, never an exception.
    assess_pitch_prompt: Callable[[str], str]
    challenge_prompt: Callable[[str], str] | None = None
    respond_prompt: Callable[[str], str] | None = None
    closing_statement_prompt: Callable[[str], str] | None = None
