"""The ``@heal`` decorator — one-line healing for a function/step.

    @tryn.heal(run="checkout-42")
    def charge_payment(order):
        return gateway.charge(order)

Each call reports ``step_started`` then ``step_succeeded`` / ``step_failed`` to
the Tryn server. Works on both sync and async functions. The step name defaults
to the function name. The decorator NEVER changes the function's behaviour — it
only observes — so a failing call still raises exactly as before.
"""

from __future__ import annotations

import functools
import inspect
import uuid
from collections.abc import Callable
from typing import Any, TypeVar

from tryn.client import TrynClient, get_client

F = TypeVar("F", bound=Callable[..., Any])


def heal(
    run: str | None = None,
    *,
    step: str | None = None,
    client: TrynClient | None = None,
) -> Callable[[F], F]:
    """Decorate a function so its calls are reported to Tryn.

    ``run`` is the pipeline run id (defaults to a per-call id); ``step`` is the
    step name (defaults to the function name).
    """

    def decorator(func: F) -> F:
        step_name = step or func.__name__

        def _run_id() -> str:
            return run or f"run_{uuid.uuid4().hex[:12]}"

        def _report(c: TrynClient, rid: str, type_: str, **kw: Any) -> None:
            c.report(rid, type_, step_name=step_name, **kw)

        if inspect.iscoroutinefunction(func):

            @functools.wraps(func)
            async def awrapper(*args: Any, **kwargs: Any) -> Any:
                c = client or get_client()
                rid = _run_id()
                _report(c, rid, "step_started", idempotency_key=f"{rid}:{step_name}:start")
                try:
                    result = await func(*args, **kwargs)
                except Exception as exc:  # noqa: BLE001
                    _report(
                        c,
                        rid,
                        "step_failed",
                        payload={"error": str(exc), "error_type": type(exc).__name__},
                        idempotency_key=f"{rid}:{step_name}:fail",
                    )
                    raise
                _report(c, rid, "step_succeeded", idempotency_key=f"{rid}:{step_name}:ok")
                return result

            return awrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            c = client or get_client()
            rid = _run_id()
            _report(c, rid, "step_started", idempotency_key=f"{rid}:{step_name}:start")
            try:
                result = func(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001
                _report(
                    c,
                    rid,
                    "step_failed",
                    payload={"error": str(exc), "error_type": type(exc).__name__},
                    idempotency_key=f"{rid}:{step_name}:fail",
                )
                raise
            _report(c, rid, "step_succeeded", idempotency_key=f"{rid}:{step_name}:ok")
            return result

        return wrapper  # type: ignore[return-value]

    return decorator
