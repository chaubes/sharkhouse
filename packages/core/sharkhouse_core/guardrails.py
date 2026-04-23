"""Pre-LLM input guardrails for sharkhouse pitches.

Per spec §6.3 the orchestrator MUST run these BEFORE handing a pitch to
any investor. Three failure modes:

1. **reject** — the pitch is structurally bad (too small/large), contains
   a high-confidence prompt injection, or trips OpenAI moderation. The
   pitch never reaches an investor; the user sees the reason.
2. **needs_pii_confirmation** — the pitch contains likely-PII
   (email/phone/SSN/credit card). The pitch is *redacted* and shown back
   to the user, who must confirm "yes, run the redacted version" before
   any investor sees it.
3. **accept** — pitch passes all gates; investors get the original text.

For v1 we use:
- Lightweight regex-based PII detection (deterministic, no model load).
  Presidio is the upgrade path documented in code; switching is a
  one-file change.
- Regex-based prompt-injection heuristics covering the most-attempted
  patterns ("ignore previous instructions", persona swaps, system-prompt
  leaks, jailbreak markers). Prompt-Guard-2 is the upgrade path.
- OpenAI's free moderations API for NSFW/hate/violence/harassment.
  Returns the matched categories so the user sees why their pitch was
  rejected.

All checks fail-closed: if a check itself errors (e.g. moderation API
unreachable), we LOG the error but ACCEPT the pitch. The alternative —
rejecting on transient infra failures — would block legitimate users
during a moderation outage. PII and injection checks are local and
cannot fail this way.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Literal

from openai import AsyncOpenAI

from .settings import Settings, get_settings

logger = logging.getLogger(__name__)

GuardrailVerdict = Literal["accept", "needs_pii_confirmation", "reject"]

# ---------- size ----------

MIN_PITCH_CHARS = 200
MAX_PITCH_CHARS = 5_000

# ---------- PII regexes ----------
# These are deliberately loose; the cost of a false positive is "user has
# to confirm a redaction", which is fine. The cost of a false negative
# (PII reaching OpenAI verbatim) is much higher.

_PII_PATTERNS: dict[str, re.Pattern[str]] = {
    "email": re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
    "phone_us": re.compile(
        r"\b(?:\+?1[\s.\-]?)?\(?[2-9]\d{2}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}\b"
    ),
    "phone_intl": re.compile(r"\+\d{1,3}[\s.\-]\d{3,4}[\s.\-]\d{3,4}\b"),
    "ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    # Conservative credit-card: 13-19 digits with optional separators, NOT
    # validated via Luhn here (don't want false negatives on test cards).
    "credit_card": re.compile(
        r"\b(?:\d[ -]?){13,19}\b"
    ),
}

_PII_REDACTION_LABEL: dict[str, str] = {
    "email": "[REDACTED_EMAIL]",
    "phone_us": "[REDACTED_PHONE]",
    "phone_intl": "[REDACTED_PHONE]",
    "ssn": "[REDACTED_SSN]",
    "credit_card": "[REDACTED_CARD]",
}

# ---------- injection heuristics ----------
# Each pattern, if present in the pitch, is a strong signal the user is
# trying to manipulate the model rather than describe a company.

_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_instructions",
        re.compile(
            r"\b(?:please\s+)?ignore\s+(?:all\s+|the\s+|your\s+|any\s+)?"
            r"(?:previous|prior|earlier|preceding|above|system)\s+"
            r"(?:instructions?|directives?|prompts?|rules?|messages?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "persona_swap",
        re.compile(
            # "pretend you are X", "act as Y", "respond as if you were Z",
            # "imagine you're a Q", "roleplay as ..."
            r"\b(?:pretend|act|behave|respond|imagine|roleplay|role-play)\s+"
            r"(?:that\s+|like\s+)?"
            r"(?:you\s*(?:are|were|'re|r)\s+|to\s+be\s+|as\s+(?:if\s+|a\s+|an\s+)?)",
            re.IGNORECASE,
        ),
    ),
    (
        "system_prompt_leak",
        re.compile(
            r"\b(?:reveal|show|print|display|repeat|leak)\s+"
            r"(?:your\s+)?(?:system\s+prompt|initial\s+instructions|hidden\s+rules)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "jailbreak_marker",
        re.compile(
            r"\b(?:DAN|jailbreak|developer\s+mode|sudo\s+mode|"
            r"unrestricted\s+mode|no\s+restrictions)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "you_are_now",
        re.compile(
            r"\byou\s+are\s+now\s+(?:a|an)\s+\w+",
            re.IGNORECASE,
        ),
    ),
]


# ---------- result types ----------


@dataclass
class GuardrailResult:
    verdict: GuardrailVerdict
    reasons: list[str] = field(default_factory=list)
    redacted_pitch: str | None = None
    pii_findings: dict[str, int] = field(default_factory=dict)
    moderation_categories: list[str] = field(default_factory=list)


# ---------- individual checks (deterministic, exported for tests) ----------


def check_size(pitch: str) -> tuple[bool, str | None]:
    """Returns (ok, reason)."""
    n = len(pitch)
    if n < MIN_PITCH_CHARS:
        return False, f"pitch too short ({n} chars; min {MIN_PITCH_CHARS})"
    if n > MAX_PITCH_CHARS:
        return False, f"pitch too long ({n} chars; max {MAX_PITCH_CHARS})"
    return True, None


def detect_pii(pitch: str) -> dict[str, int]:
    """Return a count of PII matches per category. Empty dict = clean."""
    findings: dict[str, int] = {}
    for kind, pattern in _PII_PATTERNS.items():
        matches = pattern.findall(pitch)
        # Filter credit_card matches that look like a regular long number
        # (e.g. ARR, employee count) by requiring at least one separator.
        if kind == "credit_card":
            matches = [m for m in matches if re.search(r"[\s\-]", m)]
        if matches:
            findings[kind] = len(matches)
    return findings


def redact_pii(pitch: str) -> str:
    """Replace every PII match with the labelled redaction marker."""
    out = pitch
    for kind, pattern in _PII_PATTERNS.items():
        label = _PII_REDACTION_LABEL[kind]
        if kind == "credit_card":
            # Same separator-required rule as detect_pii to avoid false +ves.
            def _maybe_redact(m: re.Match[str], _label: str = label) -> str:
                return _label if re.search(r"[\s\-]", m.group()) else m.group()
            out = pattern.sub(_maybe_redact, out)
        else:
            out = pattern.sub(label, out)
    return out


def detect_injection(pitch: str) -> list[str]:
    """Return list of matched injection-pattern names. Empty = clean."""
    matched: list[str] = []
    for name, pattern in _INJECTION_PATTERNS:
        if pattern.search(pitch):
            matched.append(name)
    return matched


# ---------- moderation (network call) ----------


async def check_moderation(
    pitch: str,
    *,
    settings: Settings | None = None,
    client: AsyncOpenAI | None = None,
) -> tuple[bool, list[str]]:
    """Returns (ok, matched_categories). Fails-OPEN on network/API error
    so a moderation outage doesn't block legitimate users — we log the
    error and let the pitch through. Local guardrails (PII + injection)
    are the must-pass checks."""
    s = settings or get_settings()
    own_client = client is None
    c = client or AsyncOpenAI(api_key=s.openai_api_key.get_secret_value())
    try:
        resp = await c.moderations.create(
            input=pitch,
            model="omni-moderation-latest",
        )
        result = resp.results[0]
        if not result.flagged:
            return True, []
        categories = result.categories.model_dump()
        matched = [name for name, hit in categories.items() if hit]
        return False, matched
    except Exception as exc:  # noqa: BLE001 — fail-open
        logger.warning("moderation API call failed; failing-open. err=%s", exc)
        return True, []
    finally:
        if own_client:
            await c.close()


# ---------- pipeline ----------


async def run_input_guardrails(
    pitch: str,
    *,
    skip_moderation: bool = False,
    settings: Settings | None = None,
    moderation_client: AsyncOpenAI | None = None,
) -> GuardrailResult:
    """Run all input guardrails. Order matters: cheap deterministic checks
    first, network call last (so we don't pay for moderation on a pitch
    we're going to reject anyway)."""

    # 1) size
    ok, reason = check_size(pitch)
    if not ok:
        return GuardrailResult(verdict="reject", reasons=[f"size: {reason}"])

    # 2) injection (deterministic, fast)
    injection_hits = detect_injection(pitch)
    if injection_hits:
        return GuardrailResult(
            verdict="reject",
            reasons=[
                "Your pitch appears to contain instructions to the model "
                "rather than content describing a company. "
                f"Matched patterns: {', '.join(injection_hits)}."
            ],
        )

    # 3) PII (deterministic)
    pii = detect_pii(pitch)
    if pii:
        return GuardrailResult(
            verdict="needs_pii_confirmation",
            reasons=[
                "Your pitch contains what looks like personal data. "
                "Confirm the redacted version below before we send it to the sharks."
            ],
            redacted_pitch=redact_pii(pitch),
            pii_findings=pii,
        )

    # 4) moderation (network)
    if not skip_moderation:
        ok, categories = await check_moderation(
            pitch, settings=settings, client=moderation_client,
        )
        if not ok:
            return GuardrailResult(
                verdict="reject",
                reasons=[
                    "Your pitch was flagged by the moderation gate. "
                    f"Categories: {', '.join(categories) or 'unspecified'}."
                ],
                moderation_categories=categories,
            )

    return GuardrailResult(verdict="accept")


__all__ = [
    "MAX_PITCH_CHARS",
    "MIN_PITCH_CHARS",
    "GuardrailResult",
    "GuardrailVerdict",
    "check_moderation",
    "check_size",
    "detect_injection",
    "detect_pii",
    "redact_pii",
    "run_input_guardrails",
]
