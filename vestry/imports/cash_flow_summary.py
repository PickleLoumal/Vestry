"""Canonical cash-flow summary for an analyzed CSV import."""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import UUID

from vestry.imports.contracts import CsvImportRow
from vestry.imports.fx_preflight import HistoricalFxRateKey, HistoricalFxRateProvider
from vestry.ledger.currencies import quantize_currency_amount

CashFlowAvailability = Literal["available", "partial", "unavailable"]
IncomeStability = Literal["stable", "somewhat_variable", "highly_variable"]

_STABLE_CV_MAX = Decimal("0.15")
_SOMEWHAT_VARIABLE_CV_MAX = Decimal("0.50")


@dataclass(frozen=True, slots=True)
class CsvCashFlowSummary:
    availability: CashFlowAvailability
    reporting_currency: str
    period_start: date | None
    period_end: date | None
    complete_months: tuple[str, ...]
    average_monthly_income: Decimal | None
    average_monthly_spending: Decimal | None
    income_stability: IncomeStability | None
    coefficient_of_variation: Decimal | None
    source_rows: int
    included_rows: int
    converted_rows: int
    omitted_rows: int

    def to_mapping(self) -> dict[str, object]:
        return {
            "availability": self.availability,
            "reporting_currency": self.reporting_currency,
            "period_start": (
                self.period_start.isoformat() if self.period_start else None
            ),
            "period_end": self.period_end.isoformat() if self.period_end else None,
            "complete_months": list(self.complete_months),
            "average_monthly_income": _decimal_string(self.average_monthly_income),
            "average_monthly_spending": _decimal_string(self.average_monthly_spending),
            "income_stability": self.income_stability,
            "coefficient_of_variation": _decimal_string(self.coefficient_of_variation),
            "source_rows": self.source_rows,
            "included_rows": self.included_rows,
            "converted_rows": self.converted_rows,
            "omitted_rows": self.omitted_rows,
            "method": "complete_calendar_months_daily_historical_fx_v1",
        }


@dataclass(frozen=True, slots=True)
class _CashFlowRow:
    booked_on: date
    month: str
    transaction_type: Literal["income", "expense"]
    amount: Decimal
    currency: str
    settled_amount: Decimal | None
    settled_currency: str | None


def _decimal_string(value: Decimal | None) -> str | None:
    return format(value, "f") if value is not None else None


def _month_start(value: date) -> date:
    return value.replace(day=1)


def _month_end(value: date) -> date:
    return value.replace(day=monthrange(value.year, value.month)[1])


def _next_month(value: date) -> date:
    return (_month_end(value) + timedelta(days=1)).replace(day=1)


def _complete_months(start: date, end: date) -> tuple[date, ...]:
    cursor = _month_start(start)
    if cursor < start:
        cursor = _next_month(cursor)
    months: list[date] = []
    while _month_end(cursor) <= end:
        months.append(cursor)
        cursor = _next_month(cursor)
    return tuple(months)


def _parse_row(row: CsvImportRow) -> _CashFlowRow | None:
    if row.decision == "exclude":
        return None
    data = row.normalized_data
    transaction_type = str(data.get("transaction_type") or "")
    if transaction_type not in {"income", "expense"}:
        return None
    try:
        booked_on = date.fromisoformat(str(data.get("date") or ""))
        amount = Decimal(str(data.get("amount") or ""))
    except (InvalidOperation, ValueError):
        return None
    currency = str(data.get("currency") or "").strip().upper()
    if amount < 0 or not currency:
        return None
    settled_currency = str(data.get("settled_currency") or "").strip().upper()
    try:
        settled_amount = (
            Decimal(str(data["settled_amount"]))
            if data.get("settled_amount") is not None
            else None
        )
    except (InvalidOperation, ValueError):
        settled_amount = None
    return _CashFlowRow(
        booked_on=booked_on,
        month=booked_on.isoformat()[:7],
        transaction_type=transaction_type,
        amount=amount,
        currency=currency,
        settled_amount=settled_amount,
        settled_currency=settled_currency or None,
    )


def _included_date(row: CsvImportRow) -> date | None:
    if row.decision == "exclude":
        return None
    try:
        return date.fromisoformat(str(row.normalized_data.get("date") or ""))
    except ValueError:
        return None


def _income_stability(
    monthly_income: tuple[Decimal, ...],
) -> tuple[IncomeStability | None, Decimal | None]:
    if len(monthly_income) < 2:
        return None, None
    mean = sum(monthly_income, Decimal("0")) / Decimal(len(monthly_income))
    if mean <= 0:
        return None, None
    variance = sum(
        ((amount - mean) ** 2 for amount in monthly_income),
        Decimal("0"),
    ) / Decimal(len(monthly_income))
    coefficient = (variance.sqrt() / mean).quantize(Decimal("0.0001"))
    if coefficient <= _STABLE_CV_MAX:
        return "stable", coefficient
    if coefficient <= _SOMEWHAT_VARIABLE_CV_MAX:
        return "somewhat_variable", coefficient
    return "highly_variable", coefficient


async def summarize_csv_cash_flow(
    rows: tuple[CsvImportRow, ...],
    *,
    owner_user_id: str,
    ledger_id: UUID,
    reporting_currency: str,
    rate_provider: HistoricalFxRateProvider,
) -> CsvCashFlowSummary:
    """Aggregate complete calendar months in one canonical reporting currency.

    Income and expense rows are converted with their transaction-date historical
    rate. Transfers and excluded rows never affect cash-flow averages.
    """

    currency = reporting_currency.strip().upper()
    included_dates = tuple(
        value for row in rows if (value := _included_date(row)) is not None
    )
    parsed_rows = tuple(value for row in rows if (value := _parse_row(row)) is not None)
    if not included_dates:
        return _unavailable(currency)

    months = _complete_months(
        min(included_dates),
        max(included_dates),
    )
    month_keys = tuple(month.isoformat()[:7] for month in months)
    scoped_rows = tuple(row for row in parsed_rows if row.month in month_keys)
    if not months or not scoped_rows:
        return _unavailable(currency, complete_months=month_keys)

    requests: tuple[HistoricalFxRateKey, ...] = tuple(
        sorted(
            {
                (row.currency, currency, row.booked_on)
                for row in scoped_rows
                if row.currency != currency
                and not (
                    row.settled_currency == currency and row.settled_amount is not None
                )
            },
            key=lambda item: item,
        )
    )
    rates = await rate_provider(owner_user_id, ledger_id, requests) if requests else {}

    monthly_income = dict.fromkeys(month_keys, Decimal("0"))
    monthly_spending = dict.fromkeys(month_keys, Decimal("0"))
    included_rows = 0
    converted_rows = 0
    omitted_rows = 0
    for row in scoped_rows:
        if row.currency == currency:
            reporting_amount = row.amount
        elif row.settled_currency == currency and row.settled_amount is not None:
            reporting_amount = row.settled_amount
            converted_rows += 1
        else:
            rate = rates.get((row.currency, currency, row.booked_on))
            if rate is None or rate <= 0:
                omitted_rows += 1
                continue
            reporting_amount = row.amount * rate
            converted_rows += 1
        target = (
            monthly_income if row.transaction_type == "income" else monthly_spending
        )
        target[row.month] += reporting_amount
        included_rows += 1

    if included_rows == 0:
        availability: CashFlowAvailability = "unavailable"
        average_income = None
        average_spending = None
        stability = None
        coefficient = None
    else:
        availability = "partial" if omitted_rows else "available"
        denominator = Decimal(len(month_keys))
        average_income = quantize_currency_amount(
            sum(monthly_income.values(), Decimal("0")) / denominator,
            currency,
        )
        average_spending = quantize_currency_amount(
            sum(monthly_spending.values(), Decimal("0")) / denominator,
            currency,
        )
        stability, coefficient = _income_stability(tuple(monthly_income.values()))

    return CsvCashFlowSummary(
        availability=availability,
        reporting_currency=currency,
        period_start=months[0],
        period_end=_month_end(months[-1]),
        complete_months=month_keys,
        average_monthly_income=average_income,
        average_monthly_spending=average_spending,
        income_stability=stability,
        coefficient_of_variation=coefficient,
        source_rows=len(scoped_rows),
        included_rows=included_rows,
        converted_rows=converted_rows,
        omitted_rows=omitted_rows,
    )


def _unavailable(
    currency: str,
    *,
    complete_months: tuple[str, ...] = (),
) -> CsvCashFlowSummary:
    return CsvCashFlowSummary(
        availability="unavailable",
        reporting_currency=currency,
        period_start=None,
        period_end=None,
        complete_months=complete_months,
        average_monthly_income=None,
        average_monthly_spending=None,
        income_stability=None,
        coefficient_of_variation=None,
        source_rows=0,
        included_rows=0,
        converted_rows=0,
        omitted_rows=0,
    )


__all__ = ["CsvCashFlowSummary", "summarize_csv_cash_flow"]
