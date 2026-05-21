"""OpenAI LLM wrapper with budget enforcement and structured output.

Every LLM call site in sharkhouse goes through ``StructuredLLM.complete()``
so that:

1. ``max_tokens`` is always passed (defence-in-depth against drift).
2. Tokens consumed are debited against the per-debate ``DebateBudget``.
3. The output is parsed into a Pydantic model with bounded retries — never
   returned as raw text.
4. Optional LangSmith tracing is plumbed through automatically when enabled.

For tool-using investors, ``complete_with_tools()`` adds an OpenAI function-
calling loop that executes MCP tools between turns and then demands the
structured final output.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from typing import Any, TypeVar

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel, ValidationError

from .budgets import BudgetExceeded, DebateBudget
from .settings import Settings, get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class StructuredOutputError(Exception):
    """Raised when the model fails to produce a parseable structured output
    after the configured retry budget."""

    def __init__(self, model_name: str, schema_name: str, last_error: str) -> None:
        self.model_name = model_name
        self.schema_name = schema_name
        self.last_error = last_error
        super().__init__(
            f"{model_name} failed to produce valid {schema_name} after retries: {last_error}"
        )


class StructuredLLM:
    """Wraps the OpenAI Chat Completions API with structured output + budget hooks."""

    def __init__(
        self,
        *,
        model: str,
        temperature: float,
        settings: Settings | None = None,
        client: AsyncOpenAI | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._model = model
        self._temperature = temperature
        raw_client = client or AsyncOpenAI(
            api_key=self._settings.openai_api_key.get_secret_value()
        )
        # Auto-wrap with LangSmith tracing when enabled. ``wrap_openai`` is
        # idempotent for already-wrapped clients and a no-op when the
        # LANGSMITH_TRACING env is unset / falsy. Two separate metadata
        # paths flow through every call:
        #   1. OpenAI's ``metadata`` kwarg → surfaces in OpenAI's Logs
        #      dashboard (Settings > Logs) for per-debate filtering.
        #   2. LangSmith's ``langsmith_extra={"metadata": ...}`` kwarg →
        #      attaches to the LangSmith run record so the SDK groups
        #      every call sharing ``metadata.thread_id`` into one
        #      trace tree. (Older langsmith versions copied OpenAI's
        #      metadata into the run record; ≥0.5 does not.)
        # The ``_tracing_enabled`` flag prevents leaking ``langsmith_extra``
        # to an unwrapped client (the openai SDK rejects unknown kwargs).
        self._tracing_enabled = False
        if self._settings.langsmith_tracing and client is None:
            try:
                from langsmith.wrappers import wrap_openai

                self._client = wrap_openai(raw_client)
                self._tracing_enabled = True
            except Exception as exc:  # noqa: BLE001
                logger.warning("langsmith wrap failed; tracing disabled. err=%s", exc)
                self._client = raw_client
        else:
            self._client = raw_client

    @classmethod
    def for_investor(cls, settings: Settings | None = None) -> StructuredLLM:
        s = settings or get_settings()
        return cls(model=s.investor_model, temperature=s.investor_temperature, settings=s)

    @classmethod
    def for_chair(cls, settings: Settings | None = None) -> StructuredLLM:
        s = settings or get_settings()
        return cls(model=s.chair_model, temperature=s.chair_temperature, settings=s)

    async def complete(
        self,
        *,
        messages: list[ChatCompletionMessageParam],
        schema: type[T],
        budget: DebateBudget,
        max_tokens: int | None = None,
        max_parse_retries: int = 2,
        thread_id: str | None = None,
        metadata: dict[str, str] | None = None,
        run_name: str | None = None,
    ) -> T:
        """Call the model and parse the response into ``schema``.

        - ``max_tokens`` defaults to the per-call ceiling from settings.
        - The token cap is reserved against ``budget`` BEFORE the call so a
          breach is caught without burning OpenAI quota.
        - Validation errors retry up to ``max_parse_retries``, each retry
          appending a corrective message and re-reserving budget.
        - ``thread_id`` and ``metadata`` are forwarded to OpenAI via the
          ``metadata`` kwarg. LangSmith reads ``metadata.thread_id`` to
          group calls under one trace tree; setting ``store=True`` makes
          the requests filterable in the OpenAI dashboard's Logs view.
        """
        cap = max_tokens or self._settings.max_output_tokens_per_call

        # Reserve UPFRONT against the per-call cap. This is the orchestrator's
        # protection against runaway calls; actual usage may be lower.
        budget.check_and_consume_output_tokens(cap)

        attempt = 0
        last_error = ""
        retry_messages = list(messages)
        extra_kwargs = self._build_trace_kwargs(thread_id, metadata, run_name)
        # wrap_openai hardcodes the run name to "ChatOpenAI"; wrapping the
        # call in our own named trace() promotes a descriptive parent
        # (e.g. "vera-opening") so the LangSmith UI surfaces the
        # investor + phase at the leaf instead of generic "ChatOpenAI".
        named_ctx = self._named_trace_ctx(run_name, metadata or {})

        while attempt <= max_parse_retries:
            try:
                with named_ctx():
                    response = await self._client.chat.completions.create(
                        model=self._model,
                        messages=retry_messages,
                        temperature=self._temperature,
                        max_tokens=cap,
                        response_format={"type": "json_object"},
                        **extra_kwargs,
                    )
            except Exception as exc:
                logger.exception("openai call failed model=%s attempt=%d", self._model, attempt)
                last_error = f"api_error: {exc}"
                attempt += 1
                if attempt > max_parse_retries:
                    raise StructuredOutputError(self._model, schema.__name__, last_error) from exc
                continue

            content = response.choices[0].message.content or ""

            try:
                parsed = schema.model_validate_json(content)
                logger.debug(
                    "llm parse ok model=%s schema=%s attempt=%d",
                    self._model,
                    schema.__name__,
                    attempt,
                )
                return parsed
            except ValidationError as ve:
                last_error = ve.json(indent=2)
                logger.warning(
                    "llm parse failed model=%s schema=%s attempt=%d errors=%s",
                    self._model,
                    schema.__name__,
                    attempt,
                    ve.errors(),
                )
                attempt += 1
                if attempt > max_parse_retries:
                    break

                # Append a corrective turn and burn another reservation.
                retry_messages = [
                    *retry_messages,
                    {"role": "assistant", "content": content},
                    {
                        "role": "user",
                        "content": (
                            "Your last response did not match the required JSON schema. "
                            "Validation errors:\n"
                            f"{last_error}\n\n"
                            "Reply with ONLY the corrected JSON. No prose, no markdown fences."
                        ),
                    },
                ]
                try:
                    budget.check_and_consume_output_tokens(cap)
                except BudgetExceeded:
                    raise StructuredOutputError(
                        self._model,
                        schema.__name__,
                        "budget exhausted during retry: " + last_error,
                    ) from None

        raise StructuredOutputError(self._model, schema.__name__, last_error)

    async def complete_with_tools(
        self,
        *,
        messages: list[ChatCompletionMessageParam],
        schema: type[T],
        budget: DebateBudget,
        tools: list[dict[str, Any]],
        tool_executor: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]],
        max_tool_rounds: int = 2,
        max_tokens: int | None = None,
        thread_id: str | None = None,
        metadata: dict[str, str] | None = None,
        run_name: str | None = None,
    ) -> T:
        """Run a tool-calling loop, then force a structured final answer.

        Each iteration:
        1. Call the model with ``tools=...`` and ``tool_choice="auto"``.
        2. If the model emits tool_calls, execute them via ``tool_executor``,
           append the results to the conversation, and loop.
        3. Otherwise, treat the response as the final answer attempt.

        After ``max_tool_rounds`` rounds the loop terminates and we run a
        regular ``complete()`` to enforce the structured-output schema.
        Token budget is checked on every round. Trace identifiers
        (``thread_id``, ``metadata``) are propagated to every round and
        to the final structured finisher so the whole tool-using turn
        groups under one LangSmith / OpenAI-logs entry.
        """
        cap = max_tokens or self._settings.max_output_tokens_per_call
        conversation: list[ChatCompletionMessageParam] = list(messages)
        trace_kwargs = self._build_trace_kwargs(thread_id, metadata, run_name)
        named_ctx = self._named_trace_ctx(run_name, metadata or {})

        for round_idx in range(max_tool_rounds):
            budget.check_and_consume_output_tokens(cap)
            try:
                with named_ctx():
                    response = await self._client.chat.completions.create(  # type: ignore[call-overload]
                        model=self._model,
                        messages=conversation,
                        temperature=self._temperature,
                        max_tokens=cap,
                        tools=tools,
                        tool_choice="auto",
                        **trace_kwargs,
                    )
            except Exception as exc:
                logger.exception(
                    "openai tool-calling round failed round=%d", round_idx
                )
                raise StructuredOutputError(
                    self._model, schema.__name__, f"api_error_round_{round_idx}: {exc}"
                ) from exc

            choice = response.choices[0]
            tool_calls = choice.message.tool_calls or []
            if not tool_calls:
                # Model didn't ask for tools — break and run the structured
                # finisher so we definitely get valid JSON.
                break

            # Append the assistant turn (with its tool_calls) to history.
            conversation.append(
                {
                    "role": "assistant",
                    "content": choice.message.content,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in tool_calls
                    ],
                }
            )

            for tc in tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                logger.info(
                    "tool call investor-side tool=%s args=%s",
                    tc.function.name,
                    {k: v for k, v in args.items() if k not in ("debate_id", "investor_id")},
                )
                try:
                    result = await tool_executor(tc.function.name, args)
                except Exception as exc:
                    logger.exception("tool_executor crashed name=%s", tc.function.name)
                    result = {"error": "executor_crash", "summary": str(exc)}
                conversation.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(result),
                    }
                )

        # Final pass: append a "now produce the JSON" instruction and run
        # the standard schema-enforcing completion. This is what guarantees
        # we end up with a valid Pydantic object even after tool use.
        conversation.append(
            {
                "role": "user",
                "content": (
                    "Now produce your final assessment as the JSON object "
                    "matching the schema previously specified. No prose, "
                    "no markdown fences."
                ),
            }
        )
        return await self.complete(
            messages=conversation,
            schema=schema,
            budget=budget,
            max_tokens=cap,
            thread_id=thread_id,
            metadata=metadata,
            run_name=run_name,
        )

    def _named_trace_ctx(
        self,
        run_name: str | None,
        metadata: dict[str, str],
    ) -> Callable[[], Any]:
        """Return a zero-arg factory that produces a langsmith.trace()
        context manager when tracing is enabled and a run_name is given,
        or a no-op nullcontext otherwise. Wrapping the OpenAI call in
        ``with trace(name=run_name):`` creates a descriptive parent run
        in LangSmith (e.g. "vera-opening") with the underlying
        ``wrap_openai``-generated "ChatOpenAI" run nested beneath it.
        Each retry inside the loop calls the factory afresh so it gets
        its own trace span."""
        if not (run_name and self._tracing_enabled):
            return lambda: nullcontext()
        try:
            from langsmith.run_helpers import trace as ls_trace
        except Exception:  # noqa: BLE001
            return lambda: nullcontext()

        def factory() -> Any:
            return ls_trace(name=run_name, run_type="llm", metadata=dict(metadata))

        return factory

    def _build_trace_kwargs(
        self,
        thread_id: str | None,
        metadata: dict[str, str] | None,
        run_name: str | None = None,
    ) -> dict[str, Any]:
        """Build the OpenAI ``metadata`` + ``store`` kwargs (plus a
        LangSmith-side ``langsmith_extra`` when this client is wrapped)
        from a thread_id plus arbitrary trace metadata.

        OpenAI metadata constraints (as of 2025-2026):
        - up to 16 key-value pairs
        - keys ≤ 64 chars, values ≤ 512 chars
        - all values must be strings

        ``store=True`` is required for the metadata to be queryable from
        the OpenAI dashboard's Logs view. LangSmith's grouping reads
        ``metadata.thread_id`` from its OWN run-record metadata, which
        modern langsmith does NOT auto-populate from OpenAI's metadata
        kwarg; we attach it explicitly via ``langsmith_extra``.
        """
        trace_meta: dict[str, str] = {}
        if thread_id:
            trace_meta["thread_id"] = thread_id
        if metadata:
            # Clamp value lengths defensively; OpenAI rejects oversize values.
            for k, v in metadata.items():
                if v is None:
                    continue
                trace_meta[str(k)[:64]] = str(v)[:512]
        if not trace_meta:
            return {}
        kwargs: dict[str, Any] = {"metadata": trace_meta, "store": True}
        if self._tracing_enabled:
            ls_extra: dict[str, Any] = {"metadata": trace_meta}
            if run_name:
                # Overrides the default "ChatOpenAI" run name in the
                # LangSmith UI so each call shows e.g. "vera-opening"
                # or "chair-verdict-synthesis".
                ls_extra["run_name"] = run_name
            kwargs["langsmith_extra"] = ls_extra
        return kwargs


__all__ = ["StructuredLLM", "StructuredOutputError"]
