"""Tests for the bring-your-own-model LLM layer.

These run fully offline using the MockProvider — no network, no API key. They
verify the contracts, the registry selection/fallback, and that structured
output is validated against the Pydantic schema.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from healer.config import Settings
from healer.llm import (
    ChatMessage,
    Diagnosis,
    FixType,
    LLMProvider,
    Role,
    get_provider,
    register_provider,
)
from healer.llm.base import LLMError
from healer.llm.litellm_provider import LiteLLMProvider
from healer.llm.mock_provider import MockProvider


def _msgs() -> list[ChatMessage]:
    return [
        ChatMessage(role=Role.SYSTEM, content="You are a diagnostician."),
        ChatMessage(role=Role.USER, content="Step failed with HTTP 429."),
    ]


async def test_mock_complete_returns_canned_text() -> None:
    provider = MockProvider(canned_text="hello")
    result = await provider.complete(_msgs())
    assert result.text == "hello"
    assert result.provider == "mock"
    assert len(provider.calls) == 1


async def test_mock_structured_returns_validated_diagnosis() -> None:
    def factory(model: type, messages: Sequence[ChatMessage]) -> Diagnosis:
        return Diagnosis(
            root_cause="provider rate-limited the request",
            fix_type=FixType.RETRY_WITH_BACKOFF,
            confidence=0.9,
            reasoning="HTTP 429 indicates throttling",
            parameters={"backoff_seconds": 5},
            is_transient=True,
        )

    provider = MockProvider(structured_factory=factory)
    diag = await provider.structured(_msgs(), Diagnosis)
    assert isinstance(diag, Diagnosis)
    assert diag.fix_type is FixType.RETRY_WITH_BACKOFF
    assert diag.parameters["backoff_seconds"] == 5


async def test_mock_structured_without_factory_raises() -> None:
    provider = MockProvider()
    with pytest.raises(LLMError):
        await provider.structured(_msgs(), Diagnosis)


def test_diagnosis_confidence_is_bounded() -> None:
    with pytest.raises(ValueError):
        Diagnosis(
            root_cause="x",
            fix_type=FixType.RETRY,
            confidence=1.5,  # out of [0, 1]
            reasoning="y",
        )


def test_registry_returns_litellm_for_known_vendors() -> None:
    for vendor in ("openai", "anthropic", "gemini", "ollama", "litellm"):
        settings = Settings(llm_provider=vendor, llm_model="some-model")
        provider = get_provider(settings)
        assert isinstance(provider, LiteLLMProvider)


def test_registry_ollama_model_prefix() -> None:
    settings = Settings(llm_provider="ollama", llm_model="llama3.1")
    provider = get_provider(settings)
    assert isinstance(provider, LiteLLMProvider)
    assert provider.model == "ollama/llama3.1"  # auto-prefixed for LiteLLM


def test_registry_unknown_provider_falls_back_gracefully() -> None:
    settings = Settings(llm_provider="totally-made-up", llm_model="m")
    provider = get_provider(settings)
    assert isinstance(provider, LiteLLMProvider)  # graceful fallback, no crash


def test_register_custom_provider() -> None:
    def make_mock(_settings: Settings) -> LLMProvider:
        return MockProvider(canned_text="custom")

    register_provider("my_custom", make_mock)
    settings = Settings(llm_provider="my_custom", llm_model="m")
    provider = get_provider(settings)
    assert isinstance(provider, MockProvider)
    assert provider.name == "mock"
