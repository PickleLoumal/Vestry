"""
Piggy bank repository for self-hosted ledger.
"""

from __future__ import annotations

import uuid as uuid_mod
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, inspect, select, update

from vestry.application.services.journal import validate_piggy_bank_target_currency
from vestry.application.services.transaction_write import TransactionWriteService
from vestry.domain.entities import PiggyBank, PiggyBankEvent, PiggyBankLinkedAccount
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    LedgerModel,
    PiggyBankEventModel,
    PiggyBankLinkedAccountModel,
    PiggyBankModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.services.account_balance import compute_single_account_balance


class LedgerPiggyBankRepository(LedgerRepositoryBase):
    """Implements IPiggyBankRepository on PostgreSQL ledger."""

    @staticmethod
    def _dedupe_account_ids(account_ids: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for raw in account_ids:
            if not raw or raw in seen:
                continue
            seen.add(raw)
            out.append(raw)
        return out

    @staticmethod
    def _inclusion_flag_for_new_link(
        account: AccountModel,
        overrides: dict[str, bool] | None,
    ) -> bool:
        if overrides is not None:
            return bool(overrides.get(str(account.id), False))
        return False

    async def _resolve_funding_accounts(
        self,
        session,
        ledger_id: uuid_mod.UUID,
        account_ids: list[str],
    ) -> list[AccountModel] | None:
        ordered: list[AccountModel] = []
        currencies: set[str] = set()
        for aid in account_ids:
            u = self._coerce_uuid(aid)
            if u is None:
                return None
            acc = await session.get(AccountModel, u)
            if acc is None or acc.ledger_id != ledger_id or acc.type != "asset":
                return None
            ordered.append(acc)
            currencies.add(acc.currency.upper())
        if len(currencies) != 1:
            return None
        return ordered

    async def _load_linked_accounts(
        self,
        session,
        piggy_bank_id: uuid_mod.UUID,
    ) -> list[tuple[int, bool, AccountModel]]:
        rows = (
            await session.execute(
                select(
                    PiggyBankLinkedAccountModel.sort_order,
                    PiggyBankLinkedAccountModel.include_ledger_balance,
                    AccountModel,
                )
                .join(
                    AccountModel,
                    AccountModel.id == PiggyBankLinkedAccountModel.account_id,
                )
                .where(PiggyBankLinkedAccountModel.piggy_bank_id == piggy_bank_id)
                .order_by(
                    PiggyBankLinkedAccountModel.sort_order.asc(),
                    PiggyBankLinkedAccountModel.account_id.asc(),
                )
            )
        ).all()
        return [
            (int(sort_order or 0), bool(include_bal), acc)
            for sort_order, include_bal, acc in rows
        ]

    async def _ensure_accounts_not_used_by_other_goals(
        self,
        session,
        ledger_id: uuid_mod.UUID,
        account_models: list[AccountModel],
        *,
        exclude_piggy_bank_id: uuid_mod.UUID | None,
    ) -> None:
        """Each asset account may fund at most one savings goal (this ledger)."""
        if not account_models:
            return
        ids = [acc.id for acc in account_models]
        stmt = (
            select(AccountModel.name, PiggyBankModel.name)
            .select_from(PiggyBankLinkedAccountModel)
            .join(
                PiggyBankModel,
                PiggyBankModel.id == PiggyBankLinkedAccountModel.piggy_bank_id,
            )
            .join(
                AccountModel,
                AccountModel.id == PiggyBankLinkedAccountModel.account_id,
            )
            .where(
                PiggyBankModel.ledger_id == ledger_id,
                PiggyBankLinkedAccountModel.account_id.in_(ids),
            )
        )
        if exclude_piggy_bank_id is not None:
            stmt = stmt.where(PiggyBankModel.id != exclude_piggy_bank_id)
        rows = (await session.execute(stmt)).all()
        if not rows:
            return
        parts = [f"«{acc_name}» → «{goal_name}»" for acc_name, goal_name in rows]
        raise ValueError(
            "Each asset account can only be linked to one savings goal. "
            "Already linked: "
            + "; ".join(parts)
        )

    def _linked_account_id_strs(
        self,
        linked: list[tuple[int, bool, AccountModel]],
    ) -> set[str]:
        return {str(acc.id) for _, _, acc in linked}

    async def _get_asset_in_ledger(
        self,
        session,
        ledger_id: uuid_mod.UUID,
        account_id: str,
        *,
        expect_currency: str,
    ) -> AccountModel:
        uid = self._coerce_uuid(account_id)
        if uid is None:
            raise ValueError("Invalid account id")
        acc = await session.get(AccountModel, uid)
        if acc is None or acc.ledger_id != ledger_id:
            raise ValueError("Account not found in this ledger")
        if acc.type != "asset":
            raise ValueError("Only asset accounts can be used for savings transfers")
        if (acc.currency or "").upper() != expect_currency.upper():
            raise ValueError("Account currency does not match this savings goal")
        return acc

    async def _post_ledger_transfer_for_goal(
        self,
        session,
        ledger_id: uuid_mod.UUID,
        row: PiggyBankModel,
        amount: Decimal,
        *,
        from_account_id: str,
        to_account_id: str,
        verb_en: str,
    ) -> str:
        cur = (row.currency or "").upper()
        if from_account_id.strip() == to_account_id.strip():
            raise ValueError("Source and destination accounts must be different")
        await self._get_asset_in_ledger(
            session, ledger_id, from_account_id, expect_currency=cur
        )
        await self._get_asset_in_ledger(
            session, ledger_id, to_account_id, expect_currency=cur
        )

        tw = TransactionWriteService(ledger_id=str(ledger_id))
        resp = await tw.create_transaction(
            {
                "type": "transfer",
                "amount": float(amount),
                "currency": cur,
                "source_account_id": from_account_id.strip(),
                "destination_account_id": to_account_id.strip(),
                "date": date.today().isoformat(),
                "description": f"Savings goal «{row.name}»: {verb_en}",
                "source_type": "piggy_bank",
            },
            session=session,
            ledger_id=ledger_id,
        )
        if not resp.get("success"):
            raise ValueError(resp.get("message") or "Ledger transfer failed")
        tx = resp.get("transaction") or {}
        jid = tx.get("journal_entry_id")
        if not jid:
            raise ValueError("Ledger transfer did not return a journal entry id")
        return str(jid)

    async def get_all(self) -> list[PiggyBank]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                await session.execute(
                    select(PiggyBankModel)
                    .where(PiggyBankModel.ledger_id == ledger_id)
                    .order_by(PiggyBankModel.created_at.desc())
                )
            ).scalars().all()
            return [await self._map_piggy_bank(session, row) for row in rows]

    async def get_by_id(self, piggy_bank_id: str) -> PiggyBank | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(PiggyBankModel, self._coerce_uuid(piggy_bank_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            return await self._map_piggy_bank(session, row)

    async def get_by_account(self, account_id: str) -> list[PiggyBank]:
        account_uuid = self._coerce_uuid(account_id)
        if account_uuid is None:
            return []
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                await session.execute(
                    select(PiggyBankModel)
                    .join(
                        PiggyBankLinkedAccountModel,
                        PiggyBankLinkedAccountModel.piggy_bank_id == PiggyBankModel.id,
                    )
                    .where(
                        PiggyBankModel.ledger_id == ledger_id,
                        PiggyBankLinkedAccountModel.account_id == account_uuid,
                    )
                    .order_by(PiggyBankModel.created_at.desc())
                    .distinct()
                )
            ).scalars().all()
            return [await self._map_piggy_bank(session, row) for row in rows]

    async def get_reporting_summary(
        self,
        piggy_banks: list[PiggyBank],
    ) -> dict[str, float | str | None]:
        async with session_scope() as session:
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

            async def convert(amount: Decimal, currency: str | None) -> Decimal:
                source_currency = (currency or reporting_currency).upper()
                if source_currency == reporting_currency:
                    return amount
                cache_key = (source_currency, reporting_currency)
                rate = rate_cache.get(cache_key)
                if rate is None:
                    rate = await fx_service.get_rate(
                        source_currency,
                        reporting_currency,
                        as_of=today,
                        session=session,
                        ledger_id=ledger_id,
                    )
                    rate_cache[cache_key] = rate
                return amount * rate

            total_current = Decimal("0")
            total_target = Decimal("0")
            for piggy_bank in piggy_banks:
                total_current += await convert(
                    Decimal(str(piggy_bank.current_amount or 0)),
                    piggy_bank.currency_code,
                )
                if piggy_bank.target_amount is not None:
                    total_target += await convert(
                        Decimal(str(piggy_bank.target_amount)),
                        piggy_bank.target_currency or piggy_bank.currency_code,
                    )

            percentage = (
                float((total_current / total_target) * Decimal("100"))
                if total_target > 0
                else None
            )
            return {
                "reporting_currency": reporting_currency,
                "total_current_reporting": float(
                    total_current.quantize(Decimal("0.01"))
                ),
                "total_target_reporting": float(
                    total_target.quantize(Decimal("0.01"))
                ),
                "percentage_reporting": percentage,
            }

    async def create(
        self,
        name: str,
        account_ids: list[str],
        target_amount: Decimal | None = None,
        target_currency: str | None = None,
        current_amount: Decimal | None = None,
        start_date: date | None = None,
        target_date: date | None = None,
        notes: str | None = None,
        object_group_title: str | None = None,
        include_ledger_balance_by_account_id: dict[str, bool] | None = None,
    ) -> PiggyBank | None:
        deduped = self._dedupe_account_ids(account_ids)
        if not deduped:
            return None
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            accounts = await self._resolve_funding_accounts(session, ledger_id, deduped)
            if accounts is None:
                return None
            await self._ensure_accounts_not_used_by_other_goals(
                session,
                ledger_id,
                accounts,
                exclude_piggy_bank_id=None,
            )
            primary = accounts[0]
            normalized_target_currency = (target_currency or primary.currency).upper()
            validate_piggy_bank_target_currency(
                funding_account_currency=primary.currency,
                target_currency=normalized_target_currency,
            )

            row = PiggyBankModel(
                ledger_id=ledger_id,
                name=name,
                target_amount=target_amount,
                current_amount=current_amount or Decimal("0"),
                currency=primary.currency,
                target_currency=normalized_target_currency,
                start_date=start_date,
                target_date=target_date,
                notes=notes,
                active=True,
            )
            session.add(row)
            await session.flush()
            for i, acc in enumerate(accounts):
                inc = self._inclusion_flag_for_new_link(
                    acc,
                    include_ledger_balance_by_account_id,
                )
                session.add(
                    PiggyBankLinkedAccountModel(
                        piggy_bank_id=row.id,
                        account_id=acc.id,
                        sort_order=i,
                        include_ledger_balance=inc,
                    )
                )
            await session.flush()
            return await self._map_piggy_bank(
                session,
                row,
                object_group_title=object_group_title,
            )

    async def update(
        self,
        piggy_bank_id: str,
        name: str | None = None,
        target_amount: Decimal | None = None,
        target_currency: str | None = None,
        current_amount: Decimal | None = None,
        start_date: date | None = None,
        target_date: date | None = None,
        notes: str | None = None,
        active: bool | None = None,
        object_group_title: str | None = None,
        account_ids: list[str] | None = None,
        include_ledger_balance_by_account_id: dict[str, bool] | None = None,
    ) -> PiggyBank | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(PiggyBankModel, self._coerce_uuid(piggy_bank_id))
            if row is None or row.ledger_id != ledger_id:
                return None

            if include_ledger_balance_by_account_id is not None and account_ids is None:
                for aid_str, val in include_ledger_balance_by_account_id.items():
                    uid = self._coerce_uuid(aid_str)
                    if uid is None:
                        continue
                    await session.execute(
                        update(PiggyBankLinkedAccountModel)
                        .where(
                            PiggyBankLinkedAccountModel.piggy_bank_id == row.id,
                            PiggyBankLinkedAccountModel.account_id == uid,
                        )
                        .values(include_ledger_balance=bool(val))
                    )

            if account_ids is not None:
                deduped = self._dedupe_account_ids(account_ids)
                if not deduped:
                    return None
                accounts = await self._resolve_funding_accounts(
                    session,
                    ledger_id,
                    deduped,
                )
                if accounts is None:
                    return None
                await self._ensure_accounts_not_used_by_other_goals(
                    session,
                    ledger_id,
                    accounts,
                    exclude_piggy_bank_id=row.id,
                )
                primary = accounts[0]
                row.currency = primary.currency
                await session.execute(
                    delete(PiggyBankLinkedAccountModel).where(
                        PiggyBankLinkedAccountModel.piggy_bank_id == row.id
                    )
                )
                for i, acc in enumerate(accounts):
                    inc = self._inclusion_flag_for_new_link(
                        acc,
                        include_ledger_balance_by_account_id,
                    )
                    session.add(
                        PiggyBankLinkedAccountModel(
                            piggy_bank_id=row.id,
                            account_id=acc.id,
                            sort_order=i,
                            include_ledger_balance=inc,
                        )
                    )

            linked = await self._load_linked_accounts(session, row.id)
            primary_acc = linked[0][2] if linked else None
            if primary_acc is None:
                return None

            if name is not None:
                row.name = name
            if target_amount is not None:
                row.target_amount = target_amount
            if target_currency is not None:
                normalized_target_currency = target_currency.upper()
                validate_piggy_bank_target_currency(
                    funding_account_currency=primary_acc.currency,
                    target_currency=normalized_target_currency,
                )
                row.target_currency = normalized_target_currency
            if current_amount is not None:
                row.current_amount = current_amount
            if start_date is not None:
                row.start_date = start_date
            if target_date is not None:
                row.target_date = target_date
            if notes is not None:
                row.notes = notes
            if active is not None:
                row.active = active

            await session.flush()
            return await self._map_piggy_bank(
                session,
                row,
                object_group_title=object_group_title,
            )

    async def delete(self, piggy_bank_id: str) -> bool:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(PiggyBankModel, self._coerce_uuid(piggy_bank_id))
            if row is None or row.ledger_id != ledger_id:
                return False
            await session.delete(row)
            return True

    async def add_money(
        self,
        piggy_bank_id: str,
        amount: Decimal,
        *,
        from_account_id: str,
        to_account_id: str,
    ) -> PiggyBank | None:
        if amount <= 0:
            return None
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(PiggyBankModel, self._coerce_uuid(piggy_bank_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            linked = await self._load_linked_accounts(session, row.id)
            if not linked:
                raise ValueError("This savings goal has no linked accounts")
            linked_ids = self._linked_account_id_strs(linked)
            if str(to_account_id).strip() not in linked_ids:
                raise ValueError(
                    "Deposit destination must be one of this goal's linked accounts"
                )

            journal_id = await self._post_ledger_transfer_for_goal(
                session,
                ledger_id,
                row,
                amount,
                from_account_id=from_account_id,
                to_account_id=to_account_id,
                verb_en="deposit",
            )

            row.current_amount = (row.current_amount or Decimal("0")) + amount
            session.add(
                PiggyBankEventModel(
                    piggy_bank_id=row.id,
                    amount=amount,
                    currency=row.target_currency or row.currency,
                    event_date=date.today(),
                    transaction_journal_id=journal_id,
                )
            )
            await session.flush()
            return await self._map_piggy_bank(session, row)

    async def remove_money(
        self,
        piggy_bank_id: str,
        amount: Decimal,
        *,
        from_account_id: str,
        to_account_id: str,
    ) -> PiggyBank | None:
        if amount <= 0:
            return None
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(PiggyBankModel, self._coerce_uuid(piggy_bank_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            prev = row.current_amount or Decimal("0")
            if amount > prev:
                raise ValueError(
                    "Withdrawal exceeds the virtual balance allocated to this goal"
                )

            linked = await self._load_linked_accounts(session, row.id)
            linked_ids = self._linked_account_id_strs(linked)
            if str(from_account_id).strip() not in linked_ids:
                raise ValueError(
                    "Withdrawal must be transferred from one of this goal's linked accounts"
                )

            journal_id = await self._post_ledger_transfer_for_goal(
                session,
                ledger_id,
                row,
                amount,
                from_account_id=from_account_id,
                to_account_id=to_account_id,
                verb_en="withdrawal",
            )

            row.current_amount = prev - amount
            session.add(
                PiggyBankEventModel(
                    piggy_bank_id=row.id,
                    amount=-amount,
                    currency=row.target_currency or row.currency,
                    event_date=date.today(),
                    transaction_journal_id=journal_id,
                )
            )
            await session.flush()
            return await self._map_piggy_bank(session, row)

    async def _effective_current_amount_for_goal(
        self,
        session,
        row: PiggyBankModel,
        linked: list[tuple[int, bool, AccountModel]],
    ) -> Decimal:
        """Combine virtual stored amount with ledger balances user opted into.

        For each linked asset account with ``include_ledger_balance`` true, adds
        that account's non-negative ledger balance to a sum, then returns
        ``max(stored, sum)``.

        When no link has the flag, returns the stored virtual amount only.
        """
        stored = row.current_amount or Decimal("0")
        if not linked:
            return stored

        flagged_sum = Decimal("0")
        any_included = False
        for _sort, include_bal, account in linked:
            if not include_bal or account.type != "asset":
                continue
            any_included = True
            bal = await compute_single_account_balance(
                session=session,
                ledger_id=row.ledger_id,
                account=account,
            )
            flagged_sum += max(Decimal("0"), bal)

        if any_included:
            return max(stored, flagged_sum)

        return stored

    async def get_events(self, piggy_bank_id: str) -> list[PiggyBankEvent]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(PiggyBankModel, self._coerce_uuid(piggy_bank_id))
            if row is None or row.ledger_id != ledger_id:
                return []
            events = (
                await session.execute(
                    select(PiggyBankEventModel)
                    .where(PiggyBankEventModel.piggy_bank_id == row.id)
                    .order_by(
                        PiggyBankEventModel.event_date.desc(),
                        PiggyBankEventModel.created_at.desc(),
                    )
                )
            ).scalars().all()
            return [
                PiggyBankEvent(
                    id=self._uuid_str(event.id) or "",
                    amount=event.amount,
                    currency=event.currency,
                    date=event.event_date,
                    piggy_bank_id=self._uuid_str(row.id) or "",
                    piggy_bank_name=row.name,
                    transaction_journal_id=event.transaction_journal_id,
                    created_at=event.created_at,
                )
                for event in events
            ]

    async def _map_piggy_bank(
        self,
        session,
        row: PiggyBankModel,
        *,
        object_group_title: str | None = None,
    ) -> PiggyBank:
        # After flush, SQLAlchemy may expire only server-derived cols (e.g. updated_at).
        # ``.expired`` can stay False while ``.expired_attributes`` is non-empty; lazy
        # reload then raises MissingGreenlet under AsyncSession.
        insp = inspect(row)
        if insp.expired or insp.expired_attributes:
            await session.refresh(row)

        linked = await self._load_linked_accounts(session, row.id)
        ref_accounts = [
            PiggyBankLinkedAccount(
                id=str(acc.id),
                name=acc.name,
                include_ledger_balance=bool(inc),
            )
            for _, inc, acc in linked
        ]
        primary = linked[0][2] if linked else None
        account_id = str(primary.id) if primary is not None else ""
        account_name = primary.name if primary is not None else ""
        current_amount = await self._effective_current_amount_for_goal(
            session,
            row,
            linked,
        )
        target_amount = row.target_amount
        percentage = None
        left_to_save = None
        if target_amount and target_amount > 0:
            percentage = float((current_amount / target_amount) * Decimal("100"))
            left_to_save = max(Decimal("0"), target_amount - current_amount)
        return PiggyBank(
            id=self._uuid_str(row.id) or "",
            name=row.name,
            account_id=account_id,
            account_name=account_name,
            currency_code=row.currency,
            current_amount=current_amount,
            linked_accounts=ref_accounts,
            target_amount=target_amount,
            target_currency=row.target_currency,
            percentage=percentage,
            left_to_save=left_to_save,
            save_per_month=None,
            start_date=row.start_date,
            target_date=row.target_date,
            notes=row.notes,
            active=row.active,
            order=0,
            object_group_id=None,
            object_group_title=object_group_title,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
