"""
Diagnostic summary queries for admin API.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select

from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import CurrentTransactionModel, LedgerModel
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.market.tools import MarketDataProvider


async def month_summary(
    year: int,
    month: int,
    *,
    market_data_provider: MarketDataProvider,
) -> dict[str, Any]:
    """Return diagnostic aggregates for a year/month window."""
    await initialize_ledger_engine()
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)

    async with session_scope() as session:
        per_type_rows = (
            await session.execute(
                select(
                    CurrentTransactionModel.type,
                    func.count(CurrentTransactionModel.id).label("cnt"),
                    func.sum(CurrentTransactionModel.amount).label("total"),
                )
                .where(
                    CurrentTransactionModel.date >= start,
                    CurrentTransactionModel.date < end,
                )
                .group_by(CurrentTransactionModel.type)
                .order_by(CurrentTransactionModel.type)
            )
        ).all()

        per_type = []
        income_total = 0.0
        expense_total = 0.0
        for tx_type, cnt, total in per_type_rows:
            amount = float(total or 0)
            per_type.append({"type": tx_type, "count": int(cnt), "sum": amount})
            if tx_type == "income":
                income_total = amount
            elif tx_type == "expense":
                expense_total = amount

        per_ledger_rows = (
            await session.execute(
                select(
                    LedgerModel.name,
                    CurrentTransactionModel.type,
                    func.count(CurrentTransactionModel.id).label("cnt"),
                    func.sum(CurrentTransactionModel.amount).label("total"),
                )
                .select_from(CurrentTransactionModel)
                .join(
                    LedgerModel,
                    CurrentTransactionModel.ledger_id == LedgerModel.id,
                )
                .where(
                    CurrentTransactionModel.date >= start,
                    CurrentTransactionModel.date < end,
                )
                .group_by(LedgerModel.name, CurrentTransactionModel.type)
                .order_by(LedgerModel.name, CurrentTransactionModel.type)
            )
        ).all()

        per_ledger = [
            {
                "ledger": name,
                "type": tx_type,
                "count": int(cnt),
                "sum": float(total or 0),
            }
            for name, tx_type, cnt, total in per_ledger_rows
        ]

        per_currency_rows = (
            await session.execute(
                select(
                    CurrentTransactionModel.type,
                    CurrentTransactionModel.currency,
                    func.count(CurrentTransactionModel.id).label("cnt"),
                    func.sum(CurrentTransactionModel.amount).label("total"),
                )
                .where(
                    CurrentTransactionModel.date >= start,
                    CurrentTransactionModel.date < end,
                )
                .group_by(
                    CurrentTransactionModel.type,
                    CurrentTransactionModel.currency,
                )
                .order_by(
                    CurrentTransactionModel.type,
                    CurrentTransactionModel.currency,
                )
            )
        ).all()

        per_currency = [
            {
                "type": tx_type,
                "currency": currency,
                "count": int(cnt),
                "sum": float(total or 0),
            }
            for tx_type, currency, cnt, total in per_currency_rows
        ]

    analytics = LedgerAnalyticsRepository(market_data_provider=market_data_provider)
    reporting_summary = await analytics.get_transaction_summary(
        start_date=start,
        end_date=end - timedelta(days=1),
    )
    reporting_income = float(reporting_summary["income"])
    reporting_expense = float(reporting_summary["expense"])

    return {
        "year": year,
        "month": month,
        "window": {"start": start.isoformat(), "end_exclusive": end.isoformat()},
        "per_type": per_type,
        "net": income_total - expense_total,
        "per_ledger": per_ledger,
        "per_currency": per_currency,
        "reporting_totals": {
            "reporting_currency": str(reporting_summary["currency"]),
            "income": reporting_income,
            "expense": reporting_expense,
            "net": reporting_income - reporting_expense,
        },
    }
