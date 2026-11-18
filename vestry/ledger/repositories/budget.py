"""
Budget repository for self-hosted ledger.
"""

from __future__ import annotations

import calendar
import hashlib
import json
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from sqlalchemy import and_, case, delete, func, or_, select
from sqlalchemy.engine import Row
from sqlalchemy.exc import IntegrityError

from vestry.application.services.journal import (
    DEFAULT_BUDGET_COMPARISON_POLICY,
    Money,
    build_budget_comparison_snapshot,
)
from vestry.attribution.scope import scope_fingerprint
from vestry.ledger.budget_commitments import load_budget_commitments
from vestry.ledger.budget_forecast import grouped_budget_forecasts
from vestry.ledger.budget_statistics import BudgetStatistics
from vestry.ledger.business_date import ledger_business_date, resolve_ledger_timezone
from vestry.ledger.currencies import (
    currency_quantum,
    normalize_currency_code,
    quantize_currency_amount,
    validate_currency_amount_precision,
)
from vestry.ledger.db import ledger_read_snapshot_scope, session_scope
from vestry.ledger.models import (
    AccountModel,
    BudgetModel,
    CategoryModel,
    LedgerModel,
)
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.spending_forecast import (
    HISTORY_MONTHS,
    SpendingHistoryMonth,
    month_end,
    shift_month,
)
from vestry.ledger.tag_query import (
    CANONICAL_LEDGER_TAGS,
    extract_business_tag_from_stored,
)
from vestry.market.tools import MarketDataProvider
from vestry.query_session import read_source

TAG_BUDGET_PRIORITY = ("Fixed Expenses", "Daily Expenses", "Unexpected Expenses")
PLAN_DEFAULT_BUDGET_TAGS = ("Fixed Expenses", "Daily Expenses", "Unexpected Expenses")


def _published_money(
    value: Decimal | int | float | str,
    currency: str,
) -> Decimal:
    """Publish a monetary value at the reporting currency's ISO quantum."""

    return quantize_currency_amount(Decimal(str(value)), currency)


@dataclass(frozen=True)
class BudgetDefinitionState:
    """One authored-plan read shared by definition and execution consumers."""

    payload: dict[str, Any]
    root_categories: list[Row]
    all_categories: list[Row]
    allocation_by_category: dict[str, Decimal]
    allocation_by_tag: dict[str, Decimal]
    ledger_id: Any
    total_amount: Decimal | None


class LedgerBudgetRepository(LedgerRepositoryBase):
    """Basic budget CRUD for week/month/year budgeting."""

    NO_EFFECTIVE_PLAN_REVISION = "no-effective-budget-plan"

    def __init__(
        self,
        ledger_id: str | None = None,
        *,
        market_data_provider: MarketDataProvider,
        owner_user_id: str | None = None,
    ) -> None:
        super().__init__(ledger_id=ledger_id, owner_user_id=owner_user_id)
        self._market_data_provider = market_data_provider

    @classmethod
    def _validated_write_amount(
        cls,
        value: Decimal | int | str | None,
        *,
        currency: str,
        field: str,
    ) -> Decimal:
        """Return exact ISO money and reject binary-float write inputs."""
        if value is None:
            raise ValueError(f"{field} is required")
        if isinstance(value, bool | float):
            raise ValueError(f"{field} must use an exact decimal value")
        try:
            amount = cls._to_decimal(value)
            return validate_currency_amount_precision(amount, currency)
        except (ArithmeticError, TypeError, ValueError) as exc:
            raise ValueError(f"{field}: {exc}") from exc

    def _get_fx_service(self) -> LedgerFxService:
        return LedgerFxService(
            market_data_provider=self._market_data_provider,
            ledger_id=self._ledger_id,
            owner_user_id=self._owner_user_id,
        )

    async def get_plan(
        self, *, month: str, as_of_date: date, assume_total: Decimal | None = None
    ):
        """Compute execution metrics from the shared authored-plan definition."""
        async with ledger_read_snapshot_scope(reuse_existing=True) as session:
            state = await self._read_definition_state(
                month=month, as_of_date=as_of_date, assume_total=assume_total
            )
            return await self._build_plan_execution(
                session=session, state=state, month=month, as_of_date=as_of_date
            )

    async def get_definition(self, *, month: str, as_of_date: date):
        """Read authored allocations without loading spending or forecasts."""
        async with ledger_read_snapshot_scope(reuse_existing=True):
            state = await self._read_definition_state(
                month=month, as_of_date=as_of_date
            )
            return state.payload

    async def _read_definition_state(self, *, month, as_of_date, assume_total=None):
        self._period_bounds(period_type="month", period_value=month)
        assume_total = self._validate_assume_total(assume_total, required=False)

        async def load():
            async with session_scope() as session:
                ledger_id = await self._resolve_ledger_id(session)
                ledger = await session.get(LedgerModel, ledger_id)
                if ledger is None:
                    raise ValueError("Ledger not found")
                roots = await self._budgetable_root_categories(
                    session=session, ledger_id=ledger_id
                )
                rows, source_type, effective_month = await self._resolve_plan_rows(
                    session=session, ledger_id=ledger_id, month=month
                )
                return await self._build_definition_state(
                    session=session,
                    ledger_id=ledger_id,
                    month=month,
                    currency=ledger.reporting_currency.upper(),
                    root_categories=roots,
                    plan_rows=rows,
                    source_type=source_type,
                    effective_month=effective_month,
                    as_of_date=as_of_date,
                    assume_total=assume_total,
                )

        state, _ = await read_source(
            (
                "budget.definition",
                self._ledger_id,
                self._owner_user_id,
                month,
                as_of_date,
                assume_total,
            ),
            load,
        )
        return state

    async def get_history(
        self,
        *,
        start_month: date,
        end_month: date,
        as_of_date: date,
        assume_total: Decimal,
    ) -> dict[str, Any]:
        """Read monthly budget history with batched FX outside SQL sessions."""
        validated_total = self._validate_assume_total(assume_total, required=True)
        assert validated_total is not None
        month_starts = self._validate_history_range(
            start_month=start_month,
            end_month=end_month,
            as_of_date=as_of_date,
        )

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            ledger = await session.get(LedgerModel, ledger_id)
            if ledger is None:
                raise ValueError("Ledger not found")
            currency = ledger.reporting_currency.upper()
            timezone_name = resolve_ledger_timezone().key

            plans = await self._resolve_plan_rows_for_months(
                session=session,
                ledger_id=ledger_id,
                months=[day.isoformat()[:7] for day in month_starts],
            )

        history_end = min(
            as_of_date,
            date(
                end_month.year,
                end_month.month,
                calendar.monthrange(end_month.year, end_month.month)[1],
            ),
        )
        flow_rows = await self._plan_expense_flow_rows(
            session=None,
            ledger_id=ledger_id,
            start_bound=start_month,
            end_bound=history_end,
            base_currency=currency,
        )
        spend_by_month: dict[str, Decimal] = {}
        comparable_spend_by_month: dict[str, Decimal] = {}
        category_spending: dict[str, dict[str, dict[str, Decimal]]] = {}
        for row in flow_rows:
            transaction_date = row.get("transaction_date")
            if isinstance(transaction_date, str):
                transaction_date = date.fromisoformat(transaction_date[:10])
            if not isinstance(transaction_date, date):
                continue
            month_key = transaction_date.isoformat()[:7]
            amount = Decimal(str(row.get("amount_base") or 0))
            spend_by_month[month_key] = (
                spend_by_month.get(month_key, Decimal("0")) + amount
            )
            if transaction_date.day <= as_of_date.day:
                comparable_spend_by_month[month_key] = (
                    comparable_spend_by_month.get(month_key, Decimal("0")) + amount
                )
            category_id = row.get("root_category_id") or row.get("category_id")
            if category_id is not None:
                category_totals = category_spending.setdefault(
                    month_key, {}
                ).setdefault(
                    str(category_id),
                    {"spent": Decimal("0"), "comparable_spent": Decimal("0")},
                )
                category_totals["spent"] += amount
                if transaction_date.day <= as_of_date.day:
                    category_totals["comparable_spent"] += amount

        dated_rows = []
        for month, (rows, _, _) in plans.items():
            _, month_end = self._period_bounds(period_type="month", period_value=month)
            dated_rows.extend((row, min(as_of_date, month_end)) for row in rows)
        projected_rows = iter(
            await self._project_budget_rows(
                dated_rows,
                currency=currency,
                ledger_id=ledger_id,
            )
        )
        points: list[dict[str, Any]] = []
        current_month = as_of_date.isoformat()[:7]
        for month_start in month_starts:
            month = month_start.isoformat()[:7]
            plan_rows, source_type, _effective_month = plans[month]
            source_revision = self._plan_source_revision(plan_rows, currency)
            plan_rows = [next(projected_rows) for _ in plan_rows]
            total_row = next(
                (row for row in plan_rows if row.scope_type == "total"),
                None,
            )
            if total_row is None:
                total_amount = validated_total
                point_source_type = "assumed"
                source_revision = self._assumed_source_revision(
                    ledger_id=ledger_id,
                    month=month,
                    currency=currency,
                    total_amount=total_amount,
                )
            else:
                total_amount = self._plan_row_amount(total_row, currency)
                point_source_type = source_type
                if source_revision is None:
                    raise ValueError("effective budget plan has no source revision")

            spent = spend_by_month.get(month, Decimal("0"))
            utilization = spent / total_amount * Decimal("100")
            points.append(
                {
                    "month": month,
                    "spent": _published_money(spent, currency),
                    "comparable_spent": _published_money(
                        comparable_spend_by_month.get(month, Decimal("0")), currency
                    ),
                    "comparable_as_of_date": month_start.replace(
                        day=min(
                            as_of_date.day,
                            calendar.monthrange(month_start.year, month_start.month)[1],
                        )
                    ).isoformat(),
                    "categories": [
                        {
                            "category_id": category_id,
                            "spent": _published_money(amounts["spent"], currency),
                            "comparable_spent": _published_money(
                                amounts["comparable_spent"], currency
                            ),
                        }
                        for category_id, amounts in sorted(
                            category_spending.get(month, {}).items()
                        )
                    ],
                    "total_amount": _published_money(total_amount, currency),
                    "utilization_pct": round(float(utilization), 2),
                    "currency": currency,
                    "source_type": point_source_type,
                    "source_revision": source_revision,
                    "period_state": (
                        "current" if month == current_month else "complete"
                    ),
                }
            )

        query_scope = {
            "ledger_id": str(ledger_id),
            "entity_scope": f"ledger:{ledger_id}",
            "start_month": start_month.isoformat()[:7],
            "end_month": end_month.isoformat()[:7],
            "as_of": as_of_date.isoformat(),
            "timezone": timezone_name,
            "reporting_currency": currency,
            "category_grain": "all_expense",
            "respect_budget_exclusion": True,
            "fallback_total_amount": self._canonical_decimal_text(validated_total),
            "fallback_total_authority": "caller_assumption",
            "range_semantics": "complete_months_and_current_mtd",
        }
        return {
            "query_scope": query_scope,
            "scope_fingerprint": self._budget_scope_fingerprint(query_scope),
            "ledger_id": str(ledger_id),
            "timezone": timezone_name,
            "start_month": start_month.isoformat()[:7],
            "end_month": end_month.isoformat()[:7],
            "as_of_date": as_of_date.isoformat(),
            "points": points,
        }

    async def save_plan(
        self,
        *,
        scope: str,
        month: str,
        total_amount: Decimal,
        currency: str,
        allocations: list[dict[str, Any]] | None = None,
        tag_allocations: list[dict[str, Any]] | None = None,
        allow_nested_category_allocations: bool = False,
    ) -> dict[str, Any]:
        """Save a snapshot while serializing writers for the ledger/month."""
        return await self._save_plan(
            scope=scope,
            month=month,
            total_amount=total_amount,
            currency=currency,
            allocations=allocations,
            tag_allocations=tag_allocations,
            allow_nested_category_allocations=allow_nested_category_allocations,
        )

    async def save_plan_if_revision(
        self,
        *,
        scope: str,
        month: str,
        total_amount: Decimal,
        currency: str,
        expected_source_revision: str,
        expected_scope_fingerprint: str,
        as_of_date: date,
        allocations: list[dict[str, Any]] | None = None,
        tag_allocations: list[dict[str, Any]] | None = None,
        allow_nested_category_allocations: bool = False,
    ) -> dict[str, Any]:
        """Compare revision and write inside one serialized transaction."""
        if not expected_source_revision.strip():
            raise ValueError("expected_source_revision is required")
        if not expected_scope_fingerprint.strip():
            raise ValueError("expected_scope_fingerprint is required")
        return await self._save_plan(
            scope=scope,
            month=month,
            total_amount=total_amount,
            currency=currency,
            allocations=allocations,
            tag_allocations=tag_allocations,
            allow_nested_category_allocations=allow_nested_category_allocations,
            expected_source_revision=expected_source_revision,
            expected_scope_fingerprint=expected_scope_fingerprint,
            as_of_date=as_of_date,
        )

    async def _save_plan(
        self,
        *,
        scope: str,
        month: str,
        total_amount: Decimal,
        currency: str,
        allocations: list[dict[str, Any]] | None = None,
        tag_allocations: list[dict[str, Any]] | None = None,
        allow_nested_category_allocations: bool = False,
        expected_source_revision: str | None = None,
        expected_scope_fingerprint: str | None = None,
        as_of_date: date | None = None,
    ) -> dict[str, Any]:
        """Save a complete global monthly budget snapshot.

        ``scope='this_month'`` stores a month override. ``scope='from_month'``
        stores a recurring template version effective from ``month``.
        """
        self._period_bounds(period_type="month", period_value=month)
        normalized_scope = scope.strip().lower()
        if normalized_scope not in {"this_month", "from_month"}:
            raise ValueError("scope must be 'this_month' or 'from_month'")
        normalized_currency = normalize_currency_code(currency)
        total = self._validated_write_amount(
            total_amount,
            currency=normalized_currency,
            field="total_amount",
        )
        if total <= 0:
            raise ValueError("total_amount must be positive")
        normalized_allocations = allocations or []
        normalized_tag_allocations = tag_allocations or []
        target_period_type = "month" if normalized_scope == "this_month" else "template"

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            ledger = await session.get(
                LedgerModel, ledger_id, with_for_update=True, populate_existing=True
            )
            if ledger is None:
                raise ValueError("Ledger not found")
            base_currency = normalize_currency_code(ledger.reporting_currency)
            if normalized_currency != base_currency:
                raise ValueError("currency must equal the ledger reporting currency")

            if expected_source_revision is not None:
                (
                    current_rows,
                    _source_type,
                    _effective_month,
                ) = await self._resolve_plan_rows(
                    session=session,
                    ledger_id=ledger_id,
                    month=month,
                )
                current_revision = (
                    self._plan_source_revision(
                        current_rows,
                        base_currency,
                    )
                    or self.NO_EFFECTIVE_PLAN_REVISION
                )
                if current_revision != expected_source_revision:
                    raise ValueError(
                        "budget plan changed after proposal creation; "
                        "create a fresh proposal"
                    )
                if as_of_date is None:
                    raise ValueError("as_of_date is required for a conditional save")
                current_scope = self._budget_query_scope(
                    ledger_id=ledger_id,
                    month=month,
                    as_of_date=as_of_date,
                    currency=base_currency,
                )
                if (
                    self._budget_scope_fingerprint(current_scope)
                    != expected_scope_fingerprint
                ):
                    raise ValueError(
                        "budget plan scope changed after proposal creation; "
                        "create a fresh proposal"
                    )

            root_categories = await self._budgetable_root_categories(
                session=session,
                ledger_id=ledger_id,
            )
            allocation_categories = root_categories
            if allow_nested_category_allocations:
                allocation_categories = list(
                    (
                        await session.execute(
                            select(CategoryModel).where(
                                CategoryModel.ledger_id == ledger_id,
                                CategoryModel.type == "expense",
                                CategoryModel.archived_at.is_(None),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
            allowed_category_ids = {
                self._uuid_str(row.id) for row in allocation_categories
            }
            allocation_by_category: dict[str, Decimal] = {}
            for allocation in normalized_allocations:
                category_id = str(allocation.get("category_id") or "").strip()
                if not category_id:
                    raise ValueError("allocation category_id is required")
                if category_id not in allowed_category_ids:
                    raise ValueError("allocations may only target expense categories")
                amount = self._validated_write_amount(
                    allocation.get("amount"),
                    currency=base_currency,
                    field="allocations.amount",
                )
                if amount < 0:
                    raise ValueError("allocation amounts must be non-negative")
                allocation_by_category[category_id] = amount

            allocation_by_tag: dict[str, Decimal] = {}
            for allocation in normalized_tag_allocations:
                tag = self._normalize_plan_tag(allocation.get("tag"))
                if not tag:
                    raise ValueError("tag allocation tag is required")
                amount = self._validated_write_amount(
                    allocation.get("amount"),
                    currency=base_currency,
                    field="tag_allocations.amount",
                )
                if amount < 0:
                    raise ValueError("tag allocation amounts must be non-negative")
                allocation_by_tag[tag] = amount

            allocated_total = sum(allocation_by_category.values(), Decimal("0"))
            if allocated_total > total:
                raise ValueError("category allocations cannot exceed total_amount")
            tag_allocated_total = sum(allocation_by_tag.values(), Decimal("0"))
            if tag_allocated_total > total:
                raise ValueError("tag allocations cannot exceed total_amount")

            snapshot_period_types = [target_period_type]
            if normalized_scope == "from_month":
                snapshot_period_types.append("month")
            for period_type in snapshot_period_types:
                await session.execute(
                    delete(BudgetModel).where(
                        BudgetModel.ledger_id == ledger_id,
                        BudgetModel.period_type == period_type,
                        BudgetModel.period_value == month,
                        BudgetModel.scope_type.in_(("total", "category", "tag")),
                    )
                )

            session.add(
                self._new_budget_row(
                    ledger_id=ledger_id,
                    period_type=target_period_type,
                    period_value=month,
                    amount=total,
                    currency=base_currency,
                    scope_type="total",
                )
            )
            for category in allocation_categories:
                category_id = self._uuid_str(category.id)
                if category_id is None:
                    continue
                amount = allocation_by_category.get(category_id, Decimal("0"))
                if amount <= 0:
                    continue
                session.add(
                    self._new_budget_row(
                        ledger_id=ledger_id,
                        period_type=target_period_type,
                        period_value=month,
                        amount=amount,
                        currency=base_currency,
                        scope_type="category",
                        category_id=category.id,
                    )
                )
            for tag, amount in allocation_by_tag.items():
                if amount <= 0:
                    continue
                session.add(
                    self._new_budget_row(
                        ledger_id=ledger_id,
                        period_type=target_period_type,
                        period_value=month,
                        amount=amount,
                        currency=base_currency,
                        scope_type="tag",
                        scope_value=tag,
                    )
                )
            await session.flush()

            plan_rows, source_type, effective_month = await self._resolve_plan_rows(
                session=session,
                ledger_id=ledger_id,
                month=month,
            )
            return await self._build_plan_payload(
                session=session,
                ledger_id=ledger_id,
                month=month,
                currency=base_currency,
                root_categories=root_categories,
                plan_rows=plan_rows,
                source_type=source_type,
                effective_month=effective_month,
                as_of_date=as_of_date,
            )

    async def get_recent_allocation_stats(
        self,
        *,
        month: str,
        months: int = HISTORY_MONTHS,
    ) -> dict[str, Any]:
        """Return trailing complete-month spending statistics for budget planning."""
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            ledger = await session.get(LedgerModel, ledger_id)
            if ledger is None:
                raise ValueError("Ledger not found")
            base_currency = ledger.reporting_currency.upper()
            root_categories = await self._budgetable_root_categories(
                session=session,
                ledger_id=ledger_id,
            )
        return await self._recent_allocation_stats(
            session=None,
            ledger_id=ledger_id,
            base_currency=base_currency,
            root_categories=root_categories,
            month=month,
            months=months,
        )

    async def _recent_allocation_stats(
        self,
        *,
        session,
        ledger_id,
        base_currency: str,
        root_categories: list[Row],
        month: str,
        months: int = HISTORY_MONTHS,
        as_of_date: date | None = None,
        tags: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        """Shared history read/calculation for proposal and saved-plan allocations."""
        target_month = date.fromisoformat(f"{month}-01")
        if as_of_date is not None:
            target_month = min(target_month, as_of_date.replace(day=1))
        month_count = max(1, int(months or HISTORY_MONTHS))
        start_month = self._add_months(target_month, -month_count)
        month_keys = [
            self._add_months(start_month, offset).isoformat()[:7]
            for offset in range(month_count)
        ]
        end_date = target_month - timedelta(days=1)

        root_id_set = {
            self._uuid_str(category.id)
            for category in root_categories
            if self._uuid_str(category.id) is not None
        }

        flow_rows = await self._monthly_allocation_totals(
            session=session,
            ledger_id=ledger_id,
            base_currency=base_currency,
            start_bound=start_month,
            end_bound=end_date,
        )

        monthly_by_root = {
            self._uuid_str(category.id): {
                month_key: Decimal("0") for month_key in month_keys
            }
            for category in root_categories
            if self._uuid_str(category.id) is not None
        }
        monthly_by_tag: dict[str, dict[str, Decimal]] = {
            tag: {month_key: Decimal("0") for month_key in month_keys}
            for tag in self._ordered_plan_tags(
                list(PLAN_DEFAULT_BUDGET_TAGS) + list(tags)
            )
        }

        for flow in flow_rows:
            month_key = flow["month"]
            amount = flow["amount"]

            root_id = flow.get("root_category_id")
            if root_id in root_id_set:
                monthly_by_root.setdefault(
                    root_id,
                    {key: Decimal("0") for key in month_keys},
                )[month_key] += amount

            normalized_tag = flow["business_tag"]
            if normalized_tag:
                monthly_by_tag.setdefault(
                    normalized_tag,
                    {key: Decimal("0") for key in month_keys},
                )[month_key] += amount

        def allocation_stats(monthly_amounts):
            statistics = BudgetStatistics.calculate(
                monthly_amounts=monthly_amounts, currency=base_currency
            )
            return {"amount": statistics["mean_amount"], **statistics}

        category_allocations = [
            {
                "category_id": self._uuid_str(category.id),
                **allocation_stats(
                    monthly_by_root.get(
                        self._uuid_str(category.id),
                        {month_key: Decimal("0") for month_key in month_keys},
                    )
                ),
            }
            for category in root_categories
            if self._uuid_str(category.id) is not None
        ]
        tag_allocations = [
            {"tag": tag, **allocation_stats(monthly_amounts)}
            for tag, monthly_amounts in monthly_by_tag.items()
        ]

        return {
            "months": month_keys,
            "currency": base_currency,
            "category_allocations": category_allocations,
            "tag_allocations": tag_allocations,
        }

    async def _monthly_allocation_totals(
        self, *, session, ledger_id, base_currency, start_bound, end_bound
    ):
        """Reduce posted flows in PostgreSQL before reading allocation inputs."""

        async def load():
            analytics = LedgerAnalyticsRepository(
                self._ledger_id,
                market_data_provider=self._market_data_provider,
                owner_user_id=self._owner_user_id,
            )
            flows = (
                await analytics.reporting_flow_relation(
                    session=session,
                    ledger_id=ledger_id,
                    base_currency=base_currency,
                    start_bound=start_bound,
                    end_bound=end_bound,
                    tx_type="expense",
                    respect_budget_exclusion=True,
                )
            ).subquery("allocation_flows")
            month = func.to_char(flows.c.transaction_date, "YYYY-MM")
            business_tag = case(
                *[(flows.c.tags.contains([tag]), tag) for tag in CANONICAL_LEDGER_TAGS],
                else_=None,
            )
            statement = select(
                month.label("month"),
                flows.c.root_category_id,
                business_tag.label("business_tag"),
                func.sum(flows.c.amount_base).label("amount"),
                func.bool_or(flows.c.missing_category_history).label(
                    "missing_category_history"
                ),
            ).group_by(month, flows.c.root_category_id, business_tag)
            if session is None:
                async with session_scope() as read_session:
                    rows = (await read_session.execute(statement)).mappings().all()
            else:
                rows = (await session.execute(statement)).mappings().all()
            if any(row["missing_category_history"] for row in rows):
                raise ValueError(
                    "Posted category history is missing; "
                    "run the category history migration"
                )
            return rows

        rows, _ = await read_source(
            (
                "monthly_budget_allocations",
                ledger_id,
                base_currency,
                start_bound,
                end_bound,
            ),
            load,
        )
        return rows

    async def _budgetable_root_categories(self, *, session, ledger_id) -> list[Row]:
        return (
            await session.execute(
                select(CategoryModel.__table__)
                .where(
                    CategoryModel.ledger_id == ledger_id,
                    CategoryModel.parent_id.is_(None),
                    CategoryModel.type == "expense",
                    CategoryModel.is_budgetable.is_(True),
                    CategoryModel.archived_at.is_(None),
                )
                .order_by(CategoryModel.created_at.asc(), CategoryModel.name.asc())
            )
        ).all()

    async def _resolve_plan_rows(self, *, session, ledger_id, month: str):
        plans = await self._resolve_plan_rows_for_months(
            session=session,
            ledger_id=ledger_id,
            months=[month],
        )
        return plans[month]

    async def _resolve_plan_rows_for_months(self, *, session, ledger_id, months):
        """One selection rule and SQL read for a single month or an entire history."""
        first, last = min(months), max(months)
        prior_template = (
            select(func.max(BudgetModel.period_value))
            .where(
                BudgetModel.ledger_id == ledger_id,
                BudgetModel.period_type == "template",
                BudgetModel.scope_type == "total",
                BudgetModel.period_value <= first,
            )
            .correlate(None)
            .scalar_subquery()
        )
        rows = (
            (
                await session.execute(
                    select(BudgetModel)
                    .where(
                        BudgetModel.ledger_id == ledger_id,
                        BudgetModel.scope_type.in_(("total", "category", "tag")),
                        or_(
                            and_(
                                BudgetModel.period_type == "month",
                                BudgetModel.period_value.in_(months),
                            ),
                            and_(
                                BudgetModel.period_type == "template",
                                BudgetModel.period_value <= last,
                                or_(
                                    BudgetModel.period_value >= first,
                                    BudgetModel.period_value == prior_template,
                                ),
                            ),
                        ),
                    )
                    .order_by(BudgetModel.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        snapshots = {}
        for row in rows:
            snapshots.setdefault((row.period_type, row.period_value), []).append(row)
        complete = {
            key
            for key, values in snapshots.items()
            if any(row.scope_type == "total" for row in values)
        }
        templates = sorted(month for kind, month in complete if kind == "template")
        plans = {}
        for month in months:
            if ("month", month) in complete:
                plans[month] = snapshots[("month", month)], "override", month
            else:
                effective = max(
                    (value for value in templates if value <= month), default=None
                )
                plans[month] = (
                    (snapshots[("template", effective)], "template", effective)
                    if effective
                    else ([], "empty", None)
                )
        return plans

    def _new_budget_row(
        self,
        *,
        ledger_id,
        period_type: str,
        period_value: str,
        amount: Decimal,
        currency: str,
        scope_type: str,
        category_id=None,
        scope_value: str | None = None,
    ) -> BudgetModel:
        return BudgetModel(
            ledger_id=ledger_id,
            period_type=period_type,
            period_value=period_value,
            category_id=category_id if scope_type == "category" else None,
            scope_type=scope_type,
            scope_value=scope_value if scope_type == "tag" else None,
            scope_ref_id=category_id if scope_type == "category" else None,
            amount=amount,
            currency=currency,
            budget_amount_original=amount,
            budget_currency_original=currency,
            comparison_amount_base=amount,
            comparison_currency=currency,
            comparison_policy=DEFAULT_BUDGET_COMPARISON_POLICY,
        )

    @staticmethod
    def _plan_row_amount(row: BudgetModel, reporting_currency: str) -> Decimal:
        comparison_currency = (row.comparison_currency or "").strip().upper()
        currency = normalize_currency_code(reporting_currency)
        amount = row.comparison_amount_base
        if not comparison_currency or amount is None:
            # Legacy recovery belongs to the migration, never to a read-time
            # fallback that could assign an unknown amount the wrong unit.
            raise ValueError(
                "Budget comparison snapshot is incomplete; restore its currency "
                f"and amount from verified source data (budget_id={row.id}, "
                f"period={row.period_value}, reporting_currency={currency})"
            )
        if comparison_currency != currency:
            raise ValueError(
                "Budget comparison currency must equal the ledger reporting currency "
                f"(budget_id={row.id}, period={row.period_value}, "
                f"comparison_currency={comparison_currency}, "
                f"reporting_currency={currency}). "
                "Project the source snapshot through verified FX before aggregation."
            )
        return Decimal(str(amount))

    async def _project_budget_rows(
        self, dated_rows, *, currency: str, ledger_id, session=None
    ):
        """Project fixed source snapshots; switching units never rewrites a plan."""
        if not dated_rows:
            return []
        amounts = [
            self._plan_row_amount(row, row.comparison_currency) for row, _ in dated_rows
        ]
        analytics = LedgerAnalyticsRepository(
            market_data_provider=self._market_data_provider,
            owner_user_id=self._owner_user_id,
        )
        rates = await analytics._conversion_rates(
            [(row.comparison_currency, as_of) for row, as_of in dated_rows],
            base_currency=currency,
            session=session,
            ledger_id=ledger_id,
        )
        projected = []
        for (row, as_of), amount in zip(dated_rows, amounts, strict=True):
            converted = await analytics._convert_to_base(
                amount=amount,
                currency=row.comparison_currency,
                base_currency=currency,
                as_of=as_of,
                session=session,
                ledger_id=ledger_id,
                rate_cache=rates,
            )
            values = {
                column.name: getattr(row, column.name, None)
                for column in BudgetModel.__table__.columns
            }
            values.update(
                comparison_amount_base=converted, comparison_currency=currency
            )
            projected.append(SimpleNamespace(**values))
        return projected

    async def _build_definition_state(
        self,
        *,
        session,
        ledger_id,
        month: str,
        currency: str,
        root_categories: list[Row],
        plan_rows: list[BudgetModel],
        source_type: str,
        effective_month: str | None,
        as_of_date: date | None = None,
        assume_total: Decimal | None = None,
    ) -> BudgetDefinitionState:
        effective_as_of = as_of_date or ledger_business_date()
        source_revision = self._plan_source_revision(plan_rows, currency)
        _, period_end = self._period_bounds(period_type="month", period_value=month)
        plan_rows = await self._project_budget_rows(
            [(row, min(effective_as_of, period_end)) for row in plan_rows],
            currency=currency,
            ledger_id=ledger_id,
            session=session,
        )
        total_row = next((row for row in plan_rows if row.scope_type == "total"), None)
        assumed_total = self._validate_assume_total(assume_total, required=False)
        if total_row is None and assumed_total is not None:
            total_amount = assumed_total
            source_type = "assumed"
            effective_month = month
            source_revision = self._assumed_source_revision(
                ledger_id=ledger_id,
                month=month,
                currency=currency,
                total_amount=total_amount,
            )
        else:
            total_amount = (
                self._plan_row_amount(total_row, currency)
                if total_row is not None
                else None
            )

        query_scope = self._budget_query_scope(
            ledger_id=ledger_id,
            month=month,
            as_of_date=effective_as_of,
            currency=currency,
            assumed_total=(total_amount if source_type == "assumed" else None),
        )
        scope_fingerprint = self._budget_scope_fingerprint(query_scope)
        identity = {
            "issues": [],
            "query_scope": query_scope,
            "scope_fingerprint": scope_fingerprint,
            "source_revision": source_revision,
            "ledger_id": str(ledger_id),
            "timezone": query_scope["timezone"],
            "month": month,
            "source_type": source_type,
            "effective_month": effective_month,
        }
        if total_amount is None:
            return BudgetDefinitionState(
                {
                    **identity,
                    "availability": "unavailable",
                    "unavailable_reason": "no_effective_plan",
                },
                root_categories,
                [],
                {},
                {},
                ledger_id,
                None,
            )
        allocation_by_category: dict[str, Decimal] = {}
        leaf_allocations: list[dict[str, Any]] = []
        allocation_by_tag: dict[str, Decimal] = {}
        category_query = select(CategoryModel.__table__).where(
            CategoryModel.ledger_id == ledger_id
        )
        if session is None:
            async with session_scope() as read_session:
                all_categories = list(
                    (await read_session.execute(category_query)).all()
                )
        else:
            all_categories = list((await session.execute(category_query)).all())
        category_by_id = {row.id: row for row in all_categories}

        for row in plan_rows:
            if row.scope_type == "category":
                raw_category_id = row.scope_ref_id or row.category_id
                snapshot = row.category_snapshot
                if snapshot is None:
                    raise ValueError(
                        "Budget category history is missing; "
                        "run the category history migration"
                    )
                ref_id = snapshot["root_id"]
                if ref_id is not None:
                    amount = self._plan_row_amount(row, currency)
                    allocation_by_category[ref_id] = (
                        allocation_by_category.get(ref_id, Decimal("0")) + amount
                    )
                    category = category_by_id.get(raw_category_id)
                    if category is not None and snapshot.get("parent_id") is not None:
                        leaf_allocations.append(
                            {
                                "category_id": self._uuid_str(category.id),
                                "parent_category_id": snapshot["parent_id"],
                                "name": category.name,
                                "amount": _published_money(amount, currency),
                            }
                        )
            elif row.scope_type == "tag" and row.scope_value:
                allocation_by_tag[self._normalize_plan_tag(row.scope_value)] = (
                    self._plan_row_amount(row, currency)
                )

        authored_ids = set(allocation_by_category)
        visible_ids = {str(row.id) for row in root_categories}
        definition_roots = [
            *root_categories,
            *(
                row
                for row in all_categories
                if str(row.id) in authored_ids - visible_ids
            ),
        ]
        allocated = sum(allocation_by_category.values(), Decimal(0))
        tagged = sum(allocation_by_tag.values(), Decimal(0))
        payload = {
            **identity,
            "availability": "available",
            "unavailable_reason": None,
            "total_amount": _published_money(total_amount, currency),
            "currency": currency,
            "allocated_amount": _published_money(allocated, currency),
            "tag_allocated_amount": _published_money(tagged, currency),
            "unallocated_amount": _published_money(total_amount - allocated, currency),
            "categories": [
                {
                    "category_id": str(row.id),
                    "category_name": row.name,
                    "allocated_amount": _published_money(
                        allocation_by_category.get(str(row.id), Decimal(0)), currency
                    ),
                }
                for row in definition_roots
            ],
            "leaf_allocations": leaf_allocations,
            "tags": [
                {
                    "tag": tag,
                    "allocated_amount": _published_money(
                        allocation_by_tag.get(tag, Decimal(0)), currency
                    ),
                }
                for tag in self._ordered_plan_tags(
                    [*PLAN_DEFAULT_BUDGET_TAGS, *allocation_by_tag]
                )
            ],
        }
        return BudgetDefinitionState(
            payload,
            root_categories,
            all_categories,
            allocation_by_category,
            allocation_by_tag,
            ledger_id,
            total_amount,
        )

    async def _build_plan_payload(self, **parameters):
        """A write receipt consumes its newly authored state before commit."""
        state = await self._build_definition_state(**parameters)
        return await self._build_plan_execution(
            session=parameters["session"],
            state=state,
            month=parameters["month"],
            as_of_date=parameters.get("as_of_date"),
        )

    async def _build_plan_execution(self, *, session, state, month, as_of_date):
        identity = state.payload
        if identity["availability"] != "available":
            return identity
        ledger_id, currency = state.ledger_id, identity["currency"]
        as_of_date = as_of_date or ledger_business_date()
        period_start, period_end = self._period_bounds(
            period_type="month", period_value=month
        )
        rows = await self._plan_expense_flow_rows(
            session=session,
            ledger_id=ledger_id,
            start_bound=period_start,
            end_bound=min(period_end, as_of_date),
            base_currency=currency,
        )
        category_by_id = {row.id: row for row in state.all_categories}
        commitments = await self._category_commitments(
            session=session,
            ledger_id=ledger_id,
            categories=category_by_id,
            start=period_start,
            end=period_end,
            as_of=as_of_date,
            currency=currency,
        )
        history = await self._spending_history(
            session=session,
            ledger_id=ledger_id,
            base_currency=currency,
            as_of_date=as_of_date,
            fixed_transaction_ids=commitments.fixed_transaction_ids,
        )
        root_ids = {str(row.id) for row in state.root_categories}
        root_ids.update(state.allocation_by_category)
        root_ids.update(
            str(row.get("root_category_id"))
            for row in rows
            if row.get("root_category_id")
        )
        visible_ids = {str(row.id) for row in state.root_categories}
        roots = [
            *state.root_categories,
            *[
                row
                for row in state.all_categories
                if str(row.id) in root_ids - visible_ids
                and row.parent_id is None
                and row.is_budgetable
            ],
        ]
        category_allocations = {
            str(row.id): state.allocation_by_category.get(str(row.id), Decimal(0))
            for row in roots
        }
        labels = self._ordered_plan_tags(
            list(PLAN_DEFAULT_BUDGET_TAGS)
            + list(state.allocation_by_tag)
            + [
                extract_business_tag_from_stored(row.get("tags") or [])
                for row in rows
                if extract_business_tag_from_stored(row.get("tags") or [])
            ]
        )
        tag_allocations = {
            tag: state.allocation_by_tag.get(tag, Decimal(0)) for tag in labels
        }
        forecasts = self._forecast_scopes(
            rows=rows,
            history=history,
            commitments=commitments,
            period_start=period_start,
            period_end=period_end,
            as_of=as_of_date,
            currency=currency,
            category_allocations=category_allocations,
            tag_allocations=tag_allocations,
            total_allocation=state.total_amount,
        )
        total_forecast = forecasts["total"]
        spent = total_forecast["spent"]
        total = state.total_amount
        pacing = {
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "as_of_date": as_of_date.isoformat(),
            "period_day_count": total_forecast["period_day_count"],
            "elapsed_day_count": total_forecast["rate_sample_day_count"],
            "remaining_day_count": total_forecast["period_day_count"]
            - total_forecast["rate_sample_day_count"],
            "period_daily_budget_amount": total_forecast["even_daily_amount"],
            "daily_budget_amount": total_forecast["daily_budget_amount"],
        }

        def amounts(allocation, forecast):
            actual = forecast["spent"]
            usage = actual / allocation * 100 if allocation > 0 else Decimal(0)
            return {
                "allocated_amount": _published_money(allocation, currency),
                "spent": _published_money(actual, currency),
                "remaining": _published_money(allocation - actual, currency),
                "utilization_pct": round(float(usage), 2),
                "allocation_pct": round(float(allocation / total * 100), 2)
                if total
                else 0.0,
                "overspend_amount": _published_money(
                    max(actual - allocation, Decimal(0)), currency
                ),
                "overspend_pct": round(float(max(usage - 100, Decimal(0))), 2),
                "period_daily_budget_amount": forecast["even_daily_amount"],
                "daily_budget_amount": forecast["daily_budget_amount"],
            }

        categories = []
        for category in roots:
            key = str(category.id)
            category_rows = [
                row for row in rows if str(row.get("root_category_id")) == key
            ]
            actual = forecasts["categories"][key]["spent"]
            children = {
                str(row.id): {
                    "category_id": str(row.id),
                    "category_name": row.name,
                    "spent": Decimal(0),
                }
                for row in state.all_categories
                if row.parent_id == category.id and row.archived_at is None
            }
            for row in category_rows:
                child_id = str(row.get("category_id") or key)
                if child_id == key:
                    continue
                child = category_by_id.get(self._coerce_uuid(child_id))
                item = children.setdefault(
                    child_id,
                    {
                        "category_id": child_id,
                        "category_name": row.get("category_name")
                        or getattr(child, "name", "Uncategorized"),
                        "spent": Decimal(0),
                    },
                )
                item["spent"] += Decimal(str(row["amount_base"]))
            categories.append(
                {
                    "category_id": key,
                    "category_name": category.name,
                    **amounts(category_allocations[key], forecasts["categories"][key]),
                    "forecast": forecasts["categories"][key],
                    "subcategories": [
                        {
                            **item,
                            "spent": _published_money(item["spent"], currency),
                            "share_pct": round(float(item["spent"] / actual * 100), 2)
                            if actual
                            else None,
                        }
                        for item in sorted(
                            children.values(),
                            key=lambda item: (
                                getattr(
                                    category_by_id.get(
                                        self._coerce_uuid(item["category_id"])
                                    ),
                                    "sort_order",
                                    0,
                                )
                                or 0,
                                item["category_name"],
                                item["category_id"],
                            ),
                        )
                    ],
                }
            )
        tags = []
        for tag in labels:
            tags.append(
                {
                    "tag": tag,
                    **amounts(tag_allocations[tag], forecasts["tags"][tag]),
                    "forecast": forecasts["tags"][tag],
                }
            )
        statistics = await self._recent_allocation_stats(
            session=session,
            ledger_id=ledger_id,
            base_currency=currency,
            month=month,
            as_of_date=as_of_date,
            root_categories=roots,
            tags=tuple(labels),
        )
        for items, stats_key, identity_key in (
            (categories, "category_allocations", "category_id"),
            (tags, "tag_allocations", "tag"),
        ):
            stats_by_key = {
                row[identity_key]: {
                    "months": statistics["months"],
                    **{
                        key: value
                        for key, value in row.items()
                        if key not in {identity_key, "amount"}
                    },
                }
                for row in statistics[stats_key]
            }
            for item in items:
                item["allocation_stats"] = stats_by_key[item[identity_key]]
        allocated = sum(state.allocation_by_category.values(), Decimal(0))
        tag_allocated = sum(state.allocation_by_tag.values(), Decimal(0))
        return {
            **identity,
            "availability": "available",
            "unavailable_reason": None,
            "total_amount": _published_money(total, currency),
            "currency": currency,
            "allocated_amount": _published_money(allocated, currency),
            "tag_allocated_amount": _published_money(tag_allocated, currency),
            "tag_unallocated_amount": _published_money(total - tag_allocated, currency),
            "tag_unallocated_pct": round(
                float((total - tag_allocated) / total * 100), 2
            )
            if total
            else 0.0,
            "unallocated_amount": _published_money(total - allocated, currency),
            "spent": _published_money(spent, currency),
            "remaining": _published_money(total - spent, currency),
            "utilization_pct": round(float(spent / total * 100), 2) if total else 0.0,
            **pacing,
            "forecast": forecasts["total"],
            "other_spending_forecast": forecasts["other"],
            "categories": categories,
            "leaf_allocations": identity["leaf_allocations"],
            "tags": tags,
        }

    @staticmethod
    def _forecast_scopes(
        *,
        rows,
        history,
        commitments,
        period_start,
        period_end,
        as_of,
        currency,
        category_allocations,
        tag_allocations,
        total_allocation,
    ):
        import json

        observed = max(
            0,
            min((period_end - period_start).days + 1, (as_of - period_start).days + 1),
        )
        daily, recurring, recorded = {}, {}, {}
        for row in rows:
            root = str(row.get("root_category_id") or "")
            tag = extract_business_tag_from_stored(row.get("tags") or []) or ""
            key = json.dumps([root, tag])
            recorded[key] = recorded.get(key, Decimal(0)) + Decimal(
                str(row["amount_base"])
            )
            when = row.get("transaction_date")
            if isinstance(when, str):
                when = date.fromisoformat(when[:10])
            values = daily.setdefault(key, [Decimal(0)] * observed)
            if not isinstance(when, date) or not period_start <= when <= min(
                as_of, period_end
            ):
                daily[key] = None
                continue
            index = (when - period_start).days
            if values is not None:
                values[index] += Decimal(str(row["amount_base"]))
            if str(row.get("id")) in commitments.fixed_transaction_ids:
                recurring.setdefault(key, [Decimal(0)] * observed)[index] += Decimal(
                    str(row["amount_base"])
                )
        return grouped_budget_forecasts(
            period_start=period_start,
            period_end=period_end,
            as_of_date=as_of,
            currency=currency,
            daily_groups=daily,
            recurring_groups=recurring,
            history=history,
            commitments=commitments.occurrences if commitments.available else None,
            category_allocations=category_allocations,
            tag_allocations=tag_allocations,
            total_allocation=total_allocation,
            undated_spend_by_group={
                key: recorded[key] for key, values in daily.items() if values is None
            },
        )

    @staticmethod
    def _budget_query_scope(
        *,
        ledger_id: Any,
        month: str,
        as_of_date: date,
        currency: str,
        assumed_total: Decimal | None = None,
    ) -> dict[str, Any]:
        scope = {
            "ledger_id": str(ledger_id),
            "entity_scope": f"ledger:{ledger_id}",
            "month": month,
            "as_of": as_of_date.isoformat(),
            "timezone": resolve_ledger_timezone().key,
            "reporting_currency": currency,
            "category_grain": "root_expense",
            "respect_budget_exclusion": True,
        }
        if assumed_total is not None:
            scope.update(
                {
                    "assumed_total_amount": (
                        LedgerBudgetRepository._canonical_decimal_text(assumed_total)
                    ),
                    "total_authority": "caller_assumption",
                }
            )
        return scope

    @staticmethod
    def _budget_scope_fingerprint(query_scope: dict[str, Any]) -> str:
        return scope_fingerprint(query_scope)

    def _plan_source_revision(
        self,
        plan_rows: list[BudgetModel],
        currency: str,
    ) -> str | None:
        source_rows = sorted(
            [
                {
                    "id": str(row.id),
                    "scope_type": row.scope_type,
                    "scope_value": row.scope_value,
                    "scope_ref_id": str(row.scope_ref_id or ""),
                    "amount": str(self._plan_row_amount(row, row.comparison_currency)),
                    "source_currency": row.comparison_currency,
                    "currency": currency,
                }
                for row in plan_rows
            ],
            key=lambda row: (
                row["scope_type"],
                row["scope_ref_id"],
                str(row["scope_value"] or ""),
                row["id"],
            ),
        )
        if not source_rows:
            return None
        return hashlib.sha256(
            json.dumps(source_rows, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

    @classmethod
    def _assumed_source_revision(
        cls,
        *,
        ledger_id: Any,
        month: str,
        currency: str,
        total_amount: Decimal,
    ) -> str:
        canonical_source = {
            "authority": "caller_assumption",
            "currency": currency,
            "ledger_id": str(ledger_id),
            "month": month,
            "total_amount": cls._canonical_decimal_text(total_amount),
        }
        digest = hashlib.sha256(
            json.dumps(
                canonical_source,
                allow_nan=False,
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        return f"assumed:{digest}"

    @staticmethod
    def _canonical_decimal_text(value: Decimal) -> str:
        if value == 0:
            return "0"
        text = format(value, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text

    @staticmethod
    def _validate_assume_total(
        value: Decimal | None,
        *,
        required: bool,
    ) -> Decimal | None:
        if value is None:
            if required:
                raise ValueError("assume_total is required")
            return None
        if not isinstance(value, Decimal):
            raise TypeError("assume_total must be a Decimal")
        if not value.is_finite() or value <= 0:
            raise ValueError("assume_total must be finite and positive")
        return value

    @classmethod
    def _validate_history_range(
        cls,
        *,
        start_month: date,
        end_month: date,
        as_of_date: date,
    ) -> list[date]:
        if start_month.day != 1 or end_month.day != 1:
            raise ValueError(
                "budget history start_month and end_month must be month-aligned"
            )
        if start_month > end_month:
            raise ValueError("budget history start_month must not exceed end_month")
        current_month = date(as_of_date.year, as_of_date.month, 1)
        if end_month > current_month:
            raise ValueError(
                "budget history end_month must not be after the as_of month"
            )

        months: list[date] = []
        cursor = start_month
        while cursor <= end_month:
            months.append(cursor)
            if len(months) > 120:
                raise ValueError("budget history range cannot exceed 120 months")
            cursor = cls._add_months(cursor, 1)
        return months

    @staticmethod
    async def clear_category_allocations(
        *, session, ledger_id, category_ids: set, month: str
    ) -> None:
        """Reset allocations from this month, preserving historical templates."""
        if not category_ids:
            return
        await session.get(LedgerModel, ledger_id, with_for_update=True)
        rows = list(
            (
                await session.execute(
                    select(BudgetModel).where(
                        BudgetModel.ledger_id == ledger_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        affected_ids = {str(category_id) for category_id in category_ids}

        def affected(row) -> bool:
            return row.scope_type == "category" and (
                str(row.scope_ref_id or row.category_id) in affected_ids
                or (row.category_snapshot or {}).get("root_id") in affected_ids
            )

        template_month = max(
            (
                row.period_value
                for row in rows
                if row.period_type == "template"
                and row.scope_type == "total"
                and row.period_value <= month
            ),
            default=None,
        )
        if template_month and template_month < month:
            template_rows = [
                row
                for row in rows
                if row.period_type == "template" and row.period_value == template_month
            ]
            if any(affected(row) for row in template_rows):
                for row in template_rows:
                    if affected(row):
                        continue
                    session.add(
                        BudgetModel(
                            **{
                                column.name: (
                                    month
                                    if column.name == "period_value"
                                    else getattr(row, column.name)
                                )
                                for column in BudgetModel.__table__.columns
                                if column.name not in {"id", "created_at"}
                            }
                        )
                    )
        for row in rows:
            if not affected(row):
                continue
            if row.period_type in {"month", "template"}:
                if row.period_value >= month:
                    await session.delete(row)
            else:
                _, end = LedgerBudgetRepository._period_bounds(
                    period_type=row.period_type, period_value=row.period_value
                )
                if end >= date.fromisoformat(f"{month}-01"):
                    raise ValueError(
                        "Convert affected legacy budgets to monthly plans "
                        "before changing category structure"
                    )
        await session.flush()

    async def _spending_history(
        self,
        *,
        session,
        ledger_id,
        base_currency: str,
        as_of_date: date,
        fixed_transaction_ids: set[str] | None = None,
        account_id: str | None = None,
    ) -> list[SpendingHistoryMonth]:
        target_month = as_of_date.replace(day=1)
        history_start = shift_month(target_month, -HISTORY_MONTHS)
        history_end = target_month - timedelta(days=1)
        analytics_repo = LedgerAnalyticsRepository(
            self._ledger_id,
            market_data_provider=self._market_data_provider,
            owner_user_id=self._owner_user_id,
        )
        flow_rows = await analytics_repo.load_posted_flow_rows(
            session=session,
            ledger_id=ledger_id,
            base_currency=base_currency,
            start_bound=history_start,
            end_bound=history_end,
            tx_type="expense",
            respect_budget_exclusion=account_id is None,
            account_id=account_id,
        )

        month_buckets: dict[str, dict[str, Any]] = {}
        for offset in range(HISTORY_MONTHS):
            month_start = self._add_months(history_start, offset)
            day_count = calendar.monthrange(month_start.year, month_start.month)[1]
            month_buckets[month_start.isoformat()[:7]] = {
                "month_start": month_start,
                "total": [Decimal("0") for _ in range(day_count)],
                "fixed": [Decimal("0") for _ in range(day_count)],
                "categories": {},
                "tags": {},
                "groups": {},
            }

        for row in flow_rows:
            tx_date = row.get("transaction_date")
            if isinstance(tx_date, str):
                tx_date = date.fromisoformat(tx_date[:10])
            if not isinstance(tx_date, date):
                continue
            month_key = f"{tx_date.year:04d}-{tx_date.month:02d}"
            bucket = month_buckets.get(month_key)
            if bucket is None:
                continue
            amount = Decimal(str(row.get("amount_base") or 0))
            day_index = min(max(tx_date.day - 1, 0), len(bucket["total"]) - 1)
            bucket["total"][day_index] += amount
            business_tag = extract_business_tag_from_stored(row.get("tags") or [])
            is_fixed = str(row.get("id")) in (fixed_transaction_ids or set())
            if is_fixed:
                bucket["fixed"][day_index] += amount
            for scope, identity in (
                ("categories", row.get("root_category_id")),
                ("tags", business_tag),
                (
                    "groups",
                    json.dumps(
                        [str(row.get("root_category_id") or ""), business_tag or ""]
                    ),
                ),
            ):
                if not identity:
                    continue
                scoped = bucket[scope].setdefault(
                    str(identity),
                    {
                        "total": [Decimal(0)] * len(bucket["total"]),
                        "fixed": [Decimal(0)] * len(bucket["total"]),
                    },
                )
                scoped["total"][day_index] += amount
                if is_fixed:
                    scoped["fixed"][day_index] += amount

        history: list[SpendingHistoryMonth] = []
        for bucket in month_buckets.values():
            total = tuple(bucket["total"])
            history.append(
                SpendingHistoryMonth(
                    month_start=bucket["month_start"],
                    daily_total_spend=total,
                    daily_fixed_spend=tuple(bucket["fixed"]),
                    **{
                        scope: {
                            identity: SpendingHistoryMonth(
                                month_start=bucket["month_start"],
                                daily_total_spend=tuple(series["total"]),
                                daily_fixed_spend=tuple(series["fixed"]),
                            )
                            for identity, series in bucket[scope].items()
                        }
                        for scope in ("categories", "tags", "groups")
                    },
                )
            )
        return history

    @staticmethod
    def _add_months(month_start: date, months: int) -> date:
        month_index = month_start.month - 1 + months
        year = month_start.year + month_index // 12
        month = month_index % 12 + 1
        return date(year, month, 1)

    @staticmethod
    def _flow_month_key(value: Any) -> str | None:
        if isinstance(value, date):
            return f"{value.year:04d}-{value.month:02d}"
        if isinstance(value, str) and len(value) >= 7:
            return value[:7]
        return None

    async def _category_commitments(
        self, *, session, ledger_id, categories, start, end, as_of, currency
    ):
        return await load_budget_commitments(
            session=session,
            ledger_id=ledger_id,
            categories=categories,
            start=start,
            end=end,
            as_of=as_of,
            current_date=ledger_business_date(),
            currency=currency,
            fx_service=self._get_fx_service(),
        )

    async def _plan_expense_flow_rows(
        self,
        *,
        session,
        ledger_id,
        start_bound: date,
        end_bound: date,
        base_currency: str | None = None,
    ) -> list[dict[str, Any]]:
        currency = base_currency
        if currency is None:
            ledger = await session.get(LedgerModel, ledger_id)
            if ledger is None:
                raise ValueError("Ledger not found")
            currency = ledger.reporting_currency.upper()
        analytics_repo = LedgerAnalyticsRepository(
            self._ledger_id,
            market_data_provider=self._market_data_provider,
            owner_user_id=self._owner_user_id,
        )
        return await analytics_repo.load_posted_flow_rows(
            session=session,
            ledger_id=ledger_id,
            base_currency=currency,
            start_bound=start_bound,
            end_bound=end_bound,
            tx_type="expense",
            respect_budget_exclusion=True,
        )

    def _normalize_plan_tag(self, tag: Any) -> str:
        raw = str(tag or "").strip()
        if not raw:
            return ""
        if raw not in CANONICAL_LEDGER_TAGS:
            raise ValueError("Budget tags must use an exact canonical label")
        return raw

    def _ordered_plan_tags(self, tags: list[str]) -> list[str]:
        unique = {
            self._normalize_plan_tag(tag)
            for tag in tags
            if self._normalize_plan_tag(tag)
        }
        return sorted(
            unique,
            key=self._tag_priority_rank,
        )

    async def list(
        self,
        period_type: str | None = None,
        scope_family: str | None = None,
    ) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = select(BudgetModel).where(BudgetModel.ledger_id == ledger_id)
            if period_type:
                stmt = stmt.where(BudgetModel.period_type == period_type)
            normalized_family = (scope_family or "all").strip().lower()
            if normalized_family == "category":
                stmt = stmt.where(BudgetModel.scope_type == "category")
            elif normalized_family == "tag":
                stmt = stmt.where(BudgetModel.scope_type == "tag")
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
        currency: str,
        comparison_amount_base: Decimal | None = None,
        comparison_currency: str | None = None,
        comparison_policy: str = DEFAULT_BUDGET_COMPARISON_POLICY,
        category_id: str | None = None,
        scope_type: str | None = None,
        scope_value: str | None = None,
        scope_ref_id: str | None = None,
    ) -> dict[str, Any]:
        normalized_period_type = period_type.lower().strip()
        if normalized_period_type != "month":
            raise ValueError("month is the only writable period")
        try:
            self._period_bounds(
                period_type=normalized_period_type,
                period_value=period_value,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "month period_value must be a valid YYYY-MM value"
            ) from exc
        normalized_currency = normalize_currency_code(currency)
        normalized_amount = self._validated_write_amount(
            amount,
            currency=normalized_currency,
            field="amount",
        )
        if normalized_amount <= 0:
            raise ValueError("amount must be positive")
        normalized_comparison_currency_input = (
            normalize_currency_code(comparison_currency)
            if comparison_currency is not None
            else None
        )

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            ledger = await session.get(
                LedgerModel, ledger_id, with_for_update=True, populate_existing=True
            )
            if ledger is None:
                raise ValueError("Ledger not found")
            (
                normalized_scope_type,
                normalized_scope_value,
                normalized_scope_ref_id,
                normalized_category_id,
            ) = self._normalize_scope_inputs(
                scope_type=scope_type,
                scope_value=scope_value,
                scope_ref_id=scope_ref_id,
                category_id=category_id,
            )
            if normalized_scope_type == "category":
                category = await session.get(
                    CategoryModel,
                    normalized_scope_ref_id,
                )
                if (
                    category is None
                    or category.ledger_id != ledger_id
                    or category.archived_at is not None
                ):
                    raise ValueError("Category not found in ledger")
                if category.type != "expense" or category.parent_id is not None:
                    raise ValueError(
                        "Category budgets may only target a root expense category"
                    )
                if not category.is_budgetable:
                    raise ValueError("Category is not budgetable")
            fx_service = self._get_fx_service()
            normalized_base_currency = normalize_currency_code(
                ledger.reporting_currency
            )
            normalized_comparison_currency = (
                normalized_comparison_currency_input or normalized_base_currency
            )
            if normalized_comparison_currency != normalized_base_currency:
                raise ValueError(
                    "comparison_currency must equal the ledger reporting currency"
                )
            normalized_explicit_comparison = (
                self._validated_write_amount(
                    comparison_amount_base,
                    currency=normalized_comparison_currency,
                    field="comparison_amount_base",
                )
                if comparison_amount_base is not None
                else None
            )
            if (
                normalized_explicit_comparison is not None
                and normalized_explicit_comparison <= 0
            ):
                raise ValueError("comparison_amount_base must be positive")
            if comparison_amount_base is None:
                computed_comparison_amount = normalized_amount
                if normalized_currency != normalized_comparison_currency:
                    computed_comparison_amount = await fx_service.convert_amount(
                        normalized_amount,
                        normalized_currency,
                        normalized_comparison_currency,
                        as_of=ledger_business_date(),
                        session=session,
                        ledger_id=ledger_id,
                        precision=str(currency_quantum(normalized_comparison_currency)),
                    )
            else:
                computed_comparison_amount = normalized_explicit_comparison
            computed_comparison_amount = self._validated_write_amount(
                computed_comparison_amount,
                currency=normalized_comparison_currency,
                field="comparison_amount_base",
            )

            snapshot = build_budget_comparison_snapshot(
                original_money=Money(
                    amount=normalized_amount,
                    currency=normalized_currency,
                ),
                comparison_money=Money(
                    amount=computed_comparison_amount,
                    currency=normalized_comparison_currency,
                ),
                comparison_policy=comparison_policy,
            )
            row = await session.scalar(
                select(BudgetModel)
                .where(
                    BudgetModel.ledger_id == ledger_id,
                    BudgetModel.period_type == normalized_period_type,
                    BudgetModel.period_value == period_value,
                    BudgetModel.scope_type == normalized_scope_type,
                    BudgetModel.scope_value == normalized_scope_value,
                    BudgetModel.scope_ref_id == normalized_scope_ref_id,
                )
                .with_for_update()
            )
            if row is None:
                row = BudgetModel(
                    ledger_id=ledger_id,
                    period_type=normalized_period_type,
                    period_value=period_value,
                    category_id=normalized_category_id,
                    scope_type=normalized_scope_type,
                    scope_value=normalized_scope_value,
                    scope_ref_id=normalized_scope_ref_id,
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
            try:
                await session.flush()
            except IntegrityError as exc:
                raise ValueError(
                    "Budget was changed concurrently; reload and retry"
                ) from exc
            return self._to_dict(row)

    async def delete(self, budget_id: str) -> bool:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            await session.get(LedgerModel, ledger_id, with_for_update=True)
            row = await session.get(BudgetModel, self._coerce_uuid(budget_id))
            if row is None or row.ledger_id != ledger_id:
                return False
            await session.delete(row)
            return True

    def _coerce_template_month(self, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if not trimmed:
            return None
        try:
            self._period_bounds(period_type="month", period_value=trimmed)
        except ValueError as exc:
            msg = f"Invalid template_period_value (expected YYYY-MM): {trimmed!r}"
            raise ValueError(msg) from exc
        return trimmed

    def _synthetic_month_budget_row(
        self, template: BudgetModel, month_period_value: str
    ) -> Any:
        return SimpleNamespace(
            id=template.id,
            period_value=month_period_value,
            scope_type=template.scope_type,
            scope_value=template.scope_value,
            scope_ref_id=template.scope_ref_id,
            category_id=template.category_id,
            comparison_amount_base=template.comparison_amount_base,
            amount=template.amount,
            currency=template.currency,
            comparison_currency=template.comparison_currency,
            created_at=template.created_at,
        )

    async def _synthetic_zero_category_budgets(
        self,
        *,
        session,
        ledger_id,
        base_currency: str,
    ) -> list[dict[str, Any]]:
        """Build zero budgets for root expense categories without targets."""
        rows = (
            (
                await session.execute(
                    select(CategoryModel).where(
                        CategoryModel.ledger_id == ledger_id,
                        CategoryModel.parent_id.is_(None),
                        CategoryModel.type == "expense",
                        CategoryModel.archived_at.is_(None),
                        CategoryModel.is_budgetable.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        out: list[dict[str, Any]] = []
        for row in rows:
            rid = self._uuid_str(row.id)
            if not rid:
                continue
            out.append(
                {
                    "id": f"virtual-cat:{rid}",
                    "category_id": rid,
                    "scope_type": "category",
                    "scope_value": None,
                    "scope_ref_id": rid,
                    "amount": 0.0,
                    "currency": base_currency,
                    "created_at": None,
                }
            )
        return out

    @staticmethod
    def _merge_category_budgets_with_synthetic(
        budgets: list[dict[str, Any]],
        synthetic: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        existing = {
            b.get("scope_ref_id")
            for b in budgets
            if b.get("scope_type") == "category" and b.get("scope_ref_id")
        }
        merged = list(budgets)
        for s in synthetic:
            ref = s.get("scope_ref_id")
            if ref and ref not in existing:
                merged.append(s)
        return merged

    async def get_budget_vs_spending(
        self,
        *,
        period_type: str,
        period_value: str,
        template_period_value: str | None = None,
        scope_family: str | None = None,
    ) -> dict[str, Any]:
        normalized_period = period_type.lower().strip()
        normalized_family = (scope_family or "all").strip().lower()
        if normalized_family not in ("all", "tag", "category"):
            raise ValueError(
                f"scope_family must be 'all', 'tag', or 'category'; "
                f"got {scope_family!r}"
            )
        template_month = self._coerce_template_month(template_period_value)
        if template_month and normalized_period == "month":
            template_month = None
        start_date, end_date = self._period_bounds(
            period_type=period_type, period_value=period_value
        )

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            ledger = await session.get(LedgerModel, ledger_id)
            if ledger is None:
                raise ValueError("Ledger not found")
            base_currency = ledger.reporting_currency.upper()
            synthetic = (
                await self._synthetic_zero_category_budgets(
                    session=session,
                    ledger_id=ledger_id,
                    base_currency=base_currency,
                )
                if normalized_family == "category"
                else []
            )

        analytics_repo = LedgerAnalyticsRepository(
            self._ledger_id,
            market_data_provider=self._market_data_provider,
            owner_user_id=self._owner_user_id,
        )

        budgets = await self._load_comparison_budgets(
            session=None,
            ledger_id=ledger_id,
            period_type=period_type,
            period_value=period_value,
            start_date=start_date,
            end_date=end_date,
            base_currency=base_currency,
            template_period_value=template_month,
            scope_family=normalized_family,
        )

        if normalized_family == "category":
            budgets = self._merge_category_budgets_with_synthetic(budgets, synthetic)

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

        flow_rows = await analytics_repo.load_posted_flow_rows(
            session=None,
            ledger_id=ledger_id,
            base_currency=base_currency,
            start_bound=start_date,
            end_bound=end_date,
            tx_type="expense",
            respect_budget_exclusion=True,
        )

        async with session_scope() as session:
            if normalized_family == "tag":
                return await self._budget_vs_spending_tag_family(
                    session=session,
                    ledger_id=ledger_id,
                    period_type=period_type,
                    period_value=period_value,
                    base_currency=base_currency,
                    budgets=budgets,
                    flow_rows=flow_rows,
                )
            elif normalized_family == "category":
                return await self._budget_vs_spending_category_family(
                    session=session,
                    ledger_id=ledger_id,
                    period_type=period_type,
                    period_value=period_value,
                    base_currency=base_currency,
                    budgets=budgets,
                    flow_rows=flow_rows,
                )
            else:
                return await self._budget_vs_spending_all_family(
                    session=session,
                    ledger_id=ledger_id,
                    period_type=period_type,
                    period_value=period_value,
                    base_currency=base_currency,
                    budgets=budgets,
                    flow_rows=flow_rows,
                )

    async def _budget_vs_spending_tag_family(
        self,
        *,
        session,
        ledger_id,
        period_type: str,
        period_value: str,
        base_currency: str,
        budgets: list[dict[str, Any]],
        flow_rows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Compare tag budgets with spend attributed by canonical business tag."""
        del session, ledger_id
        configured_tag_budget_values = [
            budget["scope_value"]
            for budget in budgets
            if budget["scope_type"] == "tag" and budget["scope_value"] is not None
        ]
        ordered_tag_budget_values = self._ordered_budget_tags(
            configured_tag_budget_values
        )

        spent_by_tag: dict[str, Decimal] = {}
        unbudgeted_spent_base = Decimal("0")
        total_spent_base = Decimal("0")

        for flow in flow_rows:
            amount_v = Decimal(str(flow["amount_base"]))
            total_spent_base += amount_v
            raw_tags = flow.get("tags") or []
            business_tag = extract_business_tag_from_stored(raw_tags)
            canonical_tag = business_tag
            matched_tag = self._select_budget_tag(
                [canonical_tag] if canonical_tag else [],
                ordered_tag_budget_values,
            )
            if matched_tag is None:
                unbudgeted_spent_base += amount_v
            else:
                spent_by_tag[matched_tag] = (
                    spent_by_tag.get(matched_tag, Decimal("0")) + amount_v
                )

        items: list[dict[str, Any]] = []
        total_budget = Decimal("0")

        for budget in budgets:
            if budget["scope_type"] != "tag":
                continue
            budget_amount = Decimal(str(budget["amount"]))
            tag_key = budget["scope_value"] or ""
            spent = spent_by_tag.get(tag_key, Decimal("0"))
            remaining = budget_amount - spent
            utilization_pct = (
                (spent / budget_amount * Decimal("100"))
                if budget_amount > 0
                else Decimal("0")
            )
            total_budget += budget_amount
            items.append(
                {
                    "id": budget["id"],
                    "category_id": budget["category_id"],
                    "scope_type": budget["scope_type"],
                    "scope_value": budget["scope_value"],
                    "scope_ref_id": budget["scope_ref_id"],
                    "category_name": budget["scope_value"] or "Tag Budget",
                    "amount": _published_money(budget_amount, base_currency),
                    "spent": _published_money(spent, base_currency),
                    "remaining": _published_money(remaining, base_currency),
                    "utilization_pct": round(float(utilization_pct), 2),
                    "currency": budget["currency"],
                }
            )

        if unbudgeted_spent_base > 0:
            items.append(
                {
                    "id": f"unbudgeted:{period_type}:{period_value}",
                    "category_id": None,
                    "scope_type": "total",
                    "scope_value": None,
                    "scope_ref_id": None,
                    "category_name": "Unbudgeted",
                    "amount": 0.0,
                    "spent": _published_money(unbudgeted_spent_base, base_currency),
                    "remaining": _published_money(
                        -unbudgeted_spent_base, base_currency
                    ),
                    "utilization_pct": 0.0,
                    "currency": base_currency,
                }
            )

        spend_matched_to_budget_rows = sum(spent_by_tag.values())
        total_spent_for_budget_usage = (
            spend_matched_to_budget_rows + unbudgeted_spent_base
        )
        total_remaining = total_budget - total_spent_for_budget_usage
        total_utilization_pct = (
            (total_spent_for_budget_usage / total_budget * Decimal("100"))
            if total_budget > 0
            else Decimal("0")
        )
        return {
            "period_type": period_type,
            "period_value": period_value,
            "items": items,
            "total_budget": _published_money(total_budget, base_currency),
            "total_spent": _published_money(
                total_spent_for_budget_usage, base_currency
            ),
            "total_remaining": _published_money(total_remaining, base_currency),
            "total_utilization_pct": round(float(total_utilization_pct), 2),
        }

    async def _budget_vs_spending_category_family(
        self,
        *,
        session,
        ledger_id,
        period_type: str,
        period_value: str,
        base_currency: str,
        budgets: list[dict[str, Any]],
        flow_rows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Category-scoped budget comparison: spend attributed by root category."""
        all_category_rows = (
            (
                await session.execute(
                    select(CategoryModel).where(CategoryModel.ledger_id == ledger_id)
                )
            )
            .scalars()
            .all()
        )
        cat_by_id: dict[Any, CategoryModel] = {row.id: row for row in all_category_rows}

        budget_root_ids = {
            self._coerce_uuid(b["scope_ref_id"])
            for b in budgets
            if b["scope_type"] == "category" and b["scope_ref_id"] is not None
        }

        spent_by_root: dict[str, Decimal] = {}
        unbudgeted_spent_base = Decimal("0")
        total_spent_base = Decimal("0")
        unbudgeted_examples: list[dict[str, Any]] = []

        for flow in flow_rows:
            amount_v = Decimal(str(flow["amount_base"]))
            total_spent_base += amount_v
            cat_id = self._coerce_uuid(flow.get("category_id"))
            if cat_id is None:
                unbudgeted_spent_base += amount_v
                if len(unbudgeted_examples) < 5:
                    unbudgeted_examples.append(
                        {
                            "reason": "no_category_id",
                            "description": flow.get("description"),
                            "amount_base": _published_money(amount_v, base_currency),
                        }
                    )
                continue
            root = cat_by_id.get(self._coerce_uuid(flow.get("root_category_id")))
            if root is None:
                unbudgeted_spent_base += amount_v
                if len(unbudgeted_examples) < 5:
                    unbudgeted_examples.append(
                        {
                            "reason": "root_not_found",
                            "category_id": self._uuid_str(cat_id),
                            "description": flow.get("description"),
                            "amount_base": _published_money(amount_v, base_currency),
                        }
                    )
                continue
            if root.type != "expense":
                unbudgeted_spent_base += amount_v
                if len(unbudgeted_examples) < 5:
                    unbudgeted_examples.append(
                        {
                            "reason": "root_not_expense",
                            "root_id": self._uuid_str(root.id),
                            "root_name": root.name,
                            "root_type": root.type,
                            "description": flow.get("description"),
                            "amount_base": _published_money(amount_v, base_currency),
                        }
                    )
                continue
            if not root.is_budgetable:
                unbudgeted_spent_base += amount_v
                if len(unbudgeted_examples) < 5:
                    unbudgeted_examples.append(
                        {
                            "reason": "root_not_budgetable",
                            "root_id": self._uuid_str(root.id),
                            "root_name": root.name,
                            "root_type": root.type,
                            "description": flow.get("description"),
                            "amount_base": _published_money(amount_v, base_currency),
                        }
                    )
                continue
            root_id_str = self._uuid_str(root.id) or ""
            if root.id not in budget_root_ids:
                unbudgeted_spent_base += amount_v
                if len(unbudgeted_examples) < 5:
                    unbudgeted_examples.append(
                        {
                            "reason": "root_not_in_budget_rows",
                            "root_id": root_id_str,
                            "root_name": root.name,
                            "root_type": root.type,
                            "description": flow.get("description"),
                            "amount_base": _published_money(amount_v, base_currency),
                        }
                    )
                continue
            spent_by_root[root_id_str] = (
                spent_by_root.get(root_id_str, Decimal("0")) + amount_v
            )

        category_name_map: dict[str, str] = {
            self._uuid_str(row.id) or "": row.name for row in all_category_rows
        }

        items: list[dict[str, Any]] = []
        total_budget = Decimal("0")

        for budget in budgets:
            if budget["scope_type"] != "category":
                continue
            budget_amount = Decimal(str(budget["amount"]))
            ref_id_str = budget["scope_ref_id"] or ""
            spent = spent_by_root.get(ref_id_str, Decimal("0"))
            remaining = budget_amount - spent
            utilization_pct = (
                (spent / budget_amount * Decimal("100"))
                if budget_amount > 0
                else Decimal("0")
            )
            total_budget += budget_amount
            items.append(
                {
                    "id": budget["id"],
                    "category_id": budget["category_id"],
                    "scope_type": budget["scope_type"],
                    "scope_value": budget["scope_value"],
                    "scope_ref_id": budget["scope_ref_id"],
                    "category_name": category_name_map.get(ref_id_str, "Uncategorized"),
                    "amount": _published_money(budget_amount, base_currency),
                    "spent": _published_money(spent, base_currency),
                    "remaining": _published_money(remaining, base_currency),
                    "utilization_pct": round(float(utilization_pct), 2),
                    "currency": budget["currency"],
                }
            )

        if unbudgeted_spent_base > 0:
            items.append(
                {
                    "id": f"unbudgeted:{period_type}:{period_value}",
                    "category_id": None,
                    "scope_type": "total",
                    "scope_value": None,
                    "scope_ref_id": None,
                    "category_name": "Unbudgeted",
                    "amount": 0.0,
                    "spent": _published_money(unbudgeted_spent_base, base_currency),
                    "remaining": _published_money(
                        -unbudgeted_spent_base, base_currency
                    ),
                    "utilization_pct": 0.0,
                    "currency": base_currency,
                }
            )

        total_remaining = total_budget - total_spent_base
        total_utilization_pct = (
            (total_spent_base / total_budget * Decimal("100"))
            if total_budget > 0
            else Decimal("0")
        )
        return {
            "period_type": period_type,
            "period_value": period_value,
            "items": items,
            "total_budget": _published_money(total_budget, base_currency),
            "total_spent": _published_money(total_spent_base, base_currency),
            "total_remaining": _published_money(total_remaining, base_currency),
            "total_utilization_pct": round(float(total_utilization_pct), 2),
        }

    async def _budget_vs_spending_all_family(
        self,
        *,
        session,
        ledger_id,
        period_type: str,
        period_value: str,
        base_currency: str,
        budgets: list[dict[str, Any]],
        flow_rows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Apply the canonical all-scope tag, category, and total policy."""
        configured_tag_budget_values = [
            budget["scope_value"]
            for budget in budgets
            if budget["scope_type"] == "tag" and budget["scope_value"] is not None
        ]
        ordered_tag_budget_values = self._ordered_budget_tags(
            configured_tag_budget_values
        )
        has_category_budgets = any(
            budget["scope_type"] == "category" for budget in budgets
        )
        category_name_map: dict[str, str] = {}
        if has_category_budgets:
            category_rows = (
                await session.execute(
                    select(
                        CategoryModel.id,
                        CategoryModel.parent_id,
                        CategoryModel.name,
                    ).where(CategoryModel.ledger_id == ledger_id)
                )
            ).all()
            category_name_map = {
                self._uuid_str(category_id) or "": name
                for category_id, _parent_id, name in category_rows
            }

        spent_by_scope_base: dict[tuple[str, str | None, str | None], Decimal] = {}
        unbudgeted_spent_base = Decimal("0")
        total_spent_base = Decimal("0")
        for flow in flow_rows:
            amount_v = Decimal(str(flow["amount_base"]))
            total_spent_base += amount_v
            raw_category_id = self._coerce_uuid(flow.get("category_id"))
            category_key = self._stringify_scope_ref(
                flow.get("root_category_id")
                if raw_category_id is not None and has_category_budgets
                else raw_category_id
            )
            if category_key is not None:
                category_scope_key = ("category", None, category_key)
                spent_by_scope_base[category_scope_key] = (
                    spent_by_scope_base.get(category_scope_key, Decimal("0")) + amount_v
                )

            matched_tag = self._select_budget_tag(
                flow.get("tags") or [],
                ordered_tag_budget_values,
            )
            if matched_tag is None:
                unbudgeted_spent_base += amount_v
                continue

            tag_scope_key = ("tag", matched_tag, None)
            spent_by_scope_base[tag_scope_key] = (
                spent_by_scope_base.get(tag_scope_key, Decimal("0")) + amount_v
            )

        items: list[dict[str, Any]] = []
        total_scope_budget = Decimal("0")
        category_scope_budget = Decimal("0")
        tag_scope_budget = Decimal("0")
        has_tag_budgets = bool(ordered_tag_budget_values)
        has_total_budget_row = False
        for budget in budgets:
            budget_amount = Decimal(str(budget["amount"]))
            scope_key = (
                budget["scope_type"],
                budget["scope_value"],
                budget["scope_ref_id"],
            )
            if budget["scope_type"] == "total":
                has_total_budget_row = True
                spent_base = (
                    unbudgeted_spent_base if has_tag_budgets else total_spent_base
                )
            else:
                spent_base = spent_by_scope_base.get(scope_key, Decimal("0"))
            spent = spent_base
            remaining = budget_amount - spent
            utilization_pct = (
                (spent / budget_amount * Decimal("100"))
                if budget_amount > 0
                else Decimal("0")
            )
            if budget["scope_type"] == "total":
                total_scope_budget += budget_amount
            elif budget["scope_type"] == "category":
                category_scope_budget += budget_amount
            elif budget["scope_type"] == "tag":
                tag_scope_budget += budget_amount

            items.append(
                {
                    "id": budget["id"],
                    "category_id": budget["category_id"],
                    "scope_type": budget["scope_type"],
                    "scope_value": budget["scope_value"],
                    "scope_ref_id": budget["scope_ref_id"],
                    "category_name": self._budget_scope_label(
                        budget=budget,
                        category_name_map=category_name_map,
                        has_tag_budgets=has_tag_budgets,
                    ),
                    "amount": _published_money(budget_amount, base_currency),
                    "spent": _published_money(spent, base_currency),
                    "remaining": _published_money(remaining, base_currency),
                    "utilization_pct": round(float(utilization_pct), 2),
                    "currency": budget["currency"],
                }
            )

        if has_tag_budgets and unbudgeted_spent_base > 0 and not has_total_budget_row:
            items.append(
                {
                    "id": f"unbudgeted:{period_type}:{period_value}",
                    "category_id": None,
                    "scope_type": "total",
                    "scope_value": None,
                    "scope_ref_id": None,
                    "category_name": "Unbudgeted",
                    "amount": 0.0,
                    "spent": _published_money(unbudgeted_spent_base, base_currency),
                    "remaining": _published_money(
                        -unbudgeted_spent_base, base_currency
                    ),
                    "utilization_pct": 0.0,
                    "currency": base_currency,
                }
            )

        # Scope families are parallel ways of allocating the same envelope.
        # Prefer an explicit total, then category allocation, then tag allocation;
        # never add overlapping dimensions together in the summary.
        total_budget = (
            total_scope_budget
            if total_scope_budget > 0
            else (
                category_scope_budget if category_scope_budget > 0 else tag_scope_budget
            )
        )
        total_spent = total_spent_base
        total_remaining = total_budget - total_spent
        total_utilization_pct = (
            (total_spent / total_budget * Decimal("100"))
            if total_budget > 0
            else Decimal("0")
        )
        return {
            "period_type": period_type,
            "period_value": period_value,
            "items": items,
            "total_budget": _published_money(total_budget, base_currency),
            "total_spent": _published_money(total_spent, base_currency),
            "total_remaining": _published_money(total_remaining, base_currency),
            "total_utilization_pct": round(float(total_utilization_pct), 2),
        }

    @staticmethod
    def _period_bounds(*, period_type: str, period_value: str) -> tuple[date, date]:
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
        if normalized_type == "day":
            day_value = date.fromisoformat(period_value)
            return day_value, day_value
        if normalized_type == "year":
            year = int(period_value)
            return date(year, 1, 1), date(year, 12, 31)
        if normalized_type == "quarter":
            raw = period_value.strip().upper()
            if "-Q" not in raw:
                raise ValueError(
                    f"quarter period_value must be like 2026-Q1; got {period_value!r}"
                )
            year_part, q_part = raw.split("-Q", 1)
            year = int(year_part)
            quarter = int(q_part)
            if quarter < 1 or quarter > 4:
                raise ValueError(
                    f"quarter must be 1-4 in period_value; got {period_value!r}"
                )
            start_month = 3 * (quarter - 1) + 1
            end_month = start_month + 2
            end_day = calendar.monthrange(year, end_month)[1]
            return date(year, start_month, 1), date(year, end_month, end_day)
        msg = f"Unsupported period_type: {period_type}"
        raise ValueError(msg)

    def _to_dict(self, row: BudgetModel) -> dict[str, Any]:
        budget_currency = str(row.currency).upper()
        original_currency = str(row.budget_currency_original).upper()
        comparison_currency = str(row.comparison_currency).upper()
        return {
            "id": self._uuid_str(row.id),
            "period_type": row.period_type,
            "period_value": row.period_value,
            "category_id": self._uuid_str(row.category_id),
            "scope_type": row.scope_type,
            "scope_value": row.scope_value,
            "scope_ref_id": self._uuid_str(row.scope_ref_id),
            "amount": _published_money(row.amount, budget_currency),
            "currency": budget_currency,
            "budget_amount_original": _published_money(
                row.budget_amount_original, original_currency
            ),
            "budget_currency_original": original_currency,
            "comparison_amount_base": _published_money(
                row.comparison_amount_base, comparison_currency
            ),
            "comparison_currency": comparison_currency,
            "comparison_policy": row.comparison_policy,
        }

    def _normalize_scope_inputs(
        self,
        *,
        scope_type: str | None,
        scope_value: str | None,
        scope_ref_id: str | None,
        category_id: str | None,
    ) -> tuple[str, str | None, Any, Any]:
        normalized_scope_type = (scope_type or "").strip().lower() or None
        normalized_scope_value = (scope_value or "").strip() or None
        normalized_scope_ref_id = self._coerce_uuid(scope_ref_id)
        normalized_category_id = self._coerce_uuid(category_id)

        if normalized_scope_type is None:
            normalized_scope_type = (
                "category"
                if normalized_scope_ref_id is not None
                or normalized_category_id is not None
                else "total"
            )

        if normalized_scope_type == "total":
            if (
                normalized_scope_value is not None
                or normalized_scope_ref_id is not None
                or normalized_category_id is not None
            ):
                raise ValueError(
                    "total scope cannot include scope_value, scope_ref_id, "
                    "or category_id"
                )
            return "total", None, None, None

        if normalized_scope_type == "category":
            resolved_ref = normalized_scope_ref_id or normalized_category_id
            if resolved_ref is None:
                raise ValueError("category scope requires scope_ref_id")
            if normalized_scope_value is not None:
                raise ValueError("category scope cannot include scope_value")
            return "category", None, resolved_ref, resolved_ref

        if normalized_scope_type == "tag":
            if normalized_scope_value is None:
                raise ValueError("tag scope requires scope_value")
            if (
                normalized_scope_ref_id is not None
                or normalized_category_id is not None
            ):
                raise ValueError("tag scope cannot include scope_ref_id or category_id")
            return "tag", normalized_scope_value, None, None

        raise ValueError(f"Unsupported scope_type: {scope_type}")

    async def _load_monthly_budget_rows(
        self,
        *,
        session,
        ledger_id,
        start_date,
        end_date,
        template_period_value,
        scope_family,
    ):
        month_values = self._month_period_values(start_date, end_date)
        if template_period_value is not None:
            tmpl_rows = (
                (
                    await session.execute(
                        select(BudgetModel)
                        .where(
                            BudgetModel.ledger_id == ledger_id,
                            BudgetModel.period_type == "month",
                            BudgetModel.period_value == template_period_value,
                        )
                        .order_by(BudgetModel.created_at.asc())
                    )
                )
                .scalars()
                .all()
            )
            if not tmpl_rows:
                return []
            filtered_tmpl_rows = (
                tmpl_rows
                if scope_family == "all"
                else [r for r in tmpl_rows if r.scope_type == scope_family]
            )
            monthly_rows = [
                self._synthetic_month_budget_row(row, mv)
                for mv in month_values
                for row in filtered_tmpl_rows
            ]
        else:
            monthly_rows = (
                (
                    await session.execute(
                        select(BudgetModel)
                        .where(
                            BudgetModel.ledger_id == ledger_id,
                            BudgetModel.period_type == "month",
                            BudgetModel.period_value.in_(month_values),
                        )
                        .order_by(BudgetModel.created_at.asc())
                    )
                )
                .scalars()
                .all()
            )
            if not monthly_rows:
                return []

        if scope_family != "all":
            monthly_rows = [
                row for row in monthly_rows if row.scope_type == scope_family
            ]

        return monthly_rows

    async def _load_comparison_budgets(
        self,
        *,
        session,
        ledger_id,
        period_type: str,
        period_value: str,
        start_date: date,
        end_date: date,
        base_currency: str,
        template_period_value: str | None = None,
        scope_family: str = "all",
    ) -> list[dict[str, Any]]:
        query = {
            "ledger_id": ledger_id,
            "start_date": start_date,
            "end_date": end_date,
            "template_period_value": template_period_value,
            "scope_family": scope_family,
        }
        if session is None:
            async with session_scope() as read_session:
                monthly_rows = await self._load_monthly_budget_rows(
                    session=read_session, **query
                )
        else:
            monthly_rows = await self._load_monthly_budget_rows(
                session=session, **query
            )
        dated_rows = []
        for row in monthly_rows:
            _, month_end = self._period_bounds(
                period_type="month", period_value=row.period_value
            )
            dated_rows.append((row, min(end_date, month_end, ledger_business_date())))
        monthly_rows = await self._project_budget_rows(
            dated_rows,
            currency=base_currency,
            ledger_id=ledger_id,
            session=session,
        )
        if period_type == "month":
            direct_rows = [
                row for row in monthly_rows if row.period_value == period_value
            ]
            return [
                self._direct_budget_payload(row, base_currency) for row in direct_rows
            ]

        grouped_budgets: dict[tuple[str, str | None, str | None], dict[str, Any]] = {}
        for row in monthly_rows:
            month_start, month_end = self._period_bounds(
                period_type="month",
                period_value=row.period_value,
            )
            overlap_start = max(start_date, month_start)
            overlap_end = min(end_date, month_end)
            if overlap_start > overlap_end:
                continue

            overlap_days = (overlap_end - overlap_start).days + 1
            month_days = (month_end - month_start).days + 1
            comparison_amount = self._plan_row_amount(row, base_currency)
            contribution = (
                comparison_amount * Decimal(overlap_days) / Decimal(month_days)
            )
            scope_key = self._budget_scope_key(
                scope_type=row.scope_type,
                scope_value=row.scope_value,
                scope_ref_id=row.scope_ref_id or row.category_id,
            )

            payload = grouped_budgets.setdefault(
                scope_key,
                {
                    "id": self._derived_budget_id(
                        period_type=period_type,
                        period_value=period_value,
                        scope_type=scope_key[0],
                        scope_value=scope_key[1],
                        scope_ref_id=scope_key[2],
                    ),
                    "category_id": scope_key[2] if scope_key[0] == "category" else None,
                    "scope_type": scope_key[0],
                    "scope_value": scope_key[1],
                    "scope_ref_id": scope_key[2],
                    "amount_decimal": Decimal("0"),
                    "currency": base_currency,
                    "created_at": row.created_at,
                },
            )
            payload["amount_decimal"] += contribution
            if row.created_at < payload["created_at"]:
                payload["created_at"] = row.created_at

        return [
            {
                "id": payload["id"],
                "category_id": payload["category_id"],
                "scope_type": payload["scope_type"],
                "scope_value": payload["scope_value"],
                "scope_ref_id": payload["scope_ref_id"],
                "amount": _published_money(
                    payload["amount_decimal"], payload["currency"]
                ),
                "currency": payload["currency"],
                "created_at": payload["created_at"],
            }
            for payload in self._sort_budget_payloads(grouped_budgets.values())
        ]

    def _direct_budget_payload(
        self, row: BudgetModel, reporting_currency: str
    ) -> dict[str, Any]:
        scope_key = self._budget_scope_key(
            scope_type=row.scope_type,
            scope_value=row.scope_value,
            scope_ref_id=row.scope_ref_id or row.category_id,
        )
        currency = normalize_currency_code(reporting_currency)
        return {
            "id": self._uuid_str(row.id),
            "category_id": scope_key[2] if scope_key[0] == "category" else None,
            "scope_type": scope_key[0],
            "scope_value": scope_key[1],
            "scope_ref_id": scope_key[2],
            "amount": _published_money(self._plan_row_amount(row, currency), currency),
            "currency": currency,
            "created_at": row.created_at,
        }

    def _month_period_values(self, start_date: date, end_date: date) -> list[str]:
        values: list[str] = []
        cursor = date(start_date.year, start_date.month, 1)
        limit = date(end_date.year, end_date.month, 1)
        while cursor <= limit:
            values.append(f"{cursor.year:04d}-{cursor.month:02d}")
            if cursor.month == 12:
                cursor = date(cursor.year + 1, 1, 1)
            else:
                cursor = date(cursor.year, cursor.month + 1, 1)
        return values

    def _budget_scope_key(
        self,
        *,
        scope_type: str | None,
        scope_value: str | None,
        scope_ref_id,
    ) -> tuple[str, str | None, str | None]:
        normalized_scope_type = (scope_type or "").strip().lower() or "total"
        normalized_scope_ref_id = (
            self._stringify_scope_ref(scope_ref_id)
            if normalized_scope_type == "category"
            else None
        )
        normalized_scope_value = scope_value if normalized_scope_type == "tag" else None
        return (
            normalized_scope_type,
            normalized_scope_value,
            normalized_scope_ref_id,
        )

    def _stringify_scope_ref(self, value: Any) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            return value
        return self._uuid_str(value)

    def _derived_budget_id(
        self,
        *,
        period_type: str,
        period_value: str,
        scope_type: str,
        scope_value: str | None,
        scope_ref_id: str | None,
    ) -> str:
        scope_fragment = scope_value or scope_ref_id or "all"
        return f"{period_type}:{period_value}:{scope_type}:{scope_fragment}"

    def _sort_budget_payloads(self, payloads: Any) -> list[dict[str, Any]]:
        return sorted(payloads, key=self._budget_payload_sort_key)

    def _budget_payload_sort_key(self, payload: dict[str, Any]) -> tuple[Any, ...]:
        if payload["scope_type"] == "tag":
            return (
                0,
                self._tag_priority_rank(payload["scope_value"]),
                payload["scope_value"] or "",
            )
        if payload["scope_type"] == "total":
            return (1, 0, "")
        return (2, payload["created_at"], payload["scope_ref_id"] or "")

    def _tag_priority_rank(self, tag: str | None) -> tuple[int, str]:
        canonical_tag = tag or ""
        if canonical_tag in TAG_BUDGET_PRIORITY:
            return (TAG_BUDGET_PRIORITY.index(canonical_tag), canonical_tag)
        return (len(TAG_BUDGET_PRIORITY), tag or "")

    def _ordered_budget_tags(self, configured_tags: list[str | None]) -> list[str]:
        unique_tags = {tag for tag in configured_tags if tag}
        return sorted(unique_tags, key=self._tag_priority_rank)

    def _select_budget_tag(
        self,
        transaction_tags: list[str],
        configured_budget_tags: list[str],
    ) -> str | None:
        transaction_tag_set = set(transaction_tags)
        for tag in configured_budget_tags:
            if tag in transaction_tag_set:
                return tag
        return None

    def _budget_scope_label(
        self,
        *,
        budget: dict[str, Any],
        category_name_map: dict[str, str],
        has_tag_budgets: bool,
    ) -> str:
        if budget["scope_type"] == "tag":
            return budget["scope_value"] or "Tag Budget"
        if budget["scope_type"] == "category":
            return category_name_map.get(
                budget["scope_ref_id"] or "",
                "Uncategorized",
            )
        return "Unbudgeted" if has_tag_budgets else "Total Budget"

    async def get_forecast(self, *, as_of_date: date, account_id: str | None = None):
        """One calendar outlook for UI and VQL, independent of saved allocations."""
        async with ledger_read_snapshot_scope(reuse_existing=True) as session:
            ledger_id = await self._resolve_ledger_id(session)
            ledger = await session.get(LedgerModel, ledger_id)
            currency = ledger.reporting_currency.upper()
            if account_id is not None:
                account = (
                    await session.execute(
                        select(AccountModel).where(
                            AccountModel.ledger_id == ledger_id,
                            AccountModel.id == self._coerce_uuid(account_id),
                        )
                    )
                ).scalar_one_or_none()
                if account is None:
                    raise ValueError("Account not found")
                currency = account.currency
            categories = list(
                (
                    await session.execute(
                        select(CategoryModel).where(
                            CategoryModel.ledger_id == ledger_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            roots = {
                str(row.id): row.name
                for row in categories
                if row.parent_id is None and row.type == "expense" and row.is_budgetable
            }
            start = as_of_date.replace(day=1)
            end = month_end(shift_month(start, 5))
            commitments = await load_budget_commitments(
                session=session,
                ledger_id=ledger_id,
                categories={row.id: row for row in categories},
                start=start,
                end=end,
                as_of=as_of_date,
                current_date=ledger_business_date(),
                currency=currency,
                fx_service=self._get_fx_service(),
                account_id=account_id,
                respect_budget_exclusion=account_id is None,
            )
            history = await self._spending_history(
                session=session,
                ledger_id=ledger_id,
                base_currency=currency,
                as_of_date=as_of_date,
                fixed_transaction_ids=commitments.fixed_transaction_ids,
                account_id=account_id,
            )
            analytics = LedgerAnalyticsRepository(
                self._ledger_id,
                market_data_provider=self._market_data_provider,
                owner_user_id=self._owner_user_id,
            )
            rows = await analytics.load_posted_flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=currency,
                start_bound=start,
                end_bound=as_of_date,
                tx_type="expense",
                respect_budget_exclusion=account_id is None,
                account_id=account_id,
            )
            tags = set(PLAN_DEFAULT_BUDGET_TAGS)
            for h in history:
                tags.update(h.tags)
            tags.update(
                extract_business_tag_from_stored(row.get("tags") or []) for row in rows
            )
            tags.update(item["business_tag"] for item in commitments.occurrences)
            tags.discard(None)
            scopes = {
                ("total", ""): {
                    "scope": "total",
                    "identity": None,
                    "name": "Total",
                    "points": [],
                },
                ("other", ""): {
                    "scope": "other",
                    "identity": None,
                    "name": "Other spending",
                    "points": [],
                },
                **{
                    ("category", key): {
                        "scope": "category",
                        "identity": key,
                        "name": name,
                        "points": [],
                    }
                    for key, name in roots.items()
                },
                **{
                    ("tag", tag): {
                        "scope": "tag",
                        "identity": tag,
                        "name": tag,
                        "points": [],
                    }
                    for tag in sorted(tags)
                },
            }
            for h in history:
                for (kind, key), series in scopes.items():
                    values = (
                        h.daily_total_spend
                        if kind == "total"
                        else (
                            (h.categories if kind == "category" else h.tags)
                            .get(key)
                            .daily_total_spend
                            if kind in {"category", "tag"}
                            and key in (h.categories if kind == "category" else h.tags)
                            else tuple(Decimal(0) for _ in h.daily_total_spend)
                        )
                    )
                    if kind == "other":
                        values = tuple(
                            h.daily_total_spend[i]
                            - sum(
                                (
                                    part.daily_total_spend[i]
                                    for root, part in h.categories.items()
                                    if root in roots
                                ),
                                Decimal(0),
                            )
                            for i in range(len(h.daily_total_spend))
                        )
                    spent = _published_money(sum(values, Decimal(0)), currency)
                    cutoff = min(as_of_date.day, len(values))
                    series["points"].append(
                        {
                            "month": h.month_start.isoformat()[:7],
                            "period_state": "complete",
                            "actual_spend": spent,
                            "forecast_total_spend": None,
                            "forecast_remaining_spend": None,
                            "comparable_spend": _published_money(
                                sum(values[:cutoff], Decimal(0)), currency
                            ),
                            "comparable_as_of_date": h.month_start.replace(
                                day=cutoff
                            ).isoformat(),
                            "projection_method": "actual",
                            "availability": "available",
                            "unavailable_reason": None,
                            "calculation": None,
                        }
                    )
            for offset in range(6):
                period_start = shift_month(start, offset)
                period_end = month_end(period_start)
                forecasts = self._forecast_scopes(
                    rows=rows if offset == 0 else [],
                    history=history,
                    commitments=commitments,
                    period_start=period_start,
                    period_end=period_end,
                    as_of=as_of_date,
                    currency=currency,
                    category_allocations={key: Decimal(0) for key in roots},
                    tag_allocations={tag: Decimal(0) for tag in tags},
                    total_allocation=Decimal(0),
                )
                for (kind, key), series in scopes.items():
                    result = (
                        forecasts["categories"][key]
                        if kind == "category"
                        else forecasts["tags"][key]
                        if kind == "tag"
                        else forecasts[kind]
                    )
                    series["points"].append(
                        {
                            "month": period_start.isoformat()[:7],
                            "period_state": "current" if offset == 0 else "future",
                            "actual_spend": result["spent"] if offset == 0 else None,
                            "forecast_total_spend": result[
                                "projected_month_end_amount"
                            ],
                            "forecast_remaining_spend": result[
                                "projected_remaining_spend"
                            ],
                            "comparable_spend": None,
                            "comparable_as_of_date": None,
                            "projection_method": result["projection_method"],
                            "availability": result["availability"],
                            "unavailable_reason": result["unavailable_reason"],
                            "calculation": result["calculation"],
                        }
                    )
            for series in scopes.values():
                actuals = [
                    point["actual_spend"]
                    for point in series["points"]
                    if point["period_state"] == "complete"
                ]
                series["average_spend"] = (
                    _published_money(sum(actuals, Decimal(0)) / len(actuals), currency)
                    if actuals
                    else None
                )
                current = next(
                    point
                    for point in series["points"]
                    if point["period_state"] == "current"
                )
                series["current_spend"] = current["actual_spend"]
                series["projected_month_end_amount"] = current["forecast_total_spend"]
            scope = {
                "ledger_id": str(ledger_id),
                "account_id": account_id,
                "as_of": as_of_date.isoformat(),
                "timezone": resolve_ledger_timezone().key,
                "currency": currency,
                "history_months": HISTORY_MONTHS,
                "future_months": 5,
                "respect_budget_exclusion": account_id is None,
                "history_basis": "recorded_calendar_activity",
            }
            return {
                "query_scope": scope,
                "scope_fingerprint": scope_fingerprint(scope),
                "ledger_id": str(ledger_id),
                "account_id": account_id,
                "as_of_date": as_of_date.isoformat(),
                "current_month": start.isoformat()[:7],
                "timezone": scope["timezone"],
                "currency": currency,
                "series": list(scopes.values()),
            }
