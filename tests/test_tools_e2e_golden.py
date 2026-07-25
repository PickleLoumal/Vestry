"""
End-to-end golden tests: engines + tool impls + fact attachment using sample numbers.

Verifies conventions:
- Valuation: mortgage_rate = annual percent (3.5), expected_return = decimal (0.08).
- Cashflow fallback: runway = liquid / burn when net cashflow is negative.

Run: ./venv/bin/python -m pytest tests/test_tools_e2e_golden.py -q
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import numpy as np
import numpy_financial as npf
import pytest

from vestry.agents.quant.engines.cashflow import CashFlowEngine
from vestry.agents.quant.engines.scoring import (
    ScoringEngine,
    calculate_burn_stats,
    detect_anomalies,
)
from vestry.agents.quant.engines.valuation import ValuationEngine


# ---------------------------------------------------------------------------
# Valuation engine: payment / DSCR cross-checked vs numpy-financial
# ---------------------------------------------------------------------------


def test_valuation_monthly_payment_matches_npf_pmt() -> None:
    principal = 1_000_000.0
    annual_pct = 3.5
    term_years = 30
    engine = ValuationEngine()

    profile = engine.calculate_comprehensive_debt_score(
        mortgage_principal=principal,
        mortgage_rate=annual_pct,
        mortgage_term_years=term_years,
        other_debt_monthly=0.0,
        monthly_income=25_000.0,
    )

    n = term_years * 12
    r = annual_pct / 100 / 12
    expected_pmt = float(-npf.pmt(r, n, principal))

    assert pytest.approx(expected_pmt, rel=1e-9) == profile.monthly_mortgage_payment
    assert profile.total_debt_service == pytest.approx(expected_pmt)
    assert profile.dscr == pytest.approx(25_000.0 / expected_pmt)
    assert 0.0 <= profile.quality_score <= 100.0
    # ``mortgage`` schedule may emit 360 or 361 rows depending on library rounding / closing row
    assert n <= len(profile.amortization_schedule) <= n + 1


def test_valuation_dscr_infinite_when_no_debt_service() -> None:
    engine = ValuationEngine()
    assert engine.calculate_dscr(
        monthly_income=10_000.0, monthly_debt_service=0.0
    ) == float("inf")


def test_valuation_prepay_vs_invest_prefers_invest_when_market_beats_mortgage() -> None:
    """Higher discount / compound rate than after-tax mortgage coupon → invest NPV usually wins."""
    engine = ValuationEngine()
    out = engine.compare_prepay_vs_invest(
        prepay_amount=200_000.0,
        mortgage_rate=4.0,
        expected_return=0.10,
        years=15,
    )
    assert out["recommendation"] == "invest"
    assert out["invest_npv"] > out["prepay_npv"]
    assert out["investment_final_value"] > 200_000.0


# ---------------------------------------------------------------------------
# Cashflow: deterministic fallback runway (no Cashflower dependency)
# ---------------------------------------------------------------------------


def test_cashflow_fallback_negative_net_runway_is_liquid_over_burn() -> None:
    engine = CashFlowEngine()
    proj = engine._project_runway_fallback(
        liquid_assets=120_000.0,
        monthly_income=4_000.0,
        monthly_expense=7_000.0,
        monthly_burn=None,
    )
    assert proj.base_scenario_months == pytest.approx(40.0)  # 120k / 3k burn
    assert proj.status in ("WARNING", "SAFE", "CRITICAL", "BANKRUPT")


def test_cashflow_fallback_uses_explicit_monthly_burn() -> None:
    engine = CashFlowEngine()
    proj = engine._project_runway_fallback(
        liquid_assets=50_000.0,
        monthly_income=2_000.0,
        monthly_expense=10_000.0,
        monthly_burn=2_500.0,
    )
    assert proj.base_scenario_months == pytest.approx(20.0)


def test_cashflow_life_event_total_income_loss_shortens_runway_when_already_burning() -> (
    None
):
    """Already negative monthly net (small burn); losing all income increases burn to full expense."""
    engine = CashFlowEngine()
    liquid = 50_000.0
    income = 9_000.0
    expense = 10_000.0
    impact = engine.simulate_life_event(
        event_type="job_loss",
        liquid_assets=liquid,
        monthly_income=income,
        monthly_expense=expense,
        event_params={"income_reduction_pct": 1.0},
    )
    burn_before = expense - income  # 1000
    assert impact.runway_before == pytest.approx(liquid / burn_before)
    assert impact.runway_after == pytest.approx(liquid / expense)
    assert impact.runway_after < impact.runway_before


def test_cashflow_life_event_partial_income_shock() -> None:
    engine = CashFlowEngine()
    impact = engine.simulate_life_event(
        event_type="income_shock",
        liquid_assets=50_000.0,
        monthly_income=8_000.0,
        monthly_expense=9_000.0,
        event_params={"income_reduction_pct": 0.5},
    )
    assert impact.runway_before == pytest.approx(50_000.0 / 1_000.0)
    assert impact.runway_after < impact.runway_before


# ---------------------------------------------------------------------------
# Monte Carlo bankruptcy: deterministic RNG
# ---------------------------------------------------------------------------


def _rng(seed: int):
    """Seeded Generator without calling ``default_rng`` (avoids monkeypatch recursion)."""
    return np.random.Generator(np.random.PCG64(seed))


def test_bankruptcy_probability_stressed_profile_high(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.agents.quant.engines.cashflow as cf

    monkeypatch.setattr(cf.np.random, "default_rng", lambda *a, **k: _rng(99999))
    engine = CashFlowEngine()
    out = engine.calculate_bankruptcy_probability(
        liquid_assets=20_000.0,
        monthly_income=3_000.0,
        monthly_expense=18_000.0,
        num_simulations=3_000,
        months=120,
    )
    assert out["bankruptcy_probability"] > 0.4


def test_bankruptcy_probability_safe_profile_near_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.agents.quant.engines.cashflow as cf

    monkeypatch.setattr(cf.np.random, "default_rng", lambda *a, **k: _rng(12345))
    engine = CashFlowEngine()
    out = engine.calculate_bankruptcy_probability(
        liquid_assets=2_000_000.0,
        monthly_income=80_000.0,
        monthly_expense=40_000.0,
        num_simulations=2000,
        months=60,
    )
    assert out["bankruptcy_probability"] < 0.05
    assert out["median_final_assets"] > 100_000.0


# ---------------------------------------------------------------------------
# Scoring (scipy): burn stats + z-score anomalies
# ---------------------------------------------------------------------------


def test_scoring_burn_stats_golden_series() -> None:
    series = [100.0, 120.0, 90.0, 110.0]
    stats = calculate_burn_stats(series)
    assert stats["mean"] == pytest.approx(np.mean(series), rel=1e-5)
    assert stats["median"] == pytest.approx(np.median(series), rel=1e-5)
    assert stats["volatility"] in {"Low", "Moderate", "High", "Very High", "Unknown"}


def test_scoring_anomaly_zscore_finds_spike() -> None:
    values = [100.0, 100.0, 101.0, 99.0, 800.0]
    labels = ["M1", "M2", "M3", "M4", "M5"]
    anomalies = detect_anomalies(values, z_threshold=1.5, labels=labels)
    assert any(a["label"] == "M5" for a in anomalies)
    assert ScoringEngine.detect_anomalies(values, 1.5, labels) == anomalies


# ---------------------------------------------------------------------------
# Tool implementation → canonical evidence (orchestrator path)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_valuation_prepay_impl_end_to_end_evidence() -> None:
    from vestry.agents.quant import tools as qt
    from vestry.orchestrator import tools as ot

    class _Repo:
        async def get_reporting_currency(self):
            return "HKD"

        async def get_monthly_cashflow(self, *, months: int):
            return []

        async def get_net_worth(self, *, avg_monthly_expense: float):
            return {
                "reporting_currency": "HKD",
                "net_worth": 0,
                "total_assets": 0,
                "total_liabilities": 0,
                "financial_structure": {"liquid_assets": 0},
            }

    agent = SimpleNamespace(valuation_engine=ValuationEngine(), sql_repo=_Repo())
    raw = await qt.valuation_prepay_vs_invest_impl(
        agent,
        prepay_amount=150_000.0,
        mortgage_rate=5.0,
        expected_return=0.09,
        years=12,
    )
    enriched = ot._attach_evidence("valuation_prepay_vs_invest", raw)
    assert enriched["recommendation"] in ("invest", "prepay")
    assert "evidence" in enriched
    labels = {item["label"] for item in enriched["evidence"]}
    assert "Prepay NPV" in labels or "Invest NPV" in labels


@pytest.mark.asyncio
async def test_quant_eval_formula_end_to_end() -> None:
    from vestry.agents.quant import tools as qt

    agent = SimpleNamespace()
    out = await qt.quant_eval_formula_impl(
        agent,
        formulas=[
            {
                "label": "ratio",
                "formula": "liquid_assets / net_worth * percent_scale",
                "expected": 50.0,
                "unit": "percentage",
            }
        ],
        extra_context={
            "liquid_assets": {"value": 50, "evidence_alias": "e_11111111111111111111"},
            "net_worth": {"value": 100, "evidence_alias": "e_22222222222222222222"},
            "percent_scale": {
                "value": 100,
                "dimension": "scalar",
                "provenance": "unit_conversion",
                "conversion": "ratio_to_percentage",
            },
        },
        _quantity_context={
            "liquid_assets": {
                "decimal_value": Decimal("50"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
            },
            "net_worth": {
                "decimal_value": Decimal("100"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
            },
        },
    )
    assert out["results"][0]["ok"] is True
    assert out["results"][0]["computed"] == "50.0"
    assert out["results"][0]["attribution_expression"] == "x0 / x1 * x2"


@pytest.mark.asyncio
async def test_cashflow_bankruptcy_impl_uses_seeded_mc(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.agents.quant.engines.cashflow as cf
    from vestry.agents.quant import tools as qt

    monkeypatch.setattr(cf.np.random, "default_rng", lambda *a, **k: _rng(42))
    agent = SimpleNamespace(
        sql_repo=SimpleNamespace(
            get_reporting_currency=AsyncMock(return_value="HKD")
        ),
        cashflow_engine=CashFlowEngine(),
    )
    out = await qt.cashflow_bankruptcy_prob_impl(
        agent,
        liquid_assets=500_000.0,
        monthly_income=15_000.0,
        monthly_expense=14_000.0,
        num_simulations=800,
        months=36,
    )
    assert 0.0 <= out["bankruptcy_probability"] <= 1.0
    assert "median_final_assets" in out
