"""
Ledger analytics repository on PostgreSQL ledger.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import aliased

from vestry.config import settings
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    JournalEntryModel,
    LedgerModel,
    PostingModel,
    TransactionModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService


class LedgerAnalyticsRepository(LedgerRepositoryBase):
    """
    SQL analytics API for Quant and pipeline services.
    """

    def __init__(self, ledger_id: str | None = None) -> None:
        super().__init__(ledger_id=ledger_id)
        self._fx_service = LedgerFxService(ledger_id=ledger_id)

    async def connect(self) -> None:
        await initialize_ledger_engine()

    async def close(self) -> None:
        return None

    # ------------------------------------------------------------------
    # Helpers: canonical ledger + unified FX conversion
    # ------------------------------------------------------------------

    async def _analytics_ledger_id(self, session):
        """Resolve the canonical ledger id used for analytics queries."""
        return await self._resolve_ledger_id(session)

    async def _base_currency(self, session, ledger_id) -> str:
        currency = await session.scalar(
            select(LedgerModel.base_currency).where(LedgerModel.id == ledger_id)
        )
        return (currency or settings.default_base_currency).upper()

    async def _convert_to_base(
        self,
        *,
        amount: Decimal,
        currency: str,
        base_currency: str,
        as_of: date,
        session,
        ledger_id,
        rate_cache: dict[tuple[str, str, str], Decimal],
    ) -> Decimal:
        normalized_currency = (currency or base_currency).upper()
        if normalized_currency == base_currency:
            return amount
        cache_key = (normalized_currency, base_currency, as_of.isoformat())
        rate = rate_cache.get(cache_key)
        if rate is None:
            rate = await self._fx_service.get_rate(
                normalized_currency,
                base_currency,
                as_of=as_of,
                session=session,
                ledger_id=ledger_id,
            )
            rate_cache[cache_key] = rate
        return amount * rate

    async def convert_projection_amounts_to_base(
        self,
        projections: list[tuple[Decimal, str, date]],
        *,
        session=None,
        ledger_id=None,
    ) -> list[Decimal]:
        """Convert posted/projection (amount, currency, as_of) to ledger base — same FX path as summaries."""
        if not projections:
            return []
        if session is None:
            async with session_scope() as owned_session:
                resolved_ledger_id = ledger_id or await self._analytics_ledger_id(
                    owned_session
                )
                return await self.convert_projection_amounts_to_base(
                    projections,
                    session=owned_session,
                    ledger_id=resolved_ledger_id,
                )

        resolved_ledger_id = ledger_id or await self._analytics_ledger_id(session)
        base_currency = await self._base_currency(session, resolved_ledger_id)
        rate_cache: dict[tuple[str, str, str], Decimal] = {}
        out: list[Decimal] = []
        for amount, currency, as_of in projections:
            base_amt = await self._convert_to_base(
                amount=abs(amount),
                currency=currency,
                base_currency=base_currency,
                as_of=as_of,
                session=session,
                ledger_id=resolved_ledger_id,
                rate_cache=rate_cache,
            )
            out.append(base_amt)
        return out

    async def _flow_rows(
        self,
        *,
        session,
        ledger_id,
        base_currency: str,
        start_bound: date | None = None,
        end_bound: date | None = None,
        tx_type: str | None = None,
        tag: str | None = None,
        respect_budget_exclusion: bool = False,
        respect_ei_exclusion: bool = False,
    ) -> list[dict[str, Any]]:
        normalized_tag = (tag or "").strip().lower() or None
        rate_cache: dict[tuple[str, str, str], Decimal] = {}
        rows: list[dict[str, Any]] = []
        category_cache: dict[tuple[str | None, str], dict[str, Any]] = {}

        legacy_stmt = (
            select(
                TransactionModel.id,
                TransactionModel.date,
                TransactionModel.description,
                TransactionModel.amount,
                TransactionModel.currency,
                TransactionModel.type,
                TransactionModel.tags,
                TransactionModel.exclude_from_budget,
                TransactionModel.exclude_from_ei,
                TransactionModel.category_id,
                CategoryModel.name.label("category_name"),
            )
            .select_from(TransactionModel)
            .outerjoin(CategoryModel, TransactionModel.category_id == CategoryModel.id)
            .where(
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.journal_entry_id.is_(None),
                self._date_filter_clause(
                    TransactionModel.date,
                    start_bound=start_bound,
                    end_bound=end_bound,
                ),
            )
        )
        if tx_type is not None:
            legacy_stmt = legacy_stmt.where(TransactionModel.type == tx_type)
        else:
            legacy_stmt = legacy_stmt.where(TransactionModel.type.in_(("income", "expense")))

        legacy_rows = (await session.execute(legacy_stmt)).all()
        for row in legacy_rows:
            tags = list(row.tags or [])
            if normalized_tag is not None and normalized_tag not in {t.lower() for t in tags}:
                continue
            exclude_from_budget = bool(getattr(row, "exclude_from_budget", False))
            exclude_from_ei = bool(getattr(row, "exclude_from_ei", False))
            if respect_budget_exclusion and exclude_from_budget:
                continue
            if respect_ei_exclusion and exclude_from_ei:
                continue
            amount_base = await self._convert_to_base(
                amount=abs(Decimal(str(row.amount or 0))),
                currency=row.currency,
                base_currency=base_currency,
                as_of=row.date,
                session=session,
                ledger_id=ledger_id,
                rate_cache=rate_cache,
            )
            category_snapshot = await self._category_snapshot(
                session=session,
                category_id=row.category_id,
                fallback_name=row.category_name or "Uncategorized",
                cache=category_cache,
            )
            rows.append(
                {
                    "id": self._uuid_str(row.id),
                    "transaction_date": row.date,
                    "description": row.description,
                    "category_id": category_snapshot["id"],
                    "category_name": category_snapshot["name"],
                    "category_path": category_snapshot["path"],
                    "category": category_snapshot["path"],
                    "type": row.type,
                    "amount_base": float(amount_base),
                    "exclude_from_budget": exclude_from_budget,
                    "exclude_from_ei": exclude_from_ei,
                }
            )

        posting_category = aliased(CategoryModel)
        primary_category = aliased(CategoryModel)
        projection_tx = aliased(TransactionModel)
        journal_stmt = (
            select(
                JournalEntryModel.id.label("journal_id"),
                JournalEntryModel.occurred_at,
                JournalEntryModel.description,
                JournalEntryModel.entry_kind,
                PostingModel.amount_signed,
                PostingModel.currency,
                PostingModel.category_id,
                JournalEntryModel.primary_category_id,
                posting_category.name.label("posting_category_name"),
                primary_category.name.label("primary_category_name"),
                projection_tx.tags.label("projection_tags"),
                projection_tx.exclude_from_budget.label("exclude_from_budget"),
                projection_tx.exclude_from_ei.label("exclude_from_ei"),
            )
            .select_from(PostingModel)
            .join(JournalEntryModel, PostingModel.journal_entry_id == JournalEntryModel.id)
            .outerjoin(posting_category, PostingModel.category_id == posting_category.id)
            .outerjoin(primary_category, JournalEntryModel.primary_category_id == primary_category.id)
            .outerjoin(projection_tx, projection_tx.journal_entry_id == JournalEntryModel.id)
            .where(
                JournalEntryModel.ledger_id == ledger_id,
                self._date_filter_clause(
                    JournalEntryModel.occurred_at,
                    start_bound=start_bound,
                    end_bound=end_bound,
                ),
            )
        )
        journal_rows = (await session.execute(journal_stmt)).all()
        for row in journal_rows:
            flow_type = self._journal_flow_type(
                entry_kind=row.entry_kind,
                amount_signed=Decimal(str(row.amount_signed or 0)),
            )
            if flow_type is None:
                continue
            if tx_type is not None and flow_type != tx_type:
                continue
            tags = list(row.projection_tags or [])
            if normalized_tag is not None and normalized_tag not in {t.lower() for t in tags}:
                continue
            exclude_from_budget = bool(getattr(row, "exclude_from_budget", False))
            exclude_from_ei = bool(getattr(row, "exclude_from_ei", False))
            if respect_budget_exclusion and exclude_from_budget:
                continue
            if respect_ei_exclusion and exclude_from_ei:
                continue

            amount_base = await self._convert_to_base(
                amount=abs(Decimal(str(row.amount_signed or 0))),
                currency=row.currency,
                base_currency=base_currency,
                as_of=row.occurred_at,
                session=session,
                ledger_id=ledger_id,
                rate_cache=rate_cache,
            )
            category_snapshot = await self._category_snapshot(
                session=session,
                category_id=row.category_id or row.primary_category_id,
                fallback_name=row.posting_category_name or row.primary_category_name or "Uncategorized",
                cache=category_cache,
            )
            rows.append(
                {
                    "id": self._uuid_str(row.journal_id),
                    "transaction_date": row.occurred_at,
                    "description": row.description,
                    "category_id": category_snapshot["id"],
                    "category_name": category_snapshot["name"],
                    "category_path": category_snapshot["path"],
                    "category": category_snapshot["path"],
                    "type": flow_type,
                    "amount_base": float(amount_base),
                    "exclude_from_budget": exclude_from_budget,
                    "exclude_from_ei": exclude_from_ei,
                }
            )

        return rows

    def _journal_flow_type(
        self,
        *,
        entry_kind: str,
        amount_signed: Decimal,
    ) -> str | None:
        normalized = (entry_kind or "").strip().lower()
        if normalized == "income":
            return "income" if amount_signed > 0 else None
        if normalized in {
            "expense",
            "foreign_purchase",
            "subscription_charge",
            "installment_charge",
            "adjustment",
        }:
            return "expense" if amount_signed < 0 else None
        return None

    async def get_net_worth(self, avg_monthly_expense: float = 0.0) -> dict[str, Any]:
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._base_currency(session, ledger_id)

            # Accounts are global in this schema, but analytics are computed against
            # the canonical ledger transaction stream.
            stmt = select(AccountModel).where(AccountModel.ledger_id == ledger_id)
            accounts = (await session.execute(stmt)).scalars().all()
            balances = await self._compute_balances(
                session=session,
                ledger_id=ledger_id,
                accounts=accounts,
            )
            rate_cache: dict[tuple[str, str, str], Decimal] = {}

            total_assets = Decimal("0")
            total_liabilities = Decimal("0")
            mortgage_debt = Decimal("0")
            other_debt = Decimal("0")
            liquid_assets = Decimal("0")
            breakdown: list[dict[str, Any]] = []

            mortgage_keywords = ("mortgage", "loan", "按揭", "房贷")
            illiquid_keywords = ("mpf", "pension", "real estate", "property", "home", "time deposit", "locked")

            for account in accounts:
                if not account.include_in_net_worth:
                    continue
                raw_balance = balances.get(account.id, Decimal("0"))
                balance = await self._convert_to_base(
                    amount=raw_balance,
                    currency=account.currency,
                    base_currency=base_currency,
                    as_of=date.today(),
                    session=session,
                    ledger_id=ledger_id,
                    rate_cache=rate_cache,
                )
                account_type = (account.type or "").lower()
                name_lower = account.name.lower()

                if account_type in {"asset", "cash"}:
                    if balance >= 0:
                        total_assets += balance
                        breakdown.append(
                            {
                                "name": account.name,
                                "value": float(balance),
                                "allocation": 0.0,
                            }
                        )
                        is_illiquid = any(word in name_lower for word in illiquid_keywords)
                        if not is_illiquid:
                            liquid_assets += balance
                    else:
                        debt_amount = abs(balance)
                        total_liabilities += debt_amount
                        other_debt += debt_amount
                elif account_type == "liability":
                    debt_amount = abs(balance)
                    total_liabilities += debt_amount
                    if any(word in name_lower for word in mortgage_keywords):
                        mortgage_debt += debt_amount
                    else:
                        other_debt += debt_amount

            if total_assets > 0:
                for item in breakdown:
                    item["allocation"] = float(Decimal(str(item["value"])) / total_assets)
            breakdown.sort(key=lambda x: x["value"], reverse=True)

            net_worth = total_assets - total_liabilities
            operational_net_worth = net_worth + mortgage_debt
            liquidity_coverage_months = (
                float(liquid_assets / Decimal(str(avg_monthly_expense)))
                if avg_monthly_expense > 0
                else 0.0
            )
            debt_quality_score = (
                float((mortgage_debt / total_liabilities) * Decimal("100"))
                if total_liabilities > 0
                else 100.0
            )

            diagnosis_tags = self._generate_diagnosis_tags(
                net_worth=float(net_worth),
                liquidity_coverage_months=liquidity_coverage_months,
                debt_quality_score=debt_quality_score,
                mortgage_debt=float(mortgage_debt),
                total_liabilities=float(total_liabilities),
            )
            financial_profile = self._determine_profile(
                net_worth=float(net_worth),
                operational_net_worth=float(operational_net_worth),
                liquidity_coverage_months=liquidity_coverage_months,
                debt_quality_score=debt_quality_score,
            )

            financial_structure = {
                "operational_net_worth": float(operational_net_worth),
                "liquidity_coverage_months": liquidity_coverage_months,
                "debt_quality_score": debt_quality_score,
                "mortgage_debt": float(mortgage_debt),
                "other_debt": float(other_debt),
                "liquid_assets": float(liquid_assets),
                "diagnosis_tags": diagnosis_tags,
                "financial_profile": financial_profile,
            }

            return {
                "total_assets": float(total_assets),
                "total_liabilities": float(total_liabilities),
                "net_worth": float(net_worth),
                "assets_breakdown": breakdown,
                "financial_structure": financial_structure,
                "base_currency": base_currency,
            }

    async def get_monthly_cashflow(self, months: int = 12) -> list[dict[str, Any]]:
        months_safe = max(1, months)
        start_date = self._start_of_month(self._shift_months(date.today(), months_safe - 1))

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._base_currency(session, ledger_id)
            flow_rows = await self._flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                start_bound=start_date,
                end_bound=None,
                tx_type=None,
                respect_ei_exclusion=True,
            )

            period_totals: dict[str, dict[str, float]] = defaultdict(
                lambda: {"income": 0.0, "expense": 0.0}
            )
            for row in flow_rows:
                period = f"{row['transaction_date'].year}-{row['transaction_date'].month:02d}"
                period_totals[period][row["type"]] += float(row["amount_base"])

            result: list[dict[str, Any]] = []
            for period in sorted(period_totals.keys(), reverse=True):
                income_v = round(period_totals[period]["income"], 2)
                expense_v = round(period_totals[period]["expense"], 2)
                result.append(
                    {
                        "period": period,
                        "income": income_v,
                        "expense": expense_v,
                        "net": round(income_v - expense_v, 2),
                    }
                )
            return result

    async def get_category_breakdown(self, account_type: str = "Expense") -> list[tuple[str, str]]:
        tx_type = "income" if account_type.lower().startswith("rev") else "expense"
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            currency = await self._base_currency(session, ledger_id)
            flow_rows = await self._flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=currency,
                tx_type=tx_type,
                respect_ei_exclusion=True,
            )

            grouped: dict[str, float] = defaultdict(float)
            for row in flow_rows:
                grouped[str(row["category"])] += float(row["amount_base"])

            out: list[tuple[str, str]] = []
            for name, total in sorted(grouped.items(), key=lambda item: item[1], reverse=True):
                cat_name = name or "Uncategorized"
                out.append((cat_name, f"{float(total or 0):,.2f} {currency}"))
            return out

    async def get_expense_category_names(self) -> list[str]:
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            categories = (
                await session.execute(
                    select(CategoryModel)
                    .where(
                        CategoryModel.ledger_id == ledger_id,
                        CategoryModel.type == "expense",
                    )
                    .order_by(CategoryModel.name.asc())
                )
            ).scalars().all()
            if categories:
                row_by_id = {row.id: row for row in categories}
                return sorted(
                    {
                        self._category_path_from_map(category, row_by_id)
                        for category in categories
                    }
                )

            # Fallback when categories have not been explicitly created yet.
            tx_categories = (
                await session.execute(
                    select(func.distinct(CategoryModel.name))
                    .select_from(TransactionModel)
                    .join(CategoryModel, TransactionModel.category_id == CategoryModel.id, isouter=True)
                    .where(
                        TransactionModel.ledger_id == ledger_id,
                        TransactionModel.type == "expense",
                        CategoryModel.name.is_not(None),
                    )
                )
            ).scalars().all()
            return sorted([name for name in tx_categories if name])

    async def get_expenses_by_period(
        self,
        period: str = "last_month",
        start_date: str | None = None,
        end_date: str | None = None,
        compare_to: str | None = None,
        categories: list[str] | None = None,
        exclude_categories: list[str] | None = None,
        min_amount: float | None = None,
        max_amount: float | None = None,
        group_by: str = "category",
        sort_by: str = "amount",
        include_transactions: bool = False,
        top_n: int = 10,
    ) -> dict[str, Any]:
        return await self._get_flow_by_period(
            tx_type="expense",
            period=period,
            start_date=start_date,
            end_date=end_date,
            compare_to=compare_to,
            categories=categories,
            exclude_categories=exclude_categories,
            min_amount=min_amount,
            max_amount=max_amount,
            group_by=group_by,
            sort_by=sort_by,
            include_transactions=include_transactions,
            top_n=top_n,
            total_key="total_expense",
            list_key="categories",
        )

    async def get_income_by_period(
        self,
        period: str = "last_month",
        start_date: str | None = None,
        end_date: str | None = None,
        compare_to: str | None = None,
        categories: list[str] | None = None,
        exclude_categories: list[str] | None = None,
        min_amount: float | None = None,
        max_amount: float | None = None,
        group_by: str = "category",
        sort_by: str = "amount",
        include_transactions: bool = False,
        top_n: int = 10,
    ) -> dict[str, Any]:
        result = await self._get_flow_by_period(
            tx_type="income",
            period=period,
            start_date=start_date,
            end_date=end_date,
            compare_to=compare_to,
            categories=categories,
            exclude_categories=exclude_categories,
            min_amount=min_amount,
            max_amount=max_amount,
            group_by=group_by,
            sort_by=sort_by,
            include_transactions=include_transactions,
            top_n=top_n,
            total_key="total_income",
            list_key="sources",
        )
        return {
            "period": result["period"],
            "total_income": result["total_income"],
            "sources": result["sources"],
            "currency": result["currency"],
        }

    async def get_balance_summary(self, include_breakdown: bool = False) -> dict[str, Any]:
        net_worth = await self.get_net_worth(avg_monthly_expense=0.0)
        result = {
            "total_assets": net_worth.get("total_assets", 0.0),
            "total_liabilities": net_worth.get("total_liabilities", 0.0),
            "net_worth": net_worth.get("net_worth", 0.0),
            "liquid_assets": (net_worth.get("financial_structure") or {}).get("liquid_assets", 0.0),
            "currency": net_worth.get("base_currency", settings.default_base_currency),
        }
        if include_breakdown:
            result["assets_breakdown"] = net_worth.get("assets_breakdown", [])
            result["financial_structure"] = net_worth.get("financial_structure", {})
        return result

    async def get_transaction_summary(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
        tag: str | None = None,
    ) -> dict[str, float | int | str]:
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._base_currency(session, ledger_id)
            flow_rows = await self._flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                start_bound=start_date,
                end_bound=end_date,
                tx_type=None,
                tag=tag,
                respect_ei_exclusion=True,
            )
            entries_stmt = select(func.count(TransactionModel.id)).where(
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.exclude_from_ei.is_(False),
                self._date_filter_clause(
                    TransactionModel.date,
                    start_bound=start_date,
                    end_bound=end_date,
                ),
            )
            normalized_tag = (tag or "").strip().lower()
            if normalized_tag:
                entries_stmt = entries_stmt.where(
                    TransactionModel.tags.contains([normalized_tag])
                )
            entries = await session.scalar(entries_stmt)

            income = round(
                sum(row["amount_base"] for row in flow_rows if row["type"] == "income"),
                2,
            )
            expense = round(
                sum(row["amount_base"] for row in flow_rows if row["type"] == "expense"),
                2,
            )
            return {
                "income": income,
                "expense": expense,
                "balance": round(income - expense, 2),
                "entries": int(entries or 0),
                "currency": base_currency,
            }

    async def get_transaction_category_breakdown(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
        tag: str | None = None,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._base_currency(session, ledger_id)
            flow_rows = await self._flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                start_bound=start_date,
                end_bound=end_date,
                tx_type="expense",
                tag=tag,
                respect_ei_exclusion=True,
            )
            grouped: dict[str, dict[str, Any]] = {}
            for row in flow_rows:
                bucket_key = str(
                    row.get("category_id")
                    or row.get("category_path")
                    or row.get("category")
                    or "Uncategorized"
                )
                bucket = grouped.setdefault(
                    bucket_key,
                    {
                        "category": row.get("category_path")
                        or row.get("category")
                        or "Uncategorized",
                        "category_id": row.get("category_id"),
                        "category_name": row.get("category_name")
                        or row.get("category")
                        or "Uncategorized",
                        "category_path": row.get("category_path")
                        or row.get("category")
                        or "Uncategorized",
                        "amount": 0.0,
                        "entries": 0,
                    },
                )
                bucket["amount"] = float(bucket["amount"]) + float(row["amount_base"])
                bucket["entries"] = int(bucket["entries"]) + 1

            items = [
                {
                    "category": str(values["category"]),
                    "category_id": values["category_id"],
                    "category_name": str(values["category_name"]),
                    "category_path": str(values["category_path"]),
                    "amount": round(float(values["amount"]), 2),
                    "entries": int(values["entries"]),
                }
                for _, values in sorted(
                    grouped.items(),
                    key=lambda item: float(item[1]["amount"]),
                    reverse=True,
                )
            ]
            return {
                "items": items,
                "total": len(items),
                "currency": base_currency,
            }

    async def _get_flow_by_period(
        self,
        *,
        tx_type: str,
        period: str,
        start_date: str | None,
        end_date: str | None,
        compare_to: str | None,
        categories: list[str] | None,
        exclude_categories: list[str] | None,
        min_amount: float | None,
        max_amount: float | None,
        group_by: str,
        sort_by: str,
        include_transactions: bool,
        top_n: int,
        total_key: str,
        list_key: str,
    ) -> dict[str, Any]:
        start_bound, end_bound, period_label = self._resolve_period_bounds(
            period=period,
            start_date=start_date,
            end_date=end_date,
        )
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            currency = await self._base_currency(session, ledger_id)
            flow_rows = await self._flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=currency,
                start_bound=start_bound,
                end_bound=end_bound,
                tx_type=tx_type,
                respect_ei_exclusion=True,
            )

            filtered: list[tuple[dict[str, Any], float, str]] = []
            include_set = {c.lower() for c in categories} if categories else None
            exclude_set = {c.lower() for c in exclude_categories} if exclude_categories else None
            for row in flow_rows:
                amount_value = float(row["amount_base"])
                category_name = str(row["category"] or "Uncategorized")
                category_lower = category_name.lower()

                if include_set is not None and category_lower not in include_set:
                    continue
                if exclude_set is not None and category_lower in exclude_set:
                    continue
                if min_amount is not None and amount_value < min_amount:
                    continue
                if max_amount is not None and amount_value > max_amount:
                    continue
                filtered.append((row, amount_value, category_name))

            grouped: dict[str, float] = defaultdict(float)
            for row, amount_value, category_name in filtered:
                key = self._group_key(
                    group_by=group_by,
                    tx_date=row["transaction_date"],
                    category_name=category_name,
                )
                grouped[key] += amount_value

            total_value = sum(grouped.values())
            sorted_items = self._sort_grouped_items(grouped=grouped, sort_by=sort_by)

            if group_by in {"day", "week", "month"}:
                trend = [
                    {
                        "period": key,
                        "amount": round(value, 2),
                        "percentage": round((value / total_value * 100) if total_value > 0 else 0.0, 2),
                    }
                    for key, value in sorted_items
                ]
                trend.sort(key=lambda x: x["period"])
                list_items: list[dict[str, Any]] = []
            else:
                trend = []
                cap = max(0, top_n)
                list_items = [
                    {
                        "name": key,
                        "amount": round(value, 2),
                        "percentage": round((value / total_value * 100) if total_value > 0 else 0.0, 2),
                    }
                    for key, value in sorted_items[:cap]
                ]

            result: dict[str, Any] = {
                "period": period_label,
                total_key: round(total_value, 2),
                list_key: list_items,
                "currency": currency,
                "filters": {
                    "categories": categories,
                    "exclude_categories": exclude_categories,
                    "min_amount": min_amount,
                    "max_amount": max_amount,
                    "group_by": group_by,
                    "sort_by": sort_by,
                },
            }

            if trend:
                result["trend"] = trend

            if compare_to:
                prev_start, prev_end = self._comparison_bounds(
                    compare_to=compare_to,
                    start_bound=start_bound,
                    end_bound=end_bound,
                )
                prev_total = 0.0
                if prev_start is not None or prev_end is not None:
                    prev_total = await self._sum_by_range(
                        session=session,
                        ledger_id=ledger_id,
                        tx_type=tx_type,
                        start_bound=prev_start,
                        end_bound=prev_end,
                        categories=include_set,
                        exclude_categories=exclude_set,
                    )
                change_pct = ((total_value - prev_total) / prev_total * 100) if prev_total > 0 else 0.0
                result["comparison"] = {
                    "compare_to": compare_to,
                    "prev_total": round(prev_total, 2),
                    "change_pct": round(change_pct, 2),
                    "change_amount": round(total_value - prev_total, 2),
                }

            if include_transactions:
                result["transactions"] = [
                    {
                        "date": row["transaction_date"].isoformat(),
                        "description": row["description"],
                        "category": category_name,
                        "amount": round(amount_value, 2),
                        "currency": currency,
                    }
                    for row, amount_value, category_name in filtered[:100]
                ]

            return result

    async def _sum_by_range(
        self,
        *,
        session,
        ledger_id,
        tx_type: str,
        start_bound: date | None,
        end_bound: date | None,
        categories: set[str] | None,
        exclude_categories: set[str] | None,
    ) -> float:
        base_currency = await self._base_currency(session, ledger_id)
        flow_rows = await self._flow_rows(
            session=session,
            ledger_id=ledger_id,
            base_currency=base_currency,
            start_bound=start_bound,
            end_bound=end_bound,
            tx_type=tx_type,
            respect_ei_exclusion=True,
        )
        total = 0.0
        for row in flow_rows:
            cat = str(row["category"] or "Uncategorized").lower()
            if categories is not None and cat not in categories:
                continue
            if exclude_categories is not None and cat in exclude_categories:
                continue
            total += float(row["amount_base"])
        return total

    async def _compute_balances(
        self,
        *,
        session,
        ledger_id,
        accounts: list[AccountModel],
    ) -> dict[Any, Decimal]:
        """Compute per-account balances using RAW amounts (no FX).

        opening_balance was back-calculated from raw tx amounts,
        so deltas here must also use raw amounts to stay consistent.
        FX conversion belongs at the reporting/aggregation layer only.
        """
        balances: dict[Any, Decimal] = {account.id: account.opening_balance for account in accounts}
        account_ids = set(balances.keys())

        outgoing_rows = (
            await session.execute(
                select(
                    TransactionModel.account_id,
                    func.coalesce(
                        func.sum(
                            case(
                                (TransactionModel.type == "income", TransactionModel.amount),
                                (TransactionModel.type == "expense", -TransactionModel.amount),
                                (TransactionModel.type == "transfer", -TransactionModel.amount),
                                else_=0,
                            )
                        ),
                        0,
                    ).label("delta"),
                )
                .where(
                    TransactionModel.ledger_id == ledger_id,
                    TransactionModel.journal_entry_id.is_(None),
                    TransactionModel.account_id.in_(account_ids) if account_ids else True,
                )
                .group_by(TransactionModel.account_id)
            )
        ).all()
        for account_id, delta in outgoing_rows:
            balances[account_id] = balances.get(account_id, Decimal("0")) + Decimal(str(delta or 0))

        incoming_transfer_rows = (
            await session.execute(
                select(
                    TransactionModel.counter_account_id,
                    func.coalesce(func.sum(TransactionModel.amount), 0).label("delta"),
                )
                .where(
                    TransactionModel.ledger_id == ledger_id,
                    TransactionModel.journal_entry_id.is_(None),
                    TransactionModel.type == "transfer",
                    TransactionModel.counter_account_id.is_not(None),
                    TransactionModel.counter_account_id.in_(account_ids) if account_ids else True,
                )
                .group_by(TransactionModel.counter_account_id)
            )
        ).all()
        for account_id, delta in incoming_transfer_rows:
            if account_id is None:
                continue
            balances[account_id] = balances.get(account_id, Decimal("0")) + Decimal(str(delta or 0))

        journal_rows = (
            await session.execute(
                select(
                    PostingModel.account_id,
                    func.coalesce(func.sum(PostingModel.amount_signed), 0).label("delta"),
                )
                .select_from(PostingModel)
                .join(JournalEntryModel, PostingModel.journal_entry_id == JournalEntryModel.id)
                .where(
                    JournalEntryModel.ledger_id == ledger_id,
                    PostingModel.account_id.in_(account_ids) if account_ids else True,
                )
                .group_by(PostingModel.account_id)
            )
        ).all()
        for account_id, delta in journal_rows:
            balances[account_id] = balances.get(account_id, Decimal("0")) + Decimal(str(delta or 0))

        return balances

    def _resolve_period_bounds(
        self,
        *,
        period: str,
        start_date: str | None,
        end_date: str | None,
    ) -> tuple[date | None, date | None, str]:
        if start_date and end_date:
            return date.fromisoformat(start_date), date.fromisoformat(end_date), f"{start_date}_to_{end_date}"
        if start_date:
            return date.fromisoformat(start_date), None, f"from_{start_date}"
        if end_date:
            return None, date.fromisoformat(end_date), f"until_{end_date}"

        today = date.today()
        normalized = (period or "last_month").lower()
        if normalized == "all_time":
            return None, None, "all_time"
        if normalized == "ytd":
            return date(today.year, 1, 1), today, "ytd"
        if normalized == "this_month":
            start = date(today.year, today.month, 1)
            return start, today, "this_month"
        if normalized == "last_3_months":
            start = self._start_of_month(self._shift_months(today, 2))
            return start, today, "last_3_months"
        if normalized == "last_year":
            start = self._start_of_month(self._shift_months(today, 11))
            return start, today, "last_year"
        # default last_month
        start_of_this_month = date(today.year, today.month, 1)
        last_day_prev_month = start_of_this_month - timedelta(days=1)
        start_prev_month = date(last_day_prev_month.year, last_day_prev_month.month, 1)
        return start_prev_month, last_day_prev_month, "last_month"

    def _comparison_bounds(
        self,
        *,
        compare_to: str,
        start_bound: date | None,
        end_bound: date | None,
    ) -> tuple[date | None, date | None]:
        if start_bound is None and end_bound is None:
            return None, None
        compare_mode = (compare_to or "").lower()
        if compare_mode == "yoy":
            return self._shift_year(start_bound, -1), self._shift_year(end_bound, -1)
        # prev_period by default
        if start_bound is None:
            return None, None
        if end_bound is None:
            # Use same day-count window ending right before current start.
            end_prev = start_bound - timedelta(days=1)
            start_prev = self._shift_months(start_bound, 1)
            return start_prev, end_prev
        span_days = (end_bound - start_bound).days + 1
        end_prev = start_bound - timedelta(days=1)
        start_prev = end_prev - timedelta(days=span_days - 1)
        return start_prev, end_prev

    def _group_key(self, *, group_by: str, tx_date: date, category_name: str) -> str:
        mode = (group_by or "category").lower()
        if mode == "day":
            return tx_date.isoformat()
        if mode == "week":
            iso_year, iso_week, _ = tx_date.isocalendar()
            return f"{iso_year}-W{iso_week:02d}"
        if mode == "month":
            return f"{tx_date.year}-{tx_date.month:02d}"
        return category_name

    async def _category_snapshot(
        self,
        *,
        session,
        category_id,
        fallback_name: str,
        cache: dict[tuple[str | None, str], dict[str, Any]],
    ) -> dict[str, Any]:
        cache_key = (self._uuid_str(category_id), str(fallback_name))
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        label = str(fallback_name or "Uncategorized")
        if category_id is None:
            snapshot = {"id": None, "name": label, "path": label}
            cache[cache_key] = snapshot
            return snapshot

        if not hasattr(session, "get"):
            snapshot = {"id": self._uuid_str(category_id), "name": label, "path": label}
            cache[cache_key] = snapshot
            return snapshot

        category = await session.get(CategoryModel, category_id)
        if category is None:
            snapshot = {"id": self._uuid_str(category_id), "name": label, "path": label}
            cache[cache_key] = snapshot
            return snapshot

        snapshot = {
            "id": self._uuid_str(category.id),
            "name": category.name,
            "path": await self._category_path(session, category),
        }
        cache[cache_key] = snapshot
        return snapshot

    async def _category_path(self, session, category: CategoryModel) -> str:
        names = [category.name]
        cursor = category.parent_id
        visited = {category.id}

        while cursor is not None and cursor not in visited:
            parent = await session.get(CategoryModel, cursor)
            if parent is None:
                break
            names.append(parent.name)
            visited.add(parent.id)
            cursor = parent.parent_id

        return " / ".join(reversed(names))

    def _category_path_from_map(
        self,
        category: CategoryModel,
        row_by_id: dict[Any, CategoryModel],
    ) -> str:
        names = [category.name]
        cursor = category.parent_id
        visited = {category.id}

        while cursor is not None and cursor not in visited:
            parent = row_by_id.get(cursor)
            if parent is None:
                break
            names.append(parent.name)
            visited.add(parent.id)
            cursor = parent.parent_id

        return " / ".join(reversed(names))

    def _sort_grouped_items(self, *, grouped: dict[str, float], sort_by: str) -> list[tuple[str, float]]:
        mode = (sort_by or "amount").lower()
        if mode == "name":
            return sorted(grouped.items(), key=lambda item: item[0])
        return sorted(grouped.items(), key=lambda item: item[1], reverse=True)

    def _date_filter_clause(self, date_column, *, start_bound: date | None, end_bound: date | None):
        conditions = []
        if start_bound is not None:
            conditions.append(date_column >= start_bound)
        if end_bound is not None:
            conditions.append(date_column <= end_bound)
        if not conditions:
            return True
        if len(conditions) == 1:
            return conditions[0]
        return and_(*conditions)

    def _start_of_month(self, value: date) -> date:
        return date(value.year, value.month, 1)

    def _shift_months(self, value: date, months_back: int) -> date:
        year = value.year
        month = value.month - months_back
        while month <= 0:
            month += 12
            year -= 1
        return date(year, month, 1)

    def _shift_year(self, value: date | None, years: int) -> date | None:
        if value is None:
            return None
        target_year = value.year + years
        try:
            return date(target_year, value.month, value.day)
        except ValueError:
            # Handle Feb-29 and month-end edge cases.
            safe_day = min(value.day, 28)
            return date(target_year, value.month, safe_day)

    def _generate_diagnosis_tags(
        self,
        *,
        net_worth: float,
        liquidity_coverage_months: float,
        debt_quality_score: float,
        mortgage_debt: float,
        total_liabilities: float,
    ) -> list[str]:
        tags: list[str] = []
        if liquidity_coverage_months >= 12:
            tags.append("High_Liquidity")
        elif liquidity_coverage_months >= 6:
            tags.append("Adequate_Liquidity")
        else:
            tags.append("Low_Liquidity")

        if total_liabilities <= 0:
            tags.append("Debt_Free")
        else:
            mortgage_ratio = (mortgage_debt / total_liabilities) if total_liabilities > 0 else 0.0
            if mortgage_ratio >= 0.8:
                tags.append("Mortgage_Dominant")
            elif mortgage_ratio >= 0.5:
                tags.append("Mortgage_Heavy")
            else:
                tags.append("Mixed_Debt")

            if debt_quality_score >= 85:
                tags.append("Healthy_Leverage")
            elif debt_quality_score >= 60:
                tags.append("Moderate_Leverage")
            else:
                tags.append("Risky_Leverage")

        if net_worth >= 0:
            tags.append("Positive_Net_Worth")
        else:
            tags.append("Negative_Net_Worth")
        return tags

    def _determine_profile(
        self,
        *,
        net_worth: float,
        operational_net_worth: float,
        liquidity_coverage_months: float,
        debt_quality_score: float,
    ) -> dict[str, Any]:
        if net_worth < 0 and operational_net_worth > 0 and liquidity_coverage_months >= 6:
            return {
                "profile_type": "high_income_asset_builder",
                "confidence": 0.82,
                "key_characteristics": [
                    "Operational net worth is positive",
                    "Liabilities dominate reported net worth",
                ],
                "optimization_focus": [
                    "Balance debt reduction and compounding investments",
                    "Improve liquidity resilience",
                ],
                "special_routing": True,
                "routing_reason": "positive_operational_with_structured_debt",
            }
        if net_worth >= 0 and liquidity_coverage_months >= 6:
            return {
                "profile_type": "wealth_accumulator",
                "confidence": 0.78,
                "key_characteristics": [
                    "Positive net worth",
                    "Healthy liquidity coverage",
                ],
                "optimization_focus": [
                    "Long-term allocation discipline",
                    "Risk-adjusted return optimization",
                ],
                "special_routing": False,
                "routing_reason": "standard_wealth_management",
            }
        if debt_quality_score < 60:
            return {
                "profile_type": "debt_manager",
                "confidence": 0.74,
                "key_characteristics": [
                    "Lower debt quality score",
                    "Potential consumer debt pressure",
                ],
                "optimization_focus": [
                    "Debt restructuring",
                    "Interest burden reduction",
                ],
                "special_routing": True,
                "routing_reason": "debt_restructuring_needed",
            }
        return {
            "profile_type": "cash_flow_optimizer",
            "confidence": 0.7,
            "key_characteristics": [
                "Liquidity runway can be improved",
                "Cash flow consistency is a priority",
            ],
            "optimization_focus": [
                "Increase savings velocity",
                "Reduce discretionary burn variance",
            ],
            "special_routing": True,
            "routing_reason": "liquidity_improvement_needed",
        }
