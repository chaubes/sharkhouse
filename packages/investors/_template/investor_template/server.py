"""Build an A2A-compliant FastAPI app for an investor persona.

Replaces the Phase 0 stub. The app exposes:

- ``GET  /health``  — liveness probe (used by docker-compose)
- ``GET  /.well-known/agent-card.json`` — A2A agent card discovery
- ``POST /a2a``     — JSON-RPC endpoint dispatching to the InvestorExecutor
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterable
from pathlib import Path

from a2a.server.agent_execution import AgentExecutor
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from fastapi import FastAPI

from .executor import InvestorExecutor
from .persona import Persona

logger = logging.getLogger(__name__)

A2A_RPC_PATH = "/a2a"
AGENT_CARD_PATH = "/.well-known/agent-card.json"


def _load_skills_from_card_json(card_path: Path) -> list[AgentSkill]:
    """Read skills out of the human-authored agent_card.json file.

    The JSON file is the single source of truth for skill metadata so
    persona authors don't have to learn the protobuf API. We translate
    here.
    """
    raw = json.loads(card_path.read_text())
    skills_raw: Iterable[dict] = raw.get("skills", [])
    return [
        AgentSkill(
            id=s["id"],
            name=s.get("name", s["id"]),
            description=s.get("description", ""),
            tags=list(s.get("tags", [])),
        )
        for s in skills_raw
    ]


def build_agent_card(
    persona: Persona,
    *,
    public_url: str,
    card_json_path: Path,
) -> AgentCard:
    """Compose an a2a-sdk AgentCard from a Persona + the human JSON file.

    The JSON file holds presentation-friendly fields (name, skills);
    the Python code injects the runtime URL.
    """
    raw = json.loads(card_json_path.read_text())
    return AgentCard(
        name=raw.get("name", persona.display_name),
        description=raw.get("description", persona.description),
        version=raw.get("version", "1.0.0"),
        capabilities=AgentCapabilities(
            streaming=False,
            push_notifications=False,
        ),
        default_input_modes=raw.get("defaultInputModes", ["application/json"]),
        default_output_modes=raw.get("defaultOutputModes", ["application/json"]),
        skills=_load_skills_from_card_json(card_json_path),
        supported_interfaces=[
            AgentInterface(
                protocol_binding="JSONRPC",
                url=f"{public_url.rstrip('/')}{A2A_RPC_PATH}",
                protocol_version="0.3.0",
            ),
        ],
    )


def build_app(
    persona: Persona,
    *,
    public_url: str,
    card_json_path: Path,
    executor: AgentExecutor | None = None,
) -> FastAPI:
    """Construct an A2A-compliant FastAPI app for the given persona."""
    card = build_agent_card(persona, public_url=public_url, card_json_path=card_json_path)
    task_store = InMemoryTaskStore()
    executor = executor or InvestorExecutor(persona)

    handler = DefaultRequestHandler(
        agent_executor=executor,
        task_store=task_store,
        agent_card=card,
    )

    app = FastAPI(title=f"sharkhouse-{persona.investor_id}", version="0.1.0")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": persona.investor_id}

    # A2A SDK returns starlette Routes — extend FastAPI's router with them.
    # enable_v0_3_compat=True so clients using the v0.3 method names
    # ("message/send", "tasks/get", ...) work alongside the new gRPC-style
    # names. Our agent card declares protocolVersion 0.3.0.
    rpc_routes = create_jsonrpc_routes(handler, rpc_url=A2A_RPC_PATH, enable_v0_3_compat=True)
    card_routes = create_agent_card_routes(card, card_url=AGENT_CARD_PATH)
    app.router.routes.extend(rpc_routes)
    app.router.routes.extend(card_routes)

    logger.info(
        "investor app built id=%s skills=%d url=%s",
        persona.investor_id,
        len(card.skills),
        public_url,
    )
    return app


def run_investor(
    persona: Persona,
    *,
    default_port: int,
    card_json_path: Path,
    public_url: str | None = None,
    executor: AgentExecutor | None = None,
) -> None:
    """Boot a uvicorn server for an investor persona.

    ``executor`` lets a persona plug in a framework-specific
    AgentExecutor — e.g., LangGraphInvestorExecutor for Hiro,
    ADKInvestorExecutor for Derek. Defaults to the direct-OpenAI
    InvestorExecutor if omitted.
    """
    # Load .env into os.environ for local-dev runs (compose uses env_file).
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass

    import uvicorn

    port = int(os.environ.get("PORT", str(default_port)))
    resolved_url = public_url or os.environ.get(
        f"INVESTOR_URL_{persona.investor_id.upper()}",
        f"http://{persona.investor_id}:{port}",
    )
    app = build_app(
        persona,
        public_url=resolved_url,
        card_json_path=card_json_path,
        executor=executor,
    )
    uvicorn.run(
        app,
        host="0.0.0.0",  # noqa: S104 — container service
        port=port,
    )


__all__ = [
    "AGENT_CARD_PATH",
    "A2A_RPC_PATH",
    "build_agent_card",
    "build_app",
    "run_investor",
]
