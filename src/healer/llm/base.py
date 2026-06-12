"""The :class:`LLMProvider` abstraction — the system's only LLM seam.

Every agent talks to this interface, never to a vendor SDK directly. That keeps
the model backend swappable (LiteLLM, a mock for tests, or a future custom
client) and keeps provider-specific concerns (keys, base URLs, retries) out of
the agent logic.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import TypeVar

from pydantic import BaseModel

from healer.llm.contracts import ChatMessage, LLMResult

StructuredT = TypeVar("StructuredT", bound=BaseModel)


class LLMError(RuntimeError):
    """Raised when a provider call fails after its own retries/fallbacks."""


class LLMProvider(ABC):
    """Abstract, async, provider-agnostic model interface."""

    #: Human-readable provider name (e.g. ``"litellm"``, ``"mock"``).
    name: str = "abstract"

    @abstractmethod
    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> LLMResult:
        """Return a plain text completion for ``messages``."""

    @abstractmethod
    async def structured(
        self,
        messages: Sequence[ChatMessage],
        response_model: type[StructuredT],
        *,
        temperature: float = 0.0,
        max_retries: int = 2,
    ) -> StructuredT:
        """Return a validated instance of ``response_model``.

        Implementations should coerce/repair model output until it satisfies the
        Pydantic schema (or raise :class:`LLMError` after ``max_retries``).
        """

    async def aclose(self) -> None:  # pragma: no cover - optional cleanup hook
        """Release any resources held by the provider."""
        return None
