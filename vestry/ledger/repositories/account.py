"""
Account repository for self-hosted ledger.

Accounts are GLOBAL — they exist independently of ledgers.
Ledgers only classify transactions, not accounts.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import and_, case, func, or_, select

from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, TransactionModel
from vestry.ledger.repositories.base import LedgerRepositoryBase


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
            )
            session.add(account)
            await session.flush()
            balance = await self._compute_balance(session, account=account)
            return self._to_account_dict(account, balance)

    async def get_account_by_id(self, account_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            account = await session.get(AccountModel, self._coerce_uuid(account_id))
            if account is None:
                return None
            balance = await self._compute_balance(session, account=account)
            return self._to_account_dict(account, balance)

    async def update_account(
        self,
        account_id: str,
        name: str | None = None,
        currency_code: str | None = None,
        include_net_worth: bool | None = None,
        notes: str | None = None,
        opening_balance: float | None = None,
        account_role: str | None = None,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            account = await session.get(AccountModel, self._coerce_uuid(account_id))
            if account is None:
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

            await session.flush()
            balance = await self._compute_balance(session, account=account)
            return self._to_account_dict(account, balance)

    async def list_accounts(self, account_type: str | None = None) -> list[dict[str, Any]]:
        """List ALL accounts globally (not scoped to any ledger)."""
        async with session_scope() as session:
            stmt = select(AccountModel)
            if account_type:
                stmt = stmt.where(AccountModel.type == account_type)
            stmt = stmt.order_by(AccountModel.display_order.asc(), AccountModel.created_at.asc())
            rows = (await session.execute(stmt)).scalars().all()

            out: list[dict[str, Any]] = []
            for account in rows:
                balance = await self._compute_balance(session, account=account)
                out.append(self._to_account_dict(account, balance))
            return out

    async def delete_account(self, account_id: str) -> bool:
        async with session_scope() as session:
            account = await session.get(AccountModel, self._coerce_uuid(account_id))
            if account is None:
                return False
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

    async def _compute_balance(
        self,
        session,
        *,
        account: AccountModel,
    ) -> float:
        """Compute account balance across ALL ledgers (accounts are global)."""
        income_sum = await session.scalar(
            select(func.coalesce(func.sum(TransactionModel.amount), 0)).where(
                and_(
                    TransactionModel.account_id == account.id,
                    TransactionModel.type == "income",
                )
            )
        )
        expense_sum = await session.scalar(
            select(func.coalesce(func.sum(TransactionModel.amount), 0)).where(
                and_(
                    TransactionModel.account_id == account.id,
                    TransactionModel.type == "expense",
                )
            )
        )
        transfer_out_sum = await session.scalar(
            select(func.coalesce(func.sum(TransactionModel.amount), 0)).where(
                and_(
                    TransactionModel.account_id == account.id,
                    TransactionModel.type == "transfer",
                )
            )
        )
        transfer_in_sum = await session.scalar(
            select(func.coalesce(func.sum(TransactionModel.amount), 0)).where(
                and_(
                    TransactionModel.counter_account_id == account.id,
                    TransactionModel.type == "transfer",
                )
            )
        )
        balance = (
            account.opening_balance
            + income_sum
            + transfer_in_sum
            - expense_sum
            - transfer_out_sum
        )
        return float(balance)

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
        }
