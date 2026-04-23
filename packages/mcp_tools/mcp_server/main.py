"""MCP tools server entrypoint.

Phase 0 stub: serves /health only. Phase 2 will add the four MCP tools.
"""

from __future__ import annotations

import os

from fastapi import FastAPI

app = FastAPI(title="sharkhouse-mcp", version="0.0.1")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "mcp"}


def run() -> None:
    import uvicorn

    uvicorn.run(
        "mcp_server.main:app",
        host="0.0.0.0",  # noqa: S104
        port=int(os.environ.get("PORT", "9000")),
        reload=False,
    )


if __name__ == "__main__":
    run()
