"""web_search MCP tool.

Provider routing controlled by the SHARKHOUSE_SEARCH_PROVIDER env var:
- ``tavily``  : queries Tavily API (requires TAVILY_API_KEY)
- ``brave``   : not yet implemented; falls back to disabled
- ``disabled``: returns a structured "search disabled" result so investors
                continue without blocking. This is the v1 OSS-friendly default.
"""

from __future__ import annotations

import logging

from sharkhouse_core.settings import get_settings

from ._models import SearchResult, WebSearchReport

logger = logging.getLogger(__name__)


def _disabled(query: str, reason: str) -> WebSearchReport:
    return WebSearchReport(
        provider="disabled",
        query=query,
        results=[],
        summary=(
            f"web_search disabled ({reason}). Reason no results available for "
            f"{query!r}. Proceed without web data; do not invent a result."
        ),
    )


async def web_search(*, query: str, max_results: int = 3) -> WebSearchReport:
    """Search the web (provider-pluggable). Always returns a report; never
    raises. If the configured provider is unavailable, returns a 'disabled'
    response that the LLM should treat as 'no data, do not invent'."""

    if not query.strip():
        return _disabled(query, "empty query")
    if max_results < 1 or max_results > 10:
        max_results = 3

    settings = get_settings()
    provider = settings.search_provider

    if provider == "disabled":
        return _disabled(query, "provider disabled in env")

    if provider == "tavily":
        key = settings.tavily_api_key
        if key is None:
            return _disabled(query, "TAVILY_API_KEY not set")
        try:
            from tavily import AsyncTavilyClient

            client = AsyncTavilyClient(api_key=key.get_secret_value())
            response = await client.search(
                query=query,
                max_results=max_results,
                search_depth="basic",
            )
            results = [
                SearchResult(
                    title=str(r.get("title", "")),
                    url=str(r.get("url", "")),
                    snippet=str(r.get("content", ""))[:500],
                )
                for r in response.get("results", [])[:max_results]
            ]
            summary = (
                f"Tavily returned {len(results)} result(s) for {query!r}. "
                "Snippets are external content; verify before quoting."
            )
            return WebSearchReport(
                provider="tavily",
                query=query,
                results=results,
                summary=summary,
            )
        except Exception as exc:
            logger.warning("tavily search failed query=%s err=%s", query, exc)
            return _disabled(query, f"tavily error: {exc.__class__.__name__}")

    if provider == "brave":
        # Phase 2 stub: Brave backend can be added when needed; not blocker for
        # the v1 OSS quickstart since users can stay on Tavily or disabled.
        return _disabled(query, "brave backend not yet implemented")

    return _disabled(query, f"unknown provider {provider!r}")


__all__ = ["web_search"]
