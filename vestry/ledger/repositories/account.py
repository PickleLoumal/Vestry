"""
Account repository for self-hosted ledger.

Accounts are GLOBAL — they exist independently of ledgers.
Ledgers only classify transactions, not accounts.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select

from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, TransactionModel
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.services.account_balance import compute_account_balances

_CARD_NETWORKS = frozenset({"generic", "visa", "mastercard"})


def _normalize_card_network(value: str | None) -> str:
    if value is None or value == "":
        return "generic"
    candidate = str(value).strip().lower()
    return candidate if candidate in _CARD_NETWORKS else "generic"


class LedgerAccountRepository(LedgerRepositoryBase):
    """CRUD and listing operations for accounts (global, not per-ledger)."""

    async def create_account(
        self,
        name: str,
        account_type: str = "asset",
        currency_code: str = "HKD",
        opening_balance: float = 0.0,
        include_net_worth: bool = True,
        notes: str | None = None,
        display_order: int = 0,
        card_network: str = "generic",
    ) -> dict[str, Any]:
        async with session_scope() as session:
            # Use resolved ledger_id only for the FK constraint
            ledger_id = await self._resolve_ledger_id(session)
            account = AccountModel(
                ledger_id=ledger_id,
                name=name,
                type=account_type,
                currency=currency_code.upper(),
                opening_balance=self._to_decimal(opening_balance),
                include_in_net_worth=include_net_worth,
                notes=notes,
                display_order=display_order,
                card_network=_normalize_card_network(card_network),
            )
            session.add(account)
            await session.flush()
            balance = (await self._balance_for_accounts_batch(session, [account]))[account.id]
            return self._to_account_dict(account, float(balance))

    async def get_account_by_id(self, account_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            account = await session.get(AccountModel, self._coerce_uuid(account_id))
            if account is None:
                return None
            if account.is_system:
                return None
            balance = (await self._balance_for_accounts_batch(session, [account]))[account.id]
            return self._to_account_dict(account, float(balance))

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
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            account = await session.get(AccountModel, self._coerce_uuid(account_id))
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

            await session.flush()
            balance = (await self._balance_for_accounts_batch(session, [account]))[account.id]
            return self._to_account_dict(account, float(balance))

    async def list_accounts(self, account_type: str | None = None) -> list[dict[str, Any]]:
        """List ALL accounts globally (not scoped to any ledger)."""
        async with session_scope() as session:
            stmt = select(AccountModel).where(AccountModel.is_system.is_(False))
            if account_type:
                stmt = stmt.where(AccountModel.type == account_type)
            stmt = stmt.order_by(AccountModel.display_order.asc(), AccountModel.created_at.asc())
            rows = (await session.execute(stmt)).scalars().all()

            balances = await self._balance_for_accounts_batch(session, list(rows))
            out: list[dict[str, Any]] = []
            for account in rows:
                bal = balances.get(account.id, Decimal("0"))
                out.append(self._to_account_dict(account, float(bal)))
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
                raise ValueError("Account has linked transactions and cannot be deleted")
            await session.delete(account)
            return True

    async def get_accounts_for_type(self, transaction_type: str) -> dict[str, list[dict[str, Any]]]:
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

    def _to_account_dict(self, account: AccountModel, current_balance: float) -> dict[str, Any]:
        return {
            "id": self._uuid_str(account.id),
            "name": account.name,
            "type": account.type,
            "currency_code": account.currency,
            "current_balance": current_balance,
            "account_role": account.type,
            "include_net_worth": account.include_in_net_worth,
            "notes": account.notes,
            "card_network": account.card_network or "generic",
        }
