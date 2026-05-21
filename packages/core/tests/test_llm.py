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


@pytest.mark.asyncio
async def test_thread_id_propagated_as_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    """thread_id + metadata must end up on the OpenAI call so LangSmith
    can group runs and OpenAI's Logs dashboard can filter by debate."""
    _settings_stub(monkeypatch)
    fake = _FakeOpenAI(['{"n": 7}'])
    llm = StructuredLLM(model="gpt-4o-mini", temperature=0.7, client=fake)  # type: ignore[arg-type]
    await llm.complete(
        messages=[{"role": "user", "content": "x"}],
        schema=_Toy,
        budget=_budget(),
        thread_id="debate-abc",
        metadata={"investor_id": "vera", "phase": "opening"},
    )
    kwargs = fake.chat.completions.calls[0]
    assert kwargs["metadata"] == {
        "thread_id": "debate-abc",
        "investor_id": "vera",
        "phase": "opening",
    }
    # store=True is required for the metadata to be queryable in the
    # OpenAI dashboard Logs view.
    assert kwargs["store"] is True


@pytest.mark.asyncio
async def test_no_trace_kwargs_when_thread_id_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the caller doesn't request tracing, the call should look
    exactly like it did before this feature landed — no metadata, no
    store. This preserves the budget tests' invariants."""
    _settings_stub(monkeypatch)
    fake = _FakeOpenAI(['{"n": 1}'])
    llm = StructuredLLM(model="gpt-4o-mini", temperature=0.7, client=fake)  # type: ignore[arg-type]
    await llm.complete(
        messages=[{"role": "user", "content": "x"}],
        schema=_Toy,
        budget=_budget(),
    )
    kwargs = fake.chat.completions.calls[0]
    assert "metadata" not in kwargs
    assert "store" not in kwargs


@pytest.mark.asyncio
async def test_complete_with_tools_propagates_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every round of the tool-calling loop AND the structured finisher
    must carry the trace identifiers."""
    _settings_stub(monkeypatch)
    # Round 1: no tool_calls in the response → loop breaks immediately
    # and falls through to the finisher call.
    fake = _FakeOpenAI(['', '{"n": 3}'])

    # Patch in tool_calls=None on the first response so the loop exits cleanly.
    async def create_with_tool_calls(**kwargs: object) -> _FakeResp:
        fake.chat.completions.calls.append(kwargs)
        body = fake.chat.completions._responses.pop(0)
        msg = _FakeMsg(content=body)
        # Stub: signal "no tools called" so the loop exits and the
        # structured-finisher complete() runs.
        msg.tool_calls = None  # type: ignore[attr-defined]
        return _FakeResp(choices=[_FakeChoice(msg)])

    fake.chat.completions.create = create_with_tool_calls  # type: ignore[method-assign]

    llm = StructuredLLM(model="gpt-4o-mini", temperature=0.7, client=fake)  # type: ignore[arg-type]
    out = await llm.complete_with_tools(
        messages=[{"role": "user", "content": "x"}],
        schema=_Toy,
        budget=_budget(per_debate=5000),
        tools=[{"type": "function", "function": {"name": "noop", "parameters": {}}}],
        tool_executor=_unreachable_tool_executor,
        thread_id="debate-xyz",
        metadata={"investor_id": "hiro", "phase": "opening"},
    )
    assert out.n == 3
    # First call (tool round) AND the follow-up finisher call must both
    # carry the metadata.
    for call in fake.chat.completions.calls:
        assert call["metadata"]["thread_id"] == "debate-xyz"
        assert call["metadata"]["investor_id"] == "hiro"
        assert call["store"] is True


async def _unreachable_tool_executor(name: str, args: dict) -> dict:
    raise AssertionError(f"tool executor should not run for {name}")
