"""
Budget repository for self-hosted ledger.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select

from vestry.application.services.journal import (
    DEFAULT_BUDGET_COMPARISON_POLICY,
    Money,
    build_budget_comparison_snapshot,
)
from vestry.ledger.db import session_scope
from vestry.ledger.models import BudgetModel, CategoryModel, LedgerModel
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService


class LedgerBudgetRepository(LedgerRepositoryBase):
    """Basic budget CRUD for week/month/year budgeting."""

    def _get_fx_service(self) -> LedgerFxService:
        return LedgerFxService(self._ledger_id)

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
        comparison_amount_base: Decimal | None = None,
        comparison_currency: str | None = None,
        comparison_policy: str = DEFAULT_BUDGET_COMPARISON_POLICY,
        category_id: str | None = None,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            ledger = await session.get(LedgerModel, ledger_id)
            if ledger is None:
                raise ValueError("Ledger not found")
            fx_service = self._get_fx_service()
            normalized_currency = currency.upper()
            normalized_base_currency = ledger.base_currency.upper()
            normalized_comparison_currency = (
                comparison_currency or normalized_base_currency
            ).upper()
            if normalized_comparison_currency != normalized_base_currency:
                raise ValueError("comparison_currency must equal the ledger base currency")
            if comparison_amount_base is None:
                computed_comparison_amount = amount
                if normalized_currency != normalized_comparison_currency:
                    computed_comparison_amount = await fx_service.convert_amount(
                        amount,
                        normalized_currency,
                        normalized_comparison_currency,
                        as_of=date.today(),
                        session=session,
                        ledger_id=ledger_id,
                    )
            else:
                computed_comparison_amount = Decimal(str(comparison_amount_base))

            snapshot = build_budget_comparison_snapshot(
                original_money=Money(amount=amount, currency=normalized_currency),
                comparison_money=Money(
                    amount=computed_comparison_amount,
                    currency=normalized_comparison_currency,
                ),
                comparison_policy=comparison_policy,
            )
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
                    amount=snapshot.original_money.amount,
                    currency=snapshot.original_money.currency,
                    budget_amount_original=snapshot.original_money.amount,
                    budget_currency_original=snapshot.original_money.currency,
                    comparison_amount_base=snapshot.comparison_money.amount,
                    comparison_currency=snapshot.comparison_money.currency,
                    comparison_policy=snapshot.comparison_policy,
                )
                session.add(row)
            else:
                row.amount = snapshot.original_money.amount
                row.currency = snapshot.original_money.currency
                row.budget_amount_original = snapshot.original_money.amount
                row.budget_currency_original = snapshot.original_money.currency
                row.comparison_amount_base = snapshot.comparison_money.amount
                row.comparison_currency = snapshot.comparison_money.currency
                row.comparison_policy = snapshot.comparison_policy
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
            ledger = await session.get(LedgerModel, ledger_id)
            if ledger is None:
                raise ValueError("Ledger not found")
            base_currency = ledger.base_currency.upper()
            analytics_repo = LedgerAnalyticsRepository(self._ledger_id)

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

            flow_rows = await analytics_repo._flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                start_bound=start_date,
                end_bound=end_date,
                tx_type="expense",
                respect_budget_exclusion=True,
            )

            spent_by_category_base: dict[str | None, float] = {}
            total_spent_base = 0.0
            for flow in flow_rows:
                amount_v = float(flow["amount_base"])
                key = flow.get("category_id")
                spent_by_category_base[key] = spent_by_category_base.get(key, 0.0) + amount_v
                total_spent_base += amount_v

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
            total_spent = 0.0
            for row in budgets:
                budget_amount = float(row.comparison_amount_base or row.amount or 0)
                category_key = self._uuid_str(row.category_id)
                spent_base = (
                    total_spent_base
                    if category_key is None
                    else spent_by_category_base.get(category_key, 0.0)
                )
                spent = spent_base
                remaining = budget_amount - spent
                utilization_pct = (
                    (spent / budget_amount * 100) if budget_amount > 0 else 0.0
                )
                total_budget += budget_amount
                total_spent += spent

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
                        "currency": row.comparison_currency or row.currency,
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
            "period_type": row.period_type,
            "period_value": row.period_value,
            "category_id": self._uuid_str(row.category_id),
            "amount": float(row.amount),
            "currency": row.currency,
            "budget_amount_original": float(row.budget_amount_original),
            "budget_currency_original": row.budget_currency_original,
            "comparison_amount_base": float(row.comparison_amount_base),
            "comparison_currency": row.comparison_currency,
            "comparison_policy": row.comparison_policy,
        }
