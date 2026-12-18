import asyncio

import pytest

from workspace.pins import approved_pins


@pytest.fixture
def run():
    """Run a coroutine in a fresh event loop."""
    return asyncio.run


@pytest.fixture(scope="session")
def pins():
    return approved_pins()
