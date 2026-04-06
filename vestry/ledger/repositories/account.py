"""
Account repository for self-hosted ledger.

Accounts are GLOBAL — they exist independently of ledgers.
Ledgers only classify transactions, not accounts.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, CreditCardProfileModel, TransactionModel
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.services.account_balance import compute_account_balances
from vestry.ledger.services.installment_exposure import (
    compute_credit_card_current_balance,
    load_active_installment_exposures,
)

_CARD_NETWORKS = frozenset({"generic", "visa", "mastercard"})
_ACCOUNT_SUBTYPES = frozenset(
    {"checking", "savings", "cash", "credit_card", "loan", "line_of_credit"}
)
_AUTOPAY_MODES = frozenset({"off", "minimum_due", "statement_balance", "full_balance"})
_MINIMUM_PAYMENT_RULES = frozenset(
    {"issuer_default", "fixed_amount", "percentage_of_balance"}
)
_UNSET = object()


def _normalize_card_network(value: str | None) -> str:
    if value is None or value == "":
        return "generic"
    candidate = str(value).strip().lower()
    return candidate if candidate in _CARD_NETWORKS else "generic"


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
                "minimum_payment_fixed_amount is required when minimum_payment_rule='fixed_amount'"
            )
        amount = Decimal(str(fixed_amount))
        if amount < 0:
            raise ValueError("minimum_payment_fixed_amount must be non-negative")
        normalized["minimum_payment_fixed_amount"] = amount.quantize(Decimal("0.01"))
    else:
        normalized["minimum_payment_fixed_amount"] = None
    return normalized


class LedgerAccountRepository(LedgerRepositoryBase):
    """CRUD and listing operations for accounts (global, not per-ledger)."""

    async def create_account(
        self,
        name: str,
        account_type: str = "asset",
        subtype: str | None = None,
        currency_code: str = "HKD",
        opening_balance: float = 0.0,
        include_net_worth: bool = True,
        notes: str | None = None,
        display_order: int = 0,
        card_network: str = "generic",
        credit_card: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            # Use resolved ledger_id only for the FK constraint
            ledger_id = await self._resolve_ledger_id(session)
            normalized_subtype = _normalize_account_subtype(subtype)
            normalized_credit_card = _normalize_credit_card_payload(credit_card)
            if normalized_subtype == "credit_card":
                account_type = "liability"
            if (
                normalized_credit_card is not None
                and normalized_subtype != "credit_card"
            ):
                raise ValueError("credit_card metadata requires subtype='credit_card'")
            account = AccountModel(
                ledger_id=ledger_id,
                name=name,
                type=account_type,
                subtype=normalized_subtype,
                currency=currency_code.upper(),
                opening_balance=self._to_decimal(opening_balance),
                include_in_net_worth=include_net_worth,
                notes=notes,
                display_order=display_order,
                card_network=_normalize_card_network(card_network),
            )
            session.add(account)
            await session.flush()
            if normalized_subtype == "credit_card":
                account.credit_card_profile = CreditCardProfileModel(
                    account_id=account.id,
                    **(normalized_credit_card or {}),
                )
                await session.flush()
            balance = (await self._balance_for_accounts_batch(session, [account]))[
                account.id
            ]
            return self._to_account_dict(account, float(balance))

    async def get_account_by_id(self, account_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            stmt = (
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(AccountModel.id == self._coerce_uuid(account_id))
            )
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
            return self._to_account_dict(
                account,
                float(balance),
                installment_outstanding_amount=float(
                    installment_exposures.get(account.id, Decimal("0"))
                ),
            )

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
        subtype: str | None | object = _UNSET,
        credit_card: dict[str, Any] | None | object = _UNSET,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            stmt = (
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(AccountModel.id == self._coerce_uuid(account_id))
            )
            account = (await session.execute(stmt)).scalars().first()
            if account is None:
                return None
            if account.is_system:
                return None

            if name is not None:
                account.name = name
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
            if subtype is not _UNSET:
                account.subtype = _normalize_account_subtype(subtype)
            if account.subtype == "credit_card":
                account.type = "liability"

            normalized_credit_card = (
                _normalize_credit_card_payload(credit_card)
                if credit_card is not _UNSET
                else _UNSET
            )
            if (
                normalized_credit_card is not _UNSET
                and account.subtype != "credit_card"
            ):
                raise ValueError("credit_card metadata requires subtype='credit_card'")
            if account.subtype == "credit_card":
                profile = account.credit_card_profile
                if profile is None:
                    profile = CreditCardProfileModel(account_id=account.id)
                    session.add(profile)
                    account.credit_card_profile = profile
                if normalized_credit_card is not _UNSET:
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
            return self._to_account_dict(
                account,
                float(balance),
                installment_outstanding_amount=float(
                    installment_exposures.get(account.id, Decimal("0"))
                ),
            )

    async def list_accounts(
        self, account_type: str | None = None
    ) -> list[dict[str, Any]]:
        """List ALL accounts globally (not scoped to any ledger)."""
        async with session_scope() as session:
            stmt = (
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(AccountModel.is_system.is_(False))
            )
            if account_type:
                stmt = stmt.where(AccountModel.type == account_type)
            stmt = stmt.order_by(
                AccountModel.display_order.asc(), AccountModel.created_at.asc()
            )
            rows = (await session.execute(stmt)).scalars().all()

            balances = await self._balance_for_accounts_batch(session, list(rows))
            installment_exposures = await self._installment_exposure_for_accounts_batch(
                session, list(rows)
            )
            out: list[dict[str, Any]] = []
            for account in rows:
                bal = balances.get(account.id, Decimal("0"))
                out.append(
                    self._to_account_dict(
                        account,
                        float(bal),
                        installment_outstanding_amount=float(
                            installment_exposures.get(account.id, Decimal("0"))
                        ),
                    )
                )
            return out

    async def delete_account(self, account_id: str) -> bool:
        async with session_scope() as session:
            account = await session.get(AccountModel, self._coerce_uuid(account_id))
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
        self, transaction_type: str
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

    def _to_account_dict(
        self,
        account: AccountModel,
        current_balance: float,
        *,
        installment_outstanding_amount: float = 0.0,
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
        )
        return {
            "id": self._uuid_str(account.id),
            "name": account.name,
            "type": account.type,
            "subtype": account.subtype,
            "currency_code": account.currency,
            "current_balance": effective_current_balance,
            "account_role": account.type,
            "include_net_worth": account.include_in_net_worth,
            "notes": account.notes,
            "card_network": account.card_network or "generic",
            "credit_card": credit_card,
        }

    def _serialize_credit_card_profile(
        self,
        profile: CreditCardProfileModel | None,
        *,
        subtype: str | None,
        current_balance: float,
        installment_outstanding_amount: float = 0.0,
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
            "installment_outstanding_amount": installment_commitment,
            "total_exposure_amount": total_exposure_amount,
            "available_credit": available_credit,
            "utilization_pct": utilization_pct,
        }
