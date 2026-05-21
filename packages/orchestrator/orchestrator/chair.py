"""The Chair — phase controller and verdict synthesizer.

Lives inside the orchestrator process. Not a participant in the debate
by design: the Chair never produces an opinion until Phase 4, and
even then it only synthesises across the others.

Responsibilities:
- Phase 1 (opening) : parallel fan-out via call_investor_skill (orchestrator/main)
- Phase 2 (peer)   : pick most-divergent pairs, sequentially run initiate_debate
- Phase 3 (closing): parallel closing_statement fan-out
- Phase 4 (verdict): internal LLM synthesis -> Verdict artifact
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from pydantic import BaseModel, Field
from sharkhouse_core.a2a_client import call_investor_skill
from sharkhouse_core.budgets import DebateBudget
from sharkhouse_core.llm import StructuredLLM
from sharkhouse_core.models import ClosingStatement, Position, Verdict
from sharkhouse_core.settings import InvestorIdName, get_settings

logger = logging.getLogger(__name__)


_POSITION_RANK = {"invest": 1, "revise": 0, "pass": -1}


def _signed_score(assessment: dict[str, Any]) -> float:
    """Map (position, confidence) to a single signed score on [-1, 1].

    Larger positive = stronger invest stance; larger negative = stronger
    pass stance. Used purely for divergence ranking; not exposed to users.
    """
    pos = assessment.get("position", "revise")
    conf = float(assessment.get("confidence", 0.0))
    base = _POSITION_RANK.get(pos, 0)
    return base * conf


def pick_divergent_pairs(
    assessments: dict[str, dict[str, Any]],
    *,
    max_pairs: int,
) -> list[tuple[str, str]]:
    """Pick up to ``max_pairs`` most-divergent investor pairs from Phase 1.

    Divergence = absolute difference in signed score. The MORE-confident
    side becomes the initiator. Pairs with at least one withdrawn
    investor are skipped. No investor appears in more than one pair so
    we get distinct conversations.
    """
    if max_pairs <= 0:
        return []
    valid = {
        inv: a for inv, a in assessments.items()
        if isinstance(a, dict) and a.get("investor_id") and "position" in a
    }
    if len(valid) < 2:
        return []

    scored = {inv: _signed_score(a) for inv, a in valid.items()}
    pairs: list[tuple[str, str, float]] = []
    invs = sorted(scored)
    for i, a in enumerate(invs):
        for b in invs[i + 1:]:
            divergence = abs(scored[a] - scored[b])
            initiator = a if abs(scored[a]) >= abs(scored[b]) else b
            target = b if initiator == a else a
            pairs.append((initiator, target, divergence))

    pairs.sort(key=lambda p: p[2], reverse=True)

    chosen: list[tuple[str, str]] = []
    used: set[str] = set()
    for initiator, target, _ in pairs:
        if initiator in used or target in used:
            continue
        chosen.append((initiator, target))
        used.add(initiator)
        used.add(target)
        if len(chosen) >= max_pairs:
            break
    return chosen


async def run_peer_debates(
    *,
    debate_id: str,
    pitch: str,
    assessments: dict[str, dict[str, Any]],
    pairs: list[tuple[str, str]],
    timeout: float,
) -> list[dict[str, Any]]:
    """Sequentially run each pair's peer debate via initiate_debate.

    Sequential (not parallel) by design: it reduces cognitive
    load for viewers and keeps shared budget tracking trivial.

    Returns the list of pair-debate transcripts. A failed pair is
    recorded as a stub with an ``error`` field so the rest of the
    debate continues.
    """
    settings = get_settings()
    pair_results: list[dict[str, Any]] = []
    for initiator, target in pairs:
        opponent_assessment = assessments.get(target, {})
        own_assessment = assessments.get(initiator, {})
        envelope = {
            "target_id": target,
            "max_turns": settings.max_peer_turns_per_pair,
            "opponent_assessment": opponent_assessment,
            "own_assessment": own_assessment,
            "pitch": pitch,
        }
        logger.info("chair phase2 pair initiator=%s target=%s", initiator, target)
        try:
            result = await call_investor_skill(
                investor_id=initiator,  # type: ignore[arg-type]
                skill="initiate_debate",
                payload=envelope,
                debate_id=debate_id,
                http_client=None,
                timeout=timeout,
            )
            pair_results.append(result)
        except Exception as exc:  # noqa: BLE001
            logger.warning("chair phase2 pair failed initiator=%s target=%s err=%s",
                           initiator, target, exc)
            pair_results.append({
                "pair": [initiator, target],
                "initiator": initiator,
                "error": str(exc),
                "transcript": [],
            })
    return pair_results


async def run_closing_statements(
    *,
    debate_id: str,
    pitch: str,
    assessments: dict[str, dict[str, Any]],
    peer_debate_turns: list[dict[str, Any]],
    timeout: float,
) -> dict[str, dict[str, Any]]:
    """Parallel closing_statement fan-out. Each investor sees the full
    Phase 1 + Phase 2 transcript."""
    investors: tuple[InvestorIdName, ...] = ("vera", "hiro", "mira", "derek", "priya")

    async def _one(inv: InvestorIdName) -> tuple[str, dict[str, Any]]:
        opening = assessments.get(inv)
        if not isinstance(opening, dict) or "position" not in opening:
            return inv, {"status": "withdrew", "error": "no opening assessment"}
        envelope = {
            "pitch": pitch,
            "opening_assessment": opening,
            "peer_debate_turns": peer_debate_turns,
        }
        try:
            result = await call_investor_skill(
                investor_id=inv,
                skill="closing_statement",
                payload=envelope,
                debate_id=debate_id,
                http_client=None,
                timeout=timeout,
            )
            return inv, result
        except Exception as exc:  # noqa: BLE001
            logger.warning("closing failed inv=%s err=%s", inv, exc)
            return inv, {"status": "withdrew", "error": str(exc)}

    results = await asyncio.gather(*(_one(inv) for inv in investors))
    return dict(results)


_VERDICT_SYSTEM_PROMPT = """\
You are The Chair of a fictional investor debate. You do NOT have your own
opinion on the company; your job is to synthesise across the five distinct
investor personas who have just debated this pitch. You are procedural,
neutral, and concise — think poker dealer, not pundit.

Your task: produce ONLY the synthesis fields below. The orchestrator
attaches the actual per-investor closings server-side; you do NOT need
to (and MUST NOT) repeat them.

Rules:
1. The verdict (invest / pass / revise) should reflect the actual balance
   of final positions, weighted by confidence. If three investors say
   pass and two say invest, the verdict leans pass — but call out the
   real disagreement.
2. consensus_strength is on [0, 1]: 1 = unanimous, 0 = perfectly split.
3. notable_moments must surface the BEST exchanges from Phase 2 (a
   genuine position change, a sharp accusation that landed, a moment
   one investor conceded ground). Two to four bullet-style strings,
   each ≤ 18 words. Quote investors by name. If Phase 2 was empty,
   draw from the closings instead.
4. shareable_headline is ≤ 120 chars, suitable for a social card.
5. summary: 150-300 words. Neutral framing. Reference specific investor
   names. NO marketing copy, NO motivational closer.
6. Do NOT invent investor names beyond vera/hiro/mira/derek/priya.
7. Output MUST be a JSON object with EXACTLY these fields and nothing
   else: verdict, consensus_strength, summary, notable_moments,
   shareable_headline. No markdown fences, no prose outside the JSON.
"""


class _VerdictSynthesis(BaseModel):
    """Subset of Verdict that the LLM produces; per_investor is spliced in
    server-side. Keeps the model output small enough to fit in one round."""

    verdict: Position
    consensus_strength: float = Field(ge=0.0, le=1.0)
    summary: str = Field(min_length=150, max_length=2500)
    notable_moments: list[str] = Field(min_length=2, max_length=4)
    shareable_headline: str = Field(min_length=10, max_length=120)


async def synthesize_verdict(
    *,
    debate_id: str,
    pitch: str,
    closings: dict[str, dict[str, Any]],
    peer_debate_turns: list[dict[str, Any]],
    chair_llm: StructuredLLM,
    budget: DebateBudget,
) -> Verdict:
    """Phase 4: Chair-internal LLM synthesis. No A2A; no tools.

    The LLM produces only the synthesis fields (verdict, consensus,
    summary, notable_moments, headline). The actual ClosingStatement
    objects are spliced in server-side from the data we already have —
    this keeps the prompt response small and guarantees per_investor
    matches the real closings exactly.

    Chair's per-call token cap is 1500 (3x the investor cap) — the
    summary + notable_moments alone can run 350-500 tokens.
    """
    import json

    valid_closings: list[ClosingStatement] = []
    for inv, c in closings.items():  # noqa: B007 — inv unused but reads cleanly
        if isinstance(c, dict) and c.get("investor_id") in {"vera", "hiro", "mira", "derek", "priya"}:
            try:
                valid_closings.append(ClosingStatement.model_validate(c))
            except Exception:  # noqa: BLE001
                continue

    # Deterministic fallback if the LLM call fails entirely — we can still
    # return a meaningful Verdict by summarising the closings directly.
    if not valid_closings:
        raise ValueError("synthesize_verdict requires at least one valid closing")

    user_payload = {
        "pitch_first_300_chars": pitch[:300],
        "closings_by_investor": [c.model_dump() for c in valid_closings],
        "peer_debate_turns": peer_debate_turns,
    }
    user_msg = (
        "Synthesise the verdict. Output ONLY the JSON object with these "
        "fields: verdict, consensus_strength, summary, notable_moments, "
        "shareable_headline. Do NOT include per_investor — the system "
        "attaches that automatically.\n\n"
        f"{json.dumps(user_payload, indent=2)}"
    )

    synthesis = await chair_llm.complete(
        messages=[
            {"role": "system", "content": _VERDICT_SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
        schema=_VerdictSynthesis,
        budget=budget,
        max_tokens=1500,
        thread_id=debate_id,
        metadata={
            "debate_id": debate_id,
            "investor_id": "chair",
            "phase": "verdict_synthesis",
            "framework": "openai-direct",
        },
        run_name="chair-verdict-synthesis",
    )

    return Verdict(
        verdict=synthesis.verdict,
        consensus_strength=synthesis.consensus_strength,
        summary=synthesis.summary,
        per_investor=valid_closings,
        notable_moments=synthesis.notable_moments,
        shareable_headline=synthesis.shareable_headline,
    )


__all__ = [
    "pick_divergent_pairs",
    "run_closing_statements",
    "run_peer_debates",
    "synthesize_verdict",
]
