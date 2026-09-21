"""
Ledger analytics repository on PostgreSQL ledger.
"""

from __future__ import annotations

import uuid
from calendar import monthrange
from collections import defaultdict
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import and_, func, or_, select

from vestry.application.services.installment_policy import (
    persisted_installment_schedule,
    scheduled_installment_amount,
)
from vestry.domain.financial_metrics import (
    LiquidityCoverage,
    MetricAvailability,
    calculate_survival_runway,
)
from vestry.ledger.account_classification import is_liquid_asset
from vestry.ledger.account_visibility import (
    account_lifetime_visible_as_of,
    user_or_active_goal_funding_account,
    user_or_goal_funding_account_visible_as_of,
)
from vestry.ledger.analysis_scope import CategoryView, FinancialAnalysisScope
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.cashflow_windows import (
    CalendarMonthComparisonWindow,
    CashFlowWindow,
    CashFlowWindowMode,
)
from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    CreditCardStatementModel,
    CurrentTransactionModel,
    GoalDefinitionRevisionModel,
    GoalFactorRuleModel,
    GoalModel,
    InstallmentModel,
    SubscriptionModel,
)
from vestry.ledger.reporting_context import load_reporting_currency
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.series_granularity import (
    financial_flow_ranges,
    resolve_series_granularity,
)
from vestry.ledger.services.account_balance import (
    compute_account_balance_series,
    compute_account_balances,
)
from vestry.ledger.services.installment_exposure import (
    load_active_installment_exposures,
    load_installment_exposure_series,
)
from vestry.ledger.services.posted_flow import load_posted_flows
from vestry.ledger.subscription_recurrence import project_occurrences
from vestry.ledger.subscription_schedule_store import (
    load_subscription_schedule_state,
)
from vestry.ledger.tag_query import (
    TAG_QUERY_UNTAGGED,
    extract_business_tag_from_stored,
    row_matches_business_tag_filter,
)
from vestry.market.tools import MarketDataProvider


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


def _quantized_money_float(
    value: Decimal | int | float | str,
    currency: str,
) -> float:
    """Publish reporting-currency money at that currency's ISO quantum."""

    return float(quantize_currency_amount(Decimal(str(value)), currency))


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

    User-facing balance-sheet totals should therefore classify positive
    liability balances as assets, not as liabilities.
    """
    zero = Decimal("0")
    normalized_type = (account_type or "").lower()

    if normalized_type == "asset":
        return (balance, zero) if balance >= 0 else (zero, abs(balance))

    if normalized_type in {"liability", "credit_card"}:
        return (balance, zero) if balance > 0 else (zero, abs(balance))

    return zero, zero


def _net_worth_account_visible_as_of(
    account: AccountModel,
    *,
    as_of: date | None,
) -> bool:
    """Canonical real/system account lifetime rule for balance-sheet reads."""

    return account_lifetime_visible_as_of(account, as_of=as_of)


class LedgerAnalyticsRepository(LedgerRepositoryBase):
    """
    SQL analytics API for Quant and pipeline services.
    """

    # Trailing window (months) for the Accounts-matrix burn/runway series,
    # matching the deep-scan default cash-flow window so the per-month numbers
    # stay consistent with the KPI cards / Quant page.
    _CATEGORY_MATRIX_RUNWAY_WINDOW = 3

    def __init__(
        self,
        ledger_id: str | None = None,
        *,
        market_data_provider: MarketDataProvider,
        owner_user_id: str | None = None,
    ) -> None:
        super().__init__(ledger_id=ledger_id, owner_user_id=owner_user_id)
        self._fx_service = LedgerFxService(
            market_data_provider=market_data_provider,
            ledger_id=ledger_id,
            owner_user_id=owner_user_id,
        )

    @property
    def owner_user_id(self) -> str | None:
        """Return the actor identity captured by this repository."""

        return self._owner_user_id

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
        return await load_reporting_currency(session, ledger_id)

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
        """Convert posted/projection money through the summaries FX path."""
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

    async def load_posted_flow_rows(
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
        account_id: str | None = None,
    ) -> list[dict[str, Any]]:
        normalized_tags = _normalize_filter_values(tag)
        rate_cache: dict[tuple[str, str, str], Decimal] = {}
        category_cache: dict[tuple[str | None, str], dict[str, Any]] = {}
        category_rows = (
            (
                await session.execute(
                    select(CategoryModel).where(CategoryModel.ledger_id == ledger_id)
                )
            )
            .scalars()
            .all()
        )
        category_map: dict[Any, CategoryModel] = {
            category.id: category for category in category_rows
        }
        flows = await load_posted_flows(
            session=session,
            ledger_id=ledger_id,
            start_date=start_bound,
            end_date=end_bound,
            **({"account_id": uuid.UUID(account_id)} if account_id else {}),
        )

        rows: list[dict[str, Any]] = []
        for flow in flows:
            if flow.flow_type is None:
                continue
            if tx_type is not None and flow.flow_type != tx_type:
                continue
            tags = list(flow.tags)
            if normalized_tags:
                matches_tag = _tags_match_any_filter(tags, normalized_tags)
                if (tag_operator == "any" and not matches_tag) or (
                    tag_operator == "not" and matches_tag
                ):
                    continue
            if respect_budget_exclusion and flow.exclude_from_budget:
                continue
            if respect_ei_exclusion and flow.exclude_from_ei:
                continue

            amount_base = await self._convert_to_base(
                amount=abs(flow.amount_signed),
                currency=flow.currency,
                base_currency=base_currency,
                as_of=flow.occurred_at,
                session=session,
                ledger_id=ledger_id,
                rate_cache=rate_cache,
            )
            category_snapshot = self._category_snapshot_from_map(
                category_id=flow.category_id,
                fallback_name="Uncategorized",
                cat_map=category_map,
                cache=category_cache,
            )
            rows.append(
                {
                    "id": self._uuid_str(flow.transaction_id),
                    "journal_entry_id": self._uuid_str(flow.journal_entry_id),
                    "transaction_date": flow.occurred_at,
                    "description": flow.description,
                    "category_id": category_snapshot["id"],
                    "root_category_id": category_snapshot["root_id"],
                    "root_category_name": category_snapshot["root_name"],
                    "category_name": category_snapshot["name"],
                    "category_path": category_snapshot["path"],
                    "category": category_snapshot["path"],
                    "category_icon_key": category_snapshot.get("icon_key"),
                    "type": flow.flow_type,
                    "amount_base": amount_base,
                    "tags": tags,
                    "exclude_from_budget": flow.exclude_from_budget,
                    "exclude_from_ei": flow.exclude_from_ei,
                }
            )
        return rows

    async def get_net_worth(
        self,
        avg_monthly_expense: float | None = None,
        *,
        as_of: date | None = None,
        exact: bool = False,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._reporting_currency(session, ledger_id)
            position_date = as_of or ledger_business_date()

            stmt = select(AccountModel).where(
                AccountModel.ledger_id == ledger_id,
                (
                    user_or_active_goal_funding_account()
                    if as_of is None
                    else user_or_goal_funding_account_visible_as_of(as_of)
                ),
            )
            accounts = [
                account
                for account in (await session.execute(stmt)).scalars().all()
                if _net_worth_account_visible_as_of(account, as_of=as_of)
            ]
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
            cash_assets = Decimal("0")
            debt_classification_complete = True
            breakdown: list[dict[str, Any]] = []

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
                            "account_id": str(account.id),
                            "name": breakdown_name,
                            "value": asset_amount,
                            "allocation": 0.0,
                        }
                    )
                    if account_type == "asset" and is_liquid_asset(
                        account.liquidity_class
                    ):
                        liquid_assets += asset_amount
                        if account.liquidity_class == "cash":
                            cash_assets += asset_amount

                if liability_amount > 0:
                    total_liabilities += liability_amount
                    if account_type == "liability":
                        if account.debt_class == "unclassified":
                            debt_classification_complete = False
                        elif account.debt_class == "mortgage":
                            mortgage_debt += liability_amount
                        else:
                            other_debt += liability_amount
                    else:
                        other_debt += liability_amount

            installment_exposures = await load_active_installment_exposures(
                session=session,
                ledger_id=ledger_id,
                account_ids={
                    account.id for account in accounts if account.include_in_net_worth
                },
                as_of=as_of,
            )
            for exposure in installment_exposures:
                amount_base = await self._convert_to_base(
                    amount=exposure.contractual_remaining_amount,
                    currency=exposure.currency,
                    base_currency=base_currency,
                    as_of=position_date,
                    session=session,
                    ledger_id=ledger_id,
                    rate_cache=rate_cache,
                )
                total_liabilities += amount_base
                other_debt += amount_base
                installment_commitments += amount_base

            published_total_assets = quantize_currency_amount(
                total_assets, base_currency
            )
            published_total_liabilities = quantize_currency_amount(
                total_liabilities, base_currency
            )
            published_net_worth = quantize_currency_amount(
                total_assets - total_liabilities, base_currency
            )
            if total_assets > 0:
                for item in breakdown:
                    exact_value = Decimal(str(item["value"]))
                    item["allocation"] = float(exact_value / total_assets)
                    item["value"] = _quantized_money_float(
                        exact_value,
                        base_currency,
                    )
            breakdown.sort(key=lambda x: x["value"], reverse=True)

            liquidity_coverage = LiquidityCoverage.calculate(
                liquid_assets=liquid_assets,
                average_monthly_expense=avg_monthly_expense,
            )
            liquidity_coverage_payload = liquidity_coverage.to_dict()
            if not exact:
                liquidity_coverage_payload["liquid_assets"] = (
                    _quantized_money_float(liquid_assets, base_currency)
                )
                if liquidity_coverage.average_monthly_expense is not None:
                    liquidity_coverage_payload["average_monthly_expense"] = (
                        _quantized_money_float(
                            liquidity_coverage.average_monthly_expense,
                            base_currency,
                        )
                    )

            financial_structure = {
                "liquidity_coverage": liquidity_coverage_payload,
                "mortgage_debt": (
                    None
                    if not debt_classification_complete
                    else (
                        mortgage_debt
                        if exact
                        else _quantized_money_float(mortgage_debt, base_currency)
                    )
                ),
                "other_debt": (
                    None
                    if not debt_classification_complete
                    else (
                        other_debt
                        if exact
                        else _quantized_money_float(other_debt, base_currency)
                    )
                ),
                "installment_commitments": (
                    installment_commitments
                    if exact
                    else _quantized_money_float(installment_commitments, base_currency)
                ),
                "liquid_assets": (
                    liquid_assets
                    if exact
                    else _quantized_money_float(liquid_assets, base_currency)
                ),
                "cash_assets": (
                    cash_assets
                    if exact
                    else _quantized_money_float(cash_assets, base_currency)
                ),
            }

            return {
                "total_assets": (
                    total_assets if exact else float(published_total_assets)
                ),
                "total_liabilities": (
                    total_liabilities if exact else float(published_total_liabilities)
                ),
                "net_worth": (
                    total_assets - total_liabilities
                    if exact
                    else float(published_net_worth)
                ),
                "assets_breakdown": breakdown,
                "financial_structure": financial_structure,
                "reporting_currency": base_currency,
            }

    async def _load_position_series(
        self,
        *,
        session,
        ledger_id,
        base_currency: str,
        position_dates: Sequence[date],
    ) -> dict[date, dict[str, Any]]:
        """Load actual ledger positions for many dates from one posting basis."""

        resolved_dates = tuple(sorted(set(position_dates)))
        if not resolved_dates:
            return {}

        earliest = resolved_dates[0]
        accounts = list(
            (
                await session.execute(
                    select(AccountModel).where(
                        AccountModel.ledger_id == ledger_id,
                        or_(
                            AccountModel.archived_at.is_(None),
                            func.date(AccountModel.archived_at) > earliest,
                        ),
                        user_or_goal_funding_account_visible_as_of(earliest),
                    )
                )
            )
            .scalars()
            .all()
        )
        balance_series = await compute_account_balance_series(
            session=session,
            ledger_id=ledger_id,
            accounts=accounts,
            as_of_dates=resolved_dates,
        )
        exposure_series = await load_installment_exposure_series(
            session=session,
            ledger_id=ledger_id,
            account_ids={account.id for account in accounts},
            as_of_dates=resolved_dates,
        )
        rate_cache: dict[tuple[str, str, str], Decimal] = {}
        positions: dict[date, dict[str, Any]] = {}
        for position_date in resolved_dates:
            total_assets = Decimal("0")
            total_liabilities = Decimal("0")
            liquid_assets = Decimal("0")
            active_account_ids: set[Any] = set()
            for account in accounts:
                if not _net_worth_account_visible_as_of(
                    account,
                    as_of=position_date,
                ):
                    continue
                if not account.include_in_net_worth:
                    continue
                active_account_ids.add(account.id)
                raw_balance = balance_series[position_date].get(
                    account.id,
                    Decimal("0"),
                )
                balance = await self._convert_to_base(
                    amount=raw_balance,
                    currency=account.currency,
                    base_currency=base_currency,
                    as_of=position_date,
                    session=session,
                    ledger_id=ledger_id,
                    rate_cache=rate_cache,
                )
                asset_amount, liability_amount = _split_net_worth_balance(
                    account_type=account.type,
                    balance=balance,
                )
                total_assets += asset_amount
                total_liabilities += liability_amount
                if (
                    asset_amount > 0
                    and account.type == "asset"
                    and is_liquid_asset(account.liquidity_class)
                ):
                    liquid_assets += asset_amount
            for exposure in exposure_series[position_date]:
                if exposure.account_id not in active_account_ids:
                    continue
                total_liabilities += await self._convert_to_base(
                    amount=exposure.contractual_remaining_amount,
                    currency=exposure.currency,
                    base_currency=base_currency,
                    as_of=position_date,
                    session=session,
                    ledger_id=ledger_id,
                    rate_cache=rate_cache,
                )
            positions[position_date] = {
                "reporting_currency": base_currency,
                "net_worth": total_assets - total_liabilities,
                "financial_structure": {
                    "liquid_assets": liquid_assets,
                },
            }
        return positions

    async def get_position_series(
        self,
        *,
        position_dates: Sequence[date],
    ) -> dict[str, Any]:
        """Return actual historical net-worth and liquid-asset positions."""

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._reporting_currency(session, ledger_id)
            positions = await self._load_position_series(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                position_dates=position_dates,
            )
            published_positions = {
                as_of: {
                    "reporting_currency": base_currency,
                    "net_worth": quantize_currency_amount(
                        Decimal(str(position["net_worth"])), base_currency
                    ),
                    "financial_structure": {
                        "liquid_assets": (
                            quantize_currency_amount(
                                Decimal(
                                    str(
                                        position["financial_structure"]["liquid_assets"]
                                    )
                                ),
                                base_currency,
                            )
                            if position["financial_structure"]["liquid_assets"]
                            is not None
                            else None
                        )
                    },
                }
                for as_of, position in positions.items()
            }
            return {
                "ledger_id": str(ledger_id),
                "reporting_currency": base_currency,
                "positions": published_positions,
            }

    async def get_goal_assessment_basis(
        self,
        *,
        position_dates: Sequence[date],
        flow_start_date: date | None,
        flow_end_date: date | None,
        flow_buckets: tuple[tuple[date, date], ...],
    ) -> dict[str, Any]:
        """Load one exact Decimal basis for a bounded Goal assessment batch."""

        resolved_dates = tuple(sorted(set(position_dates)))
        if bool(flow_buckets) != (
            flow_start_date is not None and flow_end_date is not None
        ):
            raise ValueError("Goal flow basis requires a complete bounded range")
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._reporting_currency(session, ledger_id)
            positions = await self._load_position_series(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                position_dates=resolved_dates,
            )

            flow: dict[str, Any] | None = None
            if flow_buckets:
                assert flow_start_date is not None
                assert flow_end_date is not None
                flow_rows = await self.load_posted_flow_rows(
                    session=session,
                    ledger_id=ledger_id,
                    base_currency=base_currency,
                    start_bound=flow_start_date,
                    end_bound=flow_end_date,
                    tx_type=None,
                    respect_ei_exclusion=True,
                )
                totals = [
                    {"income": Decimal("0"), "expense": Decimal("0")}
                    for _ in flow_buckets
                ]
                for row in flow_rows:
                    flow_type = row["type"]
                    if flow_type not in {"income", "expense"}:
                        continue
                    transaction_date = row["transaction_date"]
                    for index, (bucket_start, bucket_end) in enumerate(flow_buckets):
                        if bucket_start <= transaction_date <= bucket_end:
                            totals[index][flow_type] += Decimal(str(row["amount_base"]))
                            break
                flow = {
                    "reporting_currency": base_currency,
                    "buckets": [
                        {
                            "start_date": bucket_start,
                            "end_date": bucket_end,
                            "income": quantize_currency_amount(
                                values["income"], base_currency
                            ),
                            "expense": quantize_currency_amount(
                                values["expense"], base_currency
                            ),
                        }
                        for (bucket_start, bucket_end), values in zip(
                            flow_buckets,
                            totals,
                            strict=True,
                        )
                    ],
                }
            return {
                "ledger_id": str(ledger_id),
                "reporting_currency": base_currency,
                "positions": positions,
                "flow": flow,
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
            flow_rows = await self.load_posted_flow_rows(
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
                lambda: {
                    "income": Decimal("0"),
                    "expense": Decimal("0"),
                    "transaction_count": Decimal("0"),
                }
            )
            for row in flow_rows:
                transaction_date = row["transaction_date"]
                period = f"{transaction_date.year}-{transaction_date.month:02d}"
                period_totals[period][row["type"]] += row["amount_base"]
                period_totals[period]["transaction_count"] += Decimal("1")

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
                        "transaction_count": int(
                            period_totals[period]["transaction_count"]
                        ),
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
            flow_rows = await self.load_posted_flow_rows(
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
            "income": quantize_currency_amount(period_income, base_currency),
            "expense": quantize_currency_amount(period_expense, base_currency),
            "buckets": [
                {
                    "start_date": bucket_start,
                    "end_date": bucket_end,
                    "income": quantize_currency_amount(values["income"], base_currency),
                    "expense": quantize_currency_amount(
                        values["expense"], base_currency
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
                    CurrentTransactionModel.id,
                    CurrentTransactionModel.account_id,
                    CurrentTransactionModel.date,
                    CurrentTransactionModel.amount,
                    CurrentTransactionModel.currency,
                    CurrentTransactionModel.description,
                    CurrentTransactionModel.external_ref,
                    CurrentTransactionModel.request_fingerprint,
                    CurrentTransactionModel.type,
                )
                .select_from(CurrentTransactionModel)
                .where(
                    CurrentTransactionModel.ledger_id == ledger_id,
                    CurrentTransactionModel.type.in_(("income", "expense")),
                    CurrentTransactionModel.date >= query_start,
                    CurrentTransactionModel.date <= window.end_date,
                )
                .order_by(CurrentTransactionModel.date, CurrentTransactionModel.id)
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
            "upcoming_deterministic_payments_30d": _quantized_money_float(
                upcoming_subscriptions,
                base_currency,
            ),
            "minimum_debt_service_30d": _quantized_money_float(
                minimum_debt_service,
                base_currency,
            ),
            "horizon_days": (horizon - anchor).days,
            "as_of": anchor.isoformat(),
        }

    async def _resilience_target_months(self, session, ledger_id) -> float | None:
        targets = list(
            (
                await session.execute(
                    select(GoalFactorRuleModel.healthy_boundary)
                    .select_from(GoalModel)
                    .join(
                        GoalDefinitionRevisionModel,
                        GoalDefinitionRevisionModel.id
                        == GoalModel.current_definition_revision_id,
                    )
                    .join(
                        GoalFactorRuleModel,
                        GoalFactorRuleModel.definition_revision_id
                        == GoalDefinitionRevisionModel.id,
                    )
                    .where(
                        GoalModel.ledger_id == ledger_id,
                        GoalModel.lifecycle_state == "active",
                        GoalFactorRuleModel.metric_key == "liquidity_coverage_months",
                        GoalFactorRuleModel.health_effect == "required",
                    )
                )
            ).scalars()
        )
        return float(max(targets)) if targets else None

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
            snapshot = (
                persisted_installment_schedule(vars(row))
                if getattr(row, "schedule_snapshot", None) is not None
                else None
            )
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
                    amount = (
                        Decimal(
                            snapshot[int(row.installments_paid or 0) + counted]["total"]
                        )
                        if snapshot is not None
                        else scheduled_installment_amount(
                            total_amount=Decimal(str(row.total_amount or 0)),
                            regular_amount=Decimal(str(row.installment_amount or 0)),
                            installments_total=int(row.installments_total or 0),
                            payment_number=int(row.installments_paid or 0)
                            + counted
                            + 1,
                            currency=row.currency,
                        )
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
                counted += 1
                if snapshot is not None:
                    if counted >= remaining:
                        break
                    due = date.fromisoformat(
                        snapshot[int(row.installments_paid or 0) + counted]["due_date"]
                    )
                else:
                    due = self._advance_occurrence_date(
                        due,
                        frequency=row.frequency,
                        anchor_day=None,
                        allow_quarterly=False,
                    )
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
            flow_rows = await self.load_posted_flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                start_bound=query_start,
                end_bound=end_current,
                tx_type=tx_type,
                respect_ei_exclusion=True,
                tag=tag,
            )

        by_date_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        by_date_category: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
        for row in flow_rows:
            d: date = row["transaction_date"]
            amt = Decimal(str(row["amount_base"]))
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
                        "amount": Decimal("0"),
                        "category_path": path,
                        "category_id": str(cid) if cid else None,
                        "icon_key": icon_key,
                    }
                b = day_buckets[bucket_key]
                b["amount"] = Decimal(str(b["amount"])) + amt
                if b.get("icon_key") is None and icon_key:
                    b["icon_key"] = icon_key

        days_out: list[dict[str, Any]] = []
        d = start_current
        while d <= end_current:
            ds = d.isoformat()
            prior_d = self._calendar_aligned_prior_month_day(d)
            prior_ds = prior_d.isoformat()
            raw_buckets = list(by_date_category.get(ds, {}).values())
            top_buckets = sorted(raw_buckets, key=lambda x: x["amount"], reverse=True)[
                :8
            ]
            by_category = [
                {
                    "category_path": str(b["category_path"]),
                    "amount": _quantized_money_float(b["amount"], base_currency),
                    "category_id": b.get("category_id"),
                    "icon_key": b.get("icon_key"),
                }
                for b in top_buckets
                if b["amount"] > 0
            ]
            prior_raw = list(by_date_category.get(prior_ds, {}).values())
            prior_top = sorted(prior_raw, key=lambda x: x["amount"], reverse=True)[:8]
            prior_by_category = [
                {
                    "category_path": str(b["category_path"]),
                    "amount": _quantized_money_float(b["amount"], base_currency),
                    "category_id": b.get("category_id"),
                    "icon_key": b.get("icon_key"),
                }
                for b in prior_top
                if b["amount"] > 0
            ]
            days_out.append(
                {
                    "date": ds,
                    cur_field: _quantized_money_float(
                        by_date_totals.get(ds, Decimal("0")), base_currency
                    ),
                    prior_field: _quantized_money_float(
                        by_date_totals.get(prior_ds, Decimal("0")), base_currency
                    ),
                    "by_category": by_category,
                    "prior_by_category": prior_by_category,
                }
            )
            d += timedelta(days=1)

        n_days = len(days_out)
        current_total = sum(
            (by_date_totals.get(item["date"], Decimal("0")) for item in days_out),
            Decimal("0"),
        )
        daily_avg = _quantized_money_float(
            current_total / n_days if n_days else Decimal("0"),
            base_currency,
        )
        cur_total = _quantized_money_float(current_total, base_currency)
        prior_mtd_sum = Decimal("0")
        pd = start_prior
        while pd <= end_prior:
            prior_mtd_sum += by_date_totals.get(pd.isoformat(), Decimal("0"))
            pd += timedelta(days=1)
        prior_total = _quantized_money_float(prior_mtd_sum, base_currency)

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
        as_of: date | None = None,
    ) -> dict[str, float]:
        today = as_of or ledger_business_date()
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
            flow_rows = await self.load_posted_flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                start_bound=range_start,
                end_bound=today,
                tx_type=tx_type,
                respect_ei_exclusion=True,
                tag=tag,
            )

        cur_total = Decimal("0")
        prior_total = Decimal("0")
        for row in flow_rows:
            d: date = row["transaction_date"]
            amt = Decimal(str(row["amount_base"]))
            if start_current <= d <= today:
                cur_total += amt
            if start_prior <= d <= end_prior:
                prior_total += amt

        if tx_type == "expense":
            return {
                "current_mtd_expense": _quantized_money_float(cur_total, base_currency),
                "prior_mtd_expense": _quantized_money_float(prior_total, base_currency),
            }
        return {
            "current_mtd_income": _quantized_money_float(cur_total, base_currency),
            "prior_mtd_income": _quantized_money_float(prior_total, base_currency),
        }

    async def get_expense_mtd_vs_prior_mtd(
        self, tag: str | None = None, *, as_of: date | None = None
    ) -> dict[str, Any]:
        """
        Calendar month-to-date expense vs the same calendar-day span last month.

        Current window: first day of this month … ``today``. Prior window: first day of
        the previous calendar month … the same day-of-month as today, clamped to that
        month's last day (e.g. Mar 31 → Feb 28/29). Same posted-flow semantics as
        monthly cash-flow expense (``expense`` + ``respect_ei_exclusion``).
        """
        return await self._flow_mtd_vs_prior_calendar_month(
            tx_type="expense", tag=tag, as_of=as_of
        )

    async def get_income_mtd_vs_prior_mtd(
        self, tag: str | None = None, *, as_of: date | None = None
    ) -> dict[str, Any]:
        """Month-to-date income vs same span in the prior calendar month."""
        return await self._flow_mtd_vs_prior_calendar_month(
            tx_type="income", tag=tag, as_of=as_of
        )

    async def get_account_activity_series(
        self,
        account_id: str,
        days: int,
        *,
        respect_ei_exclusion: bool = True,
    ) -> dict[str, Any]:
        """
        Daily gross activity through the account, converted to ledger
        reporting currency.

        Every value is derived from current posted Postings.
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

            flows = await load_posted_flows(
                session=session,
                ledger_id=ledger_id,
                start_date=start_d,
                end_date=end_d,
                account_id=account_uuid,
            )
            for flow in flows:
                if respect_ei_exclusion and flow.exclude_from_ei:
                    continue
                amount_base = await self._convert_to_base(
                    amount=abs(flow.amount_signed),
                    currency=flow.currency,
                    base_currency=base_currency,
                    as_of=flow.occurred_at,
                    session=session,
                    ledger_id=ledger_id,
                    rate_cache=rate_cache,
                )
                key = self._uuid_str(flow.transaction_id) or ""
                bucket = daily[flow.occurred_at]
                bucket["gross"] += amount_base
                bucket["ids"].add(key)

            day_points: list[dict[str, Any]] = []
            cur = start_d
            gross_list: list[Decimal] = []
            while cur <= end_d:
                g = Decimal(str(daily[cur]["gross"])) if cur in daily else Decimal("0")
                c = len(daily[cur]["ids"]) if cur in daily else 0
                day_points.append(
                    {
                        "date": cur.isoformat(),
                        "gross_flow_base": _quantized_money_float(g, base_currency),
                        "transaction_count": c,
                    }
                )
                gross_list.append(g)
                cur += timedelta(days=1)

            total = _quantized_money_float(sum(gross_list, Decimal("0")), base_currency)
            delta = 0.0
            if len(gross_list) >= 2:
                delta = _quantized_money_float(
                    gross_list[-1] - gross_list[-2], base_currency
                )

            trend: float | None = None
            if len(gross_list) >= 4:
                mid = len(gross_list) // 2
                first = sum(gross_list[:mid])
                second = sum(gross_list[mid:])
                if first <= 0 and second <= 0:
                    trend = None
                elif first <= 0:
                    trend = 100.0 if second > 0 else None
                else:
                    trend = round(float(((second - first) / first) * 100), 2)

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
            flow_rows = await self.load_posted_flow_rows(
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

            return []

    async def get_expenses_by_period(
        self,
        period: str = "last_month",
        as_of: date | None = None,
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
            as_of=as_of,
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
        as_of: date | None = None,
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
            as_of=as_of,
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

    async def get_budget_category_history(
        self,
        months: int = 3,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        """Return complete-month category totals without analytical interpretation."""

        month_count = max(1, int(months or 3))
        period = f"last_{month_count}_complete_months"
        if as_of is None:
            start_bound, end_bound, _ = self._resolve_period_bounds(
                period=period,
                start_date=None,
                end_date=None,
            )
            snapshot_date = self._today()
        else:
            start_of_as_of_month = date(as_of.year, as_of.month, 1)
            end_bound = start_of_as_of_month - timedelta(days=1)
            start_bound = self._start_of_month(
                self._shift_months(end_bound, month_count - 1)
            )
            snapshot_date = as_of
        month_labels = self._month_labels(start_bound, end_bound)

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            currency = await self._reporting_currency(session, ledger_id)
            flow_rows = await self.load_posted_flow_rows(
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
                            "monthly_amounts": dict.fromkeys(
                                month_labels, Decimal("0")
                            ),
                        },
                    )

            for row in flow_rows:
                transaction_date = row.get("transaction_date")
                if not isinstance(transaction_date, date):
                    continue
                month_key = f"{transaction_date.year}-{transaction_date.month:02d}"
                path = str(
                    row.get("category_path") or row.get("category") or "Uncategorized"
                )
                root_name = path.split(" / ", 1)[0].strip() or "Uncategorized"
                root_category_id = self._uuid_str(row.get("root_category_id"))
                bucket = buckets.setdefault(
                    root_category_id or f"name:{root_name}",
                    {
                        "category_id": root_category_id,
                        "category": root_name,
                        "monthly_amounts": dict.fromkeys(month_labels, Decimal("0")),
                    },
                )
                bucket["monthly_amounts"][month_key] = Decimal(
                    str(bucket["monthly_amounts"].get(month_key, Decimal("0")))
                ) + Decimal(str(row["amount_base"]))

            categories = [
                {
                    "category_id": bucket.get("category_id"),
                    "category": bucket["category"],
                    "monthly_amounts": {
                        label: _quantized_money_float(
                            bucket["monthly_amounts"].get(label, Decimal("0")),
                            currency,
                        )
                        for label in month_labels
                    },
                }
                for bucket in buckets.values()
            ]
            categories.sort(
                key=lambda item: (
                    str(item["category"]).casefold(),
                    str(item.get("category_id") or ""),
                )
            )
            return {
                "as_of": snapshot_date.isoformat(),
                "start_date": start_bound.isoformat() if start_bound else None,
                "end_date": end_bound.isoformat() if end_bound else None,
                "months": month_labels,
                "currency": currency,
                "categories": categories,
                "source_transaction_count": len(flow_rows),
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
        and ``cash_series`` (the actual liquid-asset ledger position at each
        month endpoint).
        """
        months_safe = max(1, int(months or 12))
        today = self._today()
        start_bound = self._start_of_month(self._shift_months(today, months_safe - 1))
        calc_start_bound = self._start_of_month(self._shift_months(today, months_safe))
        month_labels = self._month_labels(start_bound, today)
        calc_month_labels = self._month_labels(calc_start_bound, today)
        position_date_by_label = {
            label: min(
                today,
                date(
                    int(label[:4]),
                    int(label[5:]),
                    monthrange(int(label[:4]), int(label[5:]))[1],
                ),
            )
            for label in month_labels
        }
        previous_month_by_label = {
            label: calc_month_labels[i - 1]
            for i, label in enumerate(calc_month_labels)
            if i > 0
        }

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            currency = await self._reporting_currency(session, ledger_id)
            position_series = await self._load_position_series(
                session=session,
                ledger_id=ledger_id,
                base_currency=currency,
                position_dates=tuple(position_date_by_label.values()),
            )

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

            flow_rows = await self.load_posted_flow_rows(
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
        direct: dict[str, dict[str, dict[str, Decimal]]] = {}
        meta: dict[str, dict[str, Any]] = {}
        month_income: dict[str, Decimal] = dict.fromkeys(month_labels, Decimal("0"))
        month_expense: dict[str, Decimal] = dict.fromkeys(month_labels, Decimal("0"))
        calc_month_expense: dict[str, Decimal] = dict.fromkeys(
            calc_month_labels, Decimal("0")
        )

        def _ensure_bucket(key: str) -> dict[str, dict[str, Decimal]]:
            bucket = direct.get(key)
            if bucket is None:
                bucket = {
                    "income": dict.fromkeys(calc_month_labels, Decimal("0")),
                    "expense": dict.fromkeys(calc_month_labels, Decimal("0")),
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
            amount = Decimal(str(row.get("amount_base") or 0))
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
        rolled: dict[str, dict[str, dict[str, Decimal]]] = {}

        def _roll_into(key: str, by_type: dict[str, dict[str, Decimal]]) -> None:
            target = rolled.get(key)
            if target is None:
                target = {
                    "income": dict.fromkeys(calc_month_labels, Decimal("0")),
                    "expense": dict.fromkeys(calc_month_labels, Decimal("0")),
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
                totals["income"].get(label, Decimal("0"))
                or totals["expense"].get(label, Decimal("0"))
                for label in month_labels
            ):
                continue
            monthly_cells = []
            for label in month_labels:
                expense_value = totals["expense"].get(label, Decimal("0"))
                previous_label = previous_month_by_label.get(label)
                previous_expense = (
                    totals["expense"].get(previous_label, Decimal("0"))
                    if previous_label is not None
                    else Decimal("0")
                )
                expense_delta = expense_value - previous_expense
                expense_mom_pct = (
                    float(
                        (expense_delta / previous_expense * Decimal("100")).quantize(
                            Decimal("0.01")
                        )
                    )
                    if row_meta.get("type") == "expense" and previous_expense > 0
                    else None
                )
                monthly_cells.append(
                    {
                        "period": label,
                        "income": _quantized_money_float(
                            totals["income"].get(label, Decimal("0")), currency
                        ),
                        "expense": _quantized_money_float(expense_value, currency),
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
            _quantized_money_float(
                month_income.get(label, Decimal("0"))
                - month_expense.get(label, Decimal("0")),
                currency,
            )
            for label in month_labels
        ]
        expense_mom_pct_series: list[float | None] = []
        for label in month_labels:
            expense_value = calc_month_expense.get(label, Decimal("0"))
            previous_label = previous_month_by_label.get(label)
            previous_expense = (
                calc_month_expense.get(previous_label, Decimal("0"))
                if previous_label is not None
                else Decimal("0")
            )
            expense_mom_pct_series.append(
                float(
                    (
                        (expense_value - previous_expense)
                        / previous_expense
                        * Decimal("100")
                    ).quantize(Decimal("0.01"))
                )
                if previous_expense > 0
                else None
            )
        cash_series_by_month = {
            label: _quantized_money_float(
                position_series[position_date_by_label[label]]["financial_structure"][
                    "liquid_assets"
                ],
                currency,
            )
            for label in month_labels
        }
        cash_series = [cash_series_by_month[label] for label in month_labels]

        # Trailing-window burn and the two canonical coverage metrics. Burn is
        # explicitly deficit-only; it is descriptive and is not a runway basis.
        # Survival runway delegates to the same implementation as deep scan.
        window = self._CATEGORY_MATRIX_RUNWAY_WINDOW
        burn_series: list[float] = []
        zero_income_coverage_series: list[float | None] = []
        survival_runway_series: list[float | None] = []
        for i, label in enumerate(month_labels):
            win_labels = month_labels[max(0, i - window + 1) : i + 1]
            n = Decimal(len(win_labels) or 1)
            avg_income = (
                sum(
                    (month_income.get(m, Decimal("0")) for m in win_labels),
                    Decimal("0"),
                )
                / n
            )
            avg_expense = (
                sum(
                    (month_expense.get(m, Decimal("0")) for m in win_labels),
                    Decimal("0"),
                )
                / n
            )
            avg_burn = (
                sum(
                    (
                        max(
                            month_expense.get(m, Decimal("0"))
                            - month_income.get(m, Decimal("0")),
                            Decimal("0"),
                        )
                        for m in win_labels
                    ),
                    Decimal("0"),
                )
                / n
            )
            cash_i = max(Decimal(str(cash_series_by_month[label])), Decimal("0"))
            burn_series.append(_quantized_money_float(avg_burn, currency))
            coverage = LiquidityCoverage.calculate(
                liquid_assets=cash_i,
                average_monthly_expense=(avg_expense if avg_expense > 0 else None),
            )
            zero_income_coverage_series.append(
                round(float(coverage.months), 2)
                if coverage.state is MetricAvailability.AVAILABLE
                and coverage.months is not None
                else None
            )
            survival = calculate_survival_runway(
                liquid_assets=cash_i,
                average_monthly_income=avg_income,
                average_monthly_expense=avg_expense,
            )
            survival_runway_series.append(
                float(round(survival.months, 2))
                if survival.months is not None
                else None
            )

        return {
            "months": month_labels,
            "currency": currency,
            "cash_series": cash_series,
            "net_series": net_series,
            "burn_series": burn_series,
            "expense_mom_pct_series": expense_mom_pct_series,
            "zero_income_coverage_series": zero_income_coverage_series,
            "survival_runway_series": survival_runway_series,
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
                "liquid_assets"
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
        account_id: str | None = None,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._reporting_currency(session, ledger_id)
            category_ids = await self._resolve_category_filters_ids(
                session=session,
                ledger_id=ledger_id,
                category_id=category_id,
                include_descendants=include_descendants,
            )
            flow_rows = await self.load_posted_flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                start_bound=start_date,
                end_bound=end_date,
                tx_type=None,
                tag=tag,
                tag_operator=tag_operator,
                respect_ei_exclusion=True,
                account_id=account_id,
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
            entries = len({str(row["id"]) for row in flow_rows})

            income_value = sum(
                (
                    Decimal(str(row["amount_base"]))
                    for row in flow_rows
                    if row["type"] == "income"
                ),
                Decimal("0"),
            )
            expense_value = sum(
                (
                    Decimal(str(row["amount_base"]))
                    for row in flow_rows
                    if row["type"] == "expense"
                ),
                Decimal("0"),
            )

            dated_rows = [
                row
                for row in flow_rows
                if isinstance(row.get("transaction_date"), date)
            ]
            observed_dates = [row["transaction_date"] for row in dated_rows]
            series_start = start_date or (
                min(observed_dates) if observed_dates else None
            )
            series_end = end_date or (max(observed_dates) if observed_dates else None)
            bucket_totals: dict[date, dict[str, Any]] = {}
            bucket_by_month: dict[tuple[int, int], date] = {}
            granularity = None
            if series_start and series_end:
                granularity = resolve_series_granularity(series_start, series_end)
                for bucket_start, _bucket_end in financial_flow_ranges(
                    series_start, series_end, granularity
                ):
                    bucket_totals[bucket_start] = {
                        "income": Decimal("0"),
                        "expense": Decimal("0"),
                        "entries": set(),
                    }
                    bucket_by_month[(bucket_start.year, bucket_start.month)] = (
                        bucket_start
                    )

            for row in dated_rows:
                occurred_on = row["transaction_date"]
                period = (
                    occurred_on
                    if granularity == "day"
                    else bucket_by_month.get((occurred_on.year, occurred_on.month))
                )
                if period is None:
                    continue
                flow_type = row["type"]
                if flow_type in {"income", "expense"}:
                    bucket_totals[period][flow_type] += Decimal(str(row["amount_base"]))
                    bucket_totals[period]["entries"].add(str(row["id"]))

            flow_buckets = [
                {
                    "period": period,
                    "income": _quantized_money_float(totals["income"], base_currency),
                    "expense": _quantized_money_float(totals["expense"], base_currency),
                    "entries": len(totals["entries"]),
                }
                for period, totals in sorted(bucket_totals.items())
            ]
            return {
                "income": _quantized_money_float(income_value, base_currency),
                "expense": _quantized_money_float(expense_value, base_currency),
                "balance": _quantized_money_float(
                    income_value - expense_value, base_currency
                ),
                "entries": int(entries or 0),
                "currency": base_currency,
                "flow_buckets": flow_buckets,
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
            flow_rows = await self.load_posted_flow_rows(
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
                        "amount": Decimal("0"),
                        "entries": 0,
                    },
                )
                if bucket.get("category_icon_key") is None and row.get(
                    "category_icon_key"
                ):
                    bucket["category_icon_key"] = row["category_icon_key"]
                bucket["amount"] = Decimal(str(bucket["amount"])) + Decimal(
                    str(row["amount_base"])
                )
                bucket["entries"] = int(bucket["entries"]) + 1

            items = [
                {
                    "category": str(values["category"]),
                    "category_id": values["category_id"],
                    "category_name": str(values["category_name"]),
                    "category_path": str(values["category_path"]),
                    "category_icon_key": values.get("category_icon_key"),
                    "amount": _quantized_money_float(values["amount"], base_currency),
                    "entries": int(values["entries"]),
                }
                for _, values in sorted(
                    grouped.items(),
                    key=lambda item: item[1]["amount"],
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
        as_of: date | None,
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
            as_of=as_of,
            start_date=start_date,
            end_date=end_date,
        )
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            currency = await self._reporting_currency(session, ledger_id)
            flow_rows = await self.load_posted_flow_rows(
                session=session,
                ledger_id=ledger_id,
                base_currency=currency,
                start_bound=start_bound,
                end_bound=end_bound,
                tx_type=tx_type,
                respect_ei_exclusion=True,
            )

            filtered: list[tuple[dict[str, Any], Decimal, str]] = []
            include_set = {c.lower() for c in categories} if categories else None
            exclude_set = (
                {c.lower() for c in exclude_categories} if exclude_categories else None
            )
            for row in flow_rows:
                amount_value = Decimal(str(row["amount_base"]))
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
                if min_amount is not None and amount_value < Decimal(str(min_amount)):
                    continue
                if max_amount is not None and amount_value > Decimal(str(max_amount)):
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
            grouped: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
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

            total_value = sum(grouped.values(), Decimal("0"))
            sorted_items = self._sort_grouped_items(grouped=grouped, sort_by=sort_by)

            if group_by in {"day", "week", "month"}:
                trend = [
                    {
                        "period": key,
                        "amount": _quantized_money_float(value, currency),
                        "percentage": float(
                            (
                                value / total_value * Decimal("100")
                                if total_value > 0
                                else Decimal("0")
                            ).quantize(Decimal("0.01"))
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
                            "amount": _quantized_money_float(value, currency),
                            "percentage": float(
                                (
                                    value / total_value * Decimal("100")
                                    if total_value > 0
                                    else Decimal("0")
                                ).quantize(Decimal("0.01"))
                            ),
                        }
                    )

            published_total = quantize_currency_amount(total_value, currency)
            result: dict[str, Any] = {
                "period": period_label,
                "start_date": (
                    start_bound.isoformat() if start_bound is not None else None
                ),
                "end_date": end_bound.isoformat() if end_bound is not None else None,
                total_key: float(published_total),
                list_key: list_items,
                "currency": currency,
                "source_transaction_count": len(flow_rows),
                "matched_transaction_count": len(filtered),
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
                prev_total = Decimal("0")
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
                published_prev_total = quantize_currency_amount(prev_total, currency)
                published_change_amount = published_total - published_prev_total
                percentage_available = published_prev_total > 0
                published_change_pct = (
                    (
                        published_change_amount / published_prev_total * Decimal("100")
                    ).quantize(Decimal("0.01"))
                    if percentage_available
                    else None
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
                    "change_pct": (
                        float(published_change_pct)
                        if published_change_pct is not None
                        else None
                    ),
                    "percentage_state": (
                        MetricAvailability.AVAILABLE.value
                        if percentage_available
                        else MetricAvailability.UNAVAILABLE.value
                    ),
                    "percentage_unavailable_reason": (
                        None if percentage_available else "zero_baseline"
                    ),
                    "change_amount": float(published_change_amount),
                }

            if include_transactions:
                result["transactions"] = [
                    {
                        "date": row["transaction_date"].isoformat(),
                        "description": row["description"],
                        "category": category_name,
                        "amount": _quantized_money_float(amount_value, currency),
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
    ) -> Decimal:
        base_currency = await self._reporting_currency(session, ledger_id)
        flow_rows = await self.load_posted_flow_rows(
            session=session,
            ledger_id=ledger_id,
            base_currency=base_currency,
            start_bound=start_bound,
            end_bound=end_bound,
            tx_type=tx_type,
            respect_ei_exclusion=True,
        )
        total = Decimal("0")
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
            total += Decimal(str(row["amount_base"]))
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

    def _resolve_period_bounds(
        self,
        *,
        period: str,
        start_date: str | None,
        end_date: str | None,
        as_of: date | None = None,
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

        today = as_of or self._today()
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
        if start_bound is None or end_bound is None:
            raise ValueError(
                "start_date and end_date are both required for period comparison"
            )
        compare_mode = (compare_to or "").lower()
        if compare_mode == "yoy":
            return self._shift_year(start_bound, -1), self._shift_year(end_bound, -1)
        if compare_mode == "calendar_month":
            window = CalendarMonthComparisonWindow.resolve(
                current_start_date=start_bound,
                current_end_date=end_bound,
                trailing_months=1,
            )
            return window.trailing_periods[0]
        # prev_period by default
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

        Used by ``load_posted_flow_rows`` to avoid the N+1 round-trip pattern where each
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
        self, *, grouped: dict[str, Decimal], sort_by: str
    ) -> list[tuple[str, Decimal]]:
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
