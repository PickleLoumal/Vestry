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

from sqlalchemy import and_, func, or_, select, true, union_all
from sqlalchemy.exc import IntegrityError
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
    AccountBalanceObservationModel,
    AccountModel,
    AccountReconciliationModel,
    CreditCardProfileModel,
    CreditCardStatementModel,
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
from vestry.ledger.services.credit_card_statements import current_statement
from vestry.market.tools import MarketDataProvider

_CARD_NETWORKS = frozenset({"generic", "visa", "mastercard", "amex", "unionpay", "jcb"})
_ACCOUNT_TYPES = frozenset({"asset", "liability", "credit_card"})
_UNSET = object()


def _account_name(name: str) -> str:
    value = name.strip()
    if not value:
        raise ValueError("Account name cannot be blank")
    return value


async def _flush_accounts(session):
    try:
        await session.flush()
    except IntegrityError as exc:
        if (
            getattr(exc.orig.__cause__, "constraint_name", None)
            == "ux_accounts_ledger_normalized_name"
        ):
            raise ValueError("Account name already exists") from exc
        raise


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
        "default_funding_account_id": _normalize_optional_uuid(
            payload.get("default_funding_account_id")
        ),
        "repayment_behavior": payload.get("repayment_behavior"),
        "apr": payload.get("apr"),
        "planned_monthly_payment": payload.get("planned_monthly_payment"),
    }
    dates = {}
    for field in ("closing_date", "due_date"):
        value = payload.get(field)
        dates[field] = date.fromisoformat(value) if isinstance(value, str) else value
    if any(value is not None for value in dates.values()):
        if not all(isinstance(value, date) for value in dates.values()):
            raise ValueError("Provide closing_date and due_date together")
        if not dates["closing_date"] < dates["due_date"]:
            raise ValueError("Payment due date must follow the statement date")
        normalized.update(dates)
        # Internal accrual start; never a third user-editable date.
        closing = dates["closing_date"]
        normalized["cycle_start_date"] = payload.get(
            "cycle_start_date"
        ) or _day_in_month(
            *_month_with_delta(closing.year, closing.month, -1), closing.day
        )
        normalized["statement_day"] = dates["closing_date"].day
        normalized["payment_due_day"] = dates["due_date"].day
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
        archived: bool | None = False,
    ):
        """Filter lists by archive state; None keeps historical detail readable."""
        archive_predicate = (
            true()
            if archived is None
            else AccountModel.archived_at.is_not(None)
            if archived
            else AccountModel.archived_at.is_(None)
        )
        if not include_goal_virtual:
            return and_(AccountModel.is_system.is_(False), archive_predicate)

        return and_(
            archive_predicate,
            user_or_active_goal_funding_account(),
        )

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
        self._validate_funding_account(funding, ledger_id=ledger_id)

    @staticmethod
    def _validate_funding_account(funding, *, ledger_id):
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
                CreditCardStatementModel.confirmed_balance.is_not(None)
            )

        posting_ids = select(PostingModel.id).where(
            PostingModel.account_id == account_id
        )
        return union_all(
            posting_ids,
            statement_ids,
            select(AccountBalanceObservationModel.id).where(
                AccountBalanceObservationModel.account_id == account_id
            ),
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
        is_liquid: bool | None = None,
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
        return (
            await self.create_accounts(
                [
                    {
                        "name": name,
                        "currency_code": currency_code,
                        "account_type": account_type,
                        "is_liquid": is_liquid,
                        "debt_class": debt_class,
                        "opening_balance": opening_balance,
                        "opening_balance_as_of": opening_balance_as_of,
                        "include_net_worth": include_net_worth,
                        "notes": notes,
                        "display_order": display_order,
                        "card_network": card_network,
                        "card_last4": card_last4,
                        "credit_card": credit_card,
                        "seed_statement": seed_statement,
                        "business_date": business_date,
                    }
                ]
            )
        )[0]

    def _new_account(
        self,
        ledger_id,
        name: str,
        currency_code: str,
        account_type: str = "asset",
        is_liquid: bool | None = None,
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
    ):
        account_type = _normalize_account_type(account_type)
        is_liquid, debt_class = account_classifications(
            account_type,
            is_liquid=is_liquid,
            debt_class=debt_class,
        )
        currency_code = normalize_currency_code(currency_code)
        normalized_opening_balance = self._validated_opening_balance(
            account_type=account_type,
            opening_balance=opening_balance,
            currency=currency_code,
        )
        account_name = _account_name(name)
        normalized_credit_card = _normalize_credit_card_payload(
            credit_card,
            currency=currency_code,
        )
        is_credit_card = account_type == "credit_card"
        if (
            normalized_credit_card is not None or seed_statement is not None
        ) and not is_credit_card:
            raise ValueError("credit_card metadata requires account_type='credit_card'")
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
            id=uuid.uuid4(),
            ledger_id=ledger_id,
            name=account_name,
            type=account_type,
            is_liquid=is_liquid,
            debt_class=debt_class,
            currency=currency_code.upper(),
            opening_balance=normalized_opening_balance,
            opening_balance_as_of=effective_opening_date,
            opening_balance_recorded_at=(
                datetime.now(UTC) if effective_opening_date is not None else None
            ),
            include_in_net_worth=include_net_worth,
            notes=notes,
            display_order=display_order,
            card_network=_normalize_card_network(card_network),
            card_last4=_normalize_card_last4(card_last4),
            credit_card_profile=None,
        )
        return account, normalized_credit_card, seed_statement, effective_business_date

    async def create_accounts(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Create a set of accounts in one unit of work, including card profiles."""
        if not rows:
            return []
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            prepared = [self._new_account(ledger_id=ledger_id, **row) for row in rows]
            funding_ids = {
                profile["default_funding_account_id"]
                for _, profile, _, _ in prepared
                if profile and profile.get("default_funding_account_id")
            }
            funding = (
                {
                    row.id: row
                    for row in await session.scalars(
                        select(AccountModel).where(AccountModel.id.in_(funding_ids))
                    )
                }
                if funding_ids
                else {}
            )
            accounts = []
            for account, profile, _, _ in prepared:
                if profile:
                    funding_id = profile.get("default_funding_account_id")
                    if funding_id is not None:
                        self._validate_funding_account(
                            funding.get(funding_id), ledger_id=ledger_id
                        )
                    account.credit_card_profile = CreditCardProfileModel(
                        account_id=account.id, **profile
                    )
                accounts.append(account)
            session.add_all(accounts)
            await _flush_accounts(session)
            for account, _, seed_statement, effective_business_date in prepared:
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
                            currency=account.currency,
                            field="seed_statement.statement_balance",
                        )
                        minimum_due = self._validated_exact_money(
                            seed_statement["minimum_due"],
                            currency=account.currency,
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
            balance_views = await self._balance_views_for_accounts_batch(
                session, accounts
            )
            statement_summaries = await self._statement_summary_for_accounts_batch(
                session, accounts
            )
            return [
                self._to_account_dict(
                    account,
                    balance_views[account.id],
                    statement_summary=statement_summaries.get(account.id),
                )
                for account in accounts
            ]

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
        archived: bool | None = False,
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

    async def get_balance_history(
        self,
        account_id: str,
        *,
        months: int | None,
        monthly: bool = False,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> dict[str, Any] | None:
        from vestry.ledger.services.account_balance_history import (
            read_account_balance_history,
        )

        async with session_scope() as session:
            account = await session.scalar(
                self._scope_to_owner(
                    select(AccountModel).where(
                        AccountModel.id == self._coerce_uuid(account_id)
                    )
                )
            )
            if account is None:
                return None
            if self._ledger_id and str(account.ledger_id) != str(self._ledger_id):
                return None
            end = end_date or ledger_business_date()
            start = start_date
            if start is None and months is not None:
                year, month = _month_with_delta(end.year, end.month, -months)
                start = _day_in_month(year, month, end.day)
            return await read_account_balance_history(
                session=session,
                account=account,
                start=start,
                end=end,
                monthly=monthly,
                fx=LedgerFxService(
                    market_data_provider=self._market_data_provider,
                    ledger_id=self._ledger_id,
                ),
            )

    async def get_activity_summary(self, account_id: str) -> dict[str, Any]:
        """Account-currency activity and month change from posted ledger entries."""
        async with session_scope() as session:
            query = self._scope_to_owner(
                select(AccountModel).where(
                    AccountModel.id == self._coerce_uuid(account_id),
                    self._account_visibility_predicate(
                        include_goal_virtual=True, archived=None
                    ),
                )
            )
            account = await session.scalar(query)
            if account is None:
                raise ValueError("Account not found")
            today = ledger_business_date()
            amounts = (
                await session.scalars(
                    select(PostingModel.amount_signed)
                    .join(
                        JournalEntryModel,
                        JournalEntryModel.id == PostingModel.journal_entry_id,
                    )
                    .where(
                        PostingModel.account_id == account.id,
                        PostingModel.ledger_id == account.ledger_id,
                        JournalEntryModel.ledger_id == account.ledger_id,
                        JournalEntryModel.status == "posted",
                        JournalEntryModel.occurred_at <= today,
                    )
                )
            ).all()
            current = (
                await self._balance_views_for_accounts_batch(
                    session, [account], as_of=today
                )
            )[account.id].current_balance
            month_start = today.replace(day=1)
            previous = (
                await self._balance_views_for_accounts_batch(
                    session, [account], as_of=month_start - timedelta(days=1)
                )
            )[account.id].current_balance
            return {
                "inflow": sum(
                    (amount for amount in amounts if amount > 0), Decimal("0")
                ),
                "outflow": -sum(
                    (amount for amount in amounts if amount < 0), Decimal("0")
                ),
                "month_change_percent": float(
                    (current - previous) / abs(previous) * 100
                )
                if previous
                else None,
            }

    async def get_account_preview(self, account_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            account_uuid = self._coerce_uuid(account_id)
            stmt = (
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(
                    AccountModel.id == account_uuid,
                    self._account_visibility_predicate(
                        include_goal_virtual=True, archived=None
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
        notes: str | None | object = _UNSET,
        opening_balance: Decimal | None = None,
        opening_balance_as_of: date | None = None,
        display_order: int | None = None,
        account_type: str | None = None,
        is_liquid: bool | None | object = _UNSET,
        debt_class: str | None | object = _UNSET,
        card_network: str | None = None,
        card_last4: str | None | object = _UNSET,
        credit_card: dict[str, Any] | None | object = _UNSET,
        expected_credit_card_cycle: tuple[date, date] | None | object = _UNSET,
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
                        opening_balance,
                        opening_balance_as_of,
                        display_order,
                        account_type,
                        card_network,
                    )
                )
                or notes is not _UNSET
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
            next_is_liquid, next_debt_class = account_classifications(
                next_account_type,
                is_liquid=(
                    None
                    if classification_type_changed and is_liquid is _UNSET
                    else (account.is_liquid if is_liquid is _UNSET else is_liquid)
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
                opening_balance_as_of is not None
                and opening_balance_as_of > ledger_business_date()
            ):
                raise ValueError("opening_balance_as_of cannot be in the future")
            if display_order is not None and display_order < 0:
                raise ValueError("display_order must be non-negative")
            if (
                next_account_type != account.type
                or (
                    opening_balance_as_of is not None
                    and opening_balance_as_of != account.opening_balance_as_of
                )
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

            profile = account.credit_card_profile
            merged_credit_card = credit_card
            cycle_fields = ("cycle_start_date", "closing_date", "due_date")
            requested_cycle = isinstance(credit_card, dict) and any(
                credit_card.get(field) is not None
                for field in ("closing_date", "due_date")
            )
            if (
                credit_card is not _UNSET
                and credit_card is not None
                and profile is not None
            ):
                merged_credit_card = {
                    **{
                        column.name: getattr(profile, column.name)
                        for column in CreditCardProfileModel.__table__.columns
                    },
                    **credit_card,
                }
            normalized_credit_card = (
                _normalize_credit_card_payload(
                    merged_credit_card, currency=next_currency
                )
                if credit_card is not _UNSET
                else _UNSET
            )
            if requested_cycle and profile is not None:
                statement_repo = CreditCardStatementRepository(
                    owner_user_id=self._owner_user_id
                )
                if expected_credit_card_cycle is not _UNSET:
                    drafts = (
                        await statement_repo.project_statements(
                            session, [account], ledger_business_date()
                        )
                    )[account.id]
                    current = current_statement(drafts, ledger_business_date())
                    actual_cycle = (
                        (current.cycle.closing_date, current.cycle.due_date)
                        if current is not None
                        else None
                    )
                    if (
                        expected_credit_card_cycle is None
                        or actual_cycle != expected_credit_card_cycle
                    ):
                        raise ValueError(
                            "The cycle has changed. Refresh and try again."
                        )
                await statement_repo.set_cycle_in_session(
                    session,
                    account,
                    closing_date=normalized_credit_card["closing_date"],
                    due_date=normalized_credit_card["due_date"],
                )
                # An unchanged, month-end-clamped projection must not replace
                # the original recurrence anchor (for example January 31).
                normalized_credit_card.update(
                    {field: getattr(profile, field) for field in cycle_fields}
                )
                normalized_credit_card["statement_day"] = profile.statement_day
                normalized_credit_card["payment_due_day"] = profile.payment_due_day
            has_credit_card_payload = (
                normalized_credit_card is not _UNSET
                and normalized_credit_card is not None
            )

            if name is not None:
                account_name = _account_name(name)
                account.name = account_name
            if currency_code is not None:
                account.currency = next_currency
            if account_type is not None:
                account.type = next_account_type
            account.is_liquid = next_is_liquid
            account.debt_class = next_debt_class
            if include_net_worth is not None:
                account.include_in_net_worth = include_net_worth
            if notes is not _UNSET:
                account.notes = notes
            if opening_balance is not None:
                account.opening_balance = next_opening_balance
                if account.opening_balance != Decimal("0"):
                    account.opening_balance_as_of = ledger_business_date()
            if opening_balance_as_of is not None:
                account.opening_balance_as_of = opening_balance_as_of
            if opening_balance is not None or opening_balance_as_of is not None:
                # Zero is a valid snapshot value, not a signal to fall back to
                # legacy day-end semantics. Later backdated postings must count.
                account.opening_balance_recorded_at = (
                    datetime.now(UTC)
                    if account.opening_balance_as_of is not None
                    else None
                )
            if display_order is not None:
                account.display_order = display_order
            if card_network is not None:
                account.card_network = _normalize_card_network(card_network)
            if card_last4 is not _UNSET:
                account.card_last4 = _normalize_card_last4(card_last4)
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

            await _flush_accounts(session)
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
        account_ids: list[str] | None = None,
        *,
        include_goal_virtual: bool = True,
    ) -> list[dict[str, Any]]:
        """Resolve visible account identity without loading balance analytics."""

        if account_ids == []:
            return []
        requested_ids = tuple(
            dict.fromkeys(self._coerce_uuid(item) for item in account_ids or [])
        )
        async with session_scope() as session:
            stmt = select(AccountModel).where(
                self._account_visibility_predicate(
                    include_goal_virtual=include_goal_virtual,
                    archived=False,
                ),
            )
            if account_ids is not None:
                stmt = stmt.where(AccountModel.id.in_(requested_ids))
            stmt = stmt.order_by(
                AccountModel.display_order.asc(), AccountModel.created_at.asc()
            )
            rows = (await session.execute(self._scope_to_owner(stmt))).scalars().all()
            managed_goal_ids = await self._managed_goal_ids_by_account_ids(
                session,
                [account.id for account in rows],
            )
            identities = {
                account.id: {
                    "id": str(account.id),
                    "ledger_id": str(account.ledger_id),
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
        if account_ids is None:
            return list(identities.values())
        return [
            identities[account_id]
            for account_id in requested_ids
            if account_id in identities
        ]

    async def get_account_balances(
        self, account_ids: list[str]
    ) -> list[dict[str, Any]]:
        """Read native balances for selected accounts without overview analytics."""
        if not account_ids:
            return []
        requested_ids = tuple(
            dict.fromkeys(self._coerce_uuid(item) for item in account_ids)
        )
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = self._scope_to_owner(
                select(AccountModel).where(
                    AccountModel.ledger_id == ledger_id,
                    AccountModel.id.in_(requested_ids),
                    self._account_visibility_predicate(include_goal_virtual=True),
                )
            )
            accounts = list((await session.execute(stmt)).scalars())
            balances = await self._balance_views_for_accounts_batch(session, accounts)
            return [
                {
                    "id": str(account.id),
                    "current_balance": balances[account.id].current_balance,
                    "currency_code": account.currency,
                }
                for account in accounts
            ]

    async def list_archived_account_ids(self) -> list[str]:
        """Use the same owner/visibility contract as the full archived roster."""
        async with session_scope() as session:
            stmt = self._scope_to_owner(
                select(AccountModel.id).where(
                    self._account_visibility_predicate(
                        include_goal_virtual=True, archived=True
                    )
                )
            ).order_by(AccountModel.display_order.asc(), AccountModel.created_at.asc())
            identities = (await session.execute(stmt)).scalars()
            return [str(identity) for identity in identities]

    async def _account_positions(
        self,
        session,
        *,
        balance_as_of,
        account_type=None,
        include_goal_virtual=True,
        archived=False,
        selection=None,
    ):
        stmt = self._scope_to_owner(
            select(AccountModel).where(
                self._account_visibility_predicate(
                    include_goal_virtual=include_goal_virtual,
                    archived=archived,
                )
            )
        )
        if account_type:
            if account_type == "liability":
                stmt = stmt.where(AccountModel.type.in_(("liability", "credit_card")))
            else:
                stmt = stmt.where(AccountModel.type == account_type)
        stmt = stmt.order_by(
            AccountModel.display_order.asc(), AccountModel.created_at.asc()
        )
        if selection is not None:
            stmt = selection.apply(stmt, AccountModel)
        stmt = stmt.options(selectinload(AccountModel.credit_card_profile))
        rows = list((await session.execute(stmt)).scalars().all())

        balances = await self._balance_views_for_accounts_batch(
            session, rows, as_of=balance_as_of
        )
        ids = [account.id for account in rows]
        activity = await self._last_activity_date_by_account_ids(session, ids)
        goals = await self._managed_goal_ids_by_account_ids(session, ids)
        return [
            (
                account,
                balances[account.id],
                activity.get(account.id),
                goals.get(account.id),
            )
            for account in rows
        ]

    async def list_account_positions(
        self, *, as_of: date, selection=None
    ) -> list[dict[str, Any]]:
        """Account positions in each account's own currency."""
        async with session_scope() as session:
            records = await self._account_positions(
                session, balance_as_of=as_of, selection=selection
            )
            return [
                {
                    **self._position_fields(account, balance, activity, goal),
                    "currency_code": account.currency.upper(),
                    "card_last4": (account.card_last4 or "").strip() or None,
                    "opening_balance_as_of": (
                        account.opening_balance_as_of.isoformat()
                        if account.opening_balance_as_of
                        else None
                    ),
                    "last_activity_date": activity.isoformat() if activity else None,
                    "installment_outstanding_amount": (
                        balance.installment_outstanding_amount
                        if account.type == "credit_card"
                        and account.credit_card_profile is not None
                        else None
                    ),
                }
                for account, balance, activity, goal in records
            ]

    async def list_accounts(
        self,
        account_type: str | None = None,
        *,
        include_goal_virtual: bool = True,
        archived: bool = False,
        balance_as_of: date | None = None,
        include_balance_changes: bool = False,
        selection=None,
    ) -> list[dict[str, Any]]:
        """List accounts visible to the current ledger owner."""
        async with session_scope() as session:
            effective_date = balance_as_of or ledger_business_date()
            records = await self._account_positions(
                session,
                balance_as_of=effective_date
                if include_balance_changes
                else balance_as_of,
                account_type=account_type,
                include_goal_virtual=include_goal_virtual,
                archived=archived,
                selection=selection,
            )
            rows = [record[0] for record in records]
            statements = await self._statement_summary_for_accounts_batch(
                session, rows, as_of=effective_date
            )
            ledger_id = await self._resolve_ledger_id(session)
            reporting_currency = await load_reporting_currency(session, ledger_id)
            fx_service = LedgerFxService(
                market_data_provider=self._market_data_provider,
                ledger_id=self._ledger_id,
            )
            purchase_counts = await self._purchase_counts_for_accounts_batch(
                session, rows, as_of=effective_date
            )
            previous_date = effective_date - timedelta(days=1)
            previous_views = (
                await self._balance_views_for_accounts_batch(
                    session, rows, as_of=previous_date
                )
                if include_balance_changes
                else {}
            )
            out: list[dict[str, Any]] = []
            for account, balance, activity, goal in records:
                account_payload = self._to_account_dict(
                    account,
                    balance,
                    statement_summary=statements.get(account.id),
                    last_activity_date=activity,
                    managed_by_goal_id=goal,
                )
                account_currency = (account.currency or reporting_currency).upper()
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
                            current=balance.current_balance,
                            previous=previous,
                            opening=Decimal(str(account.opening_balance)),
                            currency=account_currency,
                            as_of=effective_date,
                            since=opening_date,
                        )
                    )
                out.append(account_payload)
        # All account reads share the original snapshot above. Return its
        # connection before a missing dated FX rate can await a provider.
        rate_cache: dict[tuple[str, str], Decimal] = {}
        for account_payload in out:
            reporting_balance = Decimal(str(account_payload["current_balance"]))
            account_currency = (
                account_payload["currency_code"] or reporting_currency
            ).upper()
            if account_currency != reporting_currency:
                cache_key = (account_currency, reporting_currency)
                rate = rate_cache.get(cache_key)
                if rate is None:
                    rate = await fx_service.get_rate(
                        account_currency,
                        reporting_currency,
                        as_of=effective_date,
                        ledger_id=ledger_id,
                    )
                    rate_cache[cache_key] = rate
                reporting_balance *= rate
            account_payload["current_balance_reporting"] = quantize_currency_amount(
                reporting_balance, reporting_currency
            )
            account_payload["reporting_currency"] = reporting_currency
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
        *,
        as_of: date | None = None,
    ) -> dict[Any, dict[str, Any] | None]:
        today = as_of or ledger_business_date()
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

        from vestry.ledger.repositories.credit_card_statement import (
            CreditCardStatementRepository,
        )
        from vestry.ledger.services.credit_card_statements import (
            current_statement,
            remaining_statement_due,
        )

        repository = CreditCardStatementRepository(owner_user_id=self._owner_user_id)
        projected = await repository.project_statements(session, credit_accounts, today)
        for account in credit_accounts:
            drafts = projected[account.id]
            selected = current_statement(drafts, today)
            draft = next((row for row in drafts if row.is_open), None)
            if draft is not None:
                summaries[account.id] = {
                    "next_statement_amount": remaining_statement_due(
                        statement_balance=draft.statement_balance,
                        settled_amount=draft.settled_amount,
                        currency=account.currency,
                    ),
                    "next_statement_new_charges": draft.new_charges,
                    "next_statement_previous_balance": draft.previous_balance,
                    "next_statement_payments_credits": draft.payments_credits,
                    "next_statement_balance": draft.statement_balance,
                    "next_statement_settled_amount": draft.settled_amount,
                    "next_statement_excluded_carry_amount": draft.excluded_carry_amount,
                    "next_statement_balance_correction_amount": (
                        draft.balance_correction_amount
                    ),
                    "next_statement_cycle_start": draft.cycle.cycle_start.isoformat(),
                    "next_statement_cycle_end": draft.cycle.closing_date.isoformat(),
                    "next_statement_due_date": draft.cycle.due_date.isoformat(),
                    "current_statement_date": selected.cycle.closing_date.isoformat()
                    if selected
                    else None,
                    "current_payment_due_date": selected.cycle.due_date.isoformat()
                    if selected
                    else None,
                }
        return summaries

    def _position_fields(
        self,
        account: AccountModel,
        balance_view: AccountBalanceView,
        last_activity_date: date | None,
        managed_by_goal_id: str | None,
    ) -> dict[str, Any]:
        return {
            "id": self._uuid_str(account.id),
            "name": account.name,
            "type": account.type,
            "is_liquid": account.is_liquid,
            "debt_class": account.debt_class,
            "currency_code": account.currency,
            "posted_balance": balance_view.ledger_balance,
            "current_balance": balance_view.current_balance,
            "opening_balance_as_of": account.opening_balance_as_of,
            "include_net_worth": account.include_in_net_worth,
            "is_system": bool(account.is_system),
            "system_purpose": account.system_purpose,
            "managed_by_goal_id": managed_by_goal_id,
            "card_network": account.card_network or "generic",
            "card_last4": account.card_last4,
            "last_activity_date": last_activity_date,
        }

    def _to_account_dict(
        self,
        account: AccountModel,
        balance_view: AccountBalanceView,
        *,
        statement_summary: dict[str, Any] | None = None,
        last_activity_date: date | None = None,
        managed_by_goal_id: str | None = None,
    ) -> dict[str, Any]:
        return {
            **self._position_fields(
                account, balance_view, last_activity_date, managed_by_goal_id
            ),
            "archived_at": account.archived_at,
            "notes": account.notes,
            "credit_card": self._serialize_credit_card_profile(
                account.credit_card_profile,
                current_balance=balance_view.current_balance,
                installment_outstanding_amount=balance_view.installment_outstanding_amount,
                statement_summary=statement_summary,
            ),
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
        current_balance: Decimal,
        installment_outstanding_amount: Decimal = Decimal(0),
        statement_summary: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        if profile is None:
            return None

        credit_limit = profile.credit_limit
        current_owed = max(-current_balance, Decimal(0))
        card_credit_balance = max(current_balance, Decimal(0))
        available_credit = (
            (credit_limit - current_owed + card_credit_balance)
            if credit_limit is not None
            else None
        )
        utilization_pct = (
            (current_owed / credit_limit) * 100
            if credit_limit is not None and credit_limit > 0
            else None
        )

        statement_summary = statement_summary or {}
        return {
            "issuer": profile.issuer,
            "credit_limit": credit_limit,
            "statement_day": profile.statement_day,
            "payment_due_day": profile.payment_due_day,
            **{
                field: value.isoformat() if (value := getattr(profile, field)) else None
                for field in ("cycle_start_date", "closing_date", "due_date")
            },
            "default_funding_account_id": self._uuid_str(
                profile.default_funding_account_id
            ),
            "repayment_behavior": profile.repayment_behavior,
            "apr": profile.apr,
            "planned_monthly_payment": profile.planned_monthly_payment,
            "installment_outstanding_amount": max(
                installment_outstanding_amount, Decimal(0)
            ),
            "total_exposure_amount": current_owed,
            "available_credit": available_credit,
            "utilization_pct": utilization_pct,
            **{
                field: statement_summary.get(field)
                for field in (
                    "next_statement_amount",
                    "next_statement_new_charges",
                    "next_statement_previous_balance",
                    "next_statement_payments_credits",
                    "next_statement_balance",
                    "next_statement_settled_amount",
                    "next_statement_excluded_carry_amount",
                    "next_statement_balance_correction_amount",
                    "next_statement_due_date",
                    "next_statement_cycle_start",
                    "next_statement_cycle_end",
                    "current_statement_date",
                    "current_payment_due_date",
                )
            },
        }
