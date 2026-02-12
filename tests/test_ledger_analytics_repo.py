"""
Tests for LedgerAnalyticsRepository (PostgreSQL ledger).

Replaces test_firefly_sql_repo.py after Firefly/MariaDB removal.
"""

from unittest.mock import AsyncMock, patch

import pytest

from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository


def test_repo_interface():
    """Verify LedgerAnalyticsRepository has expected methods."""
    repo = LedgerAnalyticsRepository(ledger_id=None)
    assert hasattr(repo, "get_net_worth")
    assert hasattr(repo, "get_monthly_cashflow")
    assert hasattr(repo, "get_category_breakdown")
    assert hasattr(repo, "connect")
    assert hasattr(repo, "close")


@pytest.mark.asyncio
async def test_connect_initializes_engine():
    """Test connect() calls initialize_ledger_engine."""
    repo = LedgerAnalyticsRepository()
    with patch("vestry.ledger.repositories.analytics.initialize_ledger_engine", new_callable=AsyncMock) as mock_init:
        await repo.connect()
        mock_init.assert_awaited_once()
