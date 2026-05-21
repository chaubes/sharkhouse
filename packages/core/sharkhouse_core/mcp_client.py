"""Lightweight MCP client wrapper for the investor agents.

Each ``MCPToolset`` instance opens a single streamable-HTTP session against
the sharkhouse MCP server, lists the available tools at boot, and exposes:

- ``openai_tool_definitions()`` -> the JSON schemas for OpenAI's
  chat.completions ``tools=[...]`` parameter.
- ``call_tool(name, args)``     -> invoke a tool and return the parsed
  JSON payload (or a ``{"error": ...}`` dict on failure — never raises).

The toolset is async-context-managed so the underlying HTTP client and
MCP session close cleanly.

Why a thin wrapper rather than ``langchain-mcp-adapters``: keeps the
dependency surface narrow and the call path explicit (one transport
choice, one schema translation, one tool-call envelope). The adapter is
useful when you want LangChain's full tool-binding machinery; here we
only need OpenAI tool-calling.
"""

from __future__ import annotations

import json
import logging
from contextlib import AsyncExitStack
from types import TracebackType
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

logger = logging.getLogger(__name__)


class MCPToolset:
    """Async-context-managed connection to a single MCP server."""

    def __init__(self, server_url: str, *, timeout_seconds: float = 30.0) -> None:
        self._url = server_url.rstrip("/")
        self._timeout = timeout_seconds
        self._stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None
        self._tool_schemas: list[dict[str, Any]] = []

    async def __aenter__(self) -> MCPToolset:
        self._stack = AsyncExitStack()
        await self._stack.__aenter__()
        try:
            transport = await self._stack.enter_async_context(
                streamablehttp_client(self._url, timeout=self._timeout)
            )
            read_stream, write_stream, _get_session_id = transport
            self._session = await self._stack.enter_async_context(
                ClientSession(read_stream, write_stream)
            )
            await self._session.initialize()
            await self._refresh_tools()
            return self
        except Exception:
            await self._stack.__aexit__(None, None, None)
            raise

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._stack is not None:
            await self._stack.__aexit__(exc_type, exc, tb)
            self._stack = None
            self._session = None

    async def _refresh_tools(self) -> None:
        if self._session is None:
            return
        listed = await self._session.list_tools()
        self._tool_schemas = []
        for tool in listed.tools:
            schema = tool.inputSchema or {"type": "object", "properties": {}}
            self._tool_schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description or "",
                        "parameters": schema,
                    },
                }
            )

    def openai_tool_definitions(self) -> list[dict[str, Any]]:
        """OpenAI-compatible function definitions for chat.completions(tools=...)."""
        return list(self._tool_schemas)

    def tool_names(self) -> list[str]:
        return [t["function"]["name"] for t in self._tool_schemas]

    async def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Invoke an MCP tool. Returns the structured payload or a ``{"error": ...}``
        dict on failure. Never raises so the LLM loop can keep going."""
        if self._session is None:
            return {"error": "no_session", "summary": "MCP session not initialised."}
        try:
            result = await self._session.call_tool(name, arguments=args)
        except Exception as exc:
            logger.warning("mcp call_tool failed name=%s err=%s", name, exc)
            return {
                "error": "tool_call_failed",
                "summary": f"MCP call to {name!r} failed: {exc}",
            }

        # FastMCP returns content + structuredContent. Prefer structured.
        if getattr(result, "structuredContent", None):
            return dict(result.structuredContent or {})
        # fallback: text content -> try JSON-parse
        for block in getattr(result, "content", []) or []:
            text = getattr(block, "text", None)
            if text:
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, dict):
                        return parsed
                except (ValueError, TypeError):
                    continue
        return {
            "error": "no_structured_content",
            "summary": f"Tool {name!r} returned no structured content.",
        }


__all__ = ["MCPToolset"]
