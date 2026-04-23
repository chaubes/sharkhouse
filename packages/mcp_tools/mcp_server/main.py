"""sharkhouse MCP server.

Exposes the four tools defined in spec §5 over the streamable HTTP transport
at ``/mcp``. Includes a ``/health`` endpoint so docker-compose can probe
liveness.

Each tool requires ``debate_id`` and ``investor_id`` as parameters; these
key the per-investor rate limit. The investor-side wrapper injects them
automatically so the LLM never has to know.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse

from .rate_limit import ToolRateLimitExceeded, limiter
from .tools.comparables import lookup_comparables
from .tools.tam_sanity import check_tam_sanity
from .tools.unit_economics import check_unit_economics
from .tools.web_search import web_search

logger = logging.getLogger(__name__)

# DNS-rebinding protection: FastMCP defaults to allowing only localhost.
# In docker compose, investors connect via the service hostname "mcp" (or
# the override set in INVESTOR/MCP env), so we whitelist the hosts we
# expect to see. Wildcard via SHARKHOUSE_MCP_ALLOWED_HOSTS for users who
# customise the compose network.
_ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get(
        "SHARKHOUSE_MCP_ALLOWED_HOSTS",
        "mcp,mcp:9000,localhost,localhost:9000,127.0.0.1,127.0.0.1:9000",
    ).split(",")
    if h.strip()
]

mcp = FastMCP(
    name="sharkhouse-mcp",
    instructions=(
        "Sharkhouse research tools. Each tool requires debate_id and "
        "investor_id; these are enforced server-side for rate limiting. "
        "Tools are deterministic where possible; web_search is the only "
        "external-network tool and may be disabled."
    ),
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=_ALLOWED_HOSTS,
    ),
)


def _rate_check(tool: str, debate_id: str, investor_id: str) -> dict[str, Any] | None:
    try:
        limiter.check_and_consume(debate_id, investor_id, tool)
        return None
    except ToolRateLimitExceeded as exc:
        logger.info(
            "rate_limit_exceeded tool=%s investor=%s debate=%s",
            tool, investor_id, debate_id,
        )
        return {
            "error": "rate_limit_exceeded",
            "tool": tool,
            "investor_id": investor_id,
            "limit": exc.limit,
            "attempted": exc.attempted,
            "summary": (
                f"Tool '{tool}' rate-limited: investor {investor_id} has hit the "
                f"per-debate cap of {exc.limit}. Proceed without further "
                f"calls to this tool."
            ),
        }


@mcp.tool()
def unit_economics_check(
    debate_id: str,
    investor_id: str,
    cac: float | None = None,
    ltv: float | None = None,
    gross_margin: float | None = None,
    payback_months: float | None = None,
) -> dict[str, Any]:
    """Sanity-check unit economics. Returns PASS/WARN/FAIL per dimension and
    a quotable plain-language summary. All numeric inputs optional.

    Args:
        debate_id: required for rate limiting; injected by investor wrapper.
        investor_id: required for rate limiting; injected by investor wrapper.
        cac: customer acquisition cost (USD).
        ltv: lifetime value (USD).
        gross_margin: as a fraction in [0, 1] (e.g. 0.78 for 78%).
        payback_months: optional override; otherwise estimated from CAC/LTV/margin.
    """
    err = _rate_check("unit_economics_check", debate_id, investor_id)
    if err:
        return err
    report = check_unit_economics(
        cac=cac, ltv=ltv, gross_margin=gross_margin, payback_months=payback_months
    )
    return report.model_dump()


@mcp.tool()
def tam_sanity_check(
    debate_id: str,
    investor_id: str,
    claimed_tam_usd: int,
    market_category: str,
    country_or_global: str = "global",
) -> dict[str, Any]:
    """Sanity-check a claimed TAM against a curated reference set.
    Returns plausible / inflated / absurd / category_unknown.

    Args:
        debate_id: required for rate limiting.
        investor_id: required for rate limiting.
        claimed_tam_usd: founder's claimed TAM in USD.
        market_category: free-text label, e.g. "dental crm" or "observability".
        country_or_global: scope label, default "global".
    """
    err = _rate_check("tam_sanity_check", debate_id, investor_id)
    if err:
        return err
    report = check_tam_sanity(
        claimed_tam_usd=claimed_tam_usd,
        market_category=market_category,
        country_or_global=country_or_global,
    )
    return report.model_dump()


@mcp.tool()
def comparables_lookup(
    debate_id: str,
    investor_id: str,
    sector: str,
    stage: str | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """Look up comparable companies in the bundled snapshot. Static data —
    NOT live Crunchbase.

    Args:
        debate_id: required for rate limiting.
        investor_id: required for rate limiting.
        sector: sector keyword, e.g. "observability" or "dental".
        stage: optional stage filter, e.g. "public" or "private-late".
        limit: max companies to return (1-25).
    """
    err = _rate_check("comparables_lookup", debate_id, investor_id)
    if err:
        return err
    report = lookup_comparables(sector=sector, stage=stage, limit=limit)
    return report.model_dump()


@mcp.tool()
async def web_search_tool(
    debate_id: str,
    investor_id: str,
    query: str,
    max_results: int = 3,
) -> dict[str, Any]:
    """Web search. Backed by Tavily when configured; returns a structured
    'disabled' response otherwise. Never raises.

    Args:
        debate_id: required for rate limiting.
        investor_id: required for rate limiting.
        query: search query.
        max_results: 1-10, default 3.
    """
    err = _rate_check("web_search", debate_id, investor_id)
    if err:
        return err
    report = await web_search(query=query, max_results=max_results)
    return report.model_dump()


# Custom route piggybacks on the FastMCP starlette app so docker-compose
# can health-check the container the same way it does the others.
@mcp.custom_route("/health", methods=["GET"])
async def health(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "service": "mcp"})


def run() -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass

    port = int(os.environ.get("PORT", "9000"))
    mcp.settings.host = "0.0.0.0"  # noqa: S104 — container service
    mcp.settings.port = port
    logger.info("sharkhouse-mcp listening on 0.0.0.0:%d/mcp", port)
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    run()
