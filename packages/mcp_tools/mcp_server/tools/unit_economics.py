"""Deterministic unit economics sanity check.

Pure Python — no LLM, no network. Returns PASS / WARN / FAIL on each
dimension with a plain-language summary the LLM can quote directly in
its reasoning.

Heuristics (rough industry sniff-tests, NOT investment-grade):
- CAC:LTV >= 3:1  -> pass; 1.5-3 -> warn; <1.5 -> fail
- Payback months <= 12 -> pass; 13-24 -> warn; >24 -> fail
- Gross margin >= 70% -> pass; 50-70% -> warn; <50% -> fail (SaaS-shaped)
"""

from __future__ import annotations

from ._models import UEVerdict, UnitEconomicsReport


def _ratio_verdict(ratio: float | None) -> UEVerdict:
    if ratio is None:
        return "warn"
    if ratio >= 3.0:
        return "pass"
    if ratio >= 1.5:
        return "warn"
    return "fail"


def _payback_verdict(months: float | None) -> UEVerdict:
    if months is None:
        return "warn"
    if months <= 12:
        return "pass"
    if months <= 24:
        return "warn"
    return "fail"


def _margin_verdict(margin: float | None) -> UEVerdict:
    if margin is None:
        return "warn"
    if margin >= 0.70:
        return "pass"
    if margin >= 0.50:
        return "warn"
    return "fail"


def _overall(parts: list[UEVerdict]) -> UEVerdict:
    if "fail" in parts:
        return "fail"
    if "warn" in parts:
        return "warn"
    return "pass"


def check_unit_economics(
    *,
    cac: float | None,
    ltv: float | None,
    gross_margin: float | None,
    payback_months: float | None = None,
) -> UnitEconomicsReport:
    """Sniff-test unit economics. All inputs optional; missing fields downgrade
    to ``warn`` rather than raising."""

    cac_ltv_ratio = (ltv / cac) if (cac and cac > 0 and ltv) else None
    if payback_months is None and cac and gross_margin and gross_margin > 0 and ltv:
        # Crude payback estimate: months to recoup CAC at LTV-implied monthly margin.
        # Assumes LTV is expressed over 36 months at the given margin.
        monthly_gross_margin = (ltv * gross_margin) / 36
        payback_months = (cac / monthly_gross_margin) if monthly_gross_margin > 0 else None

    cac_ltv_v = _ratio_verdict(cac_ltv_ratio)
    payback_v = _payback_verdict(payback_months)
    margin_v = _margin_verdict(gross_margin)
    overall = _overall([cac_ltv_v, payback_v, margin_v])

    bits: list[str] = []
    if cac_ltv_ratio is not None:
        bits.append(f"LTV:CAC of {cac_ltv_ratio:.1f} ({cac_ltv_v})")
    else:
        bits.append("LTV:CAC could not be computed")
    if payback_months is not None:
        bits.append(f"payback ~{payback_months:.1f} months ({payback_v})")
    if gross_margin is not None:
        bits.append(f"gross margin {gross_margin * 100:.0f}% ({margin_v})")

    summary = (
        f"Unit-economics sniff test: {overall.upper()}. "
        + "; ".join(bits)
        + "."
    )

    return UnitEconomicsReport(
        overall=overall,
        cac_ltv_ratio=cac_ltv_ratio,
        cac_ltv_verdict=cac_ltv_v,
        payback_months_implied=payback_months,
        payback_verdict=payback_v,
        gross_margin_verdict=margin_v,
        summary=summary,
    )


__all__ = ["check_unit_economics"]
