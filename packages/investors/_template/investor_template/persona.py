"""Persona descriptor — the per-investor data the base executor needs.

A persona = identity + system prompt + assess_pitch user-prompt builder +
banned/signature phrase lists.

The peer-debate skill prompts (challenge / respond / closing_statement)
are intentionally shared across personas: only the JSON schema and
contextual scaffolding differ per skill, and voice comes from the
system prompt regardless of skill. They live in ``peer_prompts.py``.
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
    assess_pitch_prompt: Callable[[str], str]

    # Kept as forward-compat hooks if a persona ever wants per-skill prompt
    # overrides (e.g. Derek wanting a more acerbic challenge phrasing).
    # Default-None means "use the shared peer_prompts version".
    challenge_prompt_override: Callable | None = None
    respond_prompt_override: Callable | None = None
    closing_statement_prompt_override: Callable | None = None
