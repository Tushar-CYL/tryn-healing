"""The Tryn client — a tiny HTTP transport to the server's ``/ingest`` webhook.

Deliberately minimal and fail-safe: reporting must NEVER break the host
application. Every send is best-effort — network/transport errors are swallowed
(optionally logged) so instrumenting an app can only help, never hurt it.
"""

from __future__ import annotations

import logging
import os
import uuid
from typing import Any

logger = logging.getLogger("tryn")


def _new_key(run_id: str, step: str, kind: str) -> str:
    return f"{run_id}:{step}:{kind}:{uuid.uuid4().hex[:8]}"


class TrynClient:
    """Best-effort reporter to a Tryn server."""

    def __init__(
        self,
        endpoint: str = "http://localhost:8000",
        *,
        api_key: str | None = None,
        timeout: float = 3.0,
        enabled: bool = True,
        raise_on_error: bool = False,
    ) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.enabled = enabled
        self.raise_on_error = raise_on_error

    # ------------------------------------------------------------------ #
    # Reporting
    # ------------------------------------------------------------------ #
    def report(
        self,
        run_id: str,
        type: str,
        *,
        step_name: str | None = None,
        payload: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> bool:
        """Report a single pipeline event. Returns True if accepted.

        Never raises (unless ``raise_on_error`` is set) — a monitoring call must
        not take down the host app.
        """

        if not self.enabled:
            return False
        body = {
            "run_id": run_id,
            "type": type,
            "step_name": step_name,
            "payload": payload or {},
            "idempotency_key": idempotency_key or _new_key(run_id, step_name or "-", type),
        }
        try:
            import httpx
        except ImportError as exc:  # pragma: no cover - dep guard
            if self.raise_on_error:
                raise RuntimeError("tryn requires httpx: pip install httpx") from exc
            logger.warning("tryn: httpx not installed; events not reported")
            return False

        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            resp = httpx.post(
                f"{self.endpoint}/ingest", json=body, headers=headers, timeout=self.timeout
            )
            return resp.status_code < 400
        except Exception as exc:  # noqa: BLE001 - best-effort, never break the app
            if self.raise_on_error:
                raise
            logger.debug("tryn: failed to report event: %s", exc)
            return False


# --------------------------------------------------------------------------- #
# Module-level singleton (so `tryn.init()` then `@tryn.heal` just works)
# --------------------------------------------------------------------------- #
_client: TrynClient | None = None


def init(
    endpoint: str | None = None,
    *,
    api_key: str | None = None,
    enabled: bool = True,
    raise_on_error: bool = False,
) -> TrynClient:
    """Initialise the global Tryn client. Call once at app startup.

    Falls back to ``TRYN_ENDPOINT`` / ``TRYN_API_KEY`` env vars when arguments
    are omitted, so deployments can configure it without code.
    """

    global _client
    _client = TrynClient(
        endpoint or os.getenv("TRYN_ENDPOINT", "http://localhost:8000"),
        api_key=api_key or os.getenv("TRYN_API_KEY"),
        enabled=enabled,
        raise_on_error=raise_on_error,
    )
    return _client


def configure(**kwargs: Any) -> TrynClient:
    """Alias for :func:`init` (configuration-style call)."""

    return init(**kwargs)


def get_client() -> TrynClient:
    """Return the global client, auto-initialising with defaults if needed."""

    global _client
    if _client is None:
        _client = init()
    return _client
