"""Budget currency regression probes, including the historical read seam."""

from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.models import BudgetModel, LedgerModel
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.ledger import LedgerRepository


def budget(**changes):
    values = {
        "id": uuid4(),
        "ledger_id": uuid4(),
        "period_type": "month",
        "period_value": "2026-09",
        "scope_type": "total",
        "amount": Decimal("100"),
        "currency": "HKD",
        "budget_amount_original": Decimal("100"),
        "budget_currency_original": "HKD",
        "comparison_amount_base": Decimal("100"),
        "comparison_currency": "HKD",
        "comparison_fx_rate_id": None,
        "created_at": datetime.now(UTC),
    }
    return BudgetModel(**(values | changes))


@pytest.mark.parametrize(
    "changes",
    [
        {"comparison_currency": "", "comparison_amount_base": Decimal("780")},
        {
            "comparison_currency": "HKD",
            "comparison_amount_base": None,
            "currency": "USD",
            "budget_currency_original": "USD",
        },
    ],
)
def test_incomplete_snapshot_never_relabels_unproven_amount(changes):
    with pytest.raises(ValueError, match="Budget comparison"):
        LedgerBudgetRepository._plan_row_amount(budget(**changes), "HKD")


@pytest.mark.parametrize("currency", [None, "", "   "])
def test_missing_comparison_currency_requires_migration(currency):
    row = budget(comparison_currency=currency)
    with pytest.raises(ValueError, match="snapshot is incomplete"):
        LedgerBudgetRepository._plan_row_amount(row, "HKD")


def test_existing_cross_currency_snapshot_remains_fixed():
    row = budget(
        currency="USD",
        budget_currency_original="USD",
        comparison_amount_base=Decimal("780"),
    )
    assert LedgerBudgetRepository._plan_row_amount(row, "HKD") == Decimal("780")
    with pytest.raises(ValueError, match="Budget comparison currency must equal"):
        LedgerBudgetRepository._plan_row_amount(row, "USD")


@pytest.mark.asyncio
async def test_reporting_currency_switch_does_not_reject_original_budget(monkeypatch):
    row = LedgerModel(
        id=uuid4(), name="Primary", reporting_currency="HKD", owner_user_id="a"
    )
    session = SimpleNamespace(
        get=AsyncMock(return_value=row),
        scalars=AsyncMock(return_value=[budget(ledger_id=row.id)]),
        flush=AsyncMock(),
    )

    @asynccontextmanager
    async def scope():
        yield session

    monkeypatch.setattr("vestry.ledger.repositories.ledger.session_scope", scope)
    repo = LedgerRepository(owner_user_id="a")
    monkeypatch.setattr(repo, "_find_existing_ledger", AsyncMock(return_value=row))
    await repo.update_ledger(str(row.id), reporting_currency="USD")
    assert row.reporting_currency == "USD"
    session.scalars.assert_not_awaited()


@pytest.mark.asyncio
async def test_quarter_comparison_converts_mixed_currencies_before_aggregation(
    monkeypatch,
):
    rows = [
        budget(),
        budget(
            period_value="2026-08",
            currency="USD",
            budget_currency_original="USD",
            comparison_currency="USD",
        ),
    ]
    session = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: rows)
            )
        )
    )
    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.fx.LedgerFxService.ensure_historical_rates",
        AsyncMock(
            side_effect=lambda requests, **_: {key: Decimal("7.8") for key in requests}
        ),
    )
    result = await repo._load_comparison_budgets(
        session=session,
        ledger_id=rows[0].ledger_id,
        period_type="quarter",
        period_value="2026-Q3",
        start_date=date(2026, 7, 1),
        end_date=date(2026, 9, 30),
        base_currency="HKD",
    )
    assert result[0]["amount"] == 880
    assert rows[1].comparison_currency == "USD"
