"""
Diagnostic summary queries for admin API.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import case, func, select

from vestry.config import settings
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import LedgerModel, TransactionModel


def _fx_expr():
    """SQL CASE expression converting amount to base currency."""
    rates = settings.default_rates
    whens = [
        (TransactionModel.currency == cur, TransactionModel.amount * rate)
        for cur, rate in rates.items()
        if rate != 1.0
    ]
    return case(*whens, else_=TransactionModel.amount)


async def month_summary(year: int, month: int) -> dict[str, Any]:
    """Return diagnostic aggregates for a year/month window."""
    await initialize_ledger_engine()
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)

    fx = _fx_expr()

    async with session_scope() as session:
        per_type_rows = (
            await session.execute(
                select(
                    TransactionModel.type,
                    func.count(TransactionModel.id).label("cnt"),
                    func.sum(TransactionModel.amount).label("total"),
                )
                .where(
                    TransactionModel.date >= start,
                    TransactionModel.date < end,
                )
                .group_by(TransactionModel.type)
                .order_by(TransactionModel.type)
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
                    TransactionModel.type,
                    func.count(TransactionModel.id).label("cnt"),
                    func.sum(TransactionModel.amount).label("total"),
                )
                .select_from(TransactionModel)
                .join(LedgerModel, TransactionModel.ledger_id == LedgerModel.id)
                .where(
                    TransactionModel.date >= start,
                    TransactionModel.date < end,
                )
                .group_by(LedgerModel.name, TransactionModel.type)
                .order_by(LedgerModel.name, TransactionModel.type)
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
                    TransactionModel.type,
                    TransactionModel.currency,
                    func.count(TransactionModel.id).label("cnt"),
                    func.sum(TransactionModel.amount).label("total"),
                )
                .where(
                    TransactionModel.date >= start,
                    TransactionModel.date < end,
                )
                .group_by(TransactionModel.type, TransactionModel.currency)
                .order_by(TransactionModel.type, TransactionModel.currency)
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

        quant_row = (
            await session.execute(
                select(
                    func.coalesce(
                        func.sum(
                            case((TransactionModel.type == "income", fx), else_=0)
                        ),
                        0,
                    ).label("income"),
                    func.coalesce(
                        func.sum(
                            case((TransactionModel.type == "expense", fx), else_=0)
                        ),
                        0,
                    ).label("expense"),
                ).where(
                    TransactionModel.date >= start,
                    TransactionModel.date < end,
                )
            )
        ).one()
        quant_income = float(quant_row.income)
        quant_expense = float(quant_row.expense)

    return {
        "year": year,
        "month": month,
        "window": {"start": start.isoformat(), "end_exclusive": end.isoformat()},
        "per_type": per_type,
        "net": income_total - expense_total,
        "per_ledger": per_ledger,
        "per_currency": per_currency,
        "quant_ssot": {
            "base_currency": settings.default_base_currency,
            "income": quant_income,
            "expense": quant_expense,
            "net": quant_income - quant_expense,
        },
    }
