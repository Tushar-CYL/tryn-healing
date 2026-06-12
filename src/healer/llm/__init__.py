"""Bring-your-own-model LLM layer.

A thin, stable seam between the healing agents and *any* model provider. The
agents depend only on :class:`~healer.llm.base.LLMProvider`; the concrete
backend (LiteLLM by default) is selected at runtime from configuration, so
users can plug in OpenAI, Anthropic, Gemini, Groq, OpenRouter or a local Ollama
model without touching agent code.
"""

from healer.llm.base import LLMError, LLMProvider
from healer.llm.contracts import ChatMessage, Diagnosis, FixType, LLMResult, Role
from healer.llm.registry import get_provider, register_provider

__all__ = [
    "LLMProvider",
    "LLMError",
    "ChatMessage",
    "Role",
    "LLMResult",
    "Diagnosis",
    "FixType",
    "get_provider",
    "register_provider",
]
