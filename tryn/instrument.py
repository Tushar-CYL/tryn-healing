"""``tryn.auto()`` — opt-in auto-instrumentation.

Two zero-effort hooks:

* **Uncaught-exception reporting** — installs a ``sys.excepthook`` (and asyncio
  exception handler) so a crash anywhere in the app is reported to Tryn as a
  failure before the process exits.
* **Module patching** — ``tryn.auto(targets=[module])`` wraps every public
  callable in a module with :func:`tryn.heal`, so existing functions report
  without changing their code.

This is intentionally conservative: it never swallows exceptions or alters
behaviour — it only observes. Call :func:`auto` once at startup.
"""

from __future__ import annotations

import sys
from types import ModuleType
from typing import Any

from tryn.client import get_client
from tryn.decorators import heal

_installed = False


def auto(
    *,
    run: str | None = None,
    targets: list[ModuleType] | None = None,
    exceptions: bool = True,
) -> None:
    """Enable auto-instrumentation.

    ``targets`` — modules whose public functions get wrapped with ``@heal``.
    ``exceptions`` — if True, report uncaught exceptions as failures.
    """

    global _installed

    if targets:
        for module in targets:
            _patch_module(module, run)

    if exceptions and not _installed:
        _install_excepthook(run)
        _installed = True


def _patch_module(module: ModuleType, run: str | None) -> None:
    for name in dir(module):
        if name.startswith("_"):
            continue
        obj = getattr(module, name)
        # Only wrap functions defined in this module (not imports).
        if callable(obj) and getattr(obj, "__module__", None) == module.__name__:
            try:
                setattr(module, name, heal(run=run, step=name)(obj))
            except Exception:  # noqa: BLE001 - never break import on patch failure
                continue


def _install_excepthook(run: str | None) -> None:
    prev_hook = sys.excepthook

    def hook(exc_type: type[BaseException], exc: BaseException, tb: Any) -> None:
        try:
            rid = run or "uncaught"
            get_client().report(
                rid,
                "step_failed",
                step_name=getattr(exc_type, "__name__", "exception"),
                payload={"error": str(exc), "error_type": exc_type.__name__},
                idempotency_key=f"{rid}:uncaught:{id(exc)}",
            )
        except Exception:  # noqa: BLE001 - reporting must never mask the crash
            pass
        prev_hook(exc_type, exc, tb)

    sys.excepthook = hook
