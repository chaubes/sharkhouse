"""OpenAI LLM wrapper with budget enforcement and structured output.

Every LLM call site in sharkhouse goes through ``StructuredLLM.complete()``
so that:

1. ``max_tokens`` is always passed (defence-in-depth against drift).
2. Tokens consumed are debited against the per-debate ``DebateBudget``.
3. The output is parsed into a Pydantic model with bounded retries — never
   returned as raw text.
4. Optional LangSmith tracing is plumbed through automatically when enabled.
"""

from __future__ import annotations

import logging
from typing import TypeVar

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
        self._client = client or AsyncOpenAI(
            api_key=self._settings.openai_api_key.get_secret_value()
        )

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

        while attempt <= max_parse_retries:
            try:
                response = await self._client.chat.completions.create(
                    model=self._model,
                    messages=retry_messages,
                    temperature=self._temperature,
                    max_tokens=cap,
                    response_format={"type": "json_object"},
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


__all__ = ["StructuredLLM", "StructuredOutputError"]
