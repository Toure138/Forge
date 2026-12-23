"""Fixtures of the agents' tests: the bench of the parts of the Analyst (spec 012)."""

from collections.abc import AsyncIterator

import pytest

from tests.agents.bench import Bench
from tests.conftest import create_test_engine
from tests.factories import World


@pytest.fixture
async def bench(kb_world: World) -> AsyncIterator[Bench]:
    engine = create_test_engine()
    try:
        yield Bench(kb_world, engine)
    finally:
        await engine.dispose()
