"""
Account repository for self-hosted ledger.

Accounts are owned by a ledger and every read/write is tenant-scoped.
"""

from __future__ import annotations

import calendar
import uuid
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, or_, select, union_all
from sqlalchemy.orm import aliased, selectinload

from vestry.ledger.account_classification import account_classifications
from vestry.ledger.account_visibility import user_or_active_goal_funding_account
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
    normalize_currency_code,
    quantize_currency_amount,
    validate_currency_amount_precision,
)
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    AccountReconciliationModel,
    CreditCardProfileModel,
    CreditCardStatementModel,
    CreditCardStatementPaymentModel,
    CurrentTransactionModel,
    GoalFundingBindingModel,
    GoalFundingSourceModel,
    InstallmentModel,
    JournalEntryModel,
    LedgerModel,
    PostingModel,
    SubscriptionModel,
)
from vestry.ledger.reporting_context import load_reporting_currency
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.services.account_balance_changes import account_balance_changes
from vestry.ledger.services.account_balance_view import (
    AccountBalanceView,
    compute_account_balance_views,
)
from vestry.ledger.services.account_write_lock import lock_ledger_accounts_for_write
from vestry.ledger.services.credit_card_statements import (
    build_statement_drafts,
    first_statement_cycle_start,
)
from vestry.market.tools import MarketDataProvider

_CARD_NETWORKS = frozenset({"generic", "visa", "mastercard", "amex", "unionpay", "jcb"})
_ACCOUNT_TYPES = frozenset({"asset", "liability", "credit_card"})
_AUTOPAY_MODES = frozenset({"off", "minimum_due", "statement_balance", "full_balance"})
_MINIMUM_PAYMENT_RULES = frozenset({"issuer_default", "fixed_amount"})
_UNSET = object()


def _normalize_account_name_for_unique(name: str) -> str:
    return name.strip().casefold()


def _month_with_delta(year: int, month: int, delta: int) -> tuple[int, int]:
    zero_based = year * 12 + (month - 1) + delta
    target_year, target_month = divmod(zero_based, 12)
    return target_year, target_month + 1


def _day_in_month(year: int, month: int, preferred_day: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(preferred_day, last_day))


def current_credit_card_statement_window(
    statement_day: int | None,
    as_of: date | None = None,
) -> tuple[date, date] | None:
    if statement_day is None or statement_day < 1 or statement_day > 31:
        return None

    today = as_of or ledger_business_date()
    this_month_statement = _day_in_month(today.year, today.month, statement_day)
    if today < this_month_statement:
        next_statement = this_month_statement
    else:
        next_year, next_month = _month_with_delta(today.year, today.month, 1)
        next_statement = _day_in_month(next_year, next_month, statement_day)

    previous_year, previous_month = _month_with_delta(
        next_statement.year,
        next_statement.month,
        -1,
    )
    previous_statement = _day_in_month(previous_year, previous_month, statement_day)
    return previous_statement, next_statement


def compute_credit_card_statement_summary(
    *,
    statement_day: int | None,
    payment_due_day: int | None,
    as_of: date,
    flows: list[dict[str, Any]],
    first_cycle_start: date,
    opening_owed: Decimal = Decimal("0.00"),
    minimum_payment_rule: str | None = None,
    minimum_payment_fixed_amount: Decimal | None = None,
    carry_forward_disabled_closing_dates: set[date] | None = None,
    manual_close_dates_by_closing_date: dict[date, date] | None = None,
    currency: str,
) -> dict[str, Any] | None:
    # Single source of truth: derive the open-cycle headline from the same
    # draft pipeline the statement list uses, so the top-of-page number and the
    # open statement card can never diverge.
    if statement_day is None or payment_due_day is None:
        return None

    drafts = build_statement_drafts(
        statement_day=statement_day,
        payment_due_day=payment_due_day,
        opening_owed=opening_owed,
        minimum_payment_fixed_amount=minimum_payment_fixed_amount,
        as_of=as_of,
        flows=flows,
        first_cycle_start=first_cycle_start,
        minimum_payment_rule=minimum_payment_rule,
        carry_forward_disabled_closing_dates=carry_forward_disabled_closing_dates,
        manual_close_dates_by_closing_date=manual_close_dates_by_closing_date,
        currency=currency,
    )
    open_draft = next((draft for draft in drafts if draft.is_open), None)
    if open_draft is None:
        return None

    # Current balance incl. carryover is the open draft statement_balance.
    # "This cycle new" is gross cycle spend; positive inflows are paid_amount,
    # never a reduction to this owed/spend figure.
    this_cycle_new = quantize_currency_amount(
        max(open_draft.new_charges, Decimal("0")),
        currency,
    )
    return {
        "next_statement_amount": float(open_draft.statement_balance),
        "next_statement_new_charges": float(this_cycle_new),
        "next_statement_cycle_start": open_draft.cycle.cycle_start.isoformat(),
        "next_statement_cycle_end": open_draft.cycle.closing_date.isoformat(),
    }


def _normalize_card_network(value: str | None) -> str:
    if value is None or value == "":
        return "generic"
    candidate = str(value).strip().lower()
    return candidate if candidate in _CARD_NETWORKS else "generic"


def _normalize_card_last4(value: str | None) -> str | None:
    if value is None:
        return None
    candidate = str(value).strip()
    if candidate == "":
        return None
    if len(candidate) != 4 or not candidate.isdigit():
        raise ValueError("card_last4 must contain exactly 4 digits")
    return candidate


def _normalize_account_type(value: str) -> str:
    candidate = str(value).strip().lower()
    if candidate not in _ACCOUNT_TYPES:
        raise ValueError("account_type must be 'asset', 'liability', or 'credit_card'")
    return candidate


def _account_role_for_type(account_type: str) -> str:
    return "liability" if account_type == "credit_card" else account_type


def _normalize_autopay_mode(value: str | None) -> str | None:
    if value is None:
        return None
    candidate = str(value).strip().lower()
    if candidate in {"", "none", "null"}:
        return None
    if candidate not in _AUTOPAY_MODES:
        raise ValueError(f"Unsupported autopay_mode: {candidate}")
    return candidate


def _normalize_minimum_payment_rule(value: str | None) -> str | None:
    if value is None:
        return None
    candidate = str(value).strip().lower()
    if candidate in {"", "none", "null"}:
        return None
    if candidate not in _MINIMUM_PAYMENT_RULES:
        raise ValueError(f"Unsupported minimum_payment_rule: {candidate}")
    return candidate


def _normalize_day_of_month(value: Any) -> int | None:
    if value is None or value == "":
        return None
    day = int(value)
    if day < 1 or day > 31:
        raise ValueError("statement_day and payment_due_day must be between 1 and 31")
    return day


def _normalize_optional_uuid(value: Any) -> uuid.UUID | None:
    if value is None:
        return None
    candidate = str(value).strip()
    if candidate.lower() in {"", "none", "null"}:
        return None
    return uuid.UUID(candidate)


def _normalize_credit_card_payload(
    payload: dict[str, Any] | None,
    *,
    currency: str,
) -> dict[str, Any] | None:
    if payload is None:
        return None
    normalized = {
        "issuer": (str(payload.get("issuer")).strip() or None)
        if payload.get("issuer") is not None
        else None,
        "credit_limit": payload.get("credit_limit"),
        "statement_day": _normalize_day_of_month(payload.get("statement_day")),
        "payment_due_day": _normalize_day_of_month(payload.get("payment_due_day")),
        "autopay_mode": _normalize_autopay_mode(payload.get("autopay_mode")),
        "minimum_payment_rule": _normalize_minimum_payment_rule(
            payload.get("minimum_payment_rule")
        ),
        "minimum_payment_fixed_amount": payload.get("minimum_payment_fixed_amount"),
        "default_funding_account_id": _normalize_optional_uuid(
            payload.get("default_funding_account_id")
        ),
        "repayment_behavior": payload.get("repayment_behavior"),
        "apr": payload.get("apr"),
        "planned_monthly_payment": payload.get("planned_monthly_payment"),
    }
    if normalized["credit_limit"] is not None and normalized["credit_limit"] != "":
        limit = LedgerAccountRepository._validated_exact_money(
            normalized["credit_limit"],
            currency=currency,
            field="credit_limit",
        )
        if limit < 0:
            raise ValueError("credit_limit must be non-negative")
        normalized["credit_limit"] = limit
    else:
        normalized["credit_limit"] = None
    if normalized["minimum_payment_rule"] == "fixed_amount":
        fixed_amount = normalized["minimum_payment_fixed_amount"]
        if fixed_amount is None or fixed_amount == "":
            raise ValueError(
                "minimum_payment_fixed_amount is required when "
                "minimum_payment_rule='fixed_amount'"
            )
        amount = LedgerAccountRepository._validated_exact_money(
            fixed_amount,
            currency=currency,
            field="minimum_payment_fixed_amount",
        )
        if amount <= 0:
            raise ValueError("minimum_payment_fixed_amount must be greater than zero")
        normalized["minimum_payment_fixed_amount"] = amount
    else:
        normalized["minimum_payment_fixed_amount"] = None
    if normalized["repayment_behavior"] not in {None, "full", "minimum", "custom"}:
        raise ValueError("repayment_behavior must be full, minimum, or custom")
    for field in ("apr",):
        value = normalized[field]
        if value is not None and value != "":
            normalized[field] = Decimal(str(value))
        else:
            normalized[field] = None
    planned_payment = normalized["planned_monthly_payment"]
    normalized["planned_monthly_payment"] = (
        LedgerAccountRepository._validated_exact_money(
            planned_payment,
            currency=currency,
            field="planned_monthly_payment",
        )
        if planned_payment not in (None, "")
        else None
    )
    return normalized


class LedgerAccountRepository(LedgerRepositoryBase):
    """Tenant-scoped CRUD and listing operations for ledger accounts."""

    def __init__(
        self,
        ledger_id: str | None = None,
        *,
        market_data_provider: MarketDataProvider,
        owner_user_id: str | None = None,
    ) -> None:
        super().__init__(ledger_id=ledger_id, owner_user_id=owner_user_id)
        self._market_data_provider = market_data_provider

    def _scope_to_owner(self, stmt):
        if not self._owner_user_id:
            return stmt
        return stmt.join(
            LedgerModel,
            AccountModel.ledger_id == LedgerModel.id,
        ).where(LedgerModel.owner_user_id == self._owner_user_id)

    @staticmethod
    def _account_visibility_predicate(
        *,
        include_goal_virtual: bool,
        archived: bool = False,
    ):
        """Hide implementation accounts except active virtual savings Goals."""
        archive_predicate = (
            AccountModel.archived_at.is_not(None)
            if archived
            else AccountModel.archived_at.is_(None)
        )
        if not include_goal_virtual:
            return and_(AccountModel.is_system.is_(False), archive_predicate)

        return and_(
            archive_predicate,
            user_or_active_goal_funding_account(),
        )

    async def _ensure_account_name_available(
        self,
        session,
        *,
        ledger_id,
        name: str,
        exclude_account_id=None,
    ) -> None:
        normalized_name = _normalize_account_name_for_unique(name)
        if not normalized_name:
            raise ValueError("Account name cannot be blank")
        stmt = select(AccountModel.id).where(
            AccountModel.ledger_id == ledger_id,
            AccountModel.is_system.is_(False),
            func.lower(func.btrim(AccountModel.name)) == normalized_name,
        )
        if exclude_account_id is not None:
            stmt = stmt.where(AccountModel.id != exclude_account_id)
        duplicate_id = await session.scalar(stmt.limit(1))
        if duplicate_id is not None:
            raise ValueError(f"Account name '{name.strip()}' already exists")

    async def _validate_default_funding_account_id(
        self,
        session,
        *,
        ledger_id,
        funding_account_id,
    ) -> None:
        # Cross-currency defaults are allowed: statement payment already accepts
        # funding_amount + FX settlement when the funding account differs.
        if funding_account_id is None:
            return
        funding = await session.get(AccountModel, funding_account_id)
        if funding is None:
            raise ValueError("default_funding_account_id account not found")
        if funding.ledger_id != ledger_id:
            raise ValueError(
                "default_funding_account_id must belong to the same ledger"
            )
        if funding.is_system:
            raise ValueError("default_funding_account_id cannot be a system account")
        if funding.type != "asset":
            raise ValueError("default_funding_account_id must be an asset account")

    @staticmethod
    def _account_dependency_ids(
        account_id,
        *,
        confirmed_statements_only: bool,
    ):
        statement_ids = select(CreditCardStatementModel.id).where(
            CreditCardStatementModel.account_id == account_id
        )
        if confirmed_statements_only:
            statement_ids = statement_ids.where(
                CreditCardStatementModel.is_confirmed.is_(True)
            )

        posting_ids = select(PostingModel.id).where(
            PostingModel.account_id == account_id
        )
        return union_all(
            posting_ids,
            statement_ids,
            select(AccountReconciliationModel.id).where(
                AccountReconciliationModel.account_id == account_id
            ),
            select(SubscriptionModel.id).where(
                SubscriptionModel.account_id == account_id
            ),
            select(InstallmentModel.id).where(
                InstallmentModel.account_id == account_id
            ),
            select(GoalFundingBindingModel.goal_id).where(
                GoalFundingBindingModel.funding_account_id == account_id
            ),
            select(GoalFundingSourceModel.id).where(
                GoalFundingSourceModel.source_account_id == account_id
            ),
            select(CreditCardProfileModel.id).where(
                CreditCardProfileModel.default_funding_account_id == account_id
            ),
            select(AccountModel.id).where(AccountModel.linked_account_id == account_id),
        )

    async def _dependency_count(
        self,
        session,
        *,
        account_id,
        confirmed_statements_only: bool,
    ) -> int:
        dependency_ids = self._account_dependency_ids(
            account_id,
            confirmed_statements_only=confirmed_statements_only,
        ).subquery()
        dependency_count = await session.scalar(
            select(func.count()).select_from(dependency_ids)
        )
        return int(dependency_count or 0)

    async def _assert_structural_change_allowed(
        self,
        session,
        *,
        account: AccountModel,
    ) -> None:
        """Prevent currency/type reinterpretation once financial facts exist."""
        if Decimal(str(account.opening_balance or 0)) != Decimal("0"):
            raise ValueError(
                "Account currency and type cannot change after financial history exists"
            )

        if (
            await self._dependency_count(
                session,
                account_id=account.id,
                confirmed_statements_only=False,
            )
            > 0
        ):
            raise ValueError(
                "Account currency and type cannot change after financial history exists"
            )

    async def _assert_account_deletion_allowed(
        self,
        session,
        *,
        account: AccountModel,
    ) -> None:
        """Block deletion only for durable history or external dependencies."""
        if (
            await self._dependency_count(
                session,
                account_id=account.id,
                confirmed_statements_only=True,
            )
            > 0
        ):
            raise ValueError(
                "Account has financial history or active dependencies and "
                "cannot be deleted"
            )

    async def create_account(
        self,
        name: str,
        currency_code: str,
        account_type: str = "asset",
        liquidity_class: str | None = None,
        debt_class: str | None = None,
        opening_balance: Decimal = Decimal("0"),
        opening_balance_as_of: date | None = None,
        include_net_worth: bool = True,
        notes: str | None = None,
        display_order: int = 0,
        card_network: str = "generic",
        card_last4: str | None = None,
        credit_card: dict[str, Any] | None = None,
        seed_statement: dict[str, Any] | None = None,
        business_date: date | None = None,
    ) -> dict[str, Any]:

        account_type = _normalize_account_type(account_type)
        liquidity_class, debt_class = account_classifications(
            account_type,
            liquidity_class=liquidity_class,
            debt_class=debt_class,
        )
        currency_code = normalize_currency_code(currency_code)
        normalized_opening_balance = self._validated_opening_balance(
            account_type=account_type,
            opening_balance=opening_balance,
            currency=currency_code,
        )
        async with session_scope() as session:
            # Use resolved ledger_id only for the FK constraint
            ledger_id = await self._resolve_ledger_id(session)
            account_name = name.strip()
            await self._ensure_account_name_available(
                session,
                ledger_id=ledger_id,
                name=account_name,
            )
            normalized_credit_card = _normalize_credit_card_payload(
                credit_card,
                currency=currency_code,
            )
            is_credit_card = account_type == "credit_card"
            if (
                normalized_credit_card is not None or seed_statement is not None
            ) and not is_credit_card:
                raise ValueError(
                    "credit_card metadata requires account_type='credit_card'"
                )
            if normalized_credit_card is not None:
                await self._validate_default_funding_account_id(
                    session,
                    ledger_id=ledger_id,
                    funding_account_id=normalized_credit_card.get(
                        "default_funding_account_id"
                    ),
                )
            effective_business_date = business_date or ledger_business_date()
            if (
                opening_balance_as_of is not None
                and opening_balance_as_of > effective_business_date
            ):
                raise ValueError("opening_balance_as_of cannot be in the future")
            effective_opening_date = opening_balance_as_of
            if (
                normalized_opening_balance != Decimal("0")
                and effective_opening_date is None
            ):
                effective_opening_date = effective_business_date
            account = AccountModel(
                ledger_id=ledger_id,
                name=account_name,
                type=account_type,
                liquidity_class=liquidity_class,
                debt_class=debt_class,
                currency=currency_code.upper(),
                opening_balance=normalized_opening_balance,
                opening_balance_as_of=effective_opening_date,
                opening_balance_recorded_at=(
                    datetime.now(UTC)
                    if normalized_opening_balance != Decimal("0")
                    else None
                ),
                include_in_net_worth=include_net_worth,
                notes=notes,
                display_order=display_order,
                card_network=_normalize_card_network(card_network),
                card_last4=_normalize_card_last4(card_last4),
            )
            session.add(account)
            await session.flush()
            if is_credit_card:
                account.credit_card_profile = CreditCardProfileModel(
                    account_id=account.id,
                    **(normalized_credit_card or {}),
                )
                await session.flush()
            if seed_statement is not None:
                try:
                    closing_date = self._required_date(
                        seed_statement["closing_date"],
                        field_name="seed_statement.closing_date",
                    )
                    due_date = self._required_date(
                        seed_statement["due_date"],
                        field_name="seed_statement.due_date",
                    )
                    statement_balance = self._validated_exact_money(
                        seed_statement["statement_balance"],
                        currency=currency_code,
                        field="seed_statement.statement_balance",
                    )
                    minimum_due = self._validated_exact_money(
                        seed_statement["minimum_due"],
                        currency=currency_code,
                        field="seed_statement.minimum_due",
                    )
                except KeyError as exc:
                    raise ValueError(
                        f"seed_statement.{exc.args[0]} is required"
                    ) from exc
                await CreditCardStatementRepository(
                    ledger_id=str(ledger_id),
                    owner_user_id=self._owner_user_id,
                ).create_confirmed_statement(
                    account_id=str(account.id),
                    statement_balance=statement_balance,
                    closing_date=closing_date,
                    due_date=due_date,
                    minimum_payment_due=minimum_due,
                    session=session,
                    as_of=effective_business_date,
                )
            # `_to_account_dict` is synchronous. Ensure the async relationship is
            # loaded before leaving SQLAlchemy's greenlet context, including for
            # ordinary asset accounts with no credit-card profile.
            await session.refresh(account, attribute_names=["credit_card_profile"])
            balance_view = (
                await self._balance_views_for_accounts_batch(session, [account])
            )[account.id]
            statement_summaries = await self._statement_summary_for_accounts_batch(
                session, [account]
            )
            return self._to_account_dict(
                account,
                balance_view,
                statement_summary=statement_summaries.get(account.id),
            )

    @staticmethod
    def _required_date(value: date | str, *, field_name: str) -> date:
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            try:
                return date.fromisoformat(value)
            except ValueError as exc:
                raise ValueError(f"{field_name} must be an ISO date") from exc
        raise ValueError(f"{field_name} must be a date")

    @staticmethod
    def _normalize_opening_balance(
        *,
        account_type: str,
        opening_balance: Decimal,
    ) -> Decimal:
        """Store liabilities as negative net-worth balances.

        Account creation forms ask users for an amount owed, which is naturally
        entered as a positive magnitude. The ledger sign convention is enforced
        here so every client (web, CLI, onboarding, imports) produces the same
        liability balance.
        """
        if account_type.strip().lower() in {"liability", "credit_card"}:
            return -abs(opening_balance)
        return opening_balance

    @classmethod
    def _validated_exact_money(
        cls,
        value: Decimal | int | str,
        *,
        currency: str,
        field: str,
    ) -> Decimal:
        if isinstance(value, bool | float):
            raise ValueError(f"{field} must use an exact decimal value")
        return validate_currency_amount_precision(cls._to_decimal(value), currency)

    @classmethod
    def _validated_opening_balance(
        cls,
        *,
        account_type: str,
        opening_balance: Decimal | int | str,
        currency: str,
    ) -> Decimal:
        amount = cls._normalize_opening_balance(
            account_type=account_type,
            opening_balance=cls._validated_exact_money(
                opening_balance,
                currency=currency,
                field="opening_balance",
            ),
        )
        return amount

    async def get_account_by_id(
        self,
        account_id: str,
        *,
        archived: bool = False,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            stmt = (
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(
                    AccountModel.id == self._coerce_uuid(account_id),
                    self._account_visibility_predicate(
                        include_goal_virtual=True,
                        archived=archived,
                    ),
                )
            )
            stmt = self._scope_to_owner(stmt)
            account = (await session.execute(stmt)).scalars().first()
            if account is None:
                return None
            balance_view = (
                await self._balance_views_for_accounts_batch(session, [account])
            )[account.id]
            statement_summaries = await self._statement_summary_for_accounts_batch(
                session, [account]
            )
            activity_by_id = await self._last_activity_date_by_account_ids(
                session, [account.id]
            )
            managed_goal_ids = await self._managed_goal_ids_by_account_ids(
                session, [account.id]
            )
            return self._to_account_dict(
                account,
                balance_view,
                statement_summary=statement_summaries.get(account.id),
                last_activity_date=activity_by_id.get(account.id),
                managed_by_goal_id=managed_goal_ids.get(account.id),
            )

    async def get_account_preview(self, account_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            account_uuid = self._coerce_uuid(account_id)
            stmt = (
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(
                    AccountModel.id == account_uuid,
                    self._account_visibility_predicate(include_goal_virtual=True),
                )
            )
            stmt = self._scope_to_owner(stmt)
            account = (await session.execute(stmt)).scalars().first()
            if account is None:
                return None

            balance_view = (
                await self._balance_views_for_accounts_batch(session, [account])
            )[account.id]
            statement_summaries = await self._statement_summary_for_accounts_batch(
                session, [account]
            )
            activity_by_id = await self._last_activity_date_by_account_ids(
                session, [account.id]
            )
            managed_goal_ids = await self._managed_goal_ids_by_account_ids(
                session, [account.id]
            )
            account_payload = self._to_account_dict(
                account,
                balance_view,
                statement_summary=statement_summaries.get(account.id),
                last_activity_date=activity_by_id.get(account.id),
                managed_by_goal_id=managed_goal_ids.get(account.id),
            )

            source_account = aliased(AccountModel)
            destination_account = aliased(AccountModel)
            tx_stmt = (
                select(
                    CurrentTransactionModel,
                    source_account.name.label("source_account_name"),
                    destination_account.name.label("destination_account_name"),
                )
                .join(
                    source_account,
                    (source_account.id == CurrentTransactionModel.account_id)
                    & (source_account.ledger_id == CurrentTransactionModel.ledger_id),
                )
                .outerjoin(
                    destination_account,
                    (
                        destination_account.id
                        == CurrentTransactionModel.counter_account_id
                    )
                    & (
                        destination_account.ledger_id
                        == CurrentTransactionModel.ledger_id
                    ),
                )
                .where(
                    CurrentTransactionModel.ledger_id == account.ledger_id,
                    or_(
                        CurrentTransactionModel.account_id == account.id,
                        CurrentTransactionModel.counter_account_id == account.id,
                    ),
                )
                .order_by(
                    CurrentTransactionModel.date.desc(),
                    CurrentTransactionModel.created_at.desc(),
                )
                .limit(3)
            )
            transactions = (await session.execute(tx_stmt)).all()
            return {
                "account": account_payload,
                "recent_transactions": [
                    self._to_preview_transaction_dict(
                        tx,
                        source_account_name=source_name,
                        destination_account_name=destination_name,
                    )
                    for tx, source_name, destination_name in transactions
                ],
            }

    async def update_account(
        self,
        account_id: str,
        name: str | None = None,
        currency_code: str | None = None,
        include_net_worth: bool | None = None,
        notes: str | None = None,
        opening_balance: Decimal | None = None,
        account_type: str | None = None,
        liquidity_class: str | None | object = _UNSET,
        debt_class: str | None | object = _UNSET,
        card_network: str | None = None,
        card_last4: str | None | object = _UNSET,
        credit_card: dict[str, Any] | None | object = _UNSET,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            stmt = (
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(AccountModel.id == self._coerce_uuid(account_id))
            )
            stmt = self._scope_to_owner(stmt)
            account = (await session.execute(stmt)).scalars().first()
            if account is None:
                return None
            account = (
                await lock_ledger_accounts_for_write(
                    session,
                    ledger_id=account.ledger_id,
                    account_ids=[account.id],
                )
            )[account.id]
            if account.is_system and (
                any(
                    value is not None
                    for value in (
                        name,
                        currency_code,
                        include_net_worth,
                        notes,
                        opening_balance,
                        account_type,
                        card_network,
                    )
                )
                or card_last4 is not _UNSET
                or credit_card is not _UNSET
            ):
                return None

            next_account_type = (
                _normalize_account_type(account_type)
                if account_type is not None
                else account.type
            )
            classification_type_changed = next_account_type != account.type
            next_liquidity_class, next_debt_class = account_classifications(
                next_account_type,
                liquidity_class=(
                    None
                    if classification_type_changed and liquidity_class is _UNSET
                    else (
                        account.liquidity_class
                        if liquidity_class is _UNSET
                        else liquidity_class
                    )
                ),
                debt_class=(
                    None
                    if classification_type_changed and debt_class is _UNSET
                    else account.debt_class
                    if debt_class is _UNSET
                    else debt_class
                ),
            )
            next_currency = (
                normalize_currency_code(currency_code)
                if currency_code is not None
                else account.currency
            )
            next_opening_balance = (
                self._validated_opening_balance(
                    account_type=next_account_type,
                    opening_balance=opening_balance,
                    currency=next_currency,
                )
                if opening_balance is not None
                else validate_currency_amount_precision(
                    Decimal(account.opening_balance),
                    next_currency,
                )
            )
            if (
                next_account_type != account.type
                or next_currency != account.currency
                or (
                    opening_balance is not None
                    and next_opening_balance != account.opening_balance
                )
            ):
                await self._assert_structural_change_allowed(
                    session,
                    account=account,
                )

            if name is not None:
                account_name = name.strip()
                await self._ensure_account_name_available(
                    session,
                    ledger_id=account.ledger_id,
                    name=account_name,
                    exclude_account_id=account.id,
                )
                account.name = account_name
            if currency_code is not None:
                account.currency = next_currency
            if account_type is not None:
                account.type = next_account_type
            account.liquidity_class = next_liquidity_class
            account.debt_class = next_debt_class
            if include_net_worth is not None:
                account.include_in_net_worth = include_net_worth
            if notes is not None:
                account.notes = notes
            if opening_balance is not None:
                account.opening_balance = next_opening_balance
                if account.opening_balance != Decimal("0"):
                    account.opening_balance_as_of = ledger_business_date()
                    account.opening_balance_recorded_at = datetime.now(UTC)
                else:
                    account.opening_balance_recorded_at = None
            if card_network is not None:
                account.card_network = _normalize_card_network(card_network)
            if card_last4 is not _UNSET:
                account.card_last4 = _normalize_card_last4(card_last4)
            normalized_credit_card = (
                _normalize_credit_card_payload(
                    credit_card,
                    currency=next_currency,
                )
                if credit_card is not _UNSET
                else _UNSET
            )
            has_credit_card_payload = (
                normalized_credit_card is not _UNSET
                and normalized_credit_card is not None
            )
            if has_credit_card_payload and next_account_type != "credit_card":
                raise ValueError(
                    "credit_card metadata requires account_type='credit_card'"
                )
            if has_credit_card_payload:
                await self._validate_default_funding_account_id(
                    session,
                    ledger_id=account.ledger_id,
                    funding_account_id=normalized_credit_card.get(
                        "default_funding_account_id"
                    ),
                )
            if next_account_type == "credit_card":
                profile = account.credit_card_profile
                if profile is None:
                    profile = CreditCardProfileModel(account_id=account.id)
                    session.add(profile)
                    account.credit_card_profile = profile
                if has_credit_card_payload:
                    for field, value in normalized_credit_card.items():
                        setattr(profile, field, value)
            elif account.credit_card_profile is not None:
                await session.delete(account.credit_card_profile)

            await session.flush()
            balance_view = (
                await self._balance_views_for_accounts_batch(session, [account])
            )[account.id]
            statement_summaries = await self._statement_summary_for_accounts_batch(
                session, [account]
            )
            activity_by_id = await self._last_activity_date_by_account_ids(
                session, [account.id]
            )
            return self._to_account_dict(
                account,
                balance_view,
                statement_summary=statement_summaries.get(account.id),
                last_activity_date=activity_by_id.get(account.id),
            )

    async def _last_activity_date_by_account_ids(
        self,
        session,
        account_ids: list,
    ) -> dict:
        """Latest posted economic activity date per account."""
        if not account_ids:
            return {}
        stmt = (
            select(
                PostingModel.account_id,
                func.max(JournalEntryModel.occurred_at),
            )
            .join(
                JournalEntryModel,
                (JournalEntryModel.ledger_id == PostingModel.ledger_id)
                & (JournalEntryModel.id == PostingModel.journal_entry_id),
            )
            .where(
                PostingModel.account_id.in_(account_ids),
                JournalEntryModel.status == "posted",
            )
            .group_by(PostingModel.account_id)
        )
        out: dict = {}
        for aid, max_date in (await session.execute(stmt)).all():
            if aid is not None and max_date is not None:
                out[aid] = max_date
        return out

    async def _purchase_counts_for_accounts_batch(
        self,
        session,
        accounts: list[AccountModel],
        *,
        as_of: date,
    ) -> dict:
        """Count posted purchases over 90 dates, once per transaction.

        The current projection excludes void/superseded journal revisions;
        expense-only excludes transfers, repayments and income/refunds.
        """
        if not accounts:
            return {}
        stmt = (
            select(
                CurrentTransactionModel.account_id,
                func.count(CurrentTransactionModel.id),
            )
            .where(
                CurrentTransactionModel.ledger_id.in_(
                    {account.ledger_id for account in accounts}
                ),
                CurrentTransactionModel.account_id.in_(
                    [account.id for account in accounts]
                ),
                CurrentTransactionModel.type == "expense",
                CurrentTransactionModel.date >= as_of - timedelta(days=89),
                CurrentTransactionModel.date <= as_of,
            )
            .group_by(CurrentTransactionModel.account_id)
        )
        return {
            account_id: int(count)
            for account_id, count in (await session.execute(stmt)).all()
        }

    async def _managed_goal_ids_by_account_ids(
        self,
        session,
        account_ids: list,
    ) -> dict:
        """Resolve canonical Goal ownership for actively managed accounts."""

        if not account_ids:
            return {}
        stmt = select(
            GoalFundingBindingModel.funding_account_id,
            GoalFundingBindingModel.goal_id,
        ).where(
            GoalFundingBindingModel.funding_account_id.in_(account_ids),
            GoalFundingBindingModel.active_binding.is_(True),
        )
        return {
            account_id: str(goal_id)
            for account_id, goal_id in (await session.execute(stmt)).all()
        }

    async def get_account_identities(
        self,
        account_ids: list[str],
    ) -> list[dict[str, Any]]:
        """Resolve visible account identity without loading balance analytics."""

        if not account_ids:
            return []
        requested_ids = tuple(
            dict.fromkeys(self._coerce_uuid(item) for item in account_ids)
        )
        async with session_scope() as session:
            stmt = select(AccountModel).where(
                AccountModel.id.in_(requested_ids),
                self._account_visibility_predicate(
                    include_goal_virtual=True,
                    archived=False,
                ),
            )
            rows = (await session.execute(self._scope_to_owner(stmt))).scalars().all()
            managed_goal_ids = await self._managed_goal_ids_by_account_ids(
                session,
                [account.id for account in rows],
            )
            identities = {
                account.id: {
                    "id": str(account.id),
                    "name": account.name,
                    "type": account.type,
                    "currency_code": account.currency,
                    "card_network": account.card_network or "generic",
                    "card_last4": account.card_last4,
                    "is_system": bool(account.is_system),
                    "system_purpose": account.system_purpose,
                    "managed_by_goal_id": managed_goal_ids.get(account.id),
                }
                for account in rows
            }
        return [
            identities[account_id]
            for account_id in requested_ids
            if account_id in identities
        ]

    async def list_accounts(
        self,
        account_type: str | None = None,
        *,
        include_goal_virtual: bool = True,
        archived: bool = False,
        balance_as_of: date | None = None,
        include_balance_changes: bool = False,
    ) -> list[dict[str, Any]]:
        """List accounts visible to the current ledger owner."""
        async with session_scope() as session:
            stmt = (
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(
                    self._account_visibility_predicate(
                        include_goal_virtual=include_goal_virtual,
                        archived=archived,
                    )
                )
            )
            stmt = self._scope_to_owner(stmt)
            if account_type:
                if account_type == "liability":
                    stmt = stmt.where(
                        AccountModel.type.in_(("liability", "credit_card"))
                    )
                else:
                    stmt = stmt.where(AccountModel.type == account_type)
            stmt = stmt.order_by(
                AccountModel.display_order.asc(), AccountModel.created_at.asc()
            )
            rows = (await session.execute(stmt)).scalars().all()

            ledger_id = await self._resolve_ledger_id(session)
            reporting_currency = await load_reporting_currency(session, ledger_id)
            fx_service = LedgerFxService(
                market_data_provider=self._market_data_provider,
                ledger_id=self._ledger_id,
            )
            effective_date = balance_as_of or ledger_business_date()
            purchase_counts = await self._purchase_counts_for_accounts_batch(
                session, list(rows), as_of=effective_date
            )
            rate_cache: dict[tuple[str, str], Decimal] = {}
            balance_views = await self._balance_views_for_accounts_batch(
                session,
                list(rows),
                as_of=effective_date if include_balance_changes else balance_as_of,
            )
            previous_date = effective_date - timedelta(days=1)
            previous_views = (
                await self._balance_views_for_accounts_batch(
                    session, list(rows), as_of=previous_date
                )
                if include_balance_changes
                else {}
            )
            statement_summaries = await self._statement_summary_for_accounts_batch(
                session, list(rows)
            )
            activity_by_id = await self._last_activity_date_by_account_ids(
                session, [a.id for a in rows]
            )
            managed_goal_ids = await self._managed_goal_ids_by_account_ids(
                session, [a.id for a in rows]
            )
            out: list[dict[str, Any]] = []
            for account in rows:
                account_payload = self._to_account_dict(
                    account,
                    balance_views[account.id],
                    statement_summary=statement_summaries.get(account.id),
                    last_activity_date=activity_by_id.get(account.id),
                    managed_by_goal_id=managed_goal_ids.get(account.id),
                )
                reporting_balance = Decimal(str(account_payload["current_balance"]))
                account_currency = (account.currency or reporting_currency).upper()
                if account_currency != reporting_currency:
                    cache_key = (account_currency, reporting_currency)
                    rate = rate_cache.get(cache_key)
                    if rate is None:
                        rate = await fx_service.get_rate(
                            account_currency,
                            reporting_currency,
                            as_of=effective_date,
                            session=session,
                            ledger_id=ledger_id,
                        )
                        rate_cache[cache_key] = rate
                    reporting_balance *= rate
                account_payload["current_balance_reporting"] = quantize_currency_amount(
                    reporting_balance, reporting_currency
                )
                account_payload["reporting_currency"] = reporting_currency
                account_payload["purchase_count_90d"] = purchase_counts.get(
                    account.id, 0
                )
                if include_balance_changes:
                    opening_date = account.opening_balance_as_of
                    previous = previous_views[account.id].current_balance
                    if opening_date is not None and opening_date > previous_date:
                        previous = None
                    account_payload["balance_changes"] = asdict(
                        account_balance_changes(
                            current=balance_views[account.id].current_balance,
                            previous=previous,
                            opening=Decimal(str(account.opening_balance)),
                            currency=account_currency,
                            as_of=effective_date,
                            since=opening_date,
                        )
                    )
                out.append(account_payload)
            return out

    async def delete_account(self, account_id: str) -> bool:
        async with session_scope() as session:
            stmt = select(AccountModel).where(
                AccountModel.id == self._coerce_uuid(account_id)
            )
            stmt = self._scope_to_owner(stmt)
            account = (await session.execute(stmt)).scalars().first()
            if account is None:
                return False
            account = (
                await lock_ledger_accounts_for_write(
                    session,
                    ledger_id=account.ledger_id,
                    account_ids=[account.id],
                )
            )[account.id]
            if account.is_system:
                raise ValueError("System accounts cannot be deleted")
            try:
                await self._assert_account_deletion_allowed(
                    session,
                    account=account,
                )
            except ValueError as exc:
                raise ValueError(
                    "Account has financial history or active dependencies and "
                    "cannot be deleted"
                ) from exc
            await session.delete(account)
            return True

    async def archive_account(self, account_id: str) -> bool:
        return await self._set_account_archived(account_id, archived=True)

    async def restore_account(self, account_id: str) -> bool:
        return await self._set_account_archived(account_id, archived=False)

    async def _set_account_archived(self, account_id: str, *, archived: bool) -> bool:
        async with session_scope() as session:
            stmt = select(AccountModel).where(
                AccountModel.id == self._coerce_uuid(account_id)
            )
            stmt = self._scope_to_owner(stmt)
            account = (await session.execute(stmt)).scalars().first()
            if account is None:
                return False
            account = (
                await lock_ledger_accounts_for_write(
                    session,
                    ledger_id=account.ledger_id,
                    account_ids=[account.id],
                )
            )[account.id]
            if account.is_system:
                raise ValueError("System accounts cannot be archived")
            account.archived_at = datetime.now(UTC) if archived else None
            return True

    async def get_accounts_for_type(
        self, _transaction_type: str
    ) -> dict[str, list[dict[str, Any]]]:
        accounts = await self.list_accounts(include_goal_virtual=False)
        return {
            "source_accounts": accounts,
            "destination_accounts": accounts,
        }

    async def get_all_accounts(self) -> list[dict[str, Any]]:
        # Generic transaction, onboarding, and agent pickers intentionally exclude
        # Goal-owned virtual accounts.
        return await self.list_accounts(
            account_type=None,
            include_goal_virtual=False,
        )

    async def _balance_views_for_accounts_batch(
        self,
        session,
        accounts: list[AccountModel],
        *,
        as_of: date | None = None,
    ) -> dict[Any, AccountBalanceView]:
        return await compute_account_balance_views(
            session=session,
            accounts=accounts,
            fx_rate_resolver=LedgerFxService(
                market_data_provider=self._market_data_provider,
                ledger_id=self._ledger_id,
            ),
            as_of=as_of,
        )

    async def _statement_summary_for_accounts_batch(
        self,
        session,
        accounts: list[AccountModel],
    ) -> dict[Any, dict[str, Any] | None]:
        today = ledger_business_date()
        credit_accounts = [
            account
            for account in accounts
            if account.type == "credit_card"
            and account.credit_card_profile is not None
            and account.credit_card_profile.statement_day is not None
        ]
        summaries: dict[Any, dict[str, Any] | None] = {
            account.id: None for account in accounts
        }
        if not credit_accounts:
            return summaries

        account_ids = {account.id for account in credit_accounts}
        # Each card's home ledger; flows are scoped per-card to this ledger so
        # the summary headline matches the statement list (CreditCardStatement
        # repository scopes the same way).
        account_ledger: dict[Any, Any] = {
            account.id: account.ledger_id for account in credit_accounts
        }
        ledger_ids = set(account_ledger.values())
        first_cycle_starts: dict[Any, date] = {}
        for account in credit_accounts:
            created_at = account.created_at
            created_on = (
                created_at.date() if isinstance(created_at, datetime) else today
            )
            first_cycle_starts[account.id] = first_statement_cycle_start(
                created_on,
                account.credit_card_profile.statement_day,
            )
        if not first_cycle_starts:
            return summaries

        # Carryover requires every prior cycle's flows, so read back to the
        # earliest first_cycle_start across cards (not just the current window).
        min_start = min(first_cycle_starts.values())
        rows = (
            await session.execute(
                select(
                    CurrentTransactionModel.date,
                    CurrentTransactionModel.ledger_id,
                    CurrentTransactionModel.entry_kind,
                    CurrentTransactionModel.source_type,
                    PostingModel.account_id.label("touch_account_id"),
                    PostingModel.amount_signed.label("card_amount_signed"),
                    PostingModel.currency.label("card_currency"),
                    CreditCardStatementModel.closing_date.label("payment_closing_date"),
                )
                .join(
                    PostingModel,
                    (PostingModel.ledger_id == CurrentTransactionModel.ledger_id)
                    & (
                        PostingModel.journal_entry_id
                        == CurrentTransactionModel.journal_entry_id
                    ),
                )
                .outerjoin(
                    CreditCardStatementPaymentModel,
                    CreditCardStatementPaymentModel.transaction_id
                    == CurrentTransactionModel.id,
                )
                .outerjoin(
                    CreditCardStatementModel,
                    (
                        CreditCardStatementModel.id
                        == CreditCardStatementPaymentModel.statement_id
                    )
                    & (CreditCardStatementModel.account_id == PostingModel.account_id)
                    & (
                        CreditCardStatementModel.ledger_id
                        == CurrentTransactionModel.ledger_id
                    ),
                )
                .where(
                    CurrentTransactionModel.date >= min_start,
                    CurrentTransactionModel.date <= today,
                    CurrentTransactionModel.ledger_id.in_(ledger_ids),
                    PostingModel.account_id.in_(account_ids),
                    PostingModel.posting_role.in_(
                        ("source", "destination", "settlement", "primary")
                    ),
                )
            )
        ).all()

        flows_by_account: dict[Any, list[dict[str, Any]]] = {
            account.id: [] for account in credit_accounts
        }
        no_carry_by_account: dict[Any, set[date]] = {
            account.id: set() for account in credit_accounts
        }
        manual_close_by_account: dict[Any, dict[date, date]] = {
            account.id: {} for account in credit_accounts
        }
        for row in rows:
            flow = {
                "date": row.date,
                "card_amount_signed": row.card_amount_signed,
                "card_currency": row.card_currency,
                "entry_kind": row.entry_kind,
                "source_type": row.source_type,
                "payment_closing_date": row.payment_closing_date,
            }
            if (
                row.touch_account_id in flows_by_account
                and row.ledger_id == account_ledger[row.touch_account_id]
            ):
                flows_by_account[row.touch_account_id].append(flow)

        no_carry_rows = (
            await session.execute(
                select(
                    CreditCardStatementModel.account_id,
                    CreditCardStatementModel.closing_date,
                ).where(
                    CreditCardStatementModel.account_id.in_(account_ids),
                    CreditCardStatementModel.carry_forward_disabled.is_(True),
                )
            )
        ).all()
        for account_id, closing_date in no_carry_rows:
            no_carry_by_account.setdefault(account_id, set()).add(closing_date)

        manual_close_rows = (
            await session.execute(
                select(
                    CreditCardStatementModel.account_id,
                    CreditCardStatementModel.closing_date,
                    CreditCardStatementModel.manual_close_date,
                ).where(
                    CreditCardStatementModel.account_id.in_(account_ids),
                    CreditCardStatementModel.manual_close_date.is_not(None),
                )
            )
        ).all()
        for account_id, closing_date, manual_close_date in manual_close_rows:
            if manual_close_date is not None:
                manual_close_by_account.setdefault(account_id, {})[closing_date] = (
                    manual_close_date
                )

        for account in credit_accounts:
            profile = account.credit_card_profile
            opening_owed = max(
                -Decimal(str(account.opening_balance or 0)), Decimal("0.00")
            )
            summaries[account.id] = compute_credit_card_statement_summary(
                statement_day=profile.statement_day,
                payment_due_day=profile.payment_due_day,
                as_of=today,
                flows=flows_by_account.get(account.id, []),
                first_cycle_start=first_cycle_starts[account.id],
                opening_owed=opening_owed,
                minimum_payment_rule=profile.minimum_payment_rule,
                minimum_payment_fixed_amount=profile.minimum_payment_fixed_amount,
                carry_forward_disabled_closing_dates=no_carry_by_account.get(
                    account.id
                ),
                manual_close_dates_by_closing_date=manual_close_by_account.get(
                    account.id
                ),
                currency=account.currency,
            )
        return summaries

    def _to_account_dict(
        self,
        account: AccountModel,
        balance_view: AccountBalanceView,
        *,
        statement_summary: dict[str, Any] | None = None,
        last_activity_date: date | None = None,
        managed_by_goal_id: str | None = None,
    ) -> dict[str, Any]:
        effective_current_balance = balance_view.current_balance
        installment_outstanding_amount = balance_view.installment_outstanding_amount
        credit_card = self._serialize_credit_card_profile(
            account.credit_card_profile,
            current_balance=effective_current_balance,
            installment_outstanding_amount=installment_outstanding_amount,
            statement_summary=statement_summary,
        )
        return {
            "id": self._uuid_str(account.id),
            "name": account.name,
            "type": account.type,
            "liquidity_class": account.liquidity_class,
            "debt_class": account.debt_class,
            "currency_code": account.currency,
            "current_balance": effective_current_balance,
            "opening_balance_as_of": account.opening_balance_as_of,
            "archived_at": account.archived_at,
            "account_role": _account_role_for_type(account.type),
            "include_net_worth": account.include_in_net_worth,
            "is_system": bool(account.is_system),
            "system_purpose": account.system_purpose,
            "managed_by_goal_id": managed_by_goal_id,
            "notes": account.notes,
            "card_network": account.card_network or "generic",
            "card_last4": account.card_last4,
            "credit_card": credit_card,
            "last_activity_date": last_activity_date,
        }

    def _to_preview_transaction_dict(
        self,
        tx: CurrentTransactionModel,
        *,
        source_account_name: str,
        destination_account_name: str | None,
    ) -> dict[str, Any]:
        return {
            "id": self._uuid_str(tx.id),
            "transaction_type": tx.type,
            "amount": float(tx.amount),
            "currency": tx.currency,
            "transaction_date": tx.date.isoformat(),
            "description": tx.description,
            "source_account_id": self._uuid_str(tx.account_id),
            "source_account": source_account_name,
            "destination_account_id": self._uuid_str(tx.counter_account_id),
            "destination_account": (destination_account_name or ""),
        }

    def _serialize_credit_card_profile(
        self,
        profile: CreditCardProfileModel | None,
        *,
        current_balance: float,
        installment_outstanding_amount: float = 0.0,
        statement_summary: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        if profile is None:
            return None

        credit_limit = (
            float(profile.credit_limit)
            if profile and profile.credit_limit is not None
            else None
        )
        liability_balance = float(current_balance)
        current_owed = max(-liability_balance, 0.0)
        card_credit_balance = max(liability_balance, 0.0)
        installment_commitment = max(float(installment_outstanding_amount), 0.0)
        total_exposure_amount = current_owed
        available_credit = (
            (credit_limit - current_owed + card_credit_balance)
            if credit_limit is not None
            else None
        )
        utilization_pct = (
            (total_exposure_amount / credit_limit) * 100
            if credit_limit is not None and credit_limit > 0
            else None
        )

        return {
            "issuer": profile.issuer if profile else None,
            "credit_limit": credit_limit,
            "statement_day": profile.statement_day if profile else None,
            "payment_due_day": profile.payment_due_day if profile else None,
            "autopay_mode": profile.autopay_mode if profile else None,
            "minimum_payment_rule": profile.minimum_payment_rule if profile else None,
            "minimum_payment_fixed_amount": (
                float(profile.minimum_payment_fixed_amount)
                if profile and profile.minimum_payment_fixed_amount is not None
                else None
            ),
            "default_funding_account_id": (
                self._uuid_str(profile.default_funding_account_id)
                if profile and profile.default_funding_account_id is not None
                else None
            ),
            "repayment_behavior": profile.repayment_behavior if profile else None,
            "apr": (
                float(profile.apr) if profile and profile.apr is not None else None
            ),
            "planned_monthly_payment": (
                float(profile.planned_monthly_payment)
                if profile and profile.planned_monthly_payment is not None
                else None
            ),
            "installment_outstanding_amount": installment_commitment,
            "total_exposure_amount": total_exposure_amount,
            "available_credit": available_credit,
            "utilization_pct": utilization_pct,
            "next_statement_amount": (
                statement_summary.get("next_statement_amount")
                if statement_summary is not None
                else None
            ),
            "next_statement_new_charges": (
                statement_summary.get("next_statement_new_charges")
                if statement_summary is not None
                else None
            ),
            "next_statement_cycle_start": (
                statement_summary.get("next_statement_cycle_start")
                if statement_summary is not None
                else None
            ),
            "next_statement_cycle_end": (
                statement_summary.get("next_statement_cycle_end")
                if statement_summary is not None
                else None
            ),
        }
