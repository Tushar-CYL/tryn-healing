"""Integration layer — how any application connects to the healer.

See :mod:`healer.integrations.base` for the two integration styles (driven
adapters and reporting webhooks) and :mod:`healer.integrations.demo_flight` for
a worked example.
"""

from healer.integrations.base import Adapter, StepEventIn

__all__ = ["Adapter", "StepEventIn"]
