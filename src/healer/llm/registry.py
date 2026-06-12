"""Provider registry — selects an :class:`LLMProvider` from configuration.

A tiny factory so the rest of the system asks for "the configured provider"
without knowing which one it is. Custom providers can be registered by name,
which keeps the layer open for extension (a contributor can add a bespoke client
without editing this module).
"""

from __future__ import annotations

from collections.abc import Callable

from healer.config import Settings, get_settings
from healer.llm.base import LLMProvider

#: name -> factory(settings) -> LLMProvider
_REGISTRY: dict[str, Callable[[Settings], LLMProvider]] = {}


def register_provider(name: str, factory: Callable[[Settings], LLMProvider]) -> None:
    """Register a provider factory under ``name`` (overwrites if present)."""

    _REGISTRY[name.lower()] = factory


def _build_litellm(settings: Settings) -> LLMProvider:
    # Imported lazily so the litellm dependency is only required when used.
    from healer.llm.litellm_provider import LiteLLMProvider

    # LiteLLM addresses local Ollama as "ollama/<model>".
    model = settings.llm_model
    if settings.llm_provider.lower() == "ollama" and "/" not in model:
        model = f"ollama/{model}"

    return LiteLLMProvider(
        model=model,
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
    )


# Built-in default backend. All provider *vendors* (openai/anthropic/gemini/
# groq/ollama/openai_compat) are handled by LiteLLM via the model string, so a
# single registered factory covers them; the vendor name only tweaks the model
# prefix above.
for _vendor in ("litellm", "openai", "anthropic", "gemini", "groq", "ollama", "openai_compat"):
    register_provider(_vendor, _build_litellm)


def get_provider(settings: Settings | None = None) -> LLMProvider:
    """Return the configured provider instance.

    Falls back to the LiteLLM backend if the configured name is unknown, so a
    typo degrades gracefully rather than crashing the service.
    """

    settings = settings or get_settings()
    factory = _REGISTRY.get(settings.llm_provider.lower(), _build_litellm)
    return factory(settings)
