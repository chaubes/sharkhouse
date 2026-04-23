"""Settings module loads and validates env correctly."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from sharkhouse_core.settings import Settings, get_settings


def _base_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Minimal env that lets Settings construct without errors."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-fake")


class TestSettings:
    def test_required_openai_key_loaded(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _base_env(monkeypatch)
        s = Settings(_env_file=None)  # type: ignore[call-arg]
        assert s.openai_api_key.get_secret_value() == "sk-test-fake"

    def test_defaults(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _base_env(monkeypatch)
        s = Settings(_env_file=None)  # type: ignore[call-arg]
        assert s.investor_model == "gpt-4o-mini"
        assert s.chair_model == "gpt-4o-mini"
        assert s.search_provider == "disabled"
        assert s.langsmith_tracing is False
        assert s.max_peer_turns_per_pair == 4
        assert s.investor_url_vera == "http://vera:8100"

    def test_search_provider_overridable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _base_env(monkeypatch)
        monkeypatch.setenv("SHARKHOUSE_SEARCH_PROVIDER", "tavily")
        monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
        s = Settings(_env_file=None)  # type: ignore[call-arg]
        assert s.search_provider == "tavily"
        assert s.tavily_api_key is not None
        assert s.tavily_api_key.get_secret_value() == "tvly-test"

    def test_invalid_search_provider_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _base_env(monkeypatch)
        monkeypatch.setenv("SHARKHOUSE_SEARCH_PROVIDER", "google")
        with pytest.raises(ValidationError):
            Settings(_env_file=None)  # type: ignore[call-arg]

    def test_missing_openai_key_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        with pytest.raises(ValidationError):
            Settings(_env_file=None)  # type: ignore[call-arg]

    def test_investor_url_helper(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _base_env(monkeypatch)
        s = Settings(_env_file=None)  # type: ignore[call-arg]
        assert s.investor_url("vera") == "http://vera:8100"
        assert s.investor_url("derek") == "http://derek:8103"
        all_urls = s.all_investor_urls()
        assert set(all_urls) == {"vera", "hiro", "mira", "derek", "priya"}


class TestSingleton:
    def test_get_settings_is_cached(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _base_env(monkeypatch)
        get_settings.cache_clear()
        a = get_settings()
        b = get_settings()
        assert a is b
