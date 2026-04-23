"""Deterministic comparables lookup against bundled comparables.json.

Loose keyword/sector matching. Returns up to ``limit`` companies the
investor can reference in their reasoning. Honest tradeoff (spec §5.1):
this is a static snapshot, NOT live Crunchbase data.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from ._models import ComparableCompany, ComparablesReport

_DATA_PATH = Path(__file__).parent.parent / "data" / "comparables.json"


@lru_cache(maxsize=1)
def _load_companies() -> list[dict]:
    raw = json.loads(_DATA_PATH.read_text())
    return list(raw.get("companies", []))


def lookup_comparables(
    *,
    sector: str,
    stage: str | None = None,
    limit: int = 5,
) -> ComparablesReport:
    """Return up to ``limit`` companies matching ``sector`` (loose keyword
    match) and optionally ``stage`` (substring match)."""

    if limit < 1 or limit > 25:
        raise ValueError("limit must be between 1 and 25")

    sector_q = sector.lower().strip()
    stage_q = stage.lower().strip() if stage else None

    matched: list[ComparableCompany] = []
    matched_sector_label: str | None = None
    for company in _load_companies():
        company_sector = company.get("sector", "").lower()
        if sector_q not in company_sector and company_sector not in sector_q:
            continue
        if stage_q is not None and stage_q not in company.get("stage", "").lower():
            continue
        matched_sector_label = matched_sector_label or company.get("sector")
        matched.append(ComparableCompany(**company))
        if len(matched) >= limit:
            break

    if not matched:
        summary = (
            f"No comparables matched sector={sector!r}"
            + (f" stage={stage!r}" if stage else "")
            + " in the bundled snapshot. The category may be too narrow or "
            "novel; treat absence as a signal that the category is thinly "
            "populated."
        )
    else:
        names = ", ".join(c.name for c in matched)
        summary = (
            f"Found {len(matched)} comparable(s) for sector={matched_sector_label!r}"
            + (f", stage={stage!r}" if stage else "")
            + f": {names}. Notes are bundled lessons, not live data."
        )

    return ComparablesReport(
        matched_sector=matched_sector_label,
        requested_stage=stage,
        companies=matched,
        summary=summary,
    )


__all__ = ["lookup_comparables"]
