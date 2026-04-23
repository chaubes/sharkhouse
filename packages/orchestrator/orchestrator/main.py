"""The Chair — orchestrator entrypoint.

Phase 0 stub: serves /health only. Phase 1 will add /api/pitches and the SSE
relay; Phase 3 will add LangGraph phase orchestration.
"""

from __future__ import annotations

import os

from fastapi import FastAPI

app = FastAPI(title="sharkhouse-orchestrator", version="0.0.1")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "orchestrator"}


def run() -> None:
    import uvicorn

    uvicorn.run(
        "orchestrator.main:app",
        host="0.0.0.0",  # noqa: S104 — container service
        port=int(os.environ.get("PORT", "8000")),
        reload=False,
    )


if __name__ == "__main__":
    run()
