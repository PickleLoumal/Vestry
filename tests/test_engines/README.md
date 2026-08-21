# Vestry Financial Engines Unit Tests

Comprehensive unit tests for the Vestry Financial Engines module (`vestry/agents/quant/engines/`).

## Overview

This test suite validates the professional financial calculation engines that replace
hardcoded mathematical formulas with industry-standard libraries:

| Engine | Library | Purpose |
|--------|---------|---------|
| `ScoringEngine` | scipy | Statistical scoring, anomaly detection, sigmoid mapping |
| `ValuationEngine` | numpy-financial, mortgage | Debt analysis, DSCR, amortization |
| `CashFlowEngine` | NumPy + deterministic domain formulas | Runway projections, Monte Carlo |
| `RiskModelEngine` | riskfolio-lib | CVaR, stress testing, portfolio optimization |
| `MarketDataEngine` | OpenBB, yfinance | Real-time FX, historical data |

## Running Tests

### All Engine Tests

```bash
# From project root
pytest tests/test_engines/ -v

# With coverage
pytest tests/test_engines/ -v --cov=vestry.agents.quant.engines

# Fast mode (skip slow tests)
pytest tests/test_engines/ -v -m "not slow"
```

### Individual Engine Tests

```bash
# Scoring Engine
pytest tests/test_engines/test_scoring_engine.py -v

# Valuation Engine
pytest tests/test_engines/test_valuation_engine.py -v

# CashFlow Engine
pytest tests/test_engines/test_cashflow_engine.py -v

# Risk Model Engine
pytest tests/test_engines/test_risk_model_engine.py -v

# Market Data Engine
pytest tests/test_engines/test_market_data_engine.py -v

# Data Models
pytest tests/test_engines/test_models.py -v
```

### Run with Specific Markers

```bash
# Only async tests
pytest tests/test_engines/ -v -m asyncio

# Only edge case tests
pytest tests/test_engines/ -v -k "edge" 
```

## Test Structure

```
tests/test_engines/
├── __init__.py
├── conftest.py                    # Shared fixtures and configuration
├── README.md                      # This file
├── test_scoring_engine.py         # ScoringEngine tests
├── test_valuation_engine.py       # ValuationEngine tests
├── test_cashflow_engine.py        # CashFlowEngine tests
├── test_risk_model_engine.py      # RiskModelEngine tests
├── test_market_data_engine.py     # MarketDataEngine tests
└── test_models.py                 # Pydantic model tests
```

## Test Categories

### 1. ScoringEngine Tests (`test_scoring_engine.py`)

- **Burn Rate Statistics**: Tests for `calculate_burn_stats()`
  - Empty/single value handling
  - Volatility classification (Low/Moderate/High/Very High)
  - Scipy/numpy equivalence verification

- **Anomaly Detection**: Tests for `detect_anomalies()`
  - Z-score based detection
  - Custom threshold support
  - Label handling

- **Profile Confidence**: Tests for `calculate_profile_confidence()`
  - Geometric mean calculation
  - Penalty for weak scores
  - Scipy gmean equivalence

- **Sigmoid Scoring**: Tests for `liquidity_score_sigmoid()`
  - Center point behavior
  - Steepness parameter effects
  - Edge cases (negative, zero)

### 2. ValuationEngine Tests (`test_valuation_engine.py`)

- **DSCR Calculation**: Tests for `calculate_dscr()`
  - Excellent/Good/Marginal/Dangerous classifications
  - Zero/negative debt handling

- **Amortization Schedule**: Tests for `calculate_mortgage_schedule()`
  - Schedule length validation
  - Balance decrease verification
  - Payment consistency checks

- **Debt Quality Scoring**: Tests for `calculate_comprehensive_debt_score()`
  - DebtProfile model validation
  - Score calculation accuracy

- **Prepay vs Invest**: Tests for `compare_prepay_vs_invest()`
  - NPV comparison logic
  - Recommendation accuracy

### 3. CashFlowEngine Tests (`test_cashflow_engine.py`)

- **Runway Projection**: Tests for `project_runway()`
  - Multi-scenario output
  - Status classification
  - Recommendation generation

- **Life Event Simulation**: Tests for `simulate_life_event()`
  - Job loss impact
  - Expense increase impact
  - Status change tracking

- **Monte Carlo Bankruptcy**: Tests for `calculate_bankruptcy_probability()`
  - Probability bounds
  - Percentile calculations

- **Discrete Expense**: Tests for `simulate_discrete_expense()`
  - FX conversion
  - Safety margin application

### 4. RiskModelEngine Tests (`test_risk_model_engine.py`)

- **Portfolio Risk Metrics**: Tests for `calculate_portfolio_risk()`
  - CVaR calculation
  - Max drawdown
  - Volatility

- **Stress Testing**: Tests for `run_stress_test()`
  - Historical scenario support
  - Crisis return calculation

- **Allocation Optimization**: Tests for `optimize_allocation()`
  - Risk parity
  - Min risk
  - Max Sharpe

- **Historical Drawdown**: Tests for `analyze_historical_drawdown()`
  - Peak-to-trough calculation
  - Liquidity evaporation
  - Recovery tracking

### 5. MarketDataEngine Tests (`test_market_data_engine.py`)

- **FX Rate Fetching**: Tests for `get_fx_rates()`
  - Cache mechanism
  - Fallback rates

- **Macro Indicators**: Tests for `get_macro_indicators()`
  - Scout integration
  - Default values

- **Historical Returns**: Tests for `get_historical_returns()`
  - DataFrame structure
  - Caching

- **Crisis Scenarios**: Tests for `get_crisis_scenario()`
  - Scenario support
  - User ticker handling

### 6. Model Tests (`test_models.py`)

- **Pydantic Validation**: All engine models
  - Required field validation
  - Type strictness
  - Bound constraints

- **Serialization**: JSON/dict conversion
  - `model_dump()`
  - `model_dump_json()`
  - `model_validate()`

## Fixtures

Shared fixtures in `conftest.py`:

| Fixture | Description |
|---------|-------------|
| `sample_burn_series` | Monthly burn rates for testing |
| `sample_portfolio_holdings` | Portfolio weights (ticker -> weight) |
| `sample_historical_returns` | 252-day returns DataFrame |
| `sample_crisis_returns` | Crisis period returns |
| `sample_net_worth_data` | Full net worth structure |
| `mock_market_data_engine` | Mocked MarketDataEngine |
| `mock_scout_client` | Mocked Scout client |

## Writing New Tests

### Example: Adding a New Engine Test

```python
import pytest
from vestry.agents.quant.engines.new_engine import NewEngine

class TestNewEngineMethod:
    """Tests for NewEngine.new_method()."""

    def test_returns_expected_type(self, new_engine_fixture):
        """Should return expected type."""
        result = new_engine.new_method(input_data)
        assert isinstance(result, ExpectedType)

    def test_handles_edge_case(self, new_engine_fixture):
        """Should handle edge case gracefully."""
        result = new_engine.new_method(edge_case_data)
        assert result.field == expected_value

    @pytest.mark.asyncio
    async def test_async_method(self, new_engine_fixture):
        """Should work asynchronously."""
        result = await new_engine.async_method()
        assert result is not None
```

## Dependencies

Tests require these packages (see `requirements-dev.txt`):

```
pytest>=7.0.0
pytest-asyncio>=0.21.0
pytest-cov>=4.0.0
numpy>=1.24.0
pandas>=2.0.0
scipy>=1.10.0
```

Optional (for full engine testing):
```
riskfolio-lib>=4.0.0
numpy-financial>=1.0.0
mortgage>=1.0.0
yfinance>=0.2.0
openbb>=4.0.0
```

## Coverage Goals

- **Target**: 90%+ line coverage for all engines
- **Critical paths**: 100% coverage for core calculations
- **Edge cases**: Comprehensive negative/zero/invalid input testing

## Troubleshooting

### ImportError: No module named 'riskfolio'

Riskfolio-lib is optional. Tests will use fallback methods.

```bash
pip install riskfolio-lib
```

### Tests Slow Due to yfinance

Network tests are mocked by default. For integration tests:

```bash
pytest tests/test_engines/ -v -m integration
```

### Async Test Failures

Ensure `pytest-asyncio` is installed and configured:

```bash
pip install pytest-asyncio
```
