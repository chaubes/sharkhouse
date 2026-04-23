"""Tests for the structured-output LLM wrapper.

We don't hit OpenAI here — the AsyncOpenAI client is replaced with a fake
that returns canned responses, so we can verify budget integration and
retry semantics deterministically.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from pydantic import BaseModel
from sharkhouse_core.budgets import BudgetExceeded, BudgetLimits, DebateBudget
from sharkhouse_core.llm import StructuredLLM, StructuredOutputError


class _Toy(BaseModel):
    n: int


@dataclass
class _FakeMsg:
    content: str | None


@dataclass
class _FakeChoice:
    message: _FakeMsg


@dataclass
class _FakeResp:
    choices: list[_FakeChoice]


class _FakeChatCompletions:
    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls: list[dict] = []

    async def create(self, **kwargs: object) -> _FakeResp:
        self.calls.append(kwargs)
        if not self._responses:
            raise RuntimeError("FakeChatCompletions ran out of responses")
        body = self._responses.pop(0)
        return _FakeResp(choices=[_FakeChoice(_FakeMsg(content=body))])


class _FakeChat:
    def __init__(self, completions: _FakeChatCompletions) -> None:
        self.completions = completions


class _FakeOpenAI:
    def __init__(self, responses: list[str]) -> None:
        self.chat = _FakeChat(_FakeChatCompletions(responses))


def _settings_stub(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-fake")


def _budget(per_call: int = 500, per_debate: int = 15_000) -> DebateBudget:
    return DebateBudget(
        "t",
        limits=BudgetLimits(
            max_output_tokens_per_call=per_call,
            max_output_tokens_per_debate=per_debate,
        ),
    )


@pytest.mark.asyncio
async def test_first_attempt_parses(monkeypatch: pytest.MonkeyPatch) -> None:
    _settings_stub(monkeypatch)
    fake = _FakeOpenAI(['{"n": 7}'])
    llm = StructuredLLM(model="gpt-4o-mini", temperature=0.7, client=fake)  # type: ignore[arg-type]
    out = await llm.complete(
        messages=[{"role": "user", "content": "give me n=7"}],
        schema=_Toy,
        budget=_budget(),
    )
    assert out.n == 7
    assert len(fake.chat.completions.calls) == 1
    # max_tokens MUST be set per defence-in-depth rule
    assert fake.chat.completions.calls[0]["max_tokens"] == 500


@pytest.mark.asyncio
async def test_retry_on_invalid_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    _settings_stub(monkeypatch)
    fake = _FakeOpenAI(['{"oops": "no n field"}', '{"n": 42}'])
    llm = StructuredLLM(model="gpt-4o-mini", temperature=0.7, client=fake)  # type: ignore[arg-type]
    b = _budget(per_call=500, per_debate=2000)
    out = await llm.complete(
        messages=[{"role": "user", "content": "give me n"}],
        schema=_Toy,
        budget=b,
    )
    assert out.n == 42
    assert len(fake.chat.completions.calls) == 2
    # 2 reservations × 500 tokens
    assert b.snapshot()["usage"]["output_tokens_used"] == 1000


@pytest.mark.asyncio
async def test_retries_exhausted_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _settings_stub(monkeypatch)
    fake = _FakeOpenAI(['{"x":1}', '{"y":2}', '{"z":3}'])
    llm = StructuredLLM(model="gpt-4o-mini", temperature=0.7, client=fake)  # type: ignore[arg-type]
    with pytest.raises(StructuredOutputError):
        await llm.complete(
            messages=[{"role": "user", "content": "give me n"}],
            schema=_Toy,
            budget=_budget(),
        )


@pytest.mark.asyncio
async def test_budget_exhaustion_during_retry_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _settings_stub(monkeypatch)
    # First response invalid, but the per-debate cap only allows ONE reservation.
    fake = _FakeOpenAI(['{"oops":1}', '{"n":1}'])
    llm = StructuredLLM(model="gpt-4o-mini", temperature=0.7, client=fake)  # type: ignore[arg-type]
    b = _budget(per_call=500, per_debate=500)
    with pytest.raises(StructuredOutputError, match="budget exhausted"):
        await llm.complete(
            messages=[{"role": "user", "content": "x"}],
            schema=_Toy,
            budget=b,
        )


@pytest.mark.asyncio
async def test_budget_breach_before_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """If the per-call cap is set ABOVE the per-call limit, BudgetExceeded
    surfaces directly without ever hitting the API."""
    _settings_stub(monkeypatch)
    fake = _FakeOpenAI(['{"n":1}'])
    llm = StructuredLLM(model="gpt-4o-mini", temperature=0.7, client=fake)  # type: ignore[arg-type]
    b = _budget(per_call=100)  # cap < requested 500
    with pytest.raises(BudgetExceeded):
        await llm.complete(
            messages=[{"role": "user", "content": "x"}],
            schema=_Toy,
            budget=b,
            max_tokens=500,
        )
    # No API call made
    assert len(fake.chat.completions.calls) == 0


def test_for_investor_uses_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    _settings_stub(monkeypatch)
    monkeypatch.setenv("SHARKHOUSE_INVESTOR_MODEL", "gpt-4o-mini")
    monkeypatch.setenv("SHARKHOUSE_LLM_TEMPERATURE_INVESTOR", "0.55")
    from sharkhouse_core.settings import get_settings

    get_settings.cache_clear()
    llm = StructuredLLM.for_investor()
    assert llm._model == "gpt-4o-mini"
    assert llm._temperature == 0.55
