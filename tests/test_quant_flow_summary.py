"""The flow read preserves full-report money rules and owns its read lifetime."""

import asyncio
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from vestry.agents.quant.flow_summary import QuantFlowSummaryReader
from vestry.agents.quant.models import QuantFlowSummary
from vestry.agents.quant.reports import build_report
from vestry.domain.financial_metrics import MonthlyCashFlow, RunwayMetric
from vestry.ledger.analysis_scope import FinancialAnalysisScope
from vestry.ledger.repositories.analytics import LedgerFlowSummaryInputs
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.routers import quant


def repository(currency="HKD"):
    periods = {
        "current_period": {"start_date": "2026-10-01", "end_date": "2026-10-20"},
        "prior_period": {"start_date": "2026-09-01", "end_date": "2026-09-20"},
    }
    rows = [
        {
            "period": f"2026-0{month}",
            "income": Decimal("10.1234"),
            "expense": expense,
            "net": Decimal("10.1234") - expense,
            "is_partial": False,
            "transaction_count": 2,
        }
        for month, expense in zip(
            [7, 8, 9], map(Decimal, ["1.011", "2.012", "4.013"]), strict=True
        )
    ]

    class Repo:
        resolved_ledger_id = AsyncMock(return_value=str(uuid4()))
        get_reporting_currency = AsyncMock(return_value=currency)
        get_cashflow_breakdowns = AsyncMock(return_value=(rows, [], [], [], []))
        get_expense_mtd_vs_prior_mtd = AsyncMock(
            return_value={
                **periods,
                "current_mtd_expense": Decimal("1.111"),
                "prior_mtd_expense": Decimal("2.222"),
            }
        )
        get_income_mtd_vs_prior_mtd = AsyncMock(
            return_value={
                **periods,
                "current_mtd_income": Decimal("3.333"),
                "prior_mtd_income": Decimal("4.444"),
            }
        )

    repo = Repo()

    async def inputs(*, window):
        return LedgerFlowSummaryInputs(
            scope=FinancialAnalysisScope.create(
                ledger_id=str(uuid4()), window=window, reporting_currency=currency
            ),
            cash_flow=rows,
            expense_mtd=repo.get_expense_mtd_vs_prior_mtd.return_value,
            income_mtd=repo.get_income_mtd_vs_prior_mtd.return_value,
        )

    repo.get_flow_summary_inputs = AsyncMock(side_effect=inputs)
    return repo, rows


@pytest.mark.parametrize("currency", ["HKD", "JPY", "KWD"])
async def test_flow_metrics_match_full_report_including_fractional_averages(currency):
    repo, rows = repository(currency)
    result = await QuantFlowSummaryReader(repo).read(
        cash_flow_months=6, as_of=date(2026, 10, 20)
    )
    report = build_report(
        expenses=[],
        incomes=[],
        cash_flow=MonthlyCashFlow.from_rows(rows),
        burn_stats={"mean": 0, "median": 0, "std": 0, "mad": 0},
        runway=RunwayMetric.unavailable(),
        tx_count=6,
        reporting_currency=currency,
        expense_mtd_month=repo.get_expense_mtd_vs_prior_mtd.return_value,
        income_mtd_month=repo.get_income_mtd_vs_prior_mtd.return_value,
    )
    assert result.metrics.model_dump(mode="json") == report.metrics.model_dump(
        mode="json", include=set(type(result.metrics).model_fields)
    )
    assert result.metrics.avg_monthly_expense == sum(row["expense"] for row in rows) / 3
    window = repo.get_flow_summary_inputs.call_args.kwargs["window"]
    assert window.start_date == date(2026, 4, 1)
    assert window.end_date == date(2026, 9, 30)
    assert result.reporting_currency == currency
    assert result.as_of == "2026-10-20"


async def test_flow_summary_rejects_non_finite_nested_values():
    repo, _ = repository()
    result = await QuantFlowSummaryReader(repo).read()
    raw = result.model_dump(mode="python")
    raw["metrics"]["cash_flow"][0]["income"] = float("inf")
    with pytest.raises(ValidationError):
        QuantFlowSummary.model_validate(raw)


@pytest.mark.parametrize("cancel", [False, True])
async def test_failure_and_cancellation_propagate_to_the_canonical_read(cancel):
    repo, _ = repository()
    started = asyncio.Event()
    ended = asyncio.Event()
    release = asyncio.Event()

    async def read(**_kwargs):
        started.set()
        try:
            await release.wait()
            raise RuntimeError("read failed")
        finally:
            ended.set()

    repo.get_flow_summary_inputs = read
    task = asyncio.create_task(QuantFlowSummaryReader(repo).read())
    await asyncio.wait_for(started.wait(), 1)
    if cancel:
        task.cancel()
    else:
        release.set()
    with pytest.raises(asyncio.CancelledError if cancel else RuntimeError):
        await task
    assert ended.is_set()


def test_route_auth_scope_and_request_validation(monkeypatch):
    repo, _ = repository()
    owners = []

    def build_repo(**kwargs):
        owners.append(kwargs["owner_user_id"])
        return repo

    monkeypatch.setattr(quant, "LedgerAnalyticsRepository", build_repo)
    monkeypatch.setattr(quant, "get_market_data_engine", lambda: object())
    app = FastAPI()
    app.include_router(quant.router, prefix="/quant")
    user = CurrentUser(
        id=uuid4(),
        username="probe",
        display_name=None,
        avatar_url=None,
        is_admin=False,
        timezone="Asia/Hong_Kong",
    )
    app.dependency_overrides[get_current_user] = lambda: user
    client = TestClient(app)
    assert (
        client.post("/quant/flow-summary", json={"cash_flow_months": 6}).status_code
        == 200
    )
    assert owners == [user.actor]
    for body in [
        {"cash_flow_months": 1},
        {"cash_flow_months": "6"},
        {"cash_flow_months": 6, "unchecked": True},
    ]:
        assert client.post("/quant/flow-summary", json=body).status_code == 422
    assert owners == [user.actor]
