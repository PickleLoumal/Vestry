"""
Pytest Configuration for Engine Tests.

Provides shared fixtures and configuration for all engine unit tests.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pandas as pd
import pytest

if TYPE_CHECKING:
    from vestry.agents.quant.engines.cashflow import CashFlowEngine
    from vestry.agents.quant.engines.market_data import MarketDataEngine
    from vestry.agents.quant.engines.risk_model import RiskModelEngine
    from vestry.agents.quant.engines.scoring import ScoringEngine
    from vestry.agents.quant.engines.valuation import ValuationEngine


# ============================================================================
# Event Loop Configuration
# ============================================================================


@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async tests."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


# ============================================================================
# Sample Data Fixtures
# ============================================================================


@pytest.fixture
def sample_burn_series() -> list[float]:
    """Sample monthly burn rates for testing."""
    return [10000.0, 12000.0, 9500.0, 11000.0, 10500.0, 13000.0]


@pytest.fixture
def sample_portfolio_holdings() -> dict[str, float]:
    """Sample portfolio holdings (ticker -> weight)."""
    return {
        "SPY": 0.40,
        "AAPL": 0.20,
        "TSLA": 0.15,
        "BTC-USD": 0.15,
        "TLT": 0.10,
    }


@pytest.fixture
def sample_historical_returns() -> pd.DataFrame:
    """Sample historical returns DataFrame (252 trading days)."""
    np.random.seed(42)
    dates = pd.date_range("2023-01-01", periods=252, freq="D")
    
    return pd.DataFrame(
        {
            "SPY": np.random.normal(0.0005, 0.015, 252),
            "AAPL": np.random.normal(0.0008, 0.025, 252),
            "TSLA": np.random.normal(0.001, 0.045, 252),
            "BTC-USD": np.random.normal(0.002, 0.05, 252),
            "TLT": np.random.normal(0.0002, 0.01, 252),
        },
        index=dates,
    )


@pytest.fixture
def sample_crisis_returns() -> pd.DataFrame:
    """Sample crisis period returns (COVID-style crash)."""
    np.random.seed(123)
    dates = pd.date_range("2020-02-01", periods=60, freq="D")
    
    return pd.DataFrame(
        {
            "SPY": np.random.normal(-0.015, 0.04, 60),
            "AAPL": np.random.normal(-0.02, 0.05, 60),
            "TSLA": np.random.normal(-0.03, 0.07, 60),
            "BTC-USD": np.random.normal(-0.04, 0.10, 60),
            "TLT": np.random.normal(0.002, 0.02, 60),  # Bonds up during crisis
        },
        index=dates,
    )


@pytest.fixture
def sample_net_worth_data() -> dict:
    """Sample net worth data as returned by analytics.query_net_worth()."""
    return {
        "total_assets": 2500000.0,
        "total_liabilities": 500000.0,
        "net_worth": 2000000.0,
        "currency": "HKD",
        "assets": [
            {"name": "IBKR AAPL", "amount": 500000.0, "type": "asset"},
            {"name": "IBKR TSLA", "amount": 300000.0, "type": "asset"},
            {"name": "Vanguard SPY ETF", "amount": 400000.0, "type": "asset"},
            {"name": "Bitcoin Holdings BTC-USD", "amount": 200000.0, "type": "asset"},
            {"name": "Bank Savings", "amount": 300000.0, "type": "asset"},
            {"name": "Fixed Deposit", "amount": 200000.0, "type": "asset"},
            {"name": "MPF Retirement", "amount": 600000.0, "type": "asset"},
        ],
        "liabilities": [
            {"name": "Mortgage", "amount": 400000.0, "type": "liability"},
            {"name": "Car Loan", "amount": 100000.0, "type": "liability"},
        ],
        "financial_structure": {
            "liquid_assets": 1700000.0,
            "operational_net_worth": 1200000.0,
            "liquidity_coverage": {
                "state": "available",
                "months": 28.0,
            },
            "debt_quality_score": 85.0,
            "diagnosis_tags": ["positive_cash_flow", "adequate_emergency_fund"],
        },
    }


# ============================================================================
# Mock Engine Fixtures
# ============================================================================


@pytest.fixture
def mock_market_data_engine():
    """Create a mocked MarketDataEngine."""
    mock = MagicMock()
    
    # Mock FX rates
    mock.get_fx_rates = AsyncMock(
        return_value={
            "USD": 0.128,
            "EUR": 0.117,
            "GBP": 0.101,
            "JPY": 19.2,
            "CNY": 0.93,
        }
    )
    
    # Mock macro indicators
    mock.get_macro_indicators = AsyncMock(
        return_value=MagicMock(
            inflation_rate=0.025,
            risk_free_rate=0.045,
            gdp_growth=0.02,
        )
    )
    
    # Mock historical returns
    np.random.seed(42)
    dates = pd.date_range("2023-01-01", periods=252, freq="D")
    mock_returns = pd.DataFrame(
        {
            "SPY": np.random.normal(0.0005, 0.015, 252),
            "AAPL": np.random.normal(0.0008, 0.025, 252),
        },
        index=dates,
    )
    mock.get_historical_returns = AsyncMock(return_value=mock_returns)
    
    # Mock crisis scenario
    crisis_dates = pd.date_range("2020-02-01", periods=60, freq="D")
    crisis_returns = pd.DataFrame(
        {
            "SPY": np.random.normal(-0.02, 0.05, 60),
            "AAPL": np.random.normal(-0.03, 0.06, 60),
        },
        index=crisis_dates,
    )
    mock.get_crisis_scenario = AsyncMock(return_value=crisis_returns)
    
    return mock


@pytest.fixture
def mock_scout_client():
    """Create a mocked Scout AsyncMarketDataClient."""
    mock = MagicMock()
    
    # Mock snapshot method
    mock.snapshot = AsyncMock(return_value={})
    
    # Mock fetch_macro_data
    mock.fetch_macro_data = AsyncMock(
        return_value={
            "observations": [
                {
                    "metric_id": "inflation_rate",
                    "value_ratio": 0.025,
                    "unit": "ratio",
                    "entity_id": "country:US",
                    "observation_date": "2026-07-01",
                    "provider": "openbb",
                    "source_key": "cpi_yoy_us",
                },
                {
                    "metric_id": "risk_free_rate",
                    "value_ratio": 0.045,
                    "unit": "ratio",
                    "entity_id": "instrument:US10Y",
                    "observation_date": "2026-08-13",
                    "provider": "openbb",
                    "source_key": "treasury_10y_us",
                },
                {
                    "metric_id": "gdp_growth",
                    "value_ratio": 0.02,
                    "unit": "ratio",
                    "entity_id": "country:US",
                    "observation_date": "2026-04-01",
                    "provider": "openbb",
                    "source_key": "gdp_real_growth_yoy_us",
                },
            ],
            "provider": "openbb",
        }
    )
    
    return mock


# ============================================================================
# Engine Instance Fixtures
# ============================================================================


@pytest.fixture
def scoring_engine():
    """Create a ScoringEngine instance."""
    from vestry.agents.quant.engines.scoring import ScoringEngine
    return ScoringEngine


@pytest.fixture
def valuation_engine():
    """Create a ValuationEngine instance."""
    from vestry.agents.quant.engines.valuation import ValuationEngine
    return ValuationEngine()


@pytest.fixture
def cashflow_engine():
    """Create a CashFlowEngine instance without market data."""
    from vestry.agents.quant.engines.cashflow import CashFlowEngine
    return CashFlowEngine(market_data=None)


@pytest.fixture
def cashflow_engine_with_market(mock_market_data_engine):
    """Create a CashFlowEngine with mocked market data."""
    from vestry.agents.quant.engines.cashflow import CashFlowEngine
    return CashFlowEngine(market_data=mock_market_data_engine)


@pytest.fixture
def risk_model_engine():
    """Create a RiskModelEngine without market data."""
    from vestry.agents.quant.engines.risk_model import RiskModelEngine
    return RiskModelEngine(market_data=None)


@pytest.fixture
def risk_model_engine_with_market(mock_market_data_engine):
    """Create a RiskModelEngine with mocked market data."""
    from vestry.agents.quant.engines.risk_model import RiskModelEngine
    return RiskModelEngine(market_data=mock_market_data_engine)


@pytest.fixture
def market_data_engine():
    """Create a MarketDataEngine without Scout integration."""
    from vestry.agents.quant.engines.market_data import MarketDataEngine
    return MarketDataEngine(scout_sources=None)


@pytest.fixture
def market_data_engine_with_scout(mock_scout_client):
    """Create a MarketDataEngine with mocked Scout."""
    from vestry.agents.quant.engines.market_data import MarketDataEngine
    return MarketDataEngine(scout_sources=mock_scout_client)


# ============================================================================
# Helper Fixtures
# ============================================================================


@pytest.fixture
def assert_approximately():
    """Helper function for approximate floating-point comparisons."""
    
    def _assert_approx(actual: float, expected: float, tolerance: float = 0.01):
        assert abs(actual - expected) <= tolerance, (
            f"Expected {expected} ± {tolerance}, got {actual}"
        )
    
    return _assert_approx


@pytest.fixture
def sample_amortization_params():
    """Sample parameters for mortgage amortization."""
    return {
        "principal": 1000000.0,
        "annual_rate": 3.5,
        "term_years": 30,
    }


@pytest.fixture
def sample_life_event_params():
    """Sample parameters for life event simulation."""
    return {
        "job_loss": {
            "income_reduction_pct": 1.0,
            "expense_increase_pct": 0.0,
        },
        "child_birth": {
            "income_reduction_pct": 0.0,
            "expense_increase_pct": 0.25,
        },
        "retirement": {
            "income_reduction_pct": 0.5,
            "expense_increase_pct": 0.1,
        },
    }
