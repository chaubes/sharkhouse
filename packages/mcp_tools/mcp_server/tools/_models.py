"""Shared Pydantic models for MCP tool inputs and outputs.

Tool outputs are designed to be useful to the LLM AND to the orchestrator
- structured fields for the orchestrator to display + a `summary` string
the LLM can quote directly in its reasoning.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# ---------- unit_economics_check ----------

UEVerdict = Literal["pass", "warn", "fail"]


class UnitEconomicsReport(BaseModel):
    overall: UEVerdict
    cac_ltv_ratio: float | None = None
    cac_ltv_verdict: UEVerdict
    payback_months_implied: float | None = None
    payback_verdict: UEVerdict
    gross_margin_verdict: UEVerdict
    summary: str = Field(..., description="One-paragraph plain-language summary the LLM can quote.")


# ---------- tam_sanity_check ----------

TAMVerdict = Literal["plausible", "inflated", "absurd", "category_unknown"]


class TAMSanityReport(BaseModel):
    verdict: TAMVerdict
    matched_category_id: str | None = None
    reference_tam_usd: int | None = None
    claimed_tam_usd: int
    ratio_claimed_to_reference: float | None = None
    summary: str


# ---------- comparables_lookup ----------


class ComparableCompany(BaseModel):
    name: str
    sector: str
    stage: str
    founded: int | None = None
    outcome: str | None = None
    valuation_peak_usd: int | None = None
    key_lesson: str | None = None


class ComparablesReport(BaseModel):
    matched_sector: str | None = None
    requested_stage: str | None = None
    companies: list[ComparableCompany]
    summary: str


# ---------- web_search ----------


class SearchResult(BaseModel):
    title: str
    url: str
    snippet: str


class WebSearchReport(BaseModel):
    provider: Literal["tavily", "brave", "disabled"]
    query: str
    results: list[SearchResult]
    summary: str


__all__ = [
    "ComparableCompany",
    "ComparablesReport",
    "SearchResult",
    "TAMSanityReport",
    "TAMVerdict",
    "UEVerdict",
    "UnitEconomicsReport",
    "WebSearchReport",
]
