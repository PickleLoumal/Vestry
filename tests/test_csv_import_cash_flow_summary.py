from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from vestry.imports.cash_flow_summary import summarize_csv_cash_flow
from vestry.imports.contracts import CsvImportRow
from vestry.presentation.schemas.csv_imports import CsvImportCashFlowSummaryResponse

LEDGER_ID = UUID("00000000-0000-0000-0000-000000000222")


def _row(
    booked_on: str,
    amount: str,
    *,
    currency: str = "HKD",
    transaction_type: str = "expense",
    decision: str = "include",
) -> CsvImportRow:
    return CsvImportRow(
        id=uuid4(),
        row_number=1,
        raw_data={},
        normalized_data={
            "date": booked_on,
            "amount": amount,
            "currency": currency,
            "transaction_type": transaction_type,
        },
        confidence=1,
        decision=decision,
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )


async def test_summary_uses_complete_months_historical_fx_and_cash_flow_rows_only() -> (
    None
):
    rows: list[CsvImportRow] = []
    for month in range(1, 7):
        rows.extend(
            (
                _row(f"2026-{month:02d}-01", "100", transaction_type="income"),
                _row(f"2026-{month:02d}-02", "50"),
            )
        )
    rows.extend(
        (
            _row("2026-01-03", "10", currency="EUR"),
            _row("2026-02-04", "9999", decision="exclude"),
            _row("2026-03-05", "9999", transaction_type="transfer"),
            _row("2026-07-12", "9999"),
        )
    )

    async def rates(_owner, _ledger, requests):
        assert requests == (("EUR", "HKD", date(2026, 1, 3)),)
        return {requests[0]: Decimal("8.5")}

    summary = await summarize_csv_cash_flow(
        tuple(rows),
        owner_user_id="owner-1",
        ledger_id=LEDGER_ID,
        reporting_currency="HKD",
        rate_provider=rates,
    )

    assert summary.availability == "available"
    assert summary.period_start == date(2026, 1, 1)
    assert summary.period_end == date(2026, 6, 30)
    assert summary.complete_months == (
        "2026-01",
        "2026-02",
        "2026-03",
        "2026-04",
        "2026-05",
        "2026-06",
    )
    assert summary.average_monthly_income == Decimal("100.00")
    assert summary.average_monthly_spending == Decimal("64.17")
    assert summary.income_stability == "stable"
    assert summary.converted_rows == 1
    assert summary.omitted_rows == 0
    CsvImportCashFlowSummaryResponse.model_validate(summary.to_mapping(), strict=True)


async def test_summary_marks_missing_historical_fx_as_partial() -> None:
    rows = (
        _row("2026-01-01", "100", transaction_type="income"),
        _row("2026-01-02", "10", currency="EUR"),
        _row("2026-02-01", "200", transaction_type="income"),
        _row("2026-02-28", "50"),
    )

    async def no_rates(_owner, _ledger, _requests):
        return {}

    summary = await summarize_csv_cash_flow(
        rows,
        owner_user_id="owner-1",
        ledger_id=LEDGER_ID,
        reporting_currency="HKD",
        rate_provider=no_rates,
    )

    assert summary.availability == "partial"
    assert summary.average_monthly_income == Decimal("150.00")
    assert summary.average_monthly_spending == Decimal("25.00")
    assert summary.income_stability == "somewhat_variable"
    assert summary.omitted_rows == 1


async def test_summary_abstains_when_the_file_has_no_complete_calendar_month() -> None:
    rows = (
        _row("2026-01-10", "100", transaction_type="income"),
        _row("2026-01-20", "50"),
    )

    summary = await summarize_csv_cash_flow(
        rows,
        owner_user_id="owner-1",
        ledger_id=LEDGER_ID,
        reporting_currency="HKD",
        rate_provider=lambda *_args: None,
    )

    assert summary.availability == "unavailable"
    assert summary.average_monthly_income is None
    assert summary.average_monthly_spending is None
