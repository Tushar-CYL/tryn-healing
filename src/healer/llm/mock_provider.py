"""A deterministic in-memory :class:`LLMProvider` for tests and offline demos.

No network, no API key. ``complete`` returns canned/echoed text; ``structured``
returns a pre-seeded model instance (or builds one from a supplied factory).
This lets the whole healing loop be tested without a real model.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TypeVar

from pydantic import BaseModel

from healer.llm.base import LLMError, LLMProvider
from healer.llm.contracts import ChatMessage, LLMResult

StructuredT = TypeVar("StructuredT", bound=BaseModel)


class MockProvider(LLMProvider):
    """Scripted provider used in tests."""

    name = "mock"

    def __init__(
        self,
        *,
        canned_text: str = "ok",
        structured_factory: Callable[[type[BaseModel], Sequence[ChatMessage]], BaseModel]
        | None = None,
    ) -> None:
        self._canned_text = canned_text
        self._structured_factory = structured_factory
        self.calls: list[list[ChatMessage]] = []

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> LLMResult:
        self.calls.append(list(messages))
        return LLMResult(text=self._canned_text, model="mock-1", provider=self.name)

    async def structured(
        self,
        messages: Sequence[ChatMessage],
        response_model: type[StructuredT],
        *,
        temperature: float = 0.0,
        max_retries: int = 2,
    ) -> StructuredT:
        self.calls.append(list(messages))
        if self._structured_factory is None:
            raise LLMError("MockProvider has no structured_factory configured")
        obj = self._structured_factory(response_model, messages)
        if not isinstance(obj, response_model):
            raise LLMError("structured_factory returned the wrong type")
        return obj
