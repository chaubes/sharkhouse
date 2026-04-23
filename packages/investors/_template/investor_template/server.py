"""Shared investor server skeleton.

Phase 0 stub: serves /health and /.well-known/agent.json (placeholder).
Phase 1 will replace this with a real A2A executor wrapped in LangGraph.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException


def build_app(investor_id: str, agent_card_path: Path | None = None) -> FastAPI:
    """Build a FastAPI app for a given investor identity."""
    app = FastAPI(title=f"sharkhouse-{investor_id}", version="0.0.1")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": investor_id}

    @app.get("/.well-known/agent.json")
    def agent_card() -> dict:
        if agent_card_path is None or not agent_card_path.exists():
            # Phase 0 placeholder so the route exists for compose health checks.
            return {"name": investor_id, "stub": True}
        try:
            return json.loads(agent_card_path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            raise HTTPException(500, f"agent card unreadable: {exc}") from exc

    return app


def run_investor(investor_id: str, default_port: int, agent_card_path: Path | None = None) -> None:
    import uvicorn

    app = build_app(investor_id, agent_card_path=agent_card_path)
    uvicorn.run(
        app,
        host="0.0.0.0",  # noqa: S104
        port=int(os.environ.get("PORT", str(default_port))),
    )


__all__ = ["build_app", "run_investor"]
