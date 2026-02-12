"""
Budget repository for self-hosted ledger.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select

from vestry.ledger.db import session_scope
from vestry.ledger.models import BudgetModel, CategoryModel, TransactionModel
from vestry.ledger.repositories.base import LedgerRepositoryBase


class LedgerBudgetRepository(LedgerRepositoryBase):
    """Basic budget CRUD for week/month/year budgeting."""

    async def list(self, period_type: str | None = None) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = select(BudgetModel).where(BudgetModel.ledger_id == ledger_id)
            if period_type:
                stmt = stmt.where(BudgetModel.period_type == period_type)
            rows = (
                (await session.execute(stmt.order_by(BudgetModel.period_value.desc())))
                .scalars()
                .all()
            )
            return [self._to_dict(row) for row in rows]

    async def get_by_id(self, budget_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(BudgetModel, self._coerce_uuid(budget_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            return self._to_dict(row)

    async def upsert(
        self,
        *,
        period_type: str,
        period_value: str,
        amount: Decimal,
        currency: str = "HKD",
        category_id: str | None = None,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.scalar(
                select(BudgetModel).where(
                    BudgetModel.ledger_id == ledger_id,
                    BudgetModel.period_type == period_type,
                    BudgetModel.period_value == period_value,
                    BudgetModel.category_id == self._coerce_uuid(category_id),
                )
            )
            if row is None:
                row = BudgetModel(
                    ledger_id=ledger_id,
                    period_type=period_type,
                    period_value=period_value,
                    category_id=self._coerce_uuid(category_id),
                    amount=amount,
                    currency=currency.upper(),
                )
                session.add(row)
            else:
                row.amount = amount
                row.currency = currency.upper()
            await session.flush()
            return self._to_dict(row)

    async def delete(self, budget_id: str) -> bool:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(BudgetModel, self._coerce_uuid(budget_id))
            if row is None or row.ledger_id != ledger_id:
                return False
            await session.delete(row)
            return True

    async def get_budget_vs_spending(
        self,
        *,
        period_type: str,
        period_value: str,
    ) -> dict[str, Any]:
        start_date, end_date = self._period_bounds(
            period_type=period_type, period_value=period_value
        )

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)

            budgets = (
                (
                    await session.execute(
                        select(BudgetModel)
                        .where(
                            BudgetModel.ledger_id == ledger_id,
                            BudgetModel.period_type == period_type,
                            BudgetModel.period_value == period_value,
                        )
                        .order_by(BudgetModel.created_at.asc())
                    )
                )
                .scalars()
                .all()
            )

            if not budgets:
                return {
                    "period_type": period_type,
                    "period_value": period_value,
                    "items": [],
                    "total_budget": 0.0,
                    "total_spent": 0.0,
                    "total_remaining": 0.0,
                    "total_utilization_pct": 0.0,
                }

            spending_rows = (
                await session.execute(
                    select(
                        TransactionModel.category_id,
                        func.coalesce(func.sum(TransactionModel.amount), 0).label(
                            "spent_amount"
                        ),
                    )
                    .where(
                        and_(
                            TransactionModel.ledger_id == ledger_id,
                            TransactionModel.type == "expense",
                            TransactionModel.date >= start_date,
                            TransactionModel.date <= end_date,
                        )
                    )
                    .group_by(TransactionModel.category_id)
                )
            ).all()

            spent_by_category: dict[str | None, float] = {}
            total_spent = 0.0
            for category_id, spent_amount in spending_rows:
                amount_v = float(spent_amount or 0)
                key = self._uuid_str(category_id)
                spent_by_category[key] = amount_v
                total_spent += amount_v

            category_name_map: dict[str, str] = {}
            category_ids = [
                row.category_id for row in budgets if row.category_id is not None
            ]
            if category_ids:
                category_rows = (
                    await session.execute(
                        select(CategoryModel.id, CategoryModel.name).where(
                            CategoryModel.id.in_(category_ids)
                        )
                    )
                ).all()
                category_name_map = {
                    self._uuid_str(cid) or "": name for cid, name in category_rows
                }

            items: list[dict[str, Any]] = []
            total_budget = 0.0
            for row in budgets:
                budget_amount = float(row.amount or 0)
                category_key = self._uuid_str(row.category_id)
                spent = (
                    total_spent
                    if category_key is None
                    else spent_by_category.get(category_key, 0.0)
                )
                remaining = budget_amount - spent
                utilization_pct = (
                    (spent / budget_amount * 100) if budget_amount > 0 else 0.0
                )
                total_budget += budget_amount

                items.append(
                    {
                        "id": self._uuid_str(row.id),
                        "category_id": category_key,
                        "category_name": category_name_map.get(
                            category_key or "", "Total Budget"
                        )
                        if category_key
                        else "Total Budget",
                        "amount": budget_amount,
                        "spent": round(spent, 2),
                        "remaining": round(remaining, 2),
                        "utilization_pct": round(utilization_pct, 2),
                        "currency": row.currency,
                    }
                )

            total_remaining = total_budget - total_spent
            total_utilization_pct = (
                (total_spent / total_budget * 100) if total_budget > 0 else 0.0
            )
            return {
                "period_type": period_type,
                "period_value": period_value,
                "items": items,
                "total_budget": round(total_budget, 2),
                "total_spent": round(total_spent, 2),
                "total_remaining": round(total_remaining, 2),
                "total_utilization_pct": round(total_utilization_pct, 2),
            }

    def _period_bounds(
        self, *, period_type: str, period_value: str
    ) -> tuple[date, date]:
        normalized_type = period_type.lower().strip()
        if normalized_type == "week":
            iso_year, iso_week = period_value.split("-W")
            start = date.fromisocalendar(int(iso_year), int(iso_week), 1)
            return start, start + timedelta(days=6)
        if normalized_type == "month":
            year_str, month_str = period_value.split("-")
            year = int(year_str)
            month = int(month_str)
            end_day = calendar.monthrange(year, month)[1]
            return date(year, month, 1), date(year, month, end_day)
        if normalized_type == "year":
            year = int(period_value)
            return date(year, 1, 1), date(year, 12, 31)
        msg = f"Unsupported period_type: {period_type}"
        raise ValueError(msg)

    def _to_dict(self, row: BudgetModel) -> dict[str, Any]:
        return {
            "id": self._uuid_str(row.id),
            "ledger_id": self._uuid_str(row.ledger_id),
            "period_type": row.period_type,
            "period_value": row.period_value,
            "category_id": self._uuid_str(row.category_id),
            "amount": float(row.amount),
            "currency": row.currency,
        }
