"""Typed env config for the entire sharkhouse stack.

One ``Settings`` instance is constructed at boot per process and shared via
``get_settings()``. All env vars listed in ``.env.example`` are mirrored here;
missing optional vars fall back to safe defaults so the local docker stack
boots cleanly with only ``OPENAI_API_KEY`` set.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

SearchProvider = Literal["brave", "tavily", "disabled"]
InvestorIdName = Literal["vera", "hiro", "mira", "derek", "priya"]


class Settings(BaseSettings):
    """Process-wide configuration loaded from environment / .env.

    `extra='ignore'` lets the same .env feed both Python services and the
    Next.js frontend (which has its own NEXT_PUBLIC_* vars) without warnings.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---- Required ----
    openai_api_key: SecretStr = Field(..., alias="OPENAI_API_KEY")

    # ---- Models ----
    investor_model: str = Field("gpt-4o-mini", alias="SHARKHOUSE_INVESTOR_MODEL")
    chair_model: str = Field("gpt-4o-mini", alias="SHARKHOUSE_CHAIR_MODEL")
    investor_temperature: float = Field(0.7, alias="SHARKHOUSE_LLM_TEMPERATURE_INVESTOR")
    chair_temperature: float = Field(0.2, alias="SHARKHOUSE_LLM_TEMPERATURE_CHAIR")

    # ---- Search ----
    search_provider: SearchProvider = Field("disabled", alias="SHARKHOUSE_SEARCH_PROVIDER")
    tavily_api_key: SecretStr | None = Field(None, alias="TAVILY_API_KEY")
    brave_search_api_key: SecretStr | None = Field(None, alias="BRAVE_SEARCH_API_KEY")

    # ---- LangSmith (optional) ----
    langsmith_tracing: bool = Field(False, alias="LANGSMITH_TRACING")
    langsmith_endpoint: str = Field("https://api.smith.langchain.com", alias="LANGSMITH_ENDPOINT")
    langsmith_api_key: SecretStr | None = Field(None, alias="LANGSMITH_API_KEY")
    langsmith_project: str = Field("sharkhouse-dev", alias="LANGSMITH_PROJECT")

    # ---- A2A inter-service auth ----
    a2a_bearer_token: SecretStr = Field(
        SecretStr("dev-only-replace-me"), alias="A2A_BEARER_TOKEN"
    )

    # ---- Database ----
    database_url: str = Field(
        "postgresql://sharkhouse:sharkhouse@postgres:5432/sharkhouse",
        alias="DATABASE_URL",
    )

    # ---- Service URLs ----
    orchestrator_url: str = Field("http://orchestrator:8000", alias="ORCHESTRATOR_URL")
    mcp_url: str = Field("http://mcp:9000", alias="MCP_URL")
    investor_url_vera: str = Field("http://vera:8100", alias="INVESTOR_URL_VERA")
    investor_url_hiro: str = Field("http://hiro:8101", alias="INVESTOR_URL_HIRO")
    investor_url_mira: str = Field("http://mira:8102", alias="INVESTOR_URL_MIRA")
    investor_url_derek: str = Field("http://derek:8103", alias="INVESTOR_URL_DEREK")
    investor_url_priya: str = Field("http://priya:8104", alias="INVESTOR_URL_PRIYA")

    # ---- Budgets (spec §6.2) ----
    max_peer_turns_per_pair: int = Field(4, alias="SHARKHOUSE_MAX_PEER_TURNS_PER_PAIR")
    max_peer_pairs_per_debate: int = Field(2, alias="SHARKHOUSE_MAX_PEER_PAIRS_PER_DEBATE")
    max_a2a_calls_per_debate: int = Field(20, alias="SHARKHOUSE_MAX_A2A_CALLS_PER_DEBATE")
    max_output_tokens_per_call: int = Field(500, alias="SHARKHOUSE_MAX_OUTPUT_TOKENS_PER_CALL")
    max_output_tokens_per_debate: int = Field(15_000, alias="SHARKHOUSE_MAX_OUTPUT_TOKENS_PER_DEBATE")
    max_tool_calls_per_investor: int = Field(5, alias="SHARKHOUSE_MAX_TOOL_CALLS_PER_INVESTOR")
    max_debate_duration_seconds: int = Field(180, alias="SHARKHOUSE_MAX_DEBATE_DURATION_SECONDS")
    max_concurrent_debates: int = Field(8, alias="SHARKHOUSE_MAX_CONCURRENT_DEBATES")
    max_debates_per_ip_per_day: int = Field(3, alias="SHARKHOUSE_MAX_DEBATES_PER_IP_PER_DAY")
    per_phase_timeout_seconds: int = Field(30, alias="SHARKHOUSE_PER_PHASE_TIMEOUT_SECONDS")

    # ---- Guardrails ----
    prompt_guard_model: str = Field(
        "meta-llama/Prompt-Guard-2-86M",
        alias="SHARKHOUSE_PROMPT_GUARD_MODEL",
    )
    guardrail_language: str = Field("en", alias="SHARKHOUSE_GUARDRAIL_LANGUAGE")

    # ---- Helpers ----
    def investor_url(self, investor_id: InvestorIdName) -> str:
        return getattr(self, f"investor_url_{investor_id}")  # type: ignore[no-any-return]

    def all_investor_urls(self) -> dict[str, str]:
        return {
            "vera": self.investor_url_vera,
            "hiro": self.investor_url_hiro,
            "mira": self.investor_url_mira,
            "derek": self.investor_url_derek,
            "priya": self.investor_url_priya,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide singleton. Tests can clear via ``get_settings.cache_clear()``."""
    return Settings()  # type: ignore[call-arg]


__all__ = ["InvestorIdName", "SearchProvider", "Settings", "get_settings"]
