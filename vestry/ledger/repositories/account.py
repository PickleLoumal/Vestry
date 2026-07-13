"""
Account repository for self-hosted ledger.

Accounts are GLOBAL — they exist independently of ledgers.
Ledgers only classify transactions, not accounts.
"""

from __future__ import annotations

import calendar
import uuid
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select, union_all
from sqlalchemy.orm import selectinload

from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CreditCardProfileModel,
    CreditCardStatementModel,
    JournalEntryModel,
    LedgerModel,
    TransactionModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.services.account_balance import compute_account_balances
from vestry.ledger.services.credit_card_statements import (
    build_statement_drafts,
    first_statement_cycle_start,
)
from vestry.ledger.services.installment_exposure import (
    compute_credit_card_current_balance,
    load_active_installment_exposures,
)

_CARD_NETWORKS = frozenset({"generic", "visa", "mastercard", "unionpay"})
_ACCOUNT_SUBTYPES = frozenset(
    {
        "checking",
        "savings",
        "cash",
        "e_wallet",
        "credit_card",
        "loan",
        "line_of_credit",
    }
)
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

    today = as_of or date.today()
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
    account_id: Any,
    first_cycle_start: date,
    opening_owed: Decimal = Decimal("0.00"),
    minimum_payment_rule: str | None = None,
    minimum_payment_fixed_amount: Decimal | None = None,
    carry_forward_disabled_closing_dates: set[date] | None = None,
    manual_close_dates_by_closing_date: dict[date, date] | None = None,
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
        account_id=account_id,
        first_cycle_start=first_cycle_start,
        minimum_payment_rule=minimum_payment_rule,
        carry_forward_disabled_closing_dates=carry_forward_disabled_closing_dates,
        manual_close_dates_by_closing_date=manual_close_dates_by_closing_date,
    )
    open_draft = next((draft for draft in drafts if draft.is_open), None)
    if open_draft is None:
        return None

    # Current balance incl. carryover is the open draft statement_balance.
    # "This cycle new" is gross cycle spend; positive inflows are paid_amount,
    # never a reduction to this owed/spend figure.
    this_cycle_new = max(open_draft.new_charges, Decimal("0")).quantize(
        Decimal("0.01")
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


def _normalize_account_subtype(value: str | None) -> str | None:
    if value is None:
        return None
    candidate = str(value).strip().lower()
    if candidate in {"", "none", "null"}:
        return None
    return candidate if candidate in _ACCOUNT_SUBTYPES else None


def _normalize_autopay_mode(value: str | None) -> str | None:
    if value is None:
        return None
    candidate = str(value).strip().lower()
    if candidate in {"", "none", "null"}:
        return None
    return candidate if candidate in _AUTOPAY_MODES else None


def _normalize_minimum_payment_rule(value: str | None) -> str | None:
    if value is None:
        return None
    candidate = str(value).strip().lower()
    if candidate in {"", "none", "null"}:
        return None
    return candidate if candidate in _MINIMUM_PAYMENT_RULES else None


def _normalize_day_of_month(value: Any) -> int | None:
    if value is None or value == "":
        return None
    day = int(value)
    if day < 1 or day > 31:
        raise ValueError("statement_day and payment_due_day must be between 1 and 31")
    return day


def _normalize_grace_period_days(value: Any) -> int | None:
    if value is None or value == "":
        return None
    days = int(value)
    if days < 0 or days > 90:
        raise ValueError("grace_period_days must be between 0 and 90")
    return days


def _normalize_optional_uuid(value: Any) -> uuid.UUID | None:
    if value is None:
        return None
    candidate = str(value).strip()
    if candidate.lower() in {"", "none", "null"}:
        return None
    return uuid.UUID(candidate)


def _normalize_credit_card_payload(
    payload: dict[str, Any] | None,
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
        "grace_period_days": _normalize_grace_period_days(
            payload.get("grace_period_days")
        ),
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
        limit = Decimal(str(normalized["credit_limit"]))
        if limit < 0:
            raise ValueError("credit_limit must be non-negative")
        normalized["credit_limit"] = limit.quantize(Decimal("0.01"))
    else:
        normalized["credit_limit"] = None
    if normalized["minimum_payment_rule"] == "fixed_amount":
        fixed_amount = normalized["minimum_payment_fixed_amount"]
        if fixed_amount is None or fixed_amount == "":
            raise ValueError(
                "minimum_payment_fixed_amount is required when "
                "minimum_payment_rule='fixed_amount'"
            )
        amount = Decimal(str(fixed_amount))
        if amount < 0:
            raise ValueError("minimum_payment_fixed_amount must be non-negative")
        normalized["minimum_payment_fixed_amount"] = amount.quantize(Decimal("0.01"))
    else:
        normalized["minimum_payment_fixed_amount"] = None
    if normalized["repayment_behavior"] not in {None, "full", "minimum", "custom"}:
        raise ValueError("repayment_behavior must be full, minimum, or custom")
    for field in ("apr", "planned_monthly_payment"):
        value = normalized[field]
        if value is not None and value != "":
            normalized[field] = Decimal(str(value))
        else:
            normalized[field] = None
    return normalized


class LedgerAccountRepository(LedgerRepositoryBase):
    """CRUD and listing operations for accounts (global, not per-ledger)."""

    def _scope_to_owner(self, stmt):
        if not self._owner_user_id:
            return stmt
        return stmt.join(
            LedgerModel,
            AccountModel.ledger_id == LedgerModel.id,
        ).where(LedgerModel.owner_user_id == self._owner_user_id)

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

    async def create_account(
        self,
        name: str,
        account_type: str = "asset",
        subtype: str | None = None,
        currency_code: str = "HKD",
        opening_balance: float = 0.0,
        opening_balance_as_of: date | None = None,
        include_net_worth: bool = True,
        notes: str | None = None,
        display_order: int = 0,
        card_network: str = "generic",
        card_last4: str | None = None,
        credit_card: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            # Use resolved ledger_id only for the FK constraint
            ledger_id = await self._resolve_ledger_id(session)
            account_name = name.strip()
            await self._ensure_account_name_available(
                session,
                ledger_id=ledger_id,
                name=account_name,
            )
            normalized_subtype = _normalize_account_subtype(subtype)
            normalized_credit_card = _normalize_credit_card_payload(credit_card)
            if normalized_subtype == "credit_card":
                account_type = "liability"
            if (
                normalized_credit_card is not None
                and normalized_subtype != "credit_card"
            ):
                raise ValueError("credit_card metadata requires subtype='credit_card'")
            if normalized_credit_card is not None:
                await self._validate_default_funding_account_id(
                    session,
                    ledger_id=ledger_id,
                    funding_account_id=normalized_credit_card.get(
                        "default_funding_account_id"
                    ),
                )
            account = AccountModel(
                ledger_id=ledger_id,
                name=account_name,
                type=account_type,
                subtype=normalized_subtype,
                currency=currency_code.upper(),
                opening_balance=self._to_decimal(opening_balance),
                opening_balance_as_of=opening_balance_as_of,
                include_in_net_worth=include_net_worth,
                notes=notes,
                display_order=display_order,
                card_network=_normalize_card_network(card_network),
                card_last4=_normalize_card_last4(card_last4),
            )
            session.add(account)
            await session.flush()
            if normalized_subtype == "credit_card":
                account.credit_card_profile = CreditCardProfileModel(
                    account_id=account.id,
                    **(normalized_credit_card or {}),
                )
                await session.flush()
            # `_to_account_dict` is synchronous. Ensure the async relationship is
            # loaded before leaving SQLAlchemy's greenlet context, including for
            # ordinary asset accounts with no credit-card profile.
            await session.refresh(account, attribute_names=["credit_card_profile"])
            balance = (await self._balance_for_accounts_batch(session, [account]))[
                account.id
            ]
            statement_summaries = await self._statement_summary_for_accounts_batch(
                session, [account]
            )
            return self._to_account_dict(
                account,
                float(balance),
                statement_summary=statement_summaries.get(account.id),
            )

    async def get_account_by_id(self, account_id: str) -> dict[str, Any] | None:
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
            if account.is_system:
                return None
            balance = (await self._balance_for_accounts_batch(session, [account]))[
                account.id
            ]
            installment_exposures = await self._installment_exposure_for_accounts_batch(
                session, [account]
            )
            statement_summaries = await self._statement_summary_for_accounts_batch(
                session, [account]
            )
            activity_by_id = await self._last_activity_date_by_account_ids(
                session, [account.id]
            )
            return self._to_account_dict(
                account,
                float(balance),
                installment_outstanding_amount=float(
                    installment_exposures.get(account.id, Decimal("0"))
                ),
                statement_summary=statement_summaries.get(account.id),
                last_activity_date=activity_by_id.get(account.id),
            )

    async def get_account_preview(self, account_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            account_uuid = self._coerce_uuid(account_id)
            stmt = (
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(AccountModel.id == account_uuid)
            )
            stmt = self._scope_to_owner(stmt)
            account = (await session.execute(stmt)).scalars().first()
            if account is None or account.is_system:
                return None

            balance = (await self._balance_for_accounts_batch(session, [account]))[
                account.id
            ]
            installment_exposures = await self._installment_exposure_for_accounts_batch(
                session, [account]
            )
            statement_summaries = await self._statement_summary_for_accounts_batch(
                session, [account]
            )
            activity_by_id = await self._last_activity_date_by_account_ids(
                session, [account.id]
            )
            account_payload = self._to_account_dict(
                account,
                float(balance),
                installment_outstanding_amount=float(
                    installment_exposures.get(account.id, Decimal("0"))
                ),
                statement_summary=statement_summaries.get(account.id),
                last_activity_date=activity_by_id.get(account.id),
            )

            tx_stmt = (
                select(TransactionModel)
                .options(
                    selectinload(TransactionModel.account),
                    selectinload(TransactionModel.counter_account),
                )
                .where(
                    or_(
                        TransactionModel.account_id == account.id,
                        TransactionModel.counter_account_id == account.id,
                    )
                )
                .order_by(
                    TransactionModel.date.desc(),
                    TransactionModel.created_at.desc(),
                )
                .limit(3)
            )
            transactions = (await session.execute(tx_stmt)).scalars().all()
            return {
                "account": account_payload,
                "recent_transactions": [
                    self._to_preview_transaction_dict(tx) for tx in transactions
                ],
            }

    async def update_account(
        self,
        account_id: str,
        name: str | None = None,
        currency_code: str | None = None,
        include_net_worth: bool | None = None,
        notes: str | None = None,
        opening_balance: float | None = None,
        account_role: str | None = None,
        card_network: str | None = None,
        card_last4: str | None | object = _UNSET,
        subtype: str | None | object = _UNSET,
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
            if account.is_system:
                return None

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
                account.currency = currency_code.upper()
            if account_role is not None:
                account.type = account_role
            if include_net_worth is not None:
                account.include_in_net_worth = include_net_worth
            if notes is not None:
                account.notes = notes
            if opening_balance is not None:
                account.opening_balance = self._to_decimal(opening_balance)
            if card_network is not None:
                account.card_network = _normalize_card_network(card_network)
            if card_last4 is not _UNSET:
                account.card_last4 = _normalize_card_last4(card_last4)
            if subtype is not _UNSET:
                account.subtype = _normalize_account_subtype(subtype)
            if account.subtype == "credit_card":
                account.type = "liability"

            normalized_credit_card = (
                _normalize_credit_card_payload(credit_card)
                if credit_card is not _UNSET
                else _UNSET
            )
            has_credit_card_payload = (
                normalized_credit_card is not _UNSET
                and normalized_credit_card is not None
            )
            if has_credit_card_payload and account.subtype != "credit_card":
                raise ValueError("credit_card metadata requires subtype='credit_card'")
            if has_credit_card_payload:
                await self._validate_default_funding_account_id(
                    session,
                    ledger_id=account.ledger_id,
                    funding_account_id=normalized_credit_card.get(
                        "default_funding_account_id"
                    ),
                )
            if account.subtype == "credit_card":
                profile = account.credit_card_profile
                if profile is None:
                    profile = CreditCardProfileModel(account_id=account.id)
                    session.add(profile)
                    account.credit_card_profile = profile
                if has_credit_card_payload:
                    for field, value in normalized_credit_card.items():
                        setattr(profile, field, value)
            elif subtype is not _UNSET and account.credit_card_profile is not None:
                await session.delete(account.credit_card_profile)

            await session.flush()
            balance = (await self._balance_for_accounts_batch(session, [account]))[
                account.id
            ]
            installment_exposures = await self._installment_exposure_for_accounts_batch(
                session, [account]
            )
            statement_summaries = await self._statement_summary_for_accounts_batch(
                session, [account]
            )
            activity_by_id = await self._last_activity_date_by_account_ids(
                session, [account.id]
            )
            return self._to_account_dict(
                account,
                float(balance),
                installment_outstanding_amount=float(
                    installment_exposures.get(account.id, Decimal("0"))
                ),
                statement_summary=statement_summaries.get(account.id),
                last_activity_date=activity_by_id.get(account.id),
            )

    async def _last_activity_date_by_account_ids(
        self,
        session,
        account_ids: list,
    ) -> dict:
        """Latest transaction posting date per account (primary or counter account)."""
        if not account_ids:
            return {}
        touches_primary = select(
            TransactionModel.account_id.label("aid"),
            TransactionModel.date.label("activity_date"),
        ).where(TransactionModel.account_id.in_(account_ids))
        touches_counter = select(
            TransactionModel.counter_account_id.label("aid"),
            TransactionModel.date.label("activity_date"),
        ).where(
            TransactionModel.counter_account_id.isnot(None),
            TransactionModel.counter_account_id.in_(account_ids),
        )
        union_sq = union_all(touches_primary, touches_counter).subquery()
        stmt = select(
            union_sq.c.aid,
            func.max(union_sq.c.activity_date),
        ).group_by(union_sq.c.aid)
        out: dict = {}
        for aid, max_date in (await session.execute(stmt)).all():
            if aid is not None and max_date is not None:
                out[aid] = max_date
        return out

    async def list_accounts(
        self, account_type: str | None = None
    ) -> list[dict[str, Any]]:
        """List accounts visible to the current ledger owner."""
        async with session_scope() as session:
            stmt = (
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(AccountModel.is_system.is_(False))
            )
            stmt = self._scope_to_owner(stmt)
            if account_type:
                stmt = stmt.where(AccountModel.type == account_type)
            stmt = stmt.order_by(
                AccountModel.display_order.asc(), AccountModel.created_at.asc()
            )
            rows = (await session.execute(stmt)).scalars().all()

            ledger_id = await self._resolve_ledger_id(session)
            reporting_currency = (
                await session.scalar(
                    select(LedgerModel.reporting_currency).where(
                        LedgerModel.id == ledger_id
                    )
                )
                or "HKD"
            ).upper()
            fx_service = LedgerFxService(self._ledger_id)
            today = date.today()
            rate_cache: dict[tuple[str, str], Decimal] = {}
            balances = await self._balance_for_accounts_batch(session, list(rows))
            installment_exposures = await self._installment_exposure_for_accounts_batch(
                session, list(rows)
            )
            statement_summaries = await self._statement_summary_for_accounts_batch(
                session, list(rows)
            )
            activity_by_id = await self._last_activity_date_by_account_ids(
                session, [a.id for a in rows]
            )
            out: list[dict[str, Any]] = []
            for account in rows:
                bal = balances.get(account.id, Decimal("0"))
                account_payload = self._to_account_dict(
                    account,
                    float(bal),
                    installment_outstanding_amount=float(
                        installment_exposures.get(account.id, Decimal("0"))
                    ),
                    statement_summary=statement_summaries.get(account.id),
                    last_activity_date=activity_by_id.get(account.id),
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
                            as_of=today,
                            session=session,
                            ledger_id=ledger_id,
                        )
                        rate_cache[cache_key] = rate
                    reporting_balance *= rate
                account_payload["current_balance_reporting"] = float(
                    reporting_balance.quantize(Decimal("0.01"))
                )
                account_payload["reporting_currency"] = reporting_currency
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
            if account.is_system:
                raise ValueError("System accounts cannot be deleted")
            # Check for linked transactions across ALL ledgers
            linked_tx_count = await session.scalar(
                select(func.count(TransactionModel.id)).where(
                    or_(
                        TransactionModel.account_id == account.id,
                        TransactionModel.counter_account_id == account.id,
                    )
                )
            )
            if int(linked_tx_count or 0) > 0:
                raise ValueError(
                    "Account has linked transactions and cannot be deleted"
                )
            await session.delete(account)
            return True

    async def get_accounts_for_type(
        self, _transaction_type: str
    ) -> dict[str, list[dict[str, Any]]]:
        accounts = await self.list_accounts()
        return {
            "source_accounts": accounts,
            "destination_accounts": accounts,
        }

    async def get_all_accounts(self) -> list[dict[str, Any]]:
        return await self.list_accounts(account_type=None)

    async def _balance_for_accounts_batch(
        self,
        session,
        accounts: list[AccountModel],
    ) -> dict:
        """Ledger-scoped balances (legacy + journal), grouped by `account.ledger_id`."""
        by_ledger: dict = defaultdict(list)
        for account in accounts:
            by_ledger[account.ledger_id].append(account)
        merged: dict = {}
        for ledger_id, group in by_ledger.items():
            partial = await compute_account_balances(
                session=session,
                ledger_id=ledger_id,
                accounts=group,
            )
            merged.update(partial)
        return merged

    async def _installment_exposure_for_accounts_batch(
        self,
        session,
        accounts: list[AccountModel],
    ) -> dict:
        exposures_by_account: dict[Any, Decimal] = {
            account.id: Decimal("0") for account in accounts
        }
        by_ledger: dict = defaultdict(list)
        for account in accounts:
            by_ledger[account.ledger_id].append(account)

        fx_service = LedgerFxService(self._ledger_id)
        today = date.today()
        rate_cache: dict[tuple[Any, str, str, str], Decimal] = {}

        for ledger_id, group in by_ledger.items():
            account_map = {account.id: account for account in group}
            exposures = await load_active_installment_exposures(
                session=session,
                ledger_id=ledger_id,
                account_ids=set(account_map.keys()),
            )
            for exposure in exposures:
                account = account_map.get(exposure.account_id)
                if account is None:
                    continue
                amount = exposure.contractual_remaining_amount
                from_currency = (exposure.currency or account.currency).upper()
                to_currency = account.currency.upper()
                if from_currency != to_currency:
                    cache_key = (
                        ledger_id,
                        from_currency,
                        to_currency,
                        today.isoformat(),
                    )
                    rate = rate_cache.get(cache_key)
                    if rate is None:
                        rate = await fx_service.get_rate(
                            from_currency,
                            to_currency,
                            as_of=today,
                            session=session,
                            ledger_id=ledger_id,
                        )
                        rate_cache[cache_key] = rate
                    amount = (amount * rate).quantize(Decimal("0.01"))
                exposures_by_account[account.id] += amount

        return exposures_by_account

    async def _statement_summary_for_accounts_batch(
        self,
        session,
        accounts: list[AccountModel],
    ) -> dict[Any, dict[str, Any] | None]:
        today = date.today()
        credit_accounts = [
            account
            for account in accounts
            if account.subtype == "credit_card"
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
                    TransactionModel.date,
                    TransactionModel.type,
                    TransactionModel.amount,
                    TransactionModel.account_id,
                    TransactionModel.counter_account_id,
                    TransactionModel.ledger_id,
                    JournalEntryModel.entry_kind,
                )
                .outerjoin(
                    JournalEntryModel,
                    JournalEntryModel.id == TransactionModel.journal_entry_id,
                )
                .where(
                    TransactionModel.date >= min_start,
                    TransactionModel.date <= today,
                    TransactionModel.ledger_id.in_(ledger_ids),
                    or_(
                        TransactionModel.account_id.in_(account_ids),
                        TransactionModel.counter_account_id.in_(account_ids),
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
                "type": row.type,
                "amount": row.amount,
                "source_account_id": row.account_id,
                "destination_account_id": row.counter_account_id,
                "entry_kind": row.entry_kind,
            }
            if (
                row.account_id in flows_by_account
                and row.ledger_id == account_ledger[row.account_id]
            ):
                flows_by_account[row.account_id].append(flow)
            if (
                row.counter_account_id in flows_by_account
                and row.ledger_id == account_ledger[row.counter_account_id]
            ):
                flows_by_account[row.counter_account_id].append(flow)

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
                manual_close_by_account.setdefault(account_id, {})[
                    closing_date
                ] = manual_close_date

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
                account_id=account.id,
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
            )
        return summaries

    def _to_account_dict(
        self,
        account: AccountModel,
        current_balance: float,
        *,
        installment_outstanding_amount: float = 0.0,
        statement_summary: dict[str, Any] | None = None,
        last_activity_date: date | None = None,
    ) -> dict[str, Any]:
        effective_current_balance = current_balance
        if account.subtype == "credit_card":
            effective_current_balance = float(
                compute_credit_card_current_balance(
                    ledger_balance=Decimal(str(current_balance)),
                    installment_outstanding_amount=Decimal(
                        str(installment_outstanding_amount)
                    ),
                )
            )
        credit_card = self._serialize_credit_card_profile(
            account.credit_card_profile,
            subtype=account.subtype,
            current_balance=effective_current_balance,
            installment_outstanding_amount=installment_outstanding_amount,
            statement_summary=statement_summary,
        )
        return {
            "id": self._uuid_str(account.id),
            "name": account.name,
            "type": account.type,
            "subtype": account.subtype,
            "currency_code": account.currency,
            "current_balance": effective_current_balance,
            "opening_balance_as_of": account.opening_balance_as_of,
            "account_role": account.type,
            "include_net_worth": account.include_in_net_worth,
            "notes": account.notes,
            "card_network": account.card_network or "generic",
            "card_last4": account.card_last4,
            "credit_card": credit_card,
            "last_activity_date": last_activity_date,
        }

    def _to_preview_transaction_dict(self, tx: TransactionModel) -> dict[str, Any]:
        return {
            "id": self._uuid_str(tx.id),
            "transaction_type": tx.type,
            "amount": float(tx.amount),
            "currency": tx.currency,
            "transaction_date": tx.date.isoformat(),
            "description": tx.description,
            "source_account_id": self._uuid_str(tx.account_id),
            "source_account": tx.account.name if tx.account is not None else "",
            "destination_account_id": self._uuid_str(tx.counter_account_id),
            "destination_account": (
                tx.counter_account.name if tx.counter_account is not None else ""
            ),
        }

    def _serialize_credit_card_profile(
        self,
        profile: CreditCardProfileModel | None,
        *,
        subtype: str | None,
        current_balance: float,
        installment_outstanding_amount: float = 0.0,
        statement_summary: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        if subtype != "credit_card" and profile is None:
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
            "grace_period_days": profile.grace_period_days if profile else None,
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
                float(profile.apr)
                if profile and profile.apr is not None
                else None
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
