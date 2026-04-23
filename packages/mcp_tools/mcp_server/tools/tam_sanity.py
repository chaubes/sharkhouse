"""Deterministic TAM plausibility check against the bundled market_sizes.json.

Loose keyword matching against a curated reference set. Returns plausible /
inflated / absurd / category_unknown with a quotable summary.

Thresholds (claimed / reference):
- ratio <= 1.5 -> plausible
- 1.5 < ratio <= 5  -> inflated
- ratio > 5         -> absurd
- claimed < 1% of reference -> plausible (under-claiming is fine)
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from ._models import TAMSanityReport, TAMVerdict

_DATA_PATH = Path(__file__).parent.parent / "data" / "market_sizes.json"


@lru_cache(maxsize=1)
def _load_categories() -> list[dict]:
    raw = json.loads(_DATA_PATH.read_text())
    return list(raw.get("categories", []))


def _match_category(category_label: str) -> dict | None:
    label = category_label.lower().strip()
    for cat in _load_categories():
        for kw in cat.get("keywords", []):
            if kw.lower() in label:
                return cat
    return None


def _ratio_to_verdict(ratio: float) -> TAMVerdict:
    if ratio <= 1.5:
        return "plausible"
    if ratio <= 5.0:
        return "inflated"
    return "absurd"


def check_tam_sanity(
    *,
    claimed_tam_usd: int,
    market_category: str,
    country_or_global: str = "global",
) -> TAMSanityReport:
    """Compare a claimed TAM against the curated reference set."""

    if claimed_tam_usd < 0:
        raise ValueError("claimed_tam_usd must be non-negative")

    cat = _match_category(market_category)
    if cat is None:
        return TAMSanityReport(
            verdict="category_unknown",
            matched_category_id=None,
            reference_tam_usd=None,
            claimed_tam_usd=claimed_tam_usd,
            ratio_claimed_to_reference=None,
            summary=(
                f"Category {market_category!r} not in the reference set; "
                f"cannot sanity-check TAM. Treat the claimed ${claimed_tam_usd:,} "
                f"as unverified."
            ),
        )

    ref_tam = int(cat["tam_usd"])
    ratio = claimed_tam_usd / ref_tam if ref_tam > 0 else 0.0
    verdict = _ratio_to_verdict(ratio)

    summary = (
        f"Claimed TAM ${claimed_tam_usd:,} vs reference category "
        f"{cat['id']} (~${ref_tam:,}, {country_or_global}): "
        f"{ratio:.2f}x reference -> {verdict}. "
        f"Reference notes: {cat.get('notes', '')}"
    )

    return TAMSanityReport(
        verdict=verdict,
        matched_category_id=cat["id"],
        reference_tam_usd=ref_tam,
        claimed_tam_usd=claimed_tam_usd,
        ratio_claimed_to_reference=ratio,
        summary=summary,
    )


__all__ = ["check_tam_sanity"]
