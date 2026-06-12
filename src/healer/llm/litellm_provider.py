"""LiteLLM-backed :class:`LLMProvider` (the default backend).

LiteLLM exposes a single ``completion`` API across OpenAI, Anthropic, Gemini,
Groq, OpenRouter and local Ollama, plus retries, fallbacks and cost tracking —
so this one class covers the whole "bring your own model" requirement. Provider
selection is just the ``model`` string (e.g. ``"gpt-4o-mini"``,
``"anthropic/claude-3-5-sonnet"``, ``"ollama/llama3.1"``).

Imports are lazy so the rest of the system works without the ``llm`` extra
installed; only constructing this provider requires LiteLLM + Instructor.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypeVar

from pydantic import BaseModel

from healer.llm.base import LLMError, LLMProvider
from healer.llm.contracts import ChatMessage, LLMResult

StructuredT = TypeVar("StructuredT", bound=BaseModel)


class LiteLLMProvider(LLMProvider):
    """Default provider. Wraps ``litellm`` (+ ``instructor`` for structured)."""

    name = "litellm"

    def __init__(
        self,
        model: str,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        fallback_models: Sequence[str] | None = None,
        num_retries: int = 2,
        request_timeout: float = 60.0,
    ) -> None:
        self.model = model
        self._api_key = api_key
        self._base_url = base_url
        self._fallbacks = list(fallback_models or [])
        self._num_retries = num_retries
        self._timeout = request_timeout
        self._acompletion = None  # bound lazily
        self._instructor_client = None  # bound lazily

    # ------------------------------------------------------------------ #
    # Lazy backend wiring
    # ------------------------------------------------------------------ #
    def _ensure_litellm(self):
        if self._acompletion is None:
            try:
                from litellm import acompletion
            except ImportError as exc:  # pragma: no cover - dep guard
                raise LLMError(
                    "LiteLLM is not installed. Install the LLM extra: "
                    'pip install "pipeline-mcp[llm]"'
                ) from exc
            self._acompletion = acompletion
        return self._acompletion

    def _ensure_instructor(self):
        if self._instructor_client is None:
            try:
                import instructor
                import litellm
            except ImportError as exc:  # pragma: no cover - dep guard
                raise LLMError(
                    "Instructor/LiteLLM not installed. Install: "
                    'pip install "pipeline-mcp[llm]"'
                ) from exc
            # from_litellm wraps litellm.acompletion with schema validation.
            self._instructor_client = instructor.from_litellm(litellm.acompletion)
        return self._instructor_client

    def _common_kwargs(self) -> dict:
        kwargs: dict = {
            "model": self.model,
            "num_retries": self._num_retries,
            "timeout": self._timeout,
        }
        if self._api_key:
            kwargs["api_key"] = self._api_key
        if self._base_url:
            kwargs["base_url"] = self._base_url
        if self._fallbacks:
            kwargs["fallbacks"] = self._fallbacks
        return kwargs

    @staticmethod
    def _dump(messages: Sequence[ChatMessage]) -> list[dict]:
        return [{"role": m.role.value, "content": m.content} for m in messages]

    # ------------------------------------------------------------------ #
    # LLMProvider API
    # ------------------------------------------------------------------ #
    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> LLMResult:
        acompletion = self._ensure_litellm()
        kwargs = self._common_kwargs()
        kwargs["temperature"] = temperature
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        try:
            resp = await acompletion(messages=self._dump(messages), **kwargs)
        except Exception as exc:  # noqa: BLE001 - normalize all backend errors
            raise LLMError(f"LiteLLM completion failed: {exc}") from exc

        text = resp.choices[0].message.content or ""
        usage = getattr(resp, "usage", None)
        cost = None
        try:  # cost helper is best-effort
            from litellm import completion_cost

            cost = completion_cost(completion_response=resp)
        except Exception:  # noqa: BLE001 - cost is optional
            cost = None

        return LLMResult(
            text=text,
            model=getattr(resp, "model", self.model),
            provider=self.name,
            prompt_tokens=getattr(usage, "prompt_tokens", None) if usage else None,
            completion_tokens=getattr(usage, "completion_tokens", None) if usage else None,
            cost_usd=cost,
        )

    async def structured(
        self,
        messages: Sequence[ChatMessage],
        response_model: type[StructuredT],
        *,
        temperature: float = 0.0,
        max_retries: int = 2,
    ) -> StructuredT:
        client = self._ensure_instructor()
        kwargs = self._common_kwargs()
        kwargs.pop("num_retries", None)  # instructor manages its own retries
        kwargs["temperature"] = temperature
        try:
            result = await client.chat.completions.create(
                messages=self._dump(messages),
                response_model=response_model,
                max_retries=max_retries,
                **kwargs,
            )
        except Exception as exc:  # noqa: BLE001 - normalize all backend errors
            raise LLMError(f"LiteLLM structured call failed: {exc}") from exc
        return result
