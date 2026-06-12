"""Shared pytest fixtures for the core tests."""

from __future__ import annotations

import pytest_asyncio

from healer.event_bus import EventBus
from healer.models import Pipeline, PipelineStep
from healer.state_store import StateStore


@pytest_asyncio.fixture
async def store() -> StateStore:
    """A fresh in-memory event-sourced store per test."""

    s = StateStore("sqlite+aiosqlite:///:memory:")
    await s.init_models()
    try:
        yield s
    finally:
        await s.dispose()


@pytest_asyncio.fixture
async def bus() -> EventBus:
    b = EventBus(maxsize=100)
    try:
        yield b
    finally:
        await b.close()


def demo_pipeline() -> Pipeline:
    """A small 4-step pipeline mirroring the flight-search demo."""

    return Pipeline(
        name="cheapest-flight-CCU-BLR",
        steps=[
            PipelineStep(name="parse_request", params={}),
            PipelineStep(name="query_providers", params={}),
            PipelineStep(name="rank_results", params={}),
            PipelineStep(name="return_cheapest", params={}),
        ],
    )
