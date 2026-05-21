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
        # LANGSMITH_TRACING env is unset / falsy. Each call's thread_id
        # propagates via the OpenAI ``metadata`` kwarg (LangSmith reads
        # ``metadata.thread_id`` to group calls under one trace tree).
        if self._settings.langsmith_tracing and client is None:
            try:
                from langsmith.wrappers import wrap_openai

                self._client = wrap_openai(raw_client)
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
    ) -> T:
        """Call the model and parse the response into ``schema``.

        - ``max_tokens`` defaults to the per-call ceiling from settings.
        - The token cap is reserved against ``budget`` BEFORE the call so a
          breach is caught without burning OpenAI quota.
        - Validation errors retry up to ``max_parse_retries``, each retry
          appending a corrective message and re-reserving budget.
        """
        cap = max_tokens or self._settings.max_output_tokens_per_call

        # Reserve UPFRONT against the per-call cap. This is the orchestrator's
        # protection against runaway calls; actual usage may be lower.
        budget.check_and_consume_output_tokens(cap)

        attempt = 0
        last_error = ""
        retry_messages = list(messages)
        # OpenAI's metadata kwarg is the simplest way to propagate the
        # debate_id; LangSmith picks up `metadata.thread_id` to group
        # all calls in one debate under one trace tree.
        extra_kwargs: dict[str, Any] = {}
        if thread_id:
            extra_kwargs["metadata"] = {"thread_id": thread_id}

        while attempt <= max_parse_retries:
            try:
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
    ) -> T:
        """Run a tool-calling loop, then force a structured final answer.

        Each iteration:
        1. Call the model with ``tools=...`` and ``tool_choice="auto"``.
        2. If the model emits tool_calls, execute them via ``tool_executor``,
           append the results to the conversation, and loop.
        3. Otherwise, treat the response as the final answer attempt.

        After ``max_tool_rounds`` rounds the loop terminates and we run a
        regular ``complete()`` to enforce the structured-output schema.
        Token budget is checked on every round.
        """
        cap = max_tokens or self._settings.max_output_tokens_per_call
        conversation: list[ChatCompletionMessageParam] = list(messages)

        for round_idx in range(max_tool_rounds):
            budget.check_and_consume_output_tokens(cap)
            try:
                response = await self._client.chat.completions.create(  # type: ignore[call-overload]
                    model=self._model,
                    messages=conversation,
                    temperature=self._temperature,
                    max_tokens=cap,
                    tools=tools,
                    tool_choice="auto",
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
        )


__all__ = ["StructuredLLM", "StructuredOutputError"]
