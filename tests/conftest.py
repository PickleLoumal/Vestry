"""
Pytest Configuration and Shared Fixtures.
"""

import asyncio
import os

# Legacy provider protocol tests exercise direct transports with fake keys.
# Managed-inference tests explicitly override this operator-only mode.
os.environ.setdefault("VESTRY_INFERENCE_MODE", "direct")

import pytest

from tests.support.automation_db import automation_db as automation_db

# Default tests to the in-memory proposal store so pytest does not require
# proposal_* tables.
os.environ.setdefault("VESTRY_PROPOSAL_STORE_BACKEND", "memory")


@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async tests."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()
