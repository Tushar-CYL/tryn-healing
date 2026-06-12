"""pipeline-mcp — self-healing pipeline AI agents.

The Phase 1 robustness-first core: event-sourced state store, bounded async
event bus, and an orchestrator state machine with resume-from-checkpoint.
"""

from healer.config import Settings, get_settings

__all__ = ["Settings", "get_settings", "__version__"]

__version__ = "0.1.0"
