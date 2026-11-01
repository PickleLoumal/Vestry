"""
Ledger analytics repository on PostgreSQL ledger.
"""

from __future__ import annotations

import uuid
from calendar import monthrange
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import (
    Date,
    DateTime,
    Numeric,
    String,
    and_,
    column,
    func,
    literal,
    or_,
    select,
    table,
)
from sqlalchemy.orm import selectinload

from vestry.application.services.installment_policy import (
    persisted_installment_schedule,
    scheduled_installment_amount,
)
from vestry.domain.financial_metrics import (
    LiquidityCoverage,
    MetricAvailability,
    NetWorthPositionKind,
    calculate_survival_runway,
)
from vestry.domain.fx import MissingFxRatesError
from vestry.ledger.account_visibility import (
    account_lifetime_visible_as_of,
    user_or_active_goal_funding_account,
    user_or_goal_funding_account_visible_as_of,
)
from vestry.ledger.analysis_scope import CategoryView, FinancialAnalysisScope
from vestry.ledger.business_date import ledger_business_date, resolve_ledger_timezone
from vestry.ledger.cashflow_windows import (
    CalendarMonthComparisonWindow,
    CashFlowWindow,
    CashFlowWindowMode,
    resolve_period_bounds,
)
from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    CurrentTransactionModel,
    GoalDefinitionRevisionModel,
    GoalFactorRuleModel,
    GoalModel,
    InstallmentModel,
    SubscriptionModel,
)
from vestry.ledger.reporting_context import load_reporting_currency
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.series_granularity import (
    financial_flow_ranges,
    resolve_series_granularity,
)
from vestry.ledger.services.account_balance import (
    compute_account_balance_series,
    compute_account_balances,
)
from vestry.ledger.services.balance_coverage import (
    account_history_starts,
    position_coverage,
)
from vestry.ledger.services.credit_card_statements import resolve_payment_amount
from vestry.ledger.services.installment_exposure import (
    load_active_installment_exposures,
    load_installment_exposure_series,
)
from vestry.ledger.services.posted_flow import load_posted_flows, posted_flow_relation
from vestry.ledger.subscription_recurrence import project_occurrences
from vestry.ledger.subscription_schedule_store import (
    load_subscription_schedule_states,
)
from vestry.ledger.tag_query import (
    TAG_QUERY_UNTAGGED,
    extract_business_tag_from_stored,
    row_matches_business_tag_filter,
)
from vestry.market.tools import MarketDataProvider
from vestry.query_session import read_source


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


@dataclass(frozen=True, slots=True)
class LedgerFlowSummaryInputs:
    scope: FinancialAnalysisScope
    cash_flow: list[dict[str, Any]]
    expense_mtd: dict[str, Any]
    income_mtd: dict[str, Any]


def _mtd_comparison_bounds(today: date) -> tuple[date, date, date, date]:
    start_current = date(today.year, today.month, 1)
    py, pm = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    start_prior = date(py, pm, 1)
    end_prior = date(py, pm, min(today.day, monthrange(py, pm)[1]))
    return start_current, today, start_prior, end_prior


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
) -> tuple[Decimal, Decimal, NetWorthPositionKind]:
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
    if balance == 0:
        return zero, zero, "zero_balance"
    if normalized_type == "asset":
        return (
            (balance, zero, "asset_balance")
            if balance > 0
            else (zero, abs(balance), "overdraft_liability")
        )

    if normalized_type in {"liability", "credit_card"}:
        return (
            (balance, zero, "credit_balance_asset")
            if balance > 0
            else (
                zero,
                abs(balance),
                "card_debt"
                if normalized_type == "credit_card"
                else "liability_balance",
            )
        )

    return zero, zero, "zero_balance"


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

    def monthly_estimate_relation(self, *, as_of: date):
        """The confirmed assumption is a source relation, not posted cash flow."""
        baseline = table(
            "user_financial_baselines",
            column("owner_user_id", String),
            column("reporting_currency", String),
            column("confirmed_at", DateTime(timezone=True)),
            column("income_stability", String),
            column("average_monthly_take_home_income", Numeric),
            column("average_monthly_all_in_expenses", Numeric),
        ).c
        return select(
            literal("user_estimate").label("source"),
            baseline.reporting_currency.label("currency"),
            baseline.confirmed_at,
            baseline.income_stability,
            baseline.average_monthly_take_home_income.label("income"),
            baseline.average_monthly_all_in_expenses.label("expense"),
            (
                baseline.average_monthly_take_home_income
                - baseline.average_monthly_all_in_expenses
            ).label("net"),
        ).where(
            baseline.owner_user_id == self._owner_user_id,
            func.timezone(str(resolve_ledger_timezone()), baseline.confirmed_at).cast(
                Date
            )
            <= as_of,
        )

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
        if amount == 0:
            return quantize_currency_amount(amount, base_currency)
        normalized_currency = (currency or base_currency).upper()
        if normalized_currency == base_currency:
            return quantize_currency_amount(amount, base_currency)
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
        return quantize_currency_amount(amount * rate, base_currency)

    async def _conversion_rates(
        self, currencies_and_dates, *, base_currency, session, ledger_id
    ):
        requests = tuple(
            sorted(
                {
                    (currency.upper(), base_currency, day)
                    for currency, day in currencies_and_dates
                    if currency.upper() != base_currency and day <= self._today()
                }
            )
        )
        if not requests:
            return {}
        rates = await self._fx_service.ensure_historical_rates(
            requests,
            session=session,
            ledger_id=ledger_id,
        )
        missing = [
            {"from": base, "to": quote}
            for base, quote, day in requests
            if (base, quote, day) not in rates
        ]
        if missing:
            raise MissingFxRatesError(missing)
        return {
            (base, quote, day.isoformat()): rate
            for (base, quote, day), rate in rates.items()
        }

    async def convert_projection_amounts_to_base(
        self,
        projections: list[tuple[Decimal, str, date]],
        *,
        session=None,
        ledger_id=None,
        reporting_currency: str | None = None,
    ) -> list[Decimal]:
        """Convert posted/projection money through the summaries FX path."""
        if not projections:
            return []
        if session is None:
            async with session_scope() as read_session:
                resolved_ledger_id = ledger_id or await self._analytics_ledger_id(
                    read_session
                )
                base_currency = reporting_currency or await self._reporting_currency(
                    read_session, resolved_ledger_id
                )
        else:
            resolved_ledger_id = ledger_id or await self._analytics_ledger_id(session)
            base_currency = reporting_currency or await self._reporting_currency(
                session, resolved_ledger_id
            )
        rate_cache = await self._conversion_rates(
            [(currency, day) for _, currency, day in projections],
            base_currency=base_currency,
            session=session,
            ledger_id=resolved_ledger_id,
        )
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
        session=None,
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
        """Read one shared economic-flow basis within the owning query snapshot."""
        tags = tuple(sorted(set(_normalize_filter_values(tag))))

        async def load():
            statement = await self.reporting_flow_relation(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                start_bound=start_bound,
                end_bound=end_bound,
                tx_type=tx_type,
                tag=tag,
                tag_operator=tag_operator,
                respect_budget_exclusion=respect_budget_exclusion,
                respect_ei_exclusion=respect_ei_exclusion,
                account_id=account_id,
            )
            if session is None:
                async with session_scope() as read_session:
                    selected = (await read_session.execute(statement)).mappings().all()
            else:
                selected = (await session.execute(statement)).mappings().all()
            rows = []
            for record in selected:
                row = dict(record)
                if row.pop("missing_category_history"):
                    raise ValueError(
                        "Posted category history is missing; "
                        "run the category history migration"
                    )
                row["category"] = row["category_path"]
                row["tags"] = list(row["tags"] or ())
                rows.append(row)
            return rows

        rows, _ = await read_source(
            (
                "posted_reporting_rows",
                ledger_id,
                base_currency,
                start_bound,
                end_bound,
                tx_type,
                tags,
                tag_operator,
                respect_budget_exclusion,
                respect_ei_exclusion,
                account_id,
                self._today(),
            ),
            load,
        )
        return rows

    async def reporting_flow_relation(
        self,
        *,
        ledger_id,
        base_currency,
        session=None,
        start_bound=None,
        end_bound=None,
        tx_type=None,
        tag=None,
        tag_operator="any",
        respect_budget_exclusion=False,
        respect_ei_exclusion=False,
        account_id=None,
    ):
        from vestry.ledger.services.reported_flow import reported_flow_relation

        flows = posted_flow_relation(
            **{
                "ledger_id": ledger_id,
                "start_date": start_bound,
                "end_date": end_bound,
                "account_id": uuid.UUID(account_id) if account_id else None,
                "flow_type": tx_type,
                "economic_only": True,
                "tags": tuple(_normalize_filter_values(tag)),
                "tag_operator": tag_operator,
                "respect_budget_exclusion": respect_budget_exclusion,
                "respect_ei_exclusion": respect_ei_exclusion,
            }
        )
        rates = await self.reporting_rates(
            flows,
            date_field="occurred_at",
            base_currency=base_currency,
            session=session,
            ledger_id=ledger_id,
        )
        return reported_flow_relation(flows, currency=base_currency, rates=rates)

    async def reporting_rates(
        self, statement, *, date_field, base_currency, ledger_id, session=None
    ):
        """Price distinct currency/date coordinates without reading transaction rows."""
        source = statement.subquery("fx_requirements")
        requirements = (
            select(func.upper(source.c.currency), source.c[date_field])
            .where(func.upper(source.c.currency) != base_currency)
            .distinct()
        )
        if session is None:
            async with session_scope() as read_session:
                requested = (await read_session.execute(requirements)).all()
        else:
            requested = (await session.execute(requirements)).all()
        rate_cache = await self._conversion_rates(
            requested,
            base_currency=base_currency,
            session=session,
            ledger_id=ledger_id,
        )
        rates = []
        today = self._today()
        for currency, day in requested:
            key = (
                currency,
                base_currency,
                day.isoformat() if day <= today else "current",
            )
            if key not in rate_cache:
                rate_cache[key] = await self._fx_service.get_rate(
                    currency,
                    base_currency,
                    as_of=None,
                    session=session,
                    ledger_id=ledger_id,
                )
            rates.append((currency, day, rate_cache[key]))
        return rates

    async def get_net_worth(
        self,
        avg_monthly_expense: Decimal | float | None = None,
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
            inventory = list((await session.execute(stmt)).scalars().all())
            first_activity = await account_history_starts(session, ledger_id)
            accounts = [
                account
                for account in inventory
                if _net_worth_account_visible_as_of(account, as_of=as_of)
            ]
            balances = await compute_account_balances(
                session=session,
                ledger_id=ledger_id,
                accounts=accounts,
                as_of=position_date,
            )
            installment_exposures = await load_active_installment_exposures(
                session=session,
                ledger_id=ledger_id,
                account_ids={
                    account.id for account in accounts if account.include_in_net_worth
                },
                as_of=as_of,
            )
        coverage = position_coverage(
            inventory, balances, first_activity, position_date, installment_exposures
        )
        if coverage["availability"] != "available":
            return {
                "total_assets": None,
                "total_liabilities": None,
                "net_worth": None,
                "assets_breakdown": [],
                "positions": [],
                "financial_structure": {"liquid_assets": None},
                "reporting_currency": base_currency,
                "coverage": coverage,
            }
        rate_cache = await self._conversion_rates(
            [
                (account.currency, position_date)
                for account in accounts
                if account.include_in_net_worth and balances.get(account.id)
            ]
            + [
                (exposure.currency, position_date) for exposure in installment_exposures
            ],
            base_currency=base_currency,
            session=None,
            ledger_id=ledger_id,
        )

        total_assets = Decimal("0")
        total_liabilities = Decimal("0")
        mortgage_debt = Decimal("0")
        other_debt = Decimal("0")
        installment_commitments = Decimal("0")
        liquid_assets = Decimal("0")
        debt_classification_complete = True
        breakdown: list[dict[str, Any]] = []
        positions: list[dict[str, Any]] = []

        for account in accounts:
            if not account.include_in_net_worth:
                continue
            raw_balance = balances.get(account.id, Decimal("0"))
            balance = await self._convert_to_base(
                amount=raw_balance,
                currency=account.currency,
                base_currency=base_currency,
                as_of=position_date,
                session=None,
                ledger_id=ledger_id,
                rate_cache=rate_cache,
            )
            account_type = (account.type or "").lower()
            asset_amount, liability_amount, position_kind = _split_net_worth_balance(
                account_type=account_type,
                balance=balance,
            )
            positions.append(
                {
                    "position_id": f"account:{account.id}",
                    "position_kind": position_kind,
                    "account_id": str(account.id),
                    "installment_id": None,
                    "name": account.name,
                    "account_type": account_type,
                    "source_currency": account.currency,
                    "source_contribution": raw_balance,
                    "currency": base_currency,
                    "asset_amount": asset_amount,
                    "liability_amount": liability_amount,
                    "net_worth_contribution": asset_amount - liability_amount,
                    "is_liquid": account.is_liquid,
                    "debt_class": account.debt_class,
                    "included_in_liquid_assets": (
                        asset_amount > 0
                        and account_type == "asset"
                        and account.is_liquid
                    ),
                }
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
                        "account_type": account_type,
                        "account_currency": account.currency,
                        "is_liquid": account.is_liquid,
                        "debt_class": account.debt_class,
                        "value": asset_amount,
                        "allocation": 0.0,
                    }
                )
                if account_type == "asset" and account.is_liquid:
                    liquid_assets += asset_amount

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

        accounts_by_id = {account.id: account for account in accounts}
        for exposure in installment_exposures:
            amount_base = await self._convert_to_base(
                amount=exposure.contractual_remaining_amount,
                currency=exposure.currency,
                base_currency=base_currency,
                as_of=position_date,
                session=None,
                ledger_id=ledger_id,
                rate_cache=rate_cache,
            )
            total_liabilities += amount_base
            other_debt += amount_base
            installment_commitments += amount_base
            account = accounts_by_id[exposure.account_id]
            positions.append(
                {
                    "position_id": f"installment:{exposure.installment_id}",
                    "position_kind": "installment_commitment",
                    "account_id": str(exposure.account_id),
                    "installment_id": str(exposure.installment_id),
                    "name": exposure.name,
                    "account_type": account.type,
                    "source_currency": exposure.currency,
                    "source_contribution": -exposure.contractual_remaining_amount,
                    "currency": base_currency,
                    "asset_amount": Decimal(0),
                    "liability_amount": amount_base,
                    "net_worth_contribution": -amount_base,
                    "is_liquid": account.is_liquid,
                    "debt_class": account.debt_class,
                    "included_in_liquid_assets": False,
                }
            )

        published_total_assets = quantize_currency_amount(total_assets, base_currency)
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
        }

        return {
            "coverage": coverage,
            "total_assets": (total_assets if exact else float(published_total_assets)),
            "total_liabilities": (
                total_liabilities if exact else float(published_total_liabilities)
            ),
            "net_worth": (
                total_assets - total_liabilities
                if exact
                else float(published_net_worth)
            ),
            "assets_breakdown": breakdown,
            "positions": positions,
            "financial_structure": financial_structure,
            "reporting_currency": base_currency,
        }

    async def _position_basis(self, session, ledger_id, resolved_dates):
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
        first_activity = await account_history_starts(session, ledger_id)
        return accounts, balance_series, exposure_series, first_activity

    async def _load_position_series(
        self,
        *,
        session=None,
        ledger_id,
        base_currency: str,
        position_dates: Sequence[date],
    ) -> dict[date, dict[str, Any]]:
        """Load actual ledger positions for many dates from one posting basis."""

        resolved_dates = tuple(sorted(set(position_dates)))
        if not resolved_dates:
            return {}

        if session is None:
            async with session_scope() as read_session:
                (
                    accounts,
                    balance_series,
                    exposure_series,
                    first_activity,
                ) = await self._position_basis(
                    read_session,
                    ledger_id,
                    resolved_dates,
                )
        else:
            (
                accounts,
                balance_series,
                exposure_series,
                first_activity,
            ) = await self._position_basis(
                session,
                ledger_id,
                resolved_dates,
            )
        rate_cache = await self._conversion_rates(
            [
                (account.currency, day)
                for day in resolved_dates
                for account in accounts
                if account.include_in_net_worth
                and _net_worth_account_visible_as_of(account, as_of=day)
                and balance_series[day].get(account.id)
            ]
            + [
                (exposure.currency, day)
                for day in resolved_dates
                for exposure in exposure_series[day]
                if any(
                    account.id == exposure.account_id
                    and account.include_in_net_worth
                    and _net_worth_account_visible_as_of(account, as_of=day)
                    for account in accounts
                )
            ],
            base_currency=base_currency,
            session=session,
            ledger_id=ledger_id,
        )
        positions: dict[date, dict[str, Any]] = {}
        for position_date in resolved_dates:
            coverage = position_coverage(
                accounts,
                balance_series[position_date],
                first_activity,
                position_date,
                exposure_series[position_date],
            )
            if coverage["availability"] != "available":
                positions[position_date] = {
                    "reporting_currency": base_currency,
                    "net_worth": None,
                    "financial_structure": {"liquid_assets": None},
                    "coverage": coverage,
                }
                continue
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
                asset_amount, liability_amount, _ = _split_net_worth_balance(
                    account_type=account.type,
                    balance=balance,
                )
                total_assets += asset_amount
                total_liabilities += liability_amount
                if asset_amount > 0 and account.type == "asset" and account.is_liquid:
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
                "coverage": coverage,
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
            session=None,
            ledger_id=ledger_id,
            base_currency=base_currency,
            position_dates=position_dates,
        )
        published_positions = {
            as_of: {
                "reporting_currency": base_currency,
                "coverage": position.get("coverage"),
                "net_worth": (
                    quantize_currency_amount(
                        Decimal(str(position["net_worth"])), base_currency
                    )
                    if position["net_worth"] is not None
                    else None
                ),
                "financial_structure": {
                    "liquid_assets": (
                        quantize_currency_amount(
                            Decimal(
                                str(position["financial_structure"]["liquid_assets"])
                            ),
                            base_currency,
                        )
                        if position["financial_structure"]["liquid_assets"] is not None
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
            session=None,
            ledger_id=ledger_id,
            base_currency=base_currency,
            position_dates=resolved_dates,
        )

        flow: dict[str, Any] | None = None
        if flow_buckets:
            assert flow_start_date is not None
            assert flow_end_date is not None
            period = await self.get_cashflow_period(
                start_date=flow_start_date,
                end_date=flow_end_date,
                buckets=flow_buckets,
            )
            flow = {key: period[key] for key in ("reporting_currency", "buckets")}
        return {
            "ledger_id": str(ledger_id),
            "reporting_currency": base_currency,
            "positions": positions,
            "flow": flow,
        }

    async def resolve_cashflow_window(
        self, *, period: str, as_of: date, start_date=None, end_date=None
    ) -> CashFlowWindow:
        """Resolve the same calendar selection used by income and expense reads."""
        start, end, _ = resolve_period_bounds(
            period=period,
            as_of=as_of,
            start_date=start_date.isoformat()
            if isinstance(start_date, date)
            else start_date,
            end_date=end_date.isoformat() if isinstance(end_date, date) else end_date,
        )
        if start is None:
            async with session_scope() as session:
                ledger_id = await self._analytics_ledger_id(session)
                source = posted_flow_relation(
                    ledger_id=ledger_id,
                    end_date=as_of,
                    economic_only=True,
                    respect_ei_exclusion=True,
                ).subquery()
                first = await session.scalar(select(func.min(source.c.occurred_at)))
            start = (first or as_of).replace(day=1)
        window = CashFlowWindow.resolve(
            mode=CashFlowWindowMode.CUSTOM,
            months=1,
            as_of=as_of,
            start_date=start,
            end_date=end,
        )
        return window

    async def get_flow_summary_inputs(
        self, *, window: CashFlowWindow
    ) -> LedgerFlowSummaryInputs:
        """Reduce monthly and MTD views together over one native posted relation."""
        from vestry.ledger.services.reported_flow import (
            monthly_cashflow_relation,
            monthly_records,
        )
        from vestry.postgres_relations import PostgresRelations

        current_start, current_end, prior_start, prior_end = _mtd_comparison_bounds(
            window.as_of
        )
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            currency = await self._reporting_currency(session, ledger_id)
            scope = FinancialAnalysisScope.create(
                ledger_id=str(ledger_id),
                window=window,
                reporting_currency=currency,
                category_view=CategoryView.ROOT,
            )
            statement = await self.reporting_flow_relation(
                session=session,
                ledger_id=ledger_id,
                base_currency=currency,
                start_bound=min(window.start_date, prior_start),
                end_bound=window.as_of,
                respect_ei_exclusion=scope.respect_ei_exclusion,
            )
            plan = PostgresRelations()
            flows = plan.bind("reporting_flows", statement)
            monthly = flows.filter(
                flows.transaction_date.between(window.start_date, window.end_date)
            )
            comparisons = flows.aggregate(
                **{
                    f"{period}_mtd_{kind}": flows.amount_base.sum(
                        where=(flows.type == kind)
                        & flows.transaction_date.between(start, end)
                    ).fill_null(0)
                    for period, start, end in (
                        ("current", current_start, current_end),
                        ("prior", prior_start, prior_end),
                    )
                    for kind in ("expense", "income")
                }
            )
            records = await plan.execute_results(
                session,
                {"monthly": monthly_cashflow_relation(monthly), "mtd": comparisons},
            )
        periods = {
            "current_period": {
                "start_date": current_start.isoformat(),
                "end_date": current_end.isoformat(),
            },
            "prior_period": {
                "start_date": prior_start.isoformat(),
                "end_date": prior_end.isoformat(),
            },
        }
        mtd = records["mtd"][0]
        return LedgerFlowSummaryInputs(
            scope=scope,
            cash_flow=monthly_records(records["monthly"], window),
            expense_mtd={
                **periods,
                "current_mtd_expense": mtd["current_mtd_expense"],
                "prior_mtd_expense": mtd["prior_mtd_expense"],
            },
            income_mtd={
                **periods,
                "current_mtd_income": mtd["current_mtd_income"],
                "prior_mtd_income": mtd["prior_mtd_income"],
            },
        )

    async def get_monthly_cashflow(
        self,
        *,
        scope: FinancialAnalysisScope,
        tag: str | None = None,
    ) -> list[dict[str, Any]]:
        """Execute the same scope carried by the returned financial analysis."""

        from vestry.ledger.services.reported_flow import (
            monthly_cashflow_relation,
            monthly_records,
        )
        from vestry.postgres_relations import PostgresRelations

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            statement = await self.reporting_flow_relation(
                session=session,
                ledger_id=ledger_id,
                base_currency=scope.reporting_currency,
                start_bound=scope.window.start_date,
                end_bound=scope.window.end_date,
                respect_ei_exclusion=scope.respect_ei_exclusion,
                tag=tag,
            )
            plan = PostgresRelations()
            flows = plan.bind("reporting_flows", statement)
            rows = await plan.execute(session, monthly_cashflow_relation(flows))
        return monthly_records(rows, scope.window)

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

        from vestry.ledger.services.reported_flow import interval_cashflow_relation
        from vestry.postgres_relations import PostgresRelations

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._reporting_currency(session, ledger_id)
            statement = await self.reporting_flow_relation(
                session=session,
                ledger_id=ledger_id,
                base_currency=base_currency,
                start_bound=start_date,
                end_bound=end_date,
                respect_ei_exclusion=True,
            )
            plan = PostgresRelations()
            flows = plan.bind("period_flows", statement)
            intervals = interval_cashflow_relation(flows, buckets)
            records = await plan.execute_results(
                session,
                {
                    "intervals": intervals,
                    "total": intervals.aggregate(
                        income=intervals.income.sum().fill_null(0),
                        expense=intervals.expense.sum().fill_null(0),
                    ),
                },
            )
        totals = {row["interval"]: row for row in records["intervals"]}
        return {
            "reporting_currency": base_currency,
            **records["total"][0],
            "buckets": [
                {
                    "start_date": bucket_start,
                    "end_date": bucket_end,
                    "income": totals.get(index, {}).get("income", Decimal(0)),
                    "expense": totals.get(index, {}).get("expense", Decimal(0)),
                }
                for index, (bucket_start, bucket_end) in enumerate(buckets)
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

            target_months = await self._resilience_target_months(session, ledger_id)
            upcoming_subscriptions = await self._subscription_payment_projections(
                session=session,
                ledger_id=ledger_id,
                start=anchor,
                end=horizon,
            )
            minimum_debt_service = await self._debt_payment_projections(
                session=session,
                ledger_id=ledger_id,
                start=anchor,
                end=horizon,
            )

        rate_cache = await self._conversion_rates(
            [
                (currency, day)
                for _, currency, day in upcoming_subscriptions + minimum_debt_service
            ],
            base_currency=base_currency,
            session=None,
            ledger_id=ledger_id,
        )
        totals = []
        for projections in (upcoming_subscriptions, minimum_debt_service):
            total = Decimal("0")
            for amount, currency, day in projections:
                total += await self._convert_to_base(
                    amount=amount,
                    currency=currency,
                    base_currency=base_currency,
                    as_of=day,
                    session=None,
                    ledger_id=ledger_id,
                    rate_cache=rate_cache,
                )
            totals.append(total)
        upcoming_subscriptions, minimum_debt_service = totals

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

    async def _subscription_payment_projections(
        self,
        *,
        session,
        ledger_id,
        start: date,
        end: date,
    ) -> list[tuple[Decimal, str, date]]:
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

        states = await load_subscription_schedule_states(
            session, [row.id for row in rows]
        )
        projections = []
        for row in rows:
            revisions, bindings, pauses = states[row.id]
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
                projections.append(
                    (Decimal(str(row.amount or 0)), row.currency, occurrence.due_date)
                )
        return projections

    async def _debt_payment_projections(
        self,
        *,
        session,
        ledger_id,
        start: date,
        end: date,
    ) -> list[tuple[Decimal, str, date]]:
        projections = []

        cards = (
            await session.scalars(
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(
                    AccountModel.ledger_id == ledger_id,
                    AccountModel.type == "credit_card",
                )
            )
        ).all()
        statements = CreditCardStatementRepository(owner_user_id=self._owner_user_id)
        projected = await statements.project_statements(session, list(cards), start)
        for card in cards:
            # The same read-only projection feeds account summaries and the
            # locked statement refresh. Stored derived amounts/status are caches.
            for statement in projected[card.id]:
                if not start <= statement.cycle.due_date <= end:
                    continue
                remaining_minimum = resolve_payment_amount(
                    mode="minimum",
                    custom_amount=None,
                    minimum_due=statement.minimum_payment_due,
                    statement_balance=statement.statement_balance,
                    paid_amount=statement.paid_amount,
                    minimum_paid_amount=statement.settlement_cash_payments,
                    currency=card.currency,
                )
                if remaining_minimum > 0:
                    projections.append(
                        (remaining_minimum, card.currency, statement.cycle.due_date)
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
                    projections.append((amount, row.currency, due))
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
        return projections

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
            session=None,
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

        periods = {
            "current_period": {
                "start_date": start_current.isoformat(),
                "end_date": end_current.isoformat(),
            },
            "prior_period": {
                "start_date": start_prior.isoformat(),
                "end_date": end_prior.isoformat(),
            },
        }
        if is_expense:
            return {
                **periods,
                "days": days_out,
                "daily_average_expense": daily_avg,
                "current_window_total_expense": cur_total,
                "prior_window_total_expense": prior_total,
            }
        return {
            **periods,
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
    ) -> dict[str, Any]:
        today = as_of or ledger_business_date()
        start_current, _, start_prior, _ = _mtd_comparison_bounds(today)
        range_start = min(start_current, start_prior)

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            base_currency = await self._reporting_currency(session, ledger_id)
        flow_rows = await self.load_posted_flow_rows(
            session=None,
            ledger_id=ledger_id,
            base_currency=base_currency,
            start_bound=range_start,
            end_bound=today,
            tx_type=tx_type,
            respect_ei_exclusion=True,
            tag=tag,
        )

        return self._flow_mtd_from_rows(
            flow_rows, tx_type=tx_type, as_of=today, reporting_currency=base_currency
        )

    @staticmethod
    def _flow_mtd_from_rows(
        flow_rows, *, tx_type: str, as_of: date, reporting_currency: str
    ) -> dict[str, float]:
        start_current, today, start_prior, end_prior = _mtd_comparison_bounds(as_of)
        cur_total = Decimal("0")
        prior_total = Decimal("0")
        for row in flow_rows:
            if row["type"] != tx_type:
                continue
            d: date = row["transaction_date"]
            amt = Decimal(str(row["amount_base"]))
            if start_current <= d <= today:
                cur_total += amt
            if start_prior <= d <= end_prior:
                prior_total += amt

        periods = {
            "current_period": {
                "start_date": start_current.isoformat(),
                "end_date": today.isoformat(),
            },
            "prior_period": {
                "start_date": start_prior.isoformat(),
                "end_date": end_prior.isoformat(),
            },
        }
        if tx_type == "expense":
            return {
                **periods,
                "current_mtd_expense": _quantized_money_float(
                    cur_total, reporting_currency
                ),
                "prior_mtd_expense": _quantized_money_float(
                    prior_total, reporting_currency
                ),
            }
        return {
            **periods,
            "current_mtd_income": _quantized_money_float(cur_total, reporting_currency),
            "prior_mtd_income": _quantized_money_float(prior_total, reporting_currency),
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

            flows = await load_posted_flows(
                session=session,
                ledger_id=ledger_id,
                start_date=start_d,
                end_date=end_d,
                account_id=account_uuid,
            )
        rate_cache = await self._conversion_rates(
            [
                (flow.currency, flow.occurred_at)
                for flow in flows
                if not respect_ei_exclusion or not flow.exclude_from_ei
            ],
            base_currency=base_currency,
            session=None,
            ledger_id=ledger_id,
        )
        for flow in flows:
            if respect_ei_exclusion and flow.exclude_from_ei:
                continue
            amount_base = await self._convert_to_base(
                amount=abs(flow.amount_signed),
                currency=flow.currency,
                base_currency=base_currency,
                as_of=flow.occurred_at,
                session=None,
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
        from vestry.ledger.services.reported_flow import (
            category_breakdown_relation,
            category_records,
        )
        from vestry.postgres_relations import PostgresRelations

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            currency = await self._reporting_currency(session, ledger_id)
            if currency != scope.reporting_currency:
                raise RuntimeError("analysis scope reporting currency changed")
            statement = await self.reporting_flow_relation(
                session=session,
                ledger_id=ledger_id,
                base_currency=currency,
                start_bound=scope.window.start_date,
                end_bound=scope.window.end_date,
                tx_type=tx_type,
                respect_ei_exclusion=scope.respect_ei_exclusion,
                tag=tag,
            )
            plan = PostgresRelations()
            flows = plan.bind("reporting_flows", statement)
            rows = await plan.execute(
                session, category_breakdown_relation(flows, scope.category_view)
            )
        return category_records(rows, scope)

    async def get_cashflow_breakdowns(
        self, *, scope: FinancialAnalysisScope, tag: str | None = None
    ):
        """Compile five same-window projections over one native source graph."""
        from sqlalchemy import true

        from vestry.ledger.services.posted_flow import posted_tags_match
        from vestry.ledger.services.reported_flow import (
            category_breakdown_relation,
            category_records,
            monthly_cashflow_relation,
            monthly_records,
        )
        from vestry.postgres_relations import PostgresRelations

        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            currency = await self._reporting_currency(session, ledger_id)
            if currency != scope.reporting_currency:
                raise RuntimeError("analysis scope reporting currency changed")
            statement = await self.reporting_flow_relation(
                session=session,
                ledger_id=ledger_id,
                base_currency=currency,
                start_bound=scope.window.start_date,
                end_bound=scope.window.end_date,
                respect_ei_exclusion=scope.respect_ei_exclusion,
                tag=[tag, "Fixed Expenses", "Daily Expenses"] if tag else None,
            )
            source = statement.subquery("scoped_flows")
            filters = _normalize_filter_values(tag)
            statement = select(
                source,
                (
                    posted_tags_match(source.c.tags, filters) if filters else true()
                ).label("tag_primary"),
                posted_tags_match(source.c.tags, ("Fixed Expenses",)).label(
                    "tag_fixed"
                ),
                posted_tags_match(source.c.tags, ("Daily Expenses",)).label(
                    "tag_daily"
                ),
            )
            plan = PostgresRelations()
            flows = plan.bind("reporting_flows", statement)
            primary = flows.filter(flows.tag_primary)
            projections = {
                "primary": monthly_cashflow_relation(primary),
                "expenses": category_breakdown_relation(
                    primary.filter(primary.type == "expense"), scope.category_view
                ),
                "incomes": category_breakdown_relation(
                    primary.filter(primary.type == "income"), scope.category_view
                ),
                "fixed": monthly_cashflow_relation(flows.filter(flows.tag_fixed)),
                "daily": monthly_cashflow_relation(flows.filter(flows.tag_daily)),
            }
            rows = await plan.execute_results(session, projections)
        return (
            monthly_records(rows["primary"], scope.window),
            category_records(rows["expenses"], scope),
            category_records(rows["incomes"], scope),
            monthly_records(rows["fixed"], scope.window),
            monthly_records(rows["daily"], scope.window),
        )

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
                            CategoryModel.archived_at.is_(None),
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
        group_by: str | None = "category",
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
        group_by: str | None = "category",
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
            session=None,
            ledger_id=ledger_id,
            base_currency=currency,
            position_dates=tuple(position_date_by_label.values()),
        )

        flow_rows = await self.load_posted_flow_rows(
            session=None,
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

        # Group each booking by its saved parent, including after a reparent.
        rolled: dict[str, dict[str, dict[str, Decimal]]] = {}
        meta: dict[str, dict[str, Any]] = {}
        month_income: dict[str, Decimal] = dict.fromkeys(month_labels, Decimal("0"))
        month_expense: dict[str, Decimal] = dict.fromkeys(month_labels, Decimal("0"))
        calc_month_expense: dict[str, Decimal] = dict.fromkeys(
            calc_month_labels, Decimal("0")
        )

        def _ensure_bucket(key: str) -> dict[str, dict[str, Decimal]]:
            bucket = rolled.get(key)
            if bucket is None:
                bucket = {
                    "income": dict.fromkeys(calc_month_labels, Decimal("0")),
                    "expense": dict.fromkeys(calc_month_labels, Decimal("0")),
                }
                rolled[key] = bucket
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
                root_id = str(row["root_category_id"])
                parent_id = root_id if root_id != str(category_id) else None
                key = f"{parent_id}:{category_id}" if parent_id else str(category_id)
                meta.setdefault(
                    key,
                    {
                        "category_id": str(category_id),
                        "category_name": row["category_name"],
                        "category_path": row["category_path"],
                        "parent_id": parent_id,
                        "type": flow_type,
                        "icon_key": row.get("category_icon_key"),
                        "depth": 1 if parent_id else 0,
                    },
                )
                if parent_id:
                    meta.setdefault(
                        root_id,
                        {
                            "category_id": root_id,
                            "category_name": row["root_category_name"],
                            "category_path": row["root_category_name"],
                            "parent_id": None,
                            "type": flow_type,
                            "icon_key": None,
                            "depth": 0,
                        },
                    )
                    _ensure_bucket(root_id)[flow_type][month_key] += amount
            _ensure_bucket(key)[flow_type][month_key] += amount
            if flow_type == "expense":
                calc_month_expense[month_key] += amount
            if month_key in label_set:
                if flow_type == "income":
                    month_income[month_key] += amount
                else:
                    month_expense[month_key] += amount

        rows: list[dict[str, Any]] = []
        for key, totals in rolled.items():
            row_meta = meta[key]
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
            label: (
                _quantized_money_float(liquid, currency)
                if (
                    liquid := position_series[position_date_by_label[label]][
                        "financial_structure"
                    ].get("liquid_assets")
                )
                is not None
                else None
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
            burn_series.append(_quantized_money_float(avg_burn, currency))
            cash = cash_series_by_month[label]
            if cash is None:
                # Position coverage is unknown; flow-based burn remains valid,
                # but neither coverage metric can treat missing cash as zero.
                zero_income_coverage_series.append(None)
                survival_runway_series.append(None)
                continue
            cash_i = max(Decimal(str(cash)), Decimal("0"))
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
            category_ids = {
                self._coerce_uuid(value)
                for value in _normalize_filter_values(category_id)
            } or None
        flow_rows = await self.load_posted_flow_rows(
            session=None,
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
                    str(row.get("category_id")) in allowed
                    or (
                        include_descendants
                        and str(row.get("root_category_id")) in allowed
                    )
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
            row for row in flow_rows if isinstance(row.get("transaction_date"), date)
        ]
        observed_dates = [row["transaction_date"] for row in dated_rows]
        series_start = start_date or (min(observed_dates) if observed_dates else None)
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
                bucket_by_month[(bucket_start.year, bucket_start.month)] = bucket_start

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
            session=None,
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
            if bucket.get("category_icon_key") is None and row.get("category_icon_key"):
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
        group_by: str | None,
        sort_by: str,
        include_transactions: bool,
        top_n: int,
        category_match: str,
        category_view: str | None,
        total_key: str,
        list_key: str,
    ) -> dict[str, Any]:
        start_bound, end_bound, period_label = resolve_period_bounds(
            period=period,
            as_of=as_of,
            start_date=start_date,
            end_date=end_date,
        )
        from vestry.ledger.services.reported_flow import (
            period_breakdown_relation,
            select_reporting_flows,
        )
        from vestry.postgres_relations import PostgresRelations

        normalized_group_by = group_by.lower() if group_by else None
        normalized_category_view = CategoryView(
            category_view
            or (
                CategoryView.ROOT.value
                if normalized_group_by == "category"
                and (category_match or "exact").lower() == "root"
                else CategoryView.FULL_PATH.value
            )
        )
        filters = {
            "categories": categories,
            "exclude_categories": exclude_categories,
            "category_match": (category_match or "exact").lower(),
            "min_amount": min_amount,
            "max_amount": max_amount,
        }
        plan = PostgresRelations()
        async with session_scope() as session:
            ledger_id = await self._analytics_ledger_id(session)
            currency = await self._reporting_currency(session, ledger_id)
            source = plan.bind(
                "current_flows",
                await self.reporting_flow_relation(
                    session=session,
                    ledger_id=ledger_id,
                    base_currency=currency,
                    start_bound=start_bound,
                    end_bound=end_bound,
                    tx_type=tx_type,
                    respect_ei_exclusion=True,
                ),
            )
            selected = select_reporting_flows(source, **filters)
            projections = {
                "source": source.aggregate(
                    count=source.count(),
                    missing_category_history=source.missing_category_history.any(),
                ),
                "matched": selected.aggregate(
                    count=selected.count(),
                    total=selected.amount_base.sum().fill_null(0),
                ),
            }
            if normalized_group_by is not None:
                projections["groups"] = period_breakdown_relation(
                    selected,
                    group_by=normalized_group_by,
                    category_view=normalized_category_view,
                    sort_by=(sort_by or "amount").lower(),
                    top_n=top_n,
                )
            if compare_to:
                prev_start, prev_end = self._comparison_bounds(
                    compare_to=compare_to,
                    start_bound=start_bound,
                    end_bound=end_bound,
                )
                previous = select_reporting_flows(
                    plan.bind(
                        "previous_flows",
                        await self.reporting_flow_relation(
                            session=session,
                            ledger_id=ledger_id,
                            base_currency=currency,
                            start_bound=prev_start,
                            end_bound=prev_end,
                            tx_type=tx_type,
                            respect_ei_exclusion=True,
                        ),
                    ),
                    **filters,
                )
                projections["previous"] = previous.aggregate(
                    total=previous.amount_base.sum().fill_null(0),
                    missing_category_history=previous.missing_category_history.any(),
                )
            if include_transactions:
                projections["transactions"] = selected.order_by(
                    [selected.transaction_date, selected.id]
                ).select(
                    date=selected.transaction_date.strftime("%Y-%m-%d"),
                    description=selected.description,
                    category=selected.category_path,
                    amount=selected.amount_base,
                )
            records = await plan.execute_results(session, projections)

        if records["source"][0]["missing_category_history"] or (
            compare_to and records["previous"][0]["missing_category_history"]
        ):
            raise ValueError(
                "Posted category history is missing; run the category history migration"
            )
        total_value = records["matched"][0]["total"]
        trend = []
        list_items = []
        for record in records.get("groups", ()):
            row = {
                key: value
                for key, value in record.items()
                if key != "missing_category_history"
            }
            row["percentage"] = (
                row["amount"] / total_value * Decimal(100)
                if total_value > 0
                else Decimal(0)
            )
            if normalized_group_by in {"day", "week", "month"}:
                trend.append(row)
            else:
                list_items.append(
                    {
                        **row,
                        "currency": currency,
                        "category_view": normalized_category_view.value,
                    }
                )

        result: dict[str, Any] = {
            "period": period_label,
            "start_date": (
                start_bound.isoformat() if start_bound is not None else None
            ),
            "end_date": end_bound.isoformat() if end_bound is not None else None,
            total_key: total_value,
            list_key: list_items,
            "currency": currency,
            "source_transaction_count": records["source"][0]["count"],
            "matched_transaction_count": records["matched"][0]["count"],
            "filters": {
                "transaction_type": tx_type,
                "categories": categories,
                "exclude_categories": exclude_categories,
                "min_amount": min_amount,
                "max_amount": max_amount,
                "group_by": group_by,
                "sort_by": sort_by,
                "category_match": category_match,
                "category_view": normalized_category_view.value,
                "respect_ei_exclusion": True,
            },
        }

        if trend:
            result["trend"] = trend

        if compare_to:
            prev_total = records["previous"][0]["total"]
            change_amount = total_value - prev_total
            percentage_available = prev_total > 0
            change_pct = (
                change_amount / prev_total * Decimal("100")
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
                "prev_total": prev_total,
                "change_pct": change_pct,
                "percentage_state": (
                    MetricAvailability.AVAILABLE.value
                    if percentage_available
                    else MetricAvailability.UNAVAILABLE.value
                ),
                "percentage_unavailable_reason": (
                    None if percentage_available else "zero_baseline"
                ),
                "change_amount": change_amount,
            }

        if include_transactions:
            result["transactions"] = [
                {**row, "currency": currency} for row in records["transactions"]
            ]

        return result

    def _today(self) -> date:
        return ledger_business_date()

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
