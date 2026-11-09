"""Cross-scope decisions, fixed commitments and one authoritative forecast path."""

from datetime import date
from decimal import Decimal

import pytest

from vestry.ledger.budget_forecast import budget_scope_forecast
from vestry.ledger.budget_pace import (
    BudgetHistoryMonth,
    BudgetPaceCalculator,
    budget_health,
)
from vestry.ledger.repositories.budget import LedgerBudgetRepository


def forecast(
    *, daily=None, fixed=None, allowance=0, pending=(), history=(), budget=1000
):
    daily = daily if daily is not None else [Decimal(10)] * 16
    return budget_scope_forecast(
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        as_of_date=date(2026, 10, 16),
        allocated=Decimal(budget),
        spent=sum(daily, Decimal(0)),
        daily_spend=daily,
        currency="HKD",
        daily_fixed_spend=fixed,
        fixed_allowance=Decimal(allowance),
        commitments=pending,
        history=history,
    )


@pytest.mark.parametrize(
    "risk,expected",
    [
        (24.99, "on_track"),
        (25, "watch"),
        (34.1, "watch"),
        (50, "at_risk"),
        (75, "critical"),
    ],
)
def test_probability_controls_health_even_when_median_is_below_budget(risk, expected):
    band = BudgetPaceCalculator._risk_band(Decimal(str(risk)))
    assert (
        budget_health(
            budget=Decimal(25000),
            spent=Decimal("13654.15"),
            status="deficit",
            projected=18461.46,
            risk_band=band,
        )
        == expected
    )


@pytest.mark.parametrize(
    "budget,spent,projected,status,expected",
    [
        (100, 100, 100, "on_pace", "exhausted"),
        (100, 99, 100, "reserve", "at_risk"),
        (100, 0, None, "reserve", "unknown"),
        (0, 10, None, "no_budget", "no_budget"),
        (100, 99, 99, "past", "complete"),
        (100, 0, None, "future", "not_started"),
    ],
)
def test_health_boundaries(budget, spent, projected, status, expected):
    assert (
        budget_health(
            budget=Decimal(budget),
            spent=Decimal(spent),
            status=status,
            projected=projected,
            risk_band=None,
        )
        == expected
    )


def test_fixed_allowance_and_pending_are_not_added_twice_before_or_after_posting():
    obligation = {
        "occurrence_key": "rent",
        "due_date": date(2026, 10, 20),
        "amount": Decimal(300),
        "source": "subscription",
    }
    before = forecast(
        daily=[Decimal(0)] * 16,
        fixed=[Decimal(0)] * 16,
        allowance=500,
        pending=[obligation],
    )
    after = forecast(
        daily=[Decimal(300)] + [Decimal(0)] * 15,
        fixed=[Decimal(300)] + [Decimal(0)] * 15,
        allowance=500,
    )
    assert (
        before["projected_month_end_amount"]
        == after["projected_month_end_amount"]
        == 500
    )
    assert before["daily_rate"] == after["daily_rate"] == 0
    assert before["projected_cumulative_spend"][3] > 300
    assert before["pace"]["health"] == after["pace"]["health"] == "on_track"


def test_historical_curve_and_eta_share_the_same_path_in_every_scope():
    history = [
        BudgetHistoryMonth(
            date(2026, m, 1),
            tuple([Decimal(0)] * 20 + [Decimal(100)] * 10),
            tuple([Decimal(0)] * 30),
        )
        for m in range(5, 10)
    ]
    result = forecast(history=history, budget=400)
    assert result["method"] == "historical"
    assert result["projected_cumulative_spend"][0] == 160  # retains late-month shape
    assert (
        result["projected_cumulative_spend"][-1] == result["projected_month_end_amount"]
    )
    assert result["exhaustion_date"] == result["pace"]["eta_date"]
    assert result["exhaustion_date"] == result["pace"]["historical_eta_date"]


def test_zero_spend_tags_remain_real_history_and_refunds_remain_signed():
    month = BudgetHistoryMonth(
        date(2026, 9, 1), (Decimal(100), Decimal(-80)), (Decimal(0), Decimal(0))
    )
    assert month.daily_variable_spend == (Decimal(100), Decimal(-80))
    scoped = LedgerBudgetRepository._scoped_pace_history(
        [month], "tags", "Unexpected Expenses"
    )
    assert scoped[0].total_spend == 0
    assert (
        len(BudgetPaceCalculator._valid_history(scoped, period_start=date(2026, 10, 1)))
        == 1
    )


def test_actual_last_crossing_after_refund_is_also_the_published_eta():
    result = forecast(
        daily=[Decimal(200), Decimal(-150), Decimal(200)] + [Decimal(0)] * 13,
        budget=100,
    )
    assert result["pace"]["health"] == "exhausted"
    assert result["pace"]["eta_date"] == result["exhaustion_date"] == "2026-10-03"


def test_subcent_actuals_cannot_hide_a_forecast_budget_crossing():
    result = forecast(
        daily=[Decimal(100)] + [Decimal(0)] * 14 + [Decimal("99.999")],
        budget=200,
    )
    assert result["cumulative_spend"][-1] == Decimal(200)
    assert result["projected_month_end_amount"] == Decimal(300)
    assert result["status"] == "runs_out"
    assert result["pace"]["eta_status"] == "runs_out_before_month_end"
    assert result["pace"]["eta_date"] == result["exhaustion_date"] == "2026-10-17"


def test_vql_exposes_canonical_pace_health_without_another_risk_policy():
    from vestry.application.services.vql import build_catalog

    relation = build_catalog(None).resolve("budget")
    assert "health" in str(relation.columns)


def test_net_fixed_refund_does_not_invent_a_replacement_obligation():
    result = forecast(
        daily=[Decimal(-90)] + [Decimal(10)] * 15,
        fixed=[Decimal(-100)] + [Decimal(0)] * 15,
    )
    assert result["daily_rate"] == 10
    assert result["projected_month_end_amount"] == 210


def test_unavailable_commitment_evidence_cannot_certify_on_track():
    result = forecast(pending=None)
    assert result["projected_month_end_amount"] == 310
    assert result["pace"]["health"] == "unknown"


@pytest.mark.parametrize(
    "pending",
    [
        (),
        None,
        (
            {
                "occurrence_key": "rent",
                "due_date": date(2026, 10, 20),
                "amount": Decimal(300),
                "source": "subscription",
            },
        ),
    ],
)
def test_native_budget_proof_replays_current_forecast_inputs(pending):
    import json
    from vestry.attribution.domain_functions import FUNCTIONS

    result = forecast(pending=pending)
    pace = result["pace"]
    request = json.loads(json.dumps(pace["calculation"]))
    evaluate, units = FUNCTIONS[request["evaluator_version"]]
    replayed = evaluate(request["arguments"])
    assert {key: replayed[key] for key in units} == {key: pace[key] for key in units}
    assert replayed["calculation"] == pace["calculation"]
