"""
Ledger analytics repository on PostgreSQL ledger.
"""

from __future__ import annotations

import uuid
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from statistics import median
from typing import Any, Literal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import aliased

from vestry.application.services.installment_policy import (
    scheduled_installment_amount,
)
from vestry.domain.financial_metrics import LiquidityCoverage, MetricAvailability
from vestry.ledger.analysis_scope import CategoryView, FinancialAnalysisScope
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode
from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    CreditCardStatementModel,
    GoalModel,
    GoalSavingsProfileModel,
    InstallmentModel,
    JournalEntryModel,
    LedgerModel,
    PostingModel,
    SubscriptionModel,
    TransactionModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.services.account_balance import compute_account_balances
from vestry.ledger.services.installment_exposure import (
    load_active_installment_exposures,
)
from vestry.ledger.subscription_recurrence import project_occurrences
from vestry.ledger.subscription_schedule_store import (
    load_subscription_schedule_state,
)
from vestry.ledger.tag_query import (
    CANONICAL_LEDGER_TAGS,
    TAG_QUERY_UNTAGGED,
    business_tag_literals_for_filter,
    extract_business_tag_from_stored,
    row_matches_business_tag_filter,
)


def _tags_match_untagged_filter(tags: list[str] | None) -> bool:
    """True when no business bucket tag (短/长) is present."""
    return extract_business_tag_from_stored(tags) is None


def _normalize_filter_values(values: str | list[str] | None) -> list[str]:
    raw_values = [values] if isinstance(values, str) else values or []
    normalized: list[str] = []
    seen: set[str] = set()
    for value in raw_values:
        item = value.strip()
        if not item or item.casefold() == "all" or item in seen:
            continue
        seen.add(item)
        normalized.append(item)
    return normalized


def _tags_match_any_filter(
    stored_tags: list[str] | None, selected_tags: list[str]
) -> bool:
    return any(
        _tags_match_untagged_filter(stored_tags)
        if selected.casefold() == TAG_QUERY_UNTAGGED.casefold()
        else row_matches_business_tag_filter(stored_tags, selected)
        for selected in selected_tags
    )


def _empty_account_activity_series(
    account_id: str, reporting_currency: str, days_safe: int
) -> dict[str, Any]:
    end_d = ledger_business_date()
    start_d = end_d - timedelta(days=max(1, days_safe) - 1)
    day_points: list[dict[str, Any]] = []
    cur = start_d
    while cur <= end_d:
        day_points.append(
            {"date": cur.isoformat(), "gross_flow_base": 0.0, "transaction_count": 0}
        )
        cur += timedelta(days=1)
    return {
        "reporting_currency": reporting_currency,
        "account_id": account_id,
        "days": day_points,
        "period_total_gross": 0.0,
        "today_vs_yesterday_delta": 0.0,
        "half_over_half_trend_pct": None,
    }


def _split_net_worth_balance(
    *,
    account_type: str,
    balance: Decimal,
) -> tuple[Decimal, Decimal]:
    """
    Split a signed ledger balance into balance-sheet asset/liability magnitudes.

    Ledger accounts keep their natural signed balances:
    - asset accounts: positive = asset, negative = overdraft/debt
    - liability accounts: negative = debt, positive = debit balance / recoverable credit

    User-facing balance-sheet totals should therefore classify positive liability balances as
    assets, not as liabilities.
    """
    zero = Decimal("0")
    normalized_type = (account_type or "").lower()

    if normalized_type == "asset":
        return (balance, zero) if balance >= 0 else (zero, abs(balance))

    if normalized_type in {"liability", "credit_card"}:
        return (balance, zero) if balance > 0 else (zero, abs(balance))

    return zero, zero


class LedgerAnalyticsRepository(LedgerRepositoryBase):
    """
    SQL analytics API for Quant and pipeline services.
    """

    # Trailing window (months) for the Accounts-matrix burn/runway series,
    # matching the deep-scan default cash-flow window so the per-month numbers
    # stay consistent with the KPI cards / Quant page.
    _CATEGORY_MATRIX_RUNWAY_WINDOW = 3

    def __init__(
        self, ledger_id: str | None = None, *, owner_user_id: str | None = None
    ) -> None:
        super().__init__(ledger_id=ledger_id, owner_user_id=owner_user_id)
        self._fx_service = LedgerFxService(ledger_id=ledger_id)

    @staticmethod
    def _clamped_month_date(year: int, month: int, day: int) -> date:
        return date(year, month, min(day, monthrange(year, month)[1]))

    @classmethod
    def _first_occurrence_on_or_after(
        cls,
        *,
        anchor_date: date,
        frequency: str,
        start: date,
    ) -> date:
        normalized = (frequency or "monthly").lower().strip()
        if normalized == "weekly":
            days_until_anchor = (anchor_date.weekday() - start.weekday()) % 7
            return start + timedelta(days=days_until_anchor)
        if normalized == "yearly":
            candidate = cls._clamped_month_date(
                start.year,
                anchor_date.month,
                anchor_date.day,
            )
            if candidate < start:
                candidate = cls._clamped_month_date(
                    start.year + 1, anchor_date.month, anchor_date.day
                )
            return candidate

        month_step = 3 if normalized == "quarterly" else 1
        for month_offset in range(0, month_step + 12):
            month_index = start.month - 1 + month_offset
            year = start.year + month_index // 12
            month = month_index % 12 + 1
            if normalized == "quarterly" and (month - anchor_date.month) % 3 != 0:
                continue
            candidate = cls._clamped_month_date(year, month, anchor_date.day)
            if candidate >= start:
                return candidate
        raise RuntimeError("Unable to compute payment occurrence")

    @classmethod
    def _advance_occurrence_date(
        cls,
        current: date,
        *,
        frequency: str,
        anchor_day: int | None,
        allow_quarterly: bool,
    ) -> date:
        normalized = (frequency or "monthly").lower().strip()
        if normalized == "weekly":
            return current + timedelta(days=7)
        if normalized == "yearly":
            return cls._clamped_month_date(
                current.year + 1,
                current.month,
                anchor_day or current.day,
            )
        month_step = 3 if normalized == "quarterly" and allow_quarterly else 1
        month_index = current.month - 1 + month_step
        year = current.year + month_index // 12
        month = month_index % 12 + 1
        return cls._clamped_month_date(year, month, anchor_day or current.day)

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

    async def _reporting_currency(self, session, ledger_id) -> str:
        currency = await session.scalar(
            select(LedgerModel.reporting_currency).where(LedgerModel.id == ledger_id)
        )
        if not currency:
            raise RuntimeError("canonical ledger reporting currency is missing")
        return str(currency).upper()

    async def get_reporting_currency(self) -> str:
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            return await self._reporting_currency(session, ledger_id)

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
        # Future obligations are projections, not historical settlements. Use
        # the latest available quote instead of requesting a close that cannot
        # exist yet for the projected billing date.
        fx_as_of = as_of if as_of <= self._today() else None
        cache_key = (
            normalized_currency,
            base_currency,
            fx_as_of.isoformat() if fx_as_of is not None else "current",
        )
        rate = rate_cache.get(cache_key)
        if rate is None:
            rate = await self._fx_service.get_rate(
                normalized_currency,
                base_currency,
                as_of=fx_as_of,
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
        """Convert posted/projection money to ledger reporting currency using the summaries FX path."""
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
        base_currency = await self._reporting_currency(session, resolved_ledger_id)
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
        tag: str | list[str] | None = None,
        tag_operator: Literal["any", "not"] = "any",
        respect_budget_exclusion: bool = False,
        respect_ei_exclusion: bool = False,
    ) -> list[dict[str, Any]]:
        normalized_tags = _normalize_filter_values(tag)
        rate_cache: dict[tuple[str, str, str], Decimal] = {}
        rows: list[dict[str, Any]] = []
        category_cache: dict[tuple[str | None, str], dict[str, Any]] = {}

        # Eager-load all categories for this ledger in ONE round-trip so the
        # per-row category resolution below is pure Python (in-memory map
        # walk) instead of N+1 async session.get() + recursive parent fetch.
        # On a high-RTT link (Supabase us-west-2 ~200ms per round-trip) this
        # is the difference between sub-second and 30-40s per deepscan query.
        category_rows = (
            (
                await session.execute(
                    select(CategoryModel).where(CategoryModel.ledger_id == ledger_id)
                )
            )
            .scalars()
            .all()
        )
        cat_map: dict[Any, CategoryModel] = {c.id: c for c in category_rows}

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
            legacy_stmt = legacy_stmt.where(
                TransactionModel.type.in_(("income", "expense"))
            )

        legacy_rows = (await session.execute(legacy_stmt)).all()
        for row in legacy_rows:
            tags = list(row.tags or [])
            if normalized_tags:
                matches_tag = _tags_match_any_filter(tags, normalized_tags)
                if (tag_operator == "any" and not matches_tag) or (
                    tag_operator == "not" and matches_tag
                ):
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
            category_snapshot = self._category_snapshot_from_map(
                category_id=row.category_id,
                fallback_name=row.category_name or "Uncategorized",
                cat_map=cat_map,
                cache=category_cache,
            )
            rows.append(
                {
                    "id": self._uuid_str(row.id),
                    "transaction_date": row.date,
                    "description": row.description,
                    "category_id": category_snapshot["id"],
                    "root_category_id": category_snapshot["root_id"],
                    "root_category_name": category_snapshot["root_name"],
                    "category_name": category_snapshot["name"],
                    "category_path": category_snapshot["path"],
                    "category": category_snapshot["path"],
                    "category_icon_key": category_snapshot.get("icon_key"),
                    "type": row.type,
                    "amount_base": amount_base,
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
                PostingModel.posting_role,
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
            .join(
                JournalEntryModel, PostingModel.journal_entry_id == JournalEntryModel.id
            )
            .outerjoin(
                posting_category, PostingModel.category_id == posting_category.id
            )
            .outerjoin(
                primary_category,
                JournalEntryModel.primary_category_id == primary_category.id,
            )
            .outerjoin(
                projection_tx, projection_tx.journal_entry_id == JournalEntryModel.id
            )
            .where(
                JournalEntryModel.ledger_id == ledger_id,
                JournalEntryModel.status == "posted",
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
                posting_role=row.posting_role,
                amount_signed=Decimal(str(row.amount_signed or 0)),
            )
            if flow_type is None:
                continue
            if tx_type is not None and flow_type != tx_type:
                continue
            tags = list(row.projection_tags or [])
            if normalized_tags:
                matches_tag = _tags_match_any_filter(tags, normalized_tags)
                if (tag_operator == "any" and not matches_tag) or (
                    tag_operator == "not" and matches_tag
                ):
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
            category_snapshot = self._category_snapshot_from_map(
                category_id=row.category_id or row.primary_category_id,
                fallback_name=row.posting_category_name
                or row.primary_category_name
                or "Uncategorized",
                cat_map=cat_map,
                cache=category_cache,
            )
            rows.append(
                {
                    "id": self._uuid_str(row.journal_id),
                    "transaction_date": row.occurred_at,
                    "description": row.description,
                    "category_id": category_snapshot["id"],
                    "root_category_id": category_snapshot["root_id"],
                    "root_category_name": category_snapshot["root_name"],
                    "category_name": category_snapshot["name"],
                    "category_path": category_snapshot["path"],
                    "category": category_snapshot["path"],
                    "category_icon_key": category_snapshot.get("icon_key"),
                    "type": flow_type,
                    "amount_base": amount_base,
                    "exclude_from_budget": exclude_from_budget,
                    "exclude_from_ei": exclude_from_ei,
                }
            )

        return rows

    def _journal_flow_type(
        self,
        *,
        entry_kind: str,
        posting_role: str,
        amount_signed: Decimal,
    ) -> str | None:
        normalized = (entry_kind or "").strip().lower()
        normalized_role = (posting_role or "").strip().lower()
        if normalized_role == "transfer_fee":
            return "expense" if amount_signed < 0 else None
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

    async def get_net_worth(
        self,
        avg_monthly_expense: float | None = None,
        *,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._reporting_currency(session, ledger_id)
            position_date = as_of or ledger_business_date()

            active_goal_account_ids = select(
                GoalSavingsProfileModel.funding_account_id
            ).where(
                GoalSavingsProfileModel.ledger_id == ledger_id,
                GoalSavingsProfileModel.active_binding.is_(True),
            )
            active_account_clause = (
                AccountModel.archived_at.is_(None)
                if as_of is None
                else or_(
                    AccountModel.archived_at.is_(None),
                    func.date(AccountModel.archived_at) > position_date,
                )
            )
            stmt = select(AccountModel).where(
                AccountModel.ledger_id == ledger_id,
                active_account_clause,
                or_(
                    AccountModel.is_system.is_(False),
                    and_(
                        AccountModel.is_system.is_(True),
                        AccountModel.system_purpose == "goal_savings",
                        AccountModel.id.in_(active_goal_account_ids),
                    ),
                ),
            )
            accounts = (await session.execute(stmt)).scalars().all()
            balances = await compute_account_balances(
                session=session,
                ledger_id=ledger_id,
                accounts=accounts,
                as_of=position_date,
            )
            rate_cache: dict[tuple[str, str, str], Decimal] = {}

            total_assets = Decimal("0")
            total_liabilities = Decimal("0")
            mortgage_debt = Decimal("0")
            other_debt = Decimal("0")
            installment_commitments = Decimal("0")
            liquid_assets = Decimal("0")
            breakdown: list[dict[str, Any]] = []

            mortgage_keywords = ("mortgage", "loan", "按揭", "房贷")
            illiquid_keywords = (
                "mpf",
                "pension",
                "real estate",
                "property",
                "home",
                "time deposit",
                "locked",
            )

            for account in accounts:
                if not account.include_in_net_worth:
                    continue
                raw_balance = balances.get(account.id, Decimal("0"))
                balance = await self._convert_to_base(
                    amount=raw_balance,
                    currency=account.currency,
                    base_currency=base_currency,
                    as_of=position_date,
                    session=session,
                    ledger_id=ledger_id,
                    rate_cache=rate_cache,
                )
                account_type = (account.type or "").lower()
                name_lower = account.name.lower()
                asset_amount, liability_amount = _split_net_worth_balance(
                    account_type=account_type,
                    balance=balance,
                )

                if asset_amount > 0:
                    total_assets += asset_amount
                    breakdown_name = account.name
                    if account_type in {"liability", "credit_card"}:
                        breakdown_name = f"{account.name} (credit balance)"
                    breakdown.append(
                        {
                            "name": breakdown_name,
                            "value": float(asset_amount),
                            "allocation": 0.0,
                        }
                    )
                    is_illiquid = any(word in name_lower for word in illiquid_keywords)
                    if account_type == "asset" and not is_illiquid:
                        liquid_assets += asset_amount

                if liability_amount > 0:
                    total_liabilities += liability_amount
                    if account_type in {"liability", "credit_card"} and any(
                        word in name_lower for word in mortgage_keywords
                    ):
                        mortgage_debt += liability_amount
                    else:
                        other_debt += liability_amount

            installment_exposures = await load_active_installment_exposures(
                session=session,
                ledger_id=ledger_id,
                account_ids={
                    account.id for account in accounts if account.include_in_net_worth
                },
            )
            for exposure in installment_exposures:
                amount_base = await self._convert_to_base(
                    amount=exposure.contractual_remaining_amount,
                    currency=exposure.currency,
                    base_currency=base_currency,
                    as_of=ledger_business_date(),
                    session=session,
                    ledger_id=ledger_id,
                    rate_cache=rate_cache,
                )
                total_liabilities += amount_base
                other_debt += amount_base
                installment_commitments += amount_base

            if total_assets > 0:
                for item in breakdown:
                    item["allocation"] = float(
                        Decimal(str(item["value"])) / total_assets
                    )
            breakdown.sort(key=lambda x: x["value"], reverse=True)

            net_worth = total_assets - total_liabilities
            operational_net_worth = net_worth + mortgage_debt
            liquidity_coverage = LiquidityCoverage.calculate(
                liquid_assets=liquid_assets,
                average_monthly_expense=avg_monthly_expense,
            )
            debt_quality_score = (
                float((mortgage_debt / total_liabilities) * Decimal("100"))
                if total_liabilities > 0
                else 100.0
            )

            diagnosis_tags = self._generate_diagnosis_tags(
                net_worth=float(net_worth),
                liquidity_coverage_months=(
                    float(liquidity_coverage.months)
                    if liquidity_coverage.state is MetricAvailability.AVAILABLE
                    and liquidity_coverage.months is not None
                    else None
                ),
                debt_quality_score=debt_quality_score,
                mortgage_debt=float(mortgage_debt),
                total_liabilities=float(total_liabilities),
            )

            financial_structure = {
                "operational_net_worth": float(operational_net_worth),
                "liquidity_coverage": liquidity_coverage.to_dict(),
                "debt_quality_score": debt_quality_score,
                "mortgage_debt": float(mortgage_debt),
                "other_debt": float(other_debt),
                "installment_commitments": float(installment_commitments),
                "liquid_assets": float(liquid_assets),
                "diagnosis_tags": diagnosis_tags,
            }

            return {
                "total_assets": float(total_assets),
                "total_liabilities": float(total_liabilities),
                "net_worth": float(net_worth),
                "assets_breakdown": breakdown,
                "financial_structure": financial_structure,
                "reporting_currency": base_currency,
            }

    async def get_monthly_cashflow(
        self,
        months: int = 12,
        *,
        tag: str | None = None,
        window: CashFlowWindow | None = None,
        window_mode: CashFlowWindowMode | str = CashFlowWindowMode.TRAILING_MONTHS,
        as_of: date | None = None,
    ) -> list[dict[str, Any]]:
        """Return a zero-filled monthly series for one explicit calendar window."""
        resolved_window = window or CashFlowWindow.resolve(
            mode=window_mode,
            months=months,
            as_of=as_of or ledger_business_date(),
        )

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._reporting_currency(session, ledger_id)
            flow_rows = await self._flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                start_bound=resolved_window.start_date,
                end_bound=resolved_window.end_date,
                tx_type=None,
                respect_ei_exclusion=True,
                tag=tag,
            )

            period_totals: dict[str, dict[str, Decimal]] = defaultdict(
                lambda: {"income": Decimal("0"), "expense": Decimal("0")}
            )
            for row in flow_rows:
                period = f"{row['transaction_date'].year}-{row['transaction_date'].month:02d}"
                period_totals[period][row["type"]] += row["amount_base"]

            result: list[dict[str, Any]] = []
            for period in resolved_window.periods:
                income_v = quantize_currency_amount(
                    period_totals[period]["income"], base_currency
                )
                expense_v = quantize_currency_amount(
                    period_totals[period]["expense"], base_currency
                )
                result.append(
                    {
                        "period": period,
                        "income": float(income_v),
                        "expense": float(expense_v),
                        "net": float(income_v - expense_v),
                        "is_partial": resolved_window.is_partial(period),
                    }
                )
            return result

    async def get_cashflow_period(
        self,
        *,
        start_date: date,
        end_date: date,
        buckets: tuple[tuple[date, date], ...],
    ) -> dict[str, Any]:
        """Return exact period totals and non-overlapping date-clipped buckets."""
        if end_date < start_date:
            raise ValueError("end_date must be on or after start_date")
        if not buckets:
            raise ValueError("cash-flow period requires at least one bucket")

        previous_end: date | None = None
        for bucket_start, bucket_end in buckets:
            if bucket_end < bucket_start:
                raise ValueError("cash-flow bucket end must be on or after its start")
            if bucket_start < start_date or bucket_end > end_date:
                raise ValueError(
                    "cash-flow bucket must stay inside the requested period"
                )
            if previous_end is not None and bucket_start <= previous_end:
                raise ValueError(
                    "cash-flow buckets must be ordered and non-overlapping"
                )
            previous_end = bucket_end

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._reporting_currency(session, ledger_id)
            flow_rows = await self._flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                start_bound=start_date,
                end_bound=end_date,
                tx_type=None,
                respect_ei_exclusion=True,
            )

        totals = [{"income": Decimal("0"), "expense": Decimal("0")} for _ in buckets]
        period_income = Decimal("0")
        period_expense = Decimal("0")
        for row in flow_rows:
            flow_type = row["type"]
            amount = Decimal(str(row["amount_base"]))
            if flow_type == "income":
                period_income += amount
            elif flow_type == "expense":
                period_expense += amount
            else:
                continue
            transaction_date: date = row["transaction_date"]
            for index, (bucket_start, bucket_end) in enumerate(buckets):
                if bucket_start <= transaction_date <= bucket_end:
                    totals[index][flow_type] += amount
                    break

        return {
            "reporting_currency": base_currency,
            "income": float(quantize_currency_amount(period_income, base_currency)),
            "expense": float(quantize_currency_amount(period_expense, base_currency)),
            "buckets": [
                {
                    "start_date": bucket_start,
                    "end_date": bucket_end,
                    "income": float(
                        quantize_currency_amount(values["income"], base_currency)
                    ),
                    "expense": float(
                        quantize_currency_amount(values["expense"], base_currency)
                    ),
                }
                for (bucket_start, bucket_end), values in zip(
                    buckets, totals, strict=True
                )
            ],
        }

    async def get_transaction_duplicate_candidates(
        self,
        *,
        window: CashFlowWindow,
        date_guard_days: int = 3,
        limit: int = 2000,
    ) -> dict[str, Any]:
        """Load original-currency identities for duplicate analysis in one window."""
        limit_safe = max(1, min(int(limit), 10_000))
        query_start = window.start_date - timedelta(days=max(0, date_guard_days))
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            stmt = (
                select(
                    TransactionModel.id,
                    TransactionModel.account_id,
                    TransactionModel.date,
                    TransactionModel.amount,
                    TransactionModel.currency,
                    TransactionModel.description,
                    TransactionModel.external_ref,
                    TransactionModel.request_fingerprint,
                    TransactionModel.type,
                )
                .select_from(TransactionModel)
                .outerjoin(
                    JournalEntryModel,
                    TransactionModel.journal_entry_id == JournalEntryModel.id,
                )
                .where(
                    TransactionModel.ledger_id == ledger_id,
                    TransactionModel.type.in_(("income", "expense")),
                    TransactionModel.date >= query_start,
                    TransactionModel.date <= window.end_date,
                    or_(
                        TransactionModel.journal_entry_id.is_(None),
                        JournalEntryModel.status == "posted",
                    ),
                )
                .order_by(TransactionModel.date, TransactionModel.id)
                .limit(limit_safe + 1)
            )
            rows = (await session.execute(stmt)).all()

        truncated = len(rows) > limit_safe
        rows = rows[:limit_safe]
        return {
            "transactions": [
                {
                    "transaction_id": self._uuid_str(row.id),
                    "account_id": self._uuid_str(row.account_id),
                    "booked_on": row.date,
                    "amount": row.amount,
                    "currency": str(row.currency),
                    "description": str(row.description or ""),
                    "external_id": (
                        str(row.external_ref) if row.external_ref else None
                    ),
                    "fingerprint": (
                        str(row.request_fingerprint)
                        if row.request_fingerprint
                        else None
                    ),
                    "transaction_type": str(row.type),
                }
                for row in rows
            ],
            "scan": {
                "start_date": query_start.isoformat(),
                "candidate_start_date": window.start_date.isoformat(),
                "end_date": window.end_date.isoformat(),
                "transactions_scanned": len(rows),
                "truncated": truncated,
                "limit": limit_safe,
            },
        }

    async def get_resilience_floor_inputs(
        self,
        *,
        as_of: date | None = None,
        horizon_days: int = 30,
    ) -> dict[str, Any]:
        anchor = as_of or ledger_business_date()
        horizon = anchor + timedelta(days=max(1, int(horizon_days)))

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._reporting_currency(session, ledger_id)
            rate_cache: dict[tuple[str, str, str], Decimal] = {}

            target_months = await self._resilience_target_months(session, ledger_id)
            upcoming_subscriptions = await self._subscription_obligations_30d(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                rate_cache=rate_cache,
                start=anchor,
                end=horizon,
            )
            minimum_debt_service = await self._minimum_debt_service_30d(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                rate_cache=rate_cache,
                start=anchor,
                end=horizon,
            )

        return {
            "currency": base_currency,
            "target_months": target_months,
            "upcoming_deterministic_payments_30d": round(
                float(upcoming_subscriptions),
                2,
            ),
            "minimum_debt_service_30d": round(float(minimum_debt_service), 2),
            "horizon_days": (horizon - anchor).days,
            "as_of": anchor.isoformat(),
        }

    async def _resilience_target_months(self, session, ledger_id) -> float | None:
        rows = (
            (
                await session.execute(
                    select(GoalModel)
                    .where(
                        GoalModel.ledger_id == ledger_id, GoalModel.status == "active"
                    )
                    .order_by(GoalModel.priority.asc(), GoalModel.created_at.asc())
                )
            )
            .scalars()
            .all()
        )

        targets: list[float] = []
        for goal in rows:
            metrics = [goal.primary_metric] if goal.primary_metric else []
            metrics.extend(list(goal.guardrails or []))
            for metric in metrics:
                if not isinstance(metric, dict):
                    continue
                if metric.get("enabled") is False:
                    continue
                metric_id = str(metric.get("metric_id") or "")
                if not metric_id.endswith("liquidity_coverage_months"):
                    continue
                try:
                    targets.append(float(metric.get("target_value")))
                except (TypeError, ValueError):
                    continue
        return max(targets) if targets else None

    async def _subscription_obligations_30d(
        self,
        *,
        session,
        ledger_id,
        base_currency: str,
        rate_cache: dict[tuple[str, str, str], Decimal],
        start: date,
        end: date,
    ) -> Decimal:
        rows = (
            (
                await session.execute(
                    select(SubscriptionModel).where(
                        SubscriptionModel.ledger_id == ledger_id
                    )
                )
            )
            .scalars()
            .all()
        )

        total = Decimal("0")
        for row in rows:
            revisions, bindings, pauses = await load_subscription_schedule_state(
                session,
                row.id,
            )
            posted_keys = {binding.occurrence_key for binding in bindings}
            occurrences = project_occurrences(
                subscription_id=str(row.id),
                revisions=revisions,
                start=start,
                end=end,
                pauses=pauses,
            )
            for occurrence in occurrences:
                if occurrence.occurrence_key in posted_keys:
                    continue
                total += await self._convert_to_base(
                    amount=Decimal(str(row.amount or 0)),
                    currency=row.currency,
                    base_currency=base_currency,
                    as_of=occurrence.due_date,
                    session=session,
                    ledger_id=ledger_id,
                    rate_cache=rate_cache,
                )
        return total

    async def _minimum_debt_service_30d(
        self,
        *,
        session,
        ledger_id,
        base_currency: str,
        rate_cache: dict[tuple[str, str, str], Decimal],
        start: date,
        end: date,
    ) -> Decimal:
        total = Decimal("0")

        statement_rows = (
            await session.execute(
                select(CreditCardStatementModel, AccountModel.currency)
                .join(
                    AccountModel,
                    AccountModel.id == CreditCardStatementModel.account_id,
                )
                .where(
                    CreditCardStatementModel.ledger_id == ledger_id,
                    CreditCardStatementModel.due_date >= start,
                    CreditCardStatementModel.due_date <= end,
                    CreditCardStatementModel.status.notin_(("paid", "settled")),
                )
            )
        ).all()
        for statement, currency in statement_rows:
            remaining_minimum = max(
                Decimal("0"),
                Decimal(str(statement.minimum_payment_due or 0))
                - Decimal(str(statement.paid_amount or 0)),
            )
            if remaining_minimum <= 0:
                continue
            total += await self._convert_to_base(
                amount=remaining_minimum,
                currency=currency or base_currency,
                base_currency=base_currency,
                as_of=statement.due_date,
                session=session,
                ledger_id=ledger_id,
                rate_cache=rate_cache,
            )

        installment_rows = (
            (
                await session.execute(
                    select(InstallmentModel).where(
                        InstallmentModel.ledger_id == ledger_id,
                        InstallmentModel.status == "active",
                        InstallmentModel.installments_paid
                        < InstallmentModel.installments_total,
                        InstallmentModel.next_due_date.is_not(None),
                        InstallmentModel.next_due_date <= end,
                    )
                )
            )
            .scalars()
            .all()
        )
        for row in installment_rows:
            due = row.next_due_date
            if due is None:
                continue
            remaining = max(
                0,
                int(row.installments_total or 0) - int(row.installments_paid or 0),
            )
            counted = 0
            while due <= end and counted < remaining:
                if due >= start:
                    amount = scheduled_installment_amount(
                        total_amount=Decimal(str(row.total_amount or 0)),
                        regular_amount=Decimal(str(row.installment_amount or 0)),
                        installments_total=int(row.installments_total or 0),
                        payment_number=int(row.installments_paid or 0) + counted + 1,
                        currency=row.currency,
                    )
                    total += await self._convert_to_base(
                        amount=amount,
                        currency=row.currency,
                        base_currency=base_currency,
                        as_of=due,
                        session=session,
                        ledger_id=ledger_id,
                        rate_cache=rate_cache,
                    )
                due = self._advance_occurrence_date(
                    due,
                    frequency=row.frequency,
                    anchor_day=None,
                    allow_quarterly=False,
                )
                counted += 1
        return total

    @staticmethod
    def _calendar_aligned_prior_month_day(d: date) -> date:
        """Same calendar day in the previous month, clamped to that month's length."""
        if d.month == 1:
            py, pm = d.year - 1, 12
        else:
            py, pm = d.year, d.month - 1
        dim = monthrange(py, pm)[1]
        dom = min(d.day, dim)
        return date(py, pm, dom)

    async def _flow_daily_calendar_month_mtd(
        self,
        *,
        tx_type: str,
        tag: str | None = None,
        anchor_date: date | None = None,
        range_start: date | None = None,
    ) -> dict[str, Any]:
        """
        Daily flow totals with prior-period same-DOM comparison.

        Current window defaults to the full calendar month containing ``anchor_date``
        (or today). When ``range_start`` is provided, the window is the inclusive
        span ``[range_start, anchor]`` so Overview short ranges (30d, custom) can
        request cross-month daily series. Each day compares to the same calendar
        day in the previous month (DOM clamped). Headline prior total matches the
        full prior calendar month of the anchor.
        """
        anchor = anchor_date or ledger_business_date()
        if range_start is not None:
            start_current = min(range_start, anchor)
            end_current = max(range_start, anchor)
        else:
            start_current = date(anchor.year, anchor.month, 1)
            end_current = date(
                anchor.year, anchor.month, monthrange(anchor.year, anchor.month)[1]
            )
        if anchor.month == 1:
            py, pm = anchor.year - 1, 12
        else:
            py, pm = anchor.year, anchor.month - 1
        start_prior = date(py, pm, 1)
        end_prior = date(py, pm, monthrange(py, pm)[1])

        is_expense = tx_type == "expense"
        cur_field = "expense" if is_expense else "income"
        prior_field = "prior_period_expense" if is_expense else "prior_period_income"

        # Include the prior-DOM of the first current day (may precede start_prior
        # when the window starts mid-month, e.g. 30d spanning two months).
        prior_of_start = self._calendar_aligned_prior_month_day(start_current)
        query_start = min(start_prior, start_current, prior_of_start)

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._reporting_currency(session, ledger_id)
            flow_rows = await self._flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                start_bound=query_start,
                end_bound=end_current,
                tx_type=tx_type,
                respect_ei_exclusion=True,
                tag=tag,
            )

        by_date_totals: dict[str, float] = defaultdict(float)
        by_date_category: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
        for row in flow_rows:
            d: date = row["transaction_date"]
            amt = float(row["amount_base"])
            ds = d.isoformat()
            by_date_totals[ds] += amt
            if amt > 0:
                path = (
                    row.get("category_path") or row.get("category") or "Uncategorized"
                ).strip() or "Uncategorized"
                cid = row.get("category_id")
                icon_key = row.get("category_icon_key")
                bucket_key = str(cid) if cid else f"path:{path}"
                day_buckets = by_date_category[ds]
                if bucket_key not in day_buckets:
                    day_buckets[bucket_key] = {
                        "amount": 0.0,
                        "category_path": path,
                        "category_id": str(cid) if cid else None,
                        "icon_key": icon_key,
                    }
                b = day_buckets[bucket_key]
                b["amount"] = float(b["amount"]) + amt
                if b.get("icon_key") is None and icon_key:
                    b["icon_key"] = icon_key

        days_out: list[dict[str, Any]] = []
        d = start_current
        while d <= end_current:
            ds = d.isoformat()
            prior_d = self._calendar_aligned_prior_month_day(d)
            prior_ds = prior_d.isoformat()
            raw_buckets = list(by_date_category.get(ds, {}).values())
            top_buckets = sorted(raw_buckets, key=lambda x: -float(x["amount"]))[:8]
            by_category = [
                {
                    "category_path": str(b["category_path"]),
                    "amount": round(float(b["amount"]), 2),
                    "category_id": b.get("category_id"),
                    "icon_key": b.get("icon_key"),
                }
                for b in top_buckets
                if float(b["amount"]) > 1e-9
            ]
            prior_raw = list(by_date_category.get(prior_ds, {}).values())
            prior_top = sorted(prior_raw, key=lambda x: -float(x["amount"]))[:8]
            prior_by_category = [
                {
                    "category_path": str(b["category_path"]),
                    "amount": round(float(b["amount"]), 2),
                    "category_id": b.get("category_id"),
                    "icon_key": b.get("icon_key"),
                }
                for b in prior_top
                if float(b["amount"]) > 1e-9
            ]
            days_out.append(
                {
                    "date": ds,
                    cur_field: round(by_date_totals.get(ds, 0.0), 2),
                    prior_field: round(by_date_totals.get(prior_ds, 0.0), 2),
                    "by_category": by_category,
                    "prior_by_category": prior_by_category,
                }
            )
            d += timedelta(days=1)

        daily_vals = [float(x[cur_field]) for x in days_out]
        n_days = len(daily_vals)
        daily_avg = round(sum(daily_vals) / float(n_days), 2) if n_days else 0.0
        cur_total = round(sum(daily_vals), 2)
        prior_mtd_sum = 0.0
        pd = start_prior
        while pd <= end_prior:
            prior_mtd_sum += by_date_totals.get(pd.isoformat(), 0.0)
            pd += timedelta(days=1)
        prior_total = round(prior_mtd_sum, 2)

        if is_expense:
            return {
                "days": days_out,
                "daily_average_expense": daily_avg,
                "current_window_total_expense": cur_total,
                "prior_window_total_expense": prior_total,
            }
        return {
            "days": days_out,
            "daily_average_income": daily_avg,
            "current_window_total_income": cur_total,
            "prior_window_total_income": prior_total,
        }

    async def get_expense_daily_windows_1m(
        self,
        tag: str | None = None,
        anchor_date: date | None = None,
        range_start: date | None = None,
    ) -> dict[str, Any]:
        """
        Daily expense (reporting currency) with prior-period comparison.

        Default window: full calendar month of ``anchor_date``. Pass ``range_start``
        for an inclusive ``[range_start, anchor]`` span (Overview 30d / custom).
        """
        return await self._flow_daily_calendar_month_mtd(
            tx_type="expense",
            tag=tag,
            anchor_date=anchor_date,
            range_start=range_start,
        )

    async def get_income_daily_windows_1m(
        self,
        tag: str | None = None,
        anchor_date: date | None = None,
        range_start: date | None = None,
    ) -> dict[str, Any]:
        """Daily income; same windowing as expense overview."""
        return await self._flow_daily_calendar_month_mtd(
            tx_type="income",
            tag=tag,
            anchor_date=anchor_date,
            range_start=range_start,
        )

    async def _flow_mtd_vs_prior_calendar_month(
        self,
        *,
        tx_type: str,
        tag: str | None = None,
    ) -> dict[str, float]:
        today = ledger_business_date()
        start_current = date(today.year, today.month, 1)
        if today.month == 1:
            py, pm = today.year - 1, 12
        else:
            py, pm = today.year, today.month - 1
        dim_prior = monthrange(py, pm)[1]
        end_day_prior = min(today.day, dim_prior)
        start_prior = date(py, pm, 1)
        end_prior = date(py, pm, end_day_prior)
        range_start = min(start_current, start_prior)

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._reporting_currency(session, ledger_id)
            flow_rows = await self._flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                start_bound=range_start,
                end_bound=today,
                tx_type=tx_type,
                respect_ei_exclusion=True,
                tag=tag,
            )

        cur_total = 0.0
        prior_total = 0.0
        for row in flow_rows:
            d: date = row["transaction_date"]
            amt = float(row["amount_base"])
            if start_current <= d <= today:
                cur_total += amt
            if start_prior <= d <= end_prior:
                prior_total += amt

        if tx_type == "expense":
            return {
                "current_mtd_expense": round(cur_total, 2),
                "prior_mtd_expense": round(prior_total, 2),
            }
        return {
            "current_mtd_income": round(cur_total, 2),
            "prior_mtd_income": round(prior_total, 2),
        }

    async def get_expense_mtd_vs_prior_mtd(
        self, tag: str | None = None
    ) -> dict[str, Any]:
        """
        Calendar month-to-date expense vs the same calendar-day span last month.

        Current window: first day of this month … ``today``. Prior window: first day of
        the previous calendar month … the same day-of-month as today, clamped to that
        month's last day (e.g. Mar 31 → Feb 28/29). Same ``_flow_rows`` semantics as
        monthly cash-flow expense (``expense`` + ``respect_ei_exclusion``).
        """
        return await self._flow_mtd_vs_prior_calendar_month(tx_type="expense", tag=tag)

    async def get_income_mtd_vs_prior_mtd(
        self, tag: str | None = None
    ) -> dict[str, Any]:
        """Month-to-date income vs same span in the prior calendar month."""
        return await self._flow_mtd_vs_prior_calendar_month(tx_type="income", tag=tag)

    @staticmethod
    def _legacy_account_gross_native(
        row: TransactionModel, account_uuid: uuid.UUID
    ) -> Decimal:
        """Gross native amount through this account (before FX), matching list/journal semantics."""
        src = row.account_id
        dst = row.counter_account_id
        typ = (row.type or "").lower()
        amt = abs(Decimal(str(row.amount or 0)))
        if amt == 0:
            return Decimal(0)
        if typ == "income":
            return amt if src == account_uuid else Decimal(0)
        if typ == "expense":
            return amt if src == account_uuid else Decimal(0)
        if typ == "transfer":
            total = Decimal(0)
            if src == account_uuid:
                total += amt
            if dst is not None and dst == account_uuid:
                total += amt
            return total
        return Decimal(0)

    async def get_account_activity_series(
        self,
        account_id: str,
        days: int,
        *,
        respect_ei_exclusion: bool = True,
    ) -> dict[str, Any]:
        """
        Daily gross activity (inflows + outflows through the account), converted to ledger reporting currency.

        Uses journal postings when present; otherwise legacy TransactionModel rows without
        journal_entry_id. Aligns with transaction list account attribution.
        """
        days_safe = max(7, min(365, int(days)))
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            reporting_currency = await self._reporting_currency(session, ledger_id)

        try:
            account_uuid = uuid.UUID(str(account_id).strip())
        except ValueError:
            return _empty_account_activity_series(
                str(account_id), reporting_currency, days_safe
            )

        end_d = ledger_business_date()
        start_d = end_d - timedelta(days=days_safe - 1)

        async with session_scope() as session:
            base_currency = await self._reporting_currency(session, ledger_id)
            acc_row = (
                await session.execute(
                    select(AccountModel.id).where(
                        AccountModel.id == account_uuid,
                        AccountModel.ledger_id == ledger_id,
                    )
                )
            ).first()
            if acc_row is None:
                return _empty_account_activity_series(
                    str(account_id), base_currency, days_safe
                )

            daily: dict[date, dict[str, Any]] = defaultdict(
                lambda: {"gross": Decimal(0), "ids": set[str]()}
            )
            rate_cache: dict[tuple[str, str, str], Decimal] = {}

            projection_tx = aliased(TransactionModel)
            posting_stmt = (
                select(
                    JournalEntryModel.id,
                    JournalEntryModel.occurred_at,
                    PostingModel.amount_signed,
                    PostingModel.currency,
                    projection_tx.exclude_from_ei,
                )
                .select_from(PostingModel)
                .join(
                    JournalEntryModel,
                    PostingModel.journal_entry_id == JournalEntryModel.id,
                )
                .outerjoin(
                    projection_tx,
                    projection_tx.journal_entry_id == JournalEntryModel.id,
                )
                .where(
                    PostingModel.account_id == account_uuid,
                    JournalEntryModel.ledger_id == ledger_id,
                    JournalEntryModel.status == "posted",
                    self._date_filter_clause(
                        JournalEntryModel.occurred_at,
                        start_bound=start_d,
                        end_bound=end_d,
                    ),
                )
            )
            posting_rows = (await session.execute(posting_stmt)).all()
            for row in posting_rows:
                if respect_ei_exclusion and bool(
                    getattr(row, "exclude_from_ei", False)
                ):
                    continue
                raw_dt = row.occurred_at
                d = raw_dt.date() if hasattr(raw_dt, "date") else raw_dt
                if not isinstance(d, date):
                    continue
                amount_base = await self._convert_to_base(
                    amount=abs(Decimal(str(row.amount_signed or 0))),
                    currency=row.currency,
                    base_currency=base_currency,
                    as_of=d,
                    session=session,
                    ledger_id=ledger_id,
                    rate_cache=rate_cache,
                )
                key = f"j:{row.id}"
                bucket = daily[d]
                bucket["gross"] += amount_base
                bucket["ids"].add(key)

            legacy_stmt = select(TransactionModel).where(
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.journal_entry_id.is_(None),
                self._date_filter_clause(
                    TransactionModel.date,
                    start_bound=start_d,
                    end_bound=end_d,
                ),
                or_(
                    TransactionModel.account_id == account_uuid,
                    TransactionModel.counter_account_id == account_uuid,
                ),
            )
            legacy_rows = (await session.execute(legacy_stmt)).scalars().all()
            for row in legacy_rows:
                if respect_ei_exclusion and bool(row.exclude_from_ei):
                    continue
                native = self._legacy_account_gross_native(row, account_uuid)
                if native <= 0:
                    continue
                amount_base = await self._convert_to_base(
                    amount=native,
                    currency=row.currency,
                    base_currency=base_currency,
                    as_of=row.date,
                    session=session,
                    ledger_id=ledger_id,
                    rate_cache=rate_cache,
                )
                key = f"t:{row.id}"
                bucket = daily[row.date]
                bucket["gross"] += amount_base
                bucket["ids"].add(key)

            day_points: list[dict[str, Any]] = []
            cur = start_d
            gross_list: list[float] = []
            while cur <= end_d:
                g = float(daily[cur]["gross"]) if cur in daily else 0.0
                c = len(daily[cur]["ids"]) if cur in daily else 0
                day_points.append(
                    {
                        "date": cur.isoformat(),
                        "gross_flow_base": round(g, 2),
                        "transaction_count": c,
                    }
                )
                gross_list.append(g)
                cur += timedelta(days=1)

            total = round(sum(gross_list), 2)
            delta = 0.0
            if len(gross_list) >= 2:
                delta = round(gross_list[-1] - gross_list[-2], 2)

            trend: float | None = None
            if len(gross_list) >= 4:
                mid = len(gross_list) // 2
                first = sum(gross_list[:mid])
                second = sum(gross_list[mid:])
                if first <= 1e-9 and second <= 1e-9:
                    trend = None
                elif first <= 1e-9:
                    trend = 100.0 if second > 0 else None
                else:
                    trend = round(((second - first) / first) * 100, 2)

            return {
                "reporting_currency": base_currency,
                "account_id": str(account_uuid),
                "days": day_points,
                "period_total_gross": total,
                "today_vs_yesterday_delta": delta,
                "half_over_half_trend_pct": trend,
            }

    async def get_category_breakdown(
        self,
        account_type: str = "Expense",
        *,
        scope: FinancialAnalysisScope,
        tag: str | None = None,
    ) -> list[dict[str, Any]]:
        tx_type = "income" if account_type.lower().startswith("rev") else "expense"
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            currency = await self._reporting_currency(session, ledger_id)
            if currency != scope.reporting_currency:
                raise RuntimeError("analysis scope reporting currency changed")
            flow_rows = await self._flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=currency,
                start_bound=scope.window.start_date,
                end_bound=scope.window.end_date,
                tx_type=tx_type,
                respect_ei_exclusion=scope.exclude_from_ei,
                tag=tag,
            )

            grouped: dict[str, dict[str, Any]] = {}
            for row in flow_rows:
                path = str(row.get("category_path") or "Uncategorized")
                if scope.category_view is CategoryView.ROOT:
                    key = str(
                        row.get("root_category_id") or f"path:{path.split(' / ', 1)[0]}"
                    )
                    name = str(row.get("root_category_name") or path.split(" / ", 1)[0])
                    category_id = row.get("root_category_id")
                    output_path = name
                elif scope.category_view is CategoryView.LEAF:
                    key = str(row.get("category_id") or f"path:{path}")
                    name = str(row.get("category_name") or path.rsplit(" / ", 1)[-1])
                    category_id = row.get("category_id")
                    output_path = path
                else:
                    key = str(row.get("category_id") or f"path:{path}")
                    name = path
                    category_id = row.get("category_id")
                    output_path = path
                bucket = grouped.setdefault(
                    key,
                    {
                        "category_id": category_id,
                        "root_category_id": row.get("root_category_id"),
                        "name": name or "Uncategorized",
                        "path": output_path or "Uncategorized",
                        "amount": Decimal("0"),
                        "currency": currency,
                        "category_view": scope.category_view.value,
                    },
                )
                bucket["amount"] += Decimal(str(row["amount_base"]))

            ordered = sorted(
                grouped.values(), key=lambda item: item["amount"], reverse=True
            )
            return [
                {
                    **item,
                    "amount": float(quantize_currency_amount(item["amount"], currency)),
                }
                for item in ordered
            ]

    async def get_expense_category_names(self) -> list[str]:
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            categories = (
                (
                    await session.execute(
                        select(CategoryModel)
                        .where(
                            CategoryModel.ledger_id == ledger_id,
                            CategoryModel.type == "expense",
                        )
                        .order_by(CategoryModel.name.asc())
                    )
                )
                .scalars()
                .all()
            )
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
                (
                    await session.execute(
                        select(func.distinct(CategoryModel.name))
                        .select_from(TransactionModel)
                        .join(
                            CategoryModel,
                            TransactionModel.category_id == CategoryModel.id,
                            isouter=True,
                        )
                        .where(
                            TransactionModel.ledger_id == ledger_id,
                            TransactionModel.type == "expense",
                            CategoryModel.name.is_not(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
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
        category_match: str = "exact",
        category_view: str | None = None,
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
            category_match=category_match,
            category_view=category_view,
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
        category_match: str = "exact",
        category_view: str | None = None,
    ) -> dict[str, Any]:
        return await self._get_flow_by_period(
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
            category_match=category_match,
            category_view=category_view,
            total_key="total_income",
            list_key="sources",
        )

    async def get_budget_category_diagnostics(
        self,
        months: int = 3,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        month_count = max(1, int(months or 3))
        period = f"last_{month_count}_complete_months"
        if as_of is None:
            start_bound, end_bound, period_label = self._resolve_period_bounds(
                period=period,
                start_date=None,
                end_date=None,
            )
        else:
            start_of_as_of_month = date(as_of.year, as_of.month, 1)
            end_bound = start_of_as_of_month - timedelta(days=1)
            start_bound = self._start_of_month(
                self._shift_months(end_bound, month_count - 1)
            )
            period_label = period
        month_labels = self._month_labels(start_bound, end_bound)
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            currency = await self._reporting_currency(session, ledger_id)
            flow_rows = await self._flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=currency,
                start_bound=start_bound,
                end_bound=end_bound,
                tx_type="expense",
                respect_ei_exclusion=True,
            )

            buckets: dict[str, dict[str, Any]] = {}
            if hasattr(session, "execute"):
                root_rows = (
                    (
                        await session.execute(
                            select(CategoryModel).where(
                                CategoryModel.ledger_id == ledger_id,
                                CategoryModel.parent_id.is_(None),
                                CategoryModel.type == "expense",
                                CategoryModel.is_budgetable.is_(True),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                for category in root_rows:
                    category_id = self._uuid_str(category.id)
                    buckets.setdefault(
                        category_id or f"name:{category.name}",
                        {
                            "category_id": category_id,
                            "category": str(category.name),
                            "monthly_amounts": dict.fromkeys(month_labels, 0.0),
                        },
                    )
            for row in flow_rows:
                tx_date = row.get("transaction_date")
                if not isinstance(tx_date, date):
                    continue
                month_key = f"{tx_date.year}-{tx_date.month:02d}"
                path = str(
                    row.get("category_path") or row.get("category") or "Uncategorized"
                )
                root = path.split(" / ", 1)[0].strip() or "Uncategorized"
                root_category_id = self._uuid_str(row.get("root_category_id"))
                bucket = buckets.setdefault(
                    root_category_id or f"name:{root}",
                    {
                        "category_id": root_category_id,
                        "category": root,
                        "monthly_amounts": dict.fromkeys(month_labels, 0.0),
                    },
                )
                bucket["monthly_amounts"][month_key] = float(
                    bucket["monthly_amounts"].get(month_key, 0.0)
                ) + float(row["amount_base"])

            categories = [
                self._budget_category_diagnostic_from_bucket(bucket, month_labels)
                for bucket in buckets.values()
            ]
            categories.sort(key=lambda row: float(row["average"]), reverse=True)
            return {
                "period": period_label,
                "months": month_labels,
                "currency": currency,
                "categories": categories,
            }

    async def get_category_month_matrix(
        self, months: int = 12, *, tag: str | None = None
    ) -> dict[str, Any]:
        """Category x month matrix for the Accounts overview.

        Returns one row per category that has activity in the window (plus every
        ancestor of an active leaf, so the hierarchy is connected). Each cell
        carries both ``income`` and ``expense`` totals in reporting currency, and
        parent rows roll up the totals of their whole subtree. Two additional
        aligned series are returned: ``net_series`` (income - expense per month)
        and ``cash_series`` (current liquid assets walked backwards by net flow,
        mirroring ``monthly_snapshots`` in the quant report).
        """
        months_safe = max(1, int(months or 12))
        today = self._today()
        start_bound = self._start_of_month(self._shift_months(today, months_safe - 1))
        calc_start_bound = self._start_of_month(self._shift_months(today, months_safe))
        month_labels = self._month_labels(start_bound, today)
        calc_month_labels = self._month_labels(calc_start_bound, today)
        previous_month_by_label = {
            label: calc_month_labels[i - 1]
            for i, label in enumerate(calc_month_labels)
            if i > 0
        }

        # Liquid assets anchor for the Cash row (own session; cheap balance pass).
        net_worth = await self.get_net_worth()
        liquid_assets = float(
            (net_worth.get("financial_structure") or {}).get("liquid_assets", 0.0)
        )

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            currency = await self._reporting_currency(session, ledger_id)

            category_rows = (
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
            cat_map: dict[Any, CategoryModel] = {c.id: c for c in category_rows}

            flow_rows = await self._flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=currency,
                start_bound=calc_start_bound,
                end_bound=None,
                tx_type=None,
                tag=tag,
                respect_ei_exclusion=True,
            )

        label_set = set(month_labels)
        calc_label_set = set(calc_month_labels)

        # Per-category DIRECT amounts (not yet rolled up into parents).
        direct: dict[str, dict[str, dict[str, float]]] = {}
        meta: dict[str, dict[str, Any]] = {}
        month_income: dict[str, float] = dict.fromkeys(month_labels, 0.0)
        month_expense: dict[str, float] = dict.fromkeys(month_labels, 0.0)
        calc_month_expense: dict[str, float] = dict.fromkeys(calc_month_labels, 0.0)

        def _ensure_bucket(key: str) -> dict[str, dict[str, float]]:
            bucket = direct.get(key)
            if bucket is None:
                bucket = {
                    "income": dict.fromkeys(calc_month_labels, 0.0),
                    "expense": dict.fromkeys(calc_month_labels, 0.0),
                }
                direct[key] = bucket
            return bucket

        for row in flow_rows:
            tx_date = row.get("transaction_date")
            if not isinstance(tx_date, date):
                continue
            month_key = f"{tx_date.year}-{tx_date.month:02d}"
            if month_key not in calc_label_set:
                continue
            flow_type = row.get("type")
            if flow_type not in ("income", "expense"):
                continue
            amount = float(row.get("amount_base") or 0.0)
            category_id = row.get("category_id")
            if category_id is None:
                key = f"uncat:{flow_type}"
                meta.setdefault(
                    key,
                    {
                        "category_id": None,
                        "category_name": "Uncategorized",
                        "category_path": "Uncategorized",
                        "parent_id": None,
                        "type": flow_type,
                        "icon_key": None,
                        "depth": 0,
                    },
                )
            else:
                key = str(category_id)
            bucket = _ensure_bucket(key)
            bucket[flow_type][month_key] += amount
            if flow_type == "expense":
                calc_month_expense[month_key] += amount
            if month_key in label_set:
                if flow_type == "income":
                    month_income[month_key] += amount
                else:
                    month_expense[month_key] += amount

        # Roll DIRECT amounts up into every ancestor (self included) so each
        # level reflects its subtree total.
        rolled: dict[str, dict[str, dict[str, float]]] = {}

        def _roll_into(key: str, by_type: dict[str, dict[str, float]]) -> None:
            target = rolled.get(key)
            if target is None:
                target = {
                    "income": dict.fromkeys(calc_month_labels, 0.0),
                    "expense": dict.fromkeys(calc_month_labels, 0.0),
                }
                rolled[key] = target
            for flow_type, monthly in by_type.items():
                for month_key, value in monthly.items():
                    target[flow_type][month_key] += value

        for key, by_type in direct.items():
            if key.startswith("uncat:"):
                _roll_into(key, by_type)
                continue
            # Walk self + ancestors via the adjacency-list parent chain.
            try:
                node_id = uuid.UUID(key)
            except (ValueError, AttributeError, TypeError):
                node_id = None
            chain_ids: list[str] = [key]
            visited: set[Any] = set()
            cursor = cat_map.get(node_id) if node_id is not None else None
            if cursor is not None:
                visited.add(cursor.id)
                parent_cursor = cursor.parent_id
                while parent_cursor is not None and parent_cursor not in visited:
                    parent = cat_map.get(parent_cursor)
                    if parent is None:
                        break
                    chain_ids.append(str(parent.id))
                    visited.add(parent.id)
                    parent_cursor = parent.parent_id
            for ancestor_key in chain_ids:
                _roll_into(ancestor_key, by_type)
                self._ensure_category_meta(ancestor_key, meta, cat_map)

        rows: list[dict[str, Any]] = []
        for key, totals in rolled.items():
            row_meta = meta.get(key)
            if row_meta is None:
                self._ensure_category_meta(key, meta, cat_map)
                row_meta = meta.get(key)
            if row_meta is None:
                continue
            if not any(
                totals["income"].get(label, 0.0) or totals["expense"].get(label, 0.0)
                for label in month_labels
            ):
                continue
            monthly_cells = []
            for label in month_labels:
                expense_value = float(totals["expense"].get(label, 0.0))
                previous_label = previous_month_by_label.get(label)
                previous_expense = (
                    float(totals["expense"].get(previous_label, 0.0))
                    if previous_label is not None
                    else 0.0
                )
                expense_delta = expense_value - previous_expense
                expense_mom_pct = (
                    round((expense_delta / previous_expense) * 100, 2)
                    if row_meta.get("type") == "expense" and previous_expense > 0
                    else None
                )
                monthly_cells.append(
                    {
                        "period": label,
                        "income": round(totals["income"].get(label, 0.0), 2),
                        "expense": round(expense_value, 2),
                        "expense_mom_pct": expense_mom_pct,
                    }
                )
            rows.append({**row_meta, "monthly": monthly_cells})

        rows.sort(
            key=lambda r: (
                0 if r["type"] == "income" else 1,
                str(r.get("category_path") or ""),
            )
        )

        net_series = [
            round(month_income.get(label, 0.0) - month_expense.get(label, 0.0), 2)
            for label in month_labels
        ]
        expense_mom_pct_series: list[float | None] = []
        for label in month_labels:
            expense_value = calc_month_expense.get(label, 0.0)
            previous_label = previous_month_by_label.get(label)
            previous_expense = (
                calc_month_expense.get(previous_label, 0.0)
                if previous_label is not None
                else 0.0
            )
            expense_mom_pct_series.append(
                round(((expense_value - previous_expense) / previous_expense) * 100, 2)
                if previous_expense > 0
                else None
            )
        cash_series_by_month: dict[str, float] = {}
        running = liquid_assets
        for label in reversed(month_labels):
            cash_series_by_month[label] = round(running, 2)
            running -= month_income.get(label, 0.0) - month_expense.get(label, 0.0)
        cash_series = [cash_series_by_month[label] for label in month_labels]

        stable_runway_series: list[float | None] = []
        for i, label in enumerate(month_labels):
            win_labels = month_labels[: i + 1]
            active_labels = [
                month
                for month in win_labels
                if month_income.get(month, 0.0) or month_expense.get(month, 0.0)
            ]
            n = len(active_labels) or 1
            avg_net = (
                sum(
                    month_income.get(month, 0.0) - month_expense.get(month, 0.0)
                    for month in active_labels
                )
                / n
            )
            stable_runway_series.append(
                round(max(cash_series_by_month[label], 0.0) / abs(avg_net), 2)
                if avg_net < 0
                else None
            )

        # Trailing-window burn + runway, aligned to the deep-scan / KPI口径:
        #   burn  = mean over the window of per-month max(expense - income, 0)
        #           (floor each month at 0 first, THEN average — same as
        #           ``calculate_burn_stats([max(-net, 0) ...])``).
        #   gross runway = cash / trailing avg expense  (== liquidity_coverage_months)
        #   net   runway = cash / trailing avg net burn (== survival_runway口径)
        # Runway entries are ``None`` when there is no consumption (never depletes).
        window = self._CATEGORY_MATRIX_RUNWAY_WINDOW
        burn_series: list[float] = []
        gross_runway_series: list[float | None] = []
        net_runway_series: list[float | None] = []
        for i, label in enumerate(month_labels):
            win_labels = month_labels[max(0, i - window + 1) : i + 1]
            n = len(win_labels) or 1
            avg_expense = sum(month_expense.get(m, 0.0) for m in win_labels) / n
            avg_burn = (
                sum(
                    max(month_expense.get(m, 0.0) - month_income.get(m, 0.0), 0.0)
                    for m in win_labels
                )
                / n
            )
            cash_i = cash_series_by_month[label]
            burn_series.append(round(avg_burn, 2))
            gross_runway_series.append(
                round(max(cash_i, 0.0) / avg_expense, 2) if avg_expense > 0 else None
            )
            net_runway_series.append(
                round(max(cash_i, 0.0) / avg_burn, 2) if avg_burn > 0 else None
            )

        return {
            "months": month_labels,
            "currency": currency,
            "cash_series": cash_series,
            "net_series": net_series,
            "burn_series": burn_series,
            "expense_mom_pct_series": expense_mom_pct_series,
            "gross_runway_series": gross_runway_series,
            "net_runway_series": net_runway_series,
            "stable_runway_series": stable_runway_series,
            "rows": rows,
        }

    def _ensure_category_meta(
        self,
        key: str,
        meta: dict[str, dict[str, Any]],
        cat_map: dict[Any, CategoryModel],
    ) -> None:
        """Populate ``meta[key]`` from the eager-loaded category map if missing."""
        if key in meta:
            return
        try:
            node_id = uuid.UUID(key)
        except (ValueError, AttributeError, TypeError):
            return
        category = cat_map.get(node_id)
        if category is None:
            return
        path = self._category_path_from_map(category, cat_map)
        meta[key] = {
            "category_id": str(category.id),
            "category_name": category.name,
            "category_path": path,
            "parent_id": str(category.parent_id)
            if category.parent_id is not None
            else None,
            "type": (category.type or "expense").lower(),
            "icon_key": category.icon_key,
            "depth": max(0, path.count(" / ")),
        }

    async def get_balance_summary(
        self, include_breakdown: bool = False
    ) -> dict[str, Any]:
        net_worth = await self.get_net_worth()
        reporting_currency = net_worth.get("reporting_currency")
        if not reporting_currency:
            raise RuntimeError("net worth reporting currency is missing")
        result = {
            "total_assets": net_worth.get("total_assets", 0.0),
            "total_liabilities": net_worth.get("total_liabilities", 0.0),
            "net_worth": net_worth.get("net_worth", 0.0),
            "liquid_assets": (net_worth.get("financial_structure") or {}).get(
                "liquid_assets", 0.0
            ),
            "currency": reporting_currency,
        }
        if include_breakdown:
            result["assets_breakdown"] = net_worth.get("assets_breakdown", [])
            result["financial_structure"] = net_worth.get("financial_structure", {})
        return result

    async def _resolve_category_filter_ids(
        self,
        *,
        session,
        ledger_id,
        category_id: str | None,
        include_descendants: bool = True,
    ) -> set[Any] | None:
        """Resolve a category filter to matching category ids (optional subtree)."""
        if not category_id:
            return None
        root_uuid = self._coerce_uuid(category_id)
        if root_uuid is None:
            return None
        ids: set[Any] = {root_uuid}
        if not include_descendants:
            return ids
        rows = (
            await session.execute(
                select(CategoryModel.id, CategoryModel.parent_id).where(
                    CategoryModel.ledger_id == ledger_id
                )
            )
        ).all()
        children_by_parent: dict[Any, list[Any]] = {}
        for child_id, parent_id in rows:
            if parent_id is not None:
                children_by_parent.setdefault(parent_id, []).append(child_id)
        stack = [root_uuid]
        while stack:
            current = stack.pop()
            for child in children_by_parent.get(current, []):
                if child not in ids:
                    ids.add(child)
                    stack.append(child)
        return ids

    async def _resolve_category_filters_ids(
        self,
        *,
        session,
        ledger_id,
        category_id: str | list[str] | None,
        include_descendants: bool = True,
    ) -> set[Any] | None:
        roots = _normalize_filter_values(category_id)
        if not roots:
            return None
        resolved: set[Any] = set()
        for root in roots:
            root_ids = await self._resolve_category_filter_ids(
                session=session,
                ledger_id=ledger_id,
                category_id=root,
                include_descendants=include_descendants,
            )
            if root_ids:
                resolved.update(root_ids)
        return resolved

    async def get_transaction_summary(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
        tag: str | list[str] | None = None,
        category_id: str | list[str] | None = None,
        include_descendants: bool = True,
        tag_operator: Literal["any", "not"] = "any",
        category_operator: Literal["any", "not"] = "any",
    ) -> dict[str, float | int | str]:
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._reporting_currency(session, ledger_id)
            category_ids = await self._resolve_category_filters_ids(
                session=session,
                ledger_id=ledger_id,
                category_id=category_id,
                include_descendants=include_descendants,
            )
            flow_rows = await self._flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                start_bound=start_date,
                end_bound=end_date,
                tx_type=None,
                tag=tag,
                tag_operator=tag_operator,
                respect_ei_exclusion=True,
            )
            if category_ids is not None:
                allowed = {str(cid) for cid in category_ids}
                flow_rows = [
                    row
                    for row in flow_rows
                    if (
                        row.get("category_id") is not None
                        and str(row["category_id"]) in allowed
                    )
                    == (category_operator == "any")
                ]
            entries_stmt = select(func.count(TransactionModel.id)).where(
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.exclude_from_ei.is_(False),
                self._date_filter_clause(
                    TransactionModel.date,
                    start_bound=start_date,
                    end_bound=end_date,
                ),
            )
            if category_ids is not None:
                category_predicate = TransactionModel.category_id.in_(category_ids)
                entries_stmt = entries_stmt.where(
                    category_predicate
                    if category_operator == "any"
                    else or_(
                        TransactionModel.category_id.is_(None), ~category_predicate
                    )
                )
            tag_predicates: list[Any] = []
            for selected_tag in _normalize_filter_values(tag):
                if selected_tag.casefold() == TAG_QUERY_UNTAGGED.casefold():
                    has_canonical = or_(
                        *[
                            TransactionModel.tags.contains([label])
                            for label in CANONICAL_LEDGER_TAGS
                        ]
                    )
                    tag_predicates.append(~has_canonical)
                    continue
                lit_list = list(business_tag_literals_for_filter(selected_tag))
                if lit_list:
                    tag_predicates.append(
                        or_(
                            *[TransactionModel.tags.contains([lit]) for lit in lit_list]
                        )
                    )
            if tag_predicates:
                tag_predicate = or_(*tag_predicates)
                entries_stmt = entries_stmt.where(
                    tag_predicate if tag_operator == "any" else ~tag_predicate
                )
            entries = await session.scalar(entries_stmt)

            income = round(
                sum(row["amount_base"] for row in flow_rows if row["type"] == "income"),
                2,
            )
            expense = round(
                sum(
                    row["amount_base"] for row in flow_rows if row["type"] == "expense"
                ),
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
            base_currency = await self._reporting_currency(session, ledger_id)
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
                        "category_icon_key": row.get("category_icon_key"),
                        "amount": 0.0,
                        "entries": 0,
                    },
                )
                if bucket.get("category_icon_key") is None and row.get(
                    "category_icon_key"
                ):
                    bucket["category_icon_key"] = row["category_icon_key"]
                bucket["amount"] = float(bucket["amount"]) + float(row["amount_base"])
                bucket["entries"] = int(bucket["entries"]) + 1

            items = [
                {
                    "category": str(values["category"]),
                    "category_id": values["category_id"],
                    "category_name": str(values["category_name"]),
                    "category_path": str(values["category_path"]),
                    "category_icon_key": values.get("category_icon_key"),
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
        category_match: str,
        category_view: str | None,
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
            currency = await self._reporting_currency(session, ledger_id)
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
            exclude_set = (
                {c.lower() for c in exclude_categories} if exclude_categories else None
            )
            for row in flow_rows:
                amount_value = float(row["amount_base"])
                category_name = str(
                    row.get("category_path") or row["category"] or "Uncategorized"
                )
                category_lower = category_name.lower()

                if include_set is not None and not self._category_filter_matches(
                    category_lower=category_lower,
                    filters=include_set,
                    match_mode=category_match,
                ):
                    continue
                if exclude_set is not None and self._category_filter_matches(
                    category_lower=category_lower,
                    filters=exclude_set,
                    match_mode=category_match,
                ):
                    continue
                if min_amount is not None and amount_value < min_amount:
                    continue
                if max_amount is not None and amount_value > max_amount:
                    continue
                filtered.append((row, amount_value, category_name))

            normalized_group_by = (group_by or "category").lower()
            normalized_category_view = CategoryView(
                category_view
                or (
                    CategoryView.ROOT.value
                    if normalized_group_by == "category"
                    and (category_match or "exact").lower() == "root"
                    else CategoryView.FULL_PATH.value
                )
            )
            grouped: dict[str, float] = defaultdict(float)
            category_records: dict[str, dict[str, Any]] = {}
            for row, amount_value, category_name in filtered:
                if normalized_group_by == "category":
                    path = str(row.get("category_path") or category_name)
                    if normalized_category_view is CategoryView.ROOT:
                        category_id = row.get("root_category_id")
                        root_category_id = category_id
                        name = str(
                            row.get("root_category_name") or path.split(" / ", 1)[0]
                        )
                        output_path = name
                    elif normalized_category_view is CategoryView.LEAF:
                        category_id = row.get("category_id")
                        root_category_id = row.get("root_category_id")
                        name = str(
                            row.get("category_name") or path.rsplit(" / ", 1)[-1]
                        )
                        output_path = path
                    else:
                        category_id = row.get("category_id")
                        root_category_id = row.get("root_category_id")
                        name = path
                        output_path = path
                    key = str(category_id or f"path:{output_path}")
                    category_records.setdefault(
                        key,
                        {
                            "category_id": (
                                str(category_id) if category_id is not None else None
                            ),
                            "root_category_id": (
                                str(root_category_id)
                                if root_category_id is not None
                                else None
                            ),
                            "name": name or "Uncategorized",
                            "path": output_path or "Uncategorized",
                            "currency": currency,
                            "category_view": normalized_category_view.value,
                        },
                    )
                else:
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
                        "percentage": round(
                            (value / total_value * 100) if total_value > 0 else 0.0, 2
                        ),
                    }
                    for key, value in sorted_items
                ]
                trend.sort(key=lambda x: x["period"])
                list_items: list[dict[str, Any]] = []
            else:
                trend = []
                cap = len(sorted_items) if top_n <= 0 else max(0, top_n)
                list_items = []
                for key, value in sorted_items[:cap]:
                    category_record = category_records.get(key, {"name": key})
                    list_items.append(
                        {
                            **category_record,
                            "amount": round(value, 2),
                            "percentage": round(
                                (value / total_value * 100) if total_value > 0 else 0.0,
                                2,
                            ),
                        }
                    )

            published_total = Decimal(str(round(total_value, 2)))
            result: dict[str, Any] = {
                "period": period_label,
                "start_date": (
                    start_bound.isoformat() if start_bound is not None else None
                ),
                "end_date": end_bound.isoformat() if end_bound is not None else None,
                total_key: float(published_total),
                list_key: list_items,
                "currency": currency,
                "filters": {
                    "categories": categories,
                    "exclude_categories": exclude_categories,
                    "min_amount": min_amount,
                    "max_amount": max_amount,
                    "group_by": group_by,
                    "sort_by": sort_by,
                    "category_match": category_match,
                    "category_view": normalized_category_view.value,
                    "exclude_from_ei": True,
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
                        category_match=category_match,
                    )
                published_prev_total = Decimal(str(round(prev_total, 2)))
                published_change_amount = published_total - published_prev_total
                published_change_pct = (
                    (
                        published_change_amount / published_prev_total * Decimal("100")
                    ).quantize(Decimal("0.01"))
                    if published_prev_total > 0
                    else Decimal("0.00")
                )
                result["comparison"] = {
                    "compare_to": compare_to,
                    "current_start_date": (
                        start_bound.isoformat() if start_bound is not None else None
                    ),
                    "current_end_date": (
                        end_bound.isoformat() if end_bound is not None else None
                    ),
                    "previous_start_date": (
                        prev_start.isoformat() if prev_start is not None else None
                    ),
                    "previous_end_date": (
                        prev_end.isoformat() if prev_end is not None else None
                    ),
                    "prev_total": float(published_prev_total),
                    "change_pct": float(published_change_pct),
                    "change_amount": float(published_change_amount),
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
        category_match: str = "exact",
    ) -> float:
        base_currency = await self._reporting_currency(session, ledger_id)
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
            cat = str(
                row.get("category_path") or row["category"] or "Uncategorized"
            ).lower()
            if categories is not None and not self._category_filter_matches(
                category_lower=cat,
                filters=categories,
                match_mode=category_match,
            ):
                continue
            if exclude_categories is not None and self._category_filter_matches(
                category_lower=cat,
                filters=exclude_categories,
                match_mode=category_match,
            ):
                continue
            total += float(row["amount_base"])
        return total

    def _today(self) -> date:
        return ledger_business_date()

    def _category_filter_matches(
        self,
        *,
        category_lower: str,
        filters: set[str],
        match_mode: str,
    ) -> bool:
        if category_lower in filters:
            return True
        if (match_mode or "exact").lower() != "root":
            return False
        return any(category_lower.startswith(f"{item} / ") for item in filters)

    def _month_labels(
        self,
        start_bound: date | None,
        end_bound: date | None,
    ) -> list[str]:
        if start_bound is None or end_bound is None:
            return []
        labels: list[str] = []
        cursor = date(start_bound.year, start_bound.month, 1)
        end_month = date(end_bound.year, end_bound.month, 1)
        while cursor <= end_month:
            labels.append(f"{cursor.year}-{cursor.month:02d}")
            if cursor.month == 12:
                cursor = date(cursor.year + 1, 1, 1)
            else:
                cursor = date(cursor.year, cursor.month + 1, 1)
        return labels

    def _budget_category_diagnostic_from_bucket(
        self,
        bucket: dict[str, Any],
        month_labels: list[str],
    ) -> dict[str, Any]:
        amounts = [
            round(float(bucket["monthly_amounts"].get(label, 0.0)), 2)
            for label in month_labels
        ]
        count = len(amounts) or 1
        average = sum(amounts) / count
        max_amount = max(amounts) if amounts else 0.0
        active_months = sum(1 for amount in amounts if amount > 0)
        zero_months = sum(1 for amount in amounts if amount == 0)
        variance = sum((amount - average) ** 2 for amount in amounts) / count
        std_dev = variance**0.5
        p75_amount = self._percentile(amounts, 0.75)
        p90_amount = self._percentile(amounts, 0.9)
        p95_amount = self._percentile(amounts, 0.95)
        anomaly_cutoff = average + (2 * std_dev)
        positive_amounts = [amount for amount in amounts if amount > 0]
        is_fixed_candidate = bool(
            positive_amounts
            and len(positive_amounts) == len(amounts)
            and len(set(positive_amounts)) == 1
        )
        is_sparse = active_months <= 1
        if is_fixed_candidate:
            category_type = "fixed_candidate"
            classification_basis = "same_amount_each_complete_month"
            requires_user_confirmation = True
        elif is_sparse:
            category_type = "sparse_observed"
            classification_basis = "one_or_fewer_active_months"
            requires_user_confirmation = True
        else:
            category_type = "variable_observed"
            classification_basis = "varies_across_complete_months"
            requires_user_confirmation = False
        return {
            "category_id": bucket.get("category_id"),
            "category": bucket["category"],
            "category_type": category_type,
            "classification_basis": classification_basis,
            "requires_user_confirmation": requires_user_confirmation,
            "monthly_amounts": {
                label: round(float(bucket["monthly_amounts"].get(label, 0.0)), 2)
                for label in month_labels
            },
            "average": round(average, 2),
            "median": round(float(median(amounts)) if amounts else 0.0, 2),
            "max": round(max_amount, 2),
            "standard_deviation": round(std_dev, 2),
            "variance": round(variance, 2),
            "p75": round(p75_amount, 2),
            "p90": round(p90_amount, 2),
            "p95": round(p95_amount, 2),
            "reserve_hint": round(max(0.0, p90_amount - p75_amount), 2),
            "active_months": active_months,
            "zero_months": zero_months,
            "coefficient_of_variation": round(std_dev / average, 4)
            if average > 0
            else 0.0,
            "anomaly_months": [
                label
                for label, amount in zip(month_labels, amounts, strict=False)
                if amount > 0 and amount > anomaly_cutoff
            ],
            "sparse": is_sparse,
        }

    @staticmethod
    def _percentile(values: list[float], pct: float) -> float:
        if not values:
            return 0.0
        if len(values) == 1:
            return values[0]
        ordered = sorted(values)
        rank = (len(ordered) - 1) * pct
        lower = int(rank)
        upper = min(lower + 1, len(ordered) - 1)
        weight = rank - lower
        return ordered[lower] * (1 - weight) + ordered[upper] * weight

    def _resolve_period_bounds(
        self,
        *,
        period: str,
        start_date: str | None,
        end_date: str | None,
    ) -> tuple[date | None, date | None, str]:
        if start_date and end_date:
            return (
                date.fromisoformat(start_date),
                date.fromisoformat(end_date),
                f"{start_date}_to_{end_date}",
            )
        if start_date:
            return date.fromisoformat(start_date), None, f"from_{start_date}"
        if end_date:
            return None, date.fromisoformat(end_date), f"until_{end_date}"

        today = self._today()
        normalized = (period or "last_month").strip().lower()
        if normalized == "all_time":
            return None, None, "all_time"
        period_parts = normalized.split("_")
        if (
            len(period_parts) == 3
            and period_parts[0] == "last"
            and period_parts[2] == "months"
        ):
            try:
                month_count = int(period_parts[1])
            except ValueError:
                month_count = 0
            if month_count > 0:
                window = CashFlowWindow.resolve(
                    mode=CashFlowWindowMode.TRAILING_MONTHS,
                    months=month_count,
                    as_of=today,
                )
                return (
                    window.start_date,
                    window.end_date,
                    f"last_{month_count}_months",
                )
        if (
            len(period_parts) == 4
            and period_parts[0] == "last"
            and period_parts[2:] == ["complete", "months"]
        ):
            try:
                month_count = int(period_parts[1])
            except ValueError:
                month_count = 0
            if month_count > 0:
                window = CashFlowWindow.resolve(
                    mode=CashFlowWindowMode.COMPLETE_MONTHS,
                    months=month_count,
                    as_of=today,
                )
                return (
                    window.start_date,
                    window.end_date,
                    f"last_{month_count}_complete_months",
                )
        if normalized == "ytd":
            return date(today.year, 1, 1), today, "ytd"
        if normalized == "this_month":
            start = date(today.year, today.month, 1)
            return start, today, "this_month"
        if normalized == "last_year":
            start = self._start_of_month(self._shift_months(today, 11))
            return start, today, "last_year"
        if normalized == "last_month":
            start_of_this_month = date(today.year, today.month, 1)
            last_day_prev_month = start_of_this_month - timedelta(days=1)
            start_prev_month = date(
                last_day_prev_month.year,
                last_day_prev_month.month,
                1,
            )
            return start_prev_month, last_day_prev_month, "last_month"
        raise ValueError(
            "Unsupported period token. Use last_month, this_month, ytd, "
            "last_<N>_months, last_<N>_complete_months, last_year, all_time, "
            "or provide start_date/end_date."
        )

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

    def _category_snapshot_from_map(
        self,
        *,
        category_id,
        fallback_name: str,
        cat_map: dict[Any, CategoryModel],
        cache: dict[tuple[str | None, str], dict[str, Any]],
    ) -> dict[str, Any]:
        """In-memory variant of ``_category_snapshot`` — resolves category id +
        full path against an eager-loaded ``cat_map`` without touching the DB.

        Used by ``_flow_rows`` to avoid the N+1 round-trip pattern where each
        transaction/posting would trigger ``session.get()`` + recursive
        parent fetches over a high-RTT (~200ms) Supabase link.
        """
        cache_key = (self._uuid_str(category_id), str(fallback_name))
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        label = str(fallback_name or "Uncategorized")
        if category_id is None:
            snapshot = {
                "id": None,
                "root_id": None,
                "root_name": label,
                "name": label,
                "path": label,
                "icon_key": None,
            }
            cache[cache_key] = snapshot
            return snapshot

        category = cat_map.get(category_id)
        if category is None:
            snapshot = {
                "id": self._uuid_str(category_id),
                "root_id": self._uuid_str(category_id),
                "root_name": label,
                "name": label,
                "path": label,
                "icon_key": None,
            }
            cache[cache_key] = snapshot
            return snapshot

        root = category
        visited: set[Any] = set()
        while root.parent_id is not None and root.parent_id not in visited:
            visited.add(root.id)
            parent = cat_map.get(root.parent_id)
            if parent is None:
                break
            root = parent

        snapshot = {
            "id": self._uuid_str(category.id),
            "root_id": self._uuid_str(root.id),
            "root_name": root.name,
            "name": category.name,
            "path": self._category_path_from_map(category, cat_map),
            "icon_key": category.icon_key,
        }
        cache[cache_key] = snapshot
        return snapshot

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
            snapshot = {"id": None, "name": label, "path": label, "icon_key": None}
            cache[cache_key] = snapshot
            return snapshot

        if not hasattr(session, "get"):
            snapshot = {
                "id": self._uuid_str(category_id),
                "name": label,
                "path": label,
                "icon_key": None,
            }
            cache[cache_key] = snapshot
            return snapshot

        category = await session.get(CategoryModel, category_id)
        if category is None:
            snapshot = {
                "id": self._uuid_str(category_id),
                "name": label,
                "path": label,
                "icon_key": None,
            }
            cache[cache_key] = snapshot
            return snapshot

        snapshot = {
            "id": self._uuid_str(category.id),
            "name": category.name,
            "path": await self._category_path(session, category),
            "icon_key": category.icon_key,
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

    def _sort_grouped_items(
        self, *, grouped: dict[str, float], sort_by: str
    ) -> list[tuple[str, float]]:
        mode = (sort_by or "amount").lower()
        if mode == "name":
            return sorted(grouped.items(), key=lambda item: item[0])
        return sorted(grouped.items(), key=lambda item: item[1], reverse=True)

    def _date_filter_clause(
        self, date_column, *, start_bound: date | None, end_bound: date | None
    ):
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
        liquidity_coverage_months: float | None,
        debt_quality_score: float,
        mortgage_debt: float,
        total_liabilities: float,
    ) -> list[str]:
        tags: list[str] = []
        if liquidity_coverage_months is not None:
            if liquidity_coverage_months >= 12:
                tags.append("High_Liquidity")
            elif liquidity_coverage_months >= 6:
                tags.append("Adequate_Liquidity")
            else:
                tags.append("Low_Liquidity")

        if total_liabilities <= 0:
            tags.append("Debt_Free")
        else:
            mortgage_ratio = (
                (mortgage_debt / total_liabilities) if total_liabilities > 0 else 0.0
            )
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
