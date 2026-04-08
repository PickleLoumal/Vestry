"""
Pytest Configuration and Shared Fixtures.
"""

import asyncio
import os

import pytest

# Default tests to in-memory proposal store so pytest does not require proposal_* tables.
os.environ.setdefault("VESTRY_PROPOSAL_STORE_BACKEND", "memory")


@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async tests."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()
