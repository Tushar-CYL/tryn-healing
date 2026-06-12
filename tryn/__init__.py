"""Tryn — one-line self-healing for any Python app.

Connect an application to a running Tryn server with a single import:

    import tryn
    tryn.init("http://localhost:8000")   # once, at startup
    tryn.auto()                          # optional: auto-report failures

Then either decorate functions::

    @tryn.heal(run="checkout-42")
    def charge_payment(order): ...

or wrap a whole pipeline run::

    with tryn.run("nightly-etl") as run:
        with run.step("extract"): ...
        with run.step("load"): ...

Every step start/success/failure is reported to the Tryn server over its
``/ingest`` webhook, where it is detected, diagnosed and (where safe) healed.
This client has **no dependency on the Tryn server code** — only ``httpx`` — so
it stays a tiny, standalone install.
"""

from tryn.client import TrynClient, configure, get_client, init
from tryn.decorators import heal
from tryn.instrument import auto
from tryn.run import Run, run

__all__ = [
    "init",
    "configure",
    "get_client",
    "TrynClient",
    "heal",
    "run",
    "Run",
    "auto",
]

__version__ = "0.1.0"
