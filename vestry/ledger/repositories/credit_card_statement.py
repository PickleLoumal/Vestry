"""Persistence boundary for credit-card statement snapshots."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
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
    LedgerModel,
    PostingModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.services.credit_card_statement_projection import (
    project_credit_card_statement,
    reminder_disposition_from_user_controls,
)
from vestry.ledger.services.credit_card_statements import (
    CardCycle,
    DraftStatement,
    _day_in_month,
    _month_with_delta,
    build_statement_drafts,
    compute_due_date,
    first_statement_cycle_start,
    payment_progress,
)


class CreditCardStatementRepository(LedgerRepositoryBase):
    """Materialize closed credit-card cycles and append the current open draft."""

    async def materialize_closed_statements(
        self,
        account_id: str,
        *,
        as_of: date | None = None,
    ) -> list[dict[str, Any]]:
        today = as_of or ledger_business_date()
        async with session_scope() as session:
            account = await self._load_credit_card_account(session, account_id)
            if account is None:
                raise ValueError("Credit card account not found")
            drafts = await self._build_drafts(session, account, today)
            rows: list[CreditCardStatementModel] = []
            for draft in drafts:
                if draft.is_open:
                    continue
                row = await self._upsert_statement(session, account, draft, today)
                rows.append(row)
            await session.flush()
            return [
                self._statement_to_dict(
                    row,
                    is_open=False,
                    as_of=today,
                    currency=account.currency,
                )
                for row in rows
            ]

    async def list_statements(
        self,
        account_id: str,
        *,
        as_of: date | None = None,
    ) -> list[dict[str, Any]]:
        today = as_of or ledger_business_date()
        async with session_scope() as session:
            account = await self._load_credit_card_account(session, account_id)
            if account is None:
                raise ValueError("Credit card account not found")
            drafts = await self._build_drafts(session, account, today)
            # Materialize every cycle, the open one included, so it is a real row
            # with an id and can be paid through the same pipeline as closed ones.
            current_closings = {draft.cycle.closing_date for draft in drafts}
            for draft in drafts:
                await self._upsert_statement(session, account, draft, today)
            await session.flush()

            rows = (
                (
                    await session.execute(
                        select(CreditCardStatementModel)
                        .where(CreditCardStatementModel.account_id == account.id)
                        .order_by(CreditCardStatementModel.closing_date.desc())
                    )
                )
                .scalars()
                .all()
            )
            payment_statement_ids = set(
                (
                    await session.scalars(
                        select(CreditCardStatementPaymentModel.statement_id).where(
                            CreditCardStatementPaymentModel.statement_id.in_(
                                [row.id for row in rows]
                            )
                        )
                    )
                ).all()
            )
            drafts_by_closing = {draft.cycle.closing_date: draft for draft in drafts}
            # Prune derived snapshots left behind by a changed statement day /
            # cycle window so the list never shows two parallel cycle sets.
            # Recorded inputs and their history are retained; all projections refresh.
            kept: list[CreditCardStatementModel] = []
            for row in rows:
                superseded_projection = self._is_superseded_open_projection(
                    row,
                    current_closings,
                    as_of=today,
                )
                if self._is_stale_derived(
                    row,
                    current_closings,
                    as_of=today,
                    has_payments=row.id in payment_statement_ids,
                ):
                    await session.delete(row)
                elif superseded_projection:
                    # A payment link is immutable accounting history, so retain
                    # its old projection in storage while hiding that superseded
                    # schedule from the active statement timeline.
                    continue
                else:
                    kept.append(row)
            await session.flush()

            timeline_segment_states = self._timeline_segment_states(kept, today)
            timeline_node_states = self._timeline_node_states(timeline_segment_states)
            return [
                self._statement_to_dict(
                    row,
                    is_open=self._row_is_open(row, today),
                    activity=drafts_by_closing.get(row.closing_date),
                    timeline_node_state=timeline_node_states[index],
                    timeline_segment_state=timeline_segment_states[index],
                    as_of=today,
                    currency=account.currency,
                )
                for index, row in enumerate(kept)
            ]

    async def create_confirmed_statement(
        self,
        *,
        account_id: str,
        statement_balance: Decimal,
        closing_date: date,
        due_date: date,
        minimum_payment_due: Decimal,
        previous_balance: Decimal | None = None,
        notes: str | None = None,
        session: AsyncSession | None = None,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        effective_as_of = as_of or ledger_business_date()
        if session is not None:
            return await self._create_confirmed_statement_in_session(
                session,
                account_id=account_id,
                statement_balance=statement_balance,
                closing_date=closing_date,
                due_date=due_date,
                minimum_payment_due=minimum_payment_due,
                previous_balance=previous_balance,
                notes=notes,
                as_of=effective_as_of,
            )
        async with session_scope() as owned_session:
            return await self._create_confirmed_statement_in_session(
                owned_session,
                account_id=account_id,
                statement_balance=statement_balance,
                closing_date=closing_date,
                due_date=due_date,
                minimum_payment_due=minimum_payment_due,
                previous_balance=previous_balance,
                notes=notes,
                as_of=effective_as_of,
            )

    async def _create_confirmed_statement_in_session(
        self,
        session: AsyncSession,
        *,
        account_id: str,
        statement_balance: Decimal,
        closing_date: date,
        due_date: date,
        minimum_payment_due: Decimal,
        previous_balance: Decimal | None,
        notes: str | None,
        as_of: date,
    ) -> dict[str, Any]:
        account = await self._load_credit_card_account(session, account_id)
        if account is None:
            raise ValueError("Credit card account not found")
        normalized_statement_balance = self._money(
            statement_balance,
            currency=account.currency,
            validate=True,
        )
        normalized_minimum_due = self._money(
            minimum_payment_due,
            currency=account.currency,
            validate=True,
        )
        normalized_previous_balance = self._money(
            previous_balance or Decimal("0"),
            currency=account.currency,
            validate=True,
        )
        self._validate_confirmed_statement_input(
            statement_balance=normalized_statement_balance,
            due_date=due_date,
            closing_date=closing_date,
            minimum_payment_due=normalized_minimum_due,
        )
        cycle_start = self._previous_statement_date(
            closing_date,
            account.credit_card_profile.statement_day
            if account.credit_card_profile
            and account.credit_card_profile.statement_day is not None
            else closing_date.day,
        )
        row = CreditCardStatementModel(
            account_id=account.id,
            ledger_id=account.ledger_id,
            cycle_start_date=cycle_start,
            closing_date=closing_date,
            due_date=due_date,
            previous_balance=normalized_previous_balance,
            confirmed_balance=normalized_statement_balance,
            confirmed_minimum_payment_due=normalized_minimum_due,
            new_charges=normalized_statement_balance,
            payments_credits=Decimal("0.00"),
            statement_balance=normalized_statement_balance,
            minimum_payment_due=normalized_minimum_due,
            paid_amount=Decimal("0.00"),
            cash_paid_amount=Decimal("0.00"),
            statement_credit_amount=Decimal("0.00"),
            status="closed",
            source="confirmed",
            is_confirmed=True,
            notes=notes,
        )
        session.add(row)
        await session.flush()
        return self._statement_to_dict(
            row,
            is_open=False,
            as_of=as_of,
            currency=account.currency,
        )

    async def update_carry_forward(
        self,
        *,
        account_id: str,
        statement_id: str,
        disabled: bool,
        note: str | None = None,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        today = as_of or ledger_business_date()
        async with session_scope() as session:
            account = await self._load_credit_card_account(session, account_id)
            if account is None:
                raise ValueError("Credit card account not found")
            row = (
                (
                    await session.execute(
                        select(CreditCardStatementModel).where(
                            CreditCardStatementModel.id
                            == self._coerce_uuid(statement_id),
                            CreditCardStatementModel.account_id == account.id,
                        )
                    )
                )
                .scalars()
                .first()
            )
            if row is None:
                raise ValueError("Credit card statement not found")

            normalized_note = (note or "").strip() or None
            changed_at = datetime.now(UTC)
            row.carry_forward_disabled = bool(disabled)
            row.carry_forward_note = normalized_note if disabled else None
            row.carry_forward_updated_at = changed_at
            self._synchronize_reminder_disposition(row, changed_at=changed_at)
            await session.flush()
            return self._statement_to_dict(
                row,
                is_open=self._row_is_open(row, today),
                as_of=today,
                currency=account.currency,
            )

    async def update_manual_close(
        self,
        *,
        account_id: str,
        statement_id: str,
        closed: bool,
        close_date: date | None = None,
        note: str | None = None,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        today = as_of or ledger_business_date()
        effective_close_date = close_date or today
        async with session_scope() as session:
            account = await self._load_credit_card_account(session, account_id)
            if account is None:
                raise ValueError("Credit card account not found")
            row = (
                (
                    await session.execute(
                        select(CreditCardStatementModel).where(
                            CreditCardStatementModel.id
                            == self._coerce_uuid(statement_id),
                            CreditCardStatementModel.account_id == account.id,
                        )
                    )
                )
                .scalars()
                .first()
            )
            if row is None:
                raise ValueError("Credit card statement not found")
            if not self._manual_close_actionable(row, today):
                raise ValueError(
                    "Manual close can only be changed during the active billing window"
                )
            if closed:
                self._validate_manual_close_date(
                    row,
                    effective_close_date,
                    as_of=today,
                )
                row.manual_close_date = effective_close_date
                row.manual_close_note = (note or "").strip() or None
            else:
                row.manual_close_date = None
                row.manual_close_note = None
            changed_at = datetime.now(UTC)
            row.manual_close_updated_at = changed_at
            self._synchronize_reminder_disposition(row, changed_at=changed_at)
            await session.flush()
            return self._statement_to_dict(
                row,
                is_open=self._row_is_open(row, today),
                as_of=today,
                currency=account.currency,
            )

    @staticmethod
    def _validate_manual_close_date(
        row: CreditCardStatementModel,
        close_date: date,
        *,
        as_of: date | None = None,
    ) -> None:
        actionable = CreditCardStatementRepository._manual_close_actionable
        if as_of is not None and not actionable(row, as_of):
            raise ValueError(
                "Manual close can only be changed during the active billing window"
            )
        if close_date < row.cycle_start_date:
            raise ValueError("Manual close date cannot precede cycle start")
        if close_date > row.due_date:
            raise ValueError("Manual close date cannot be later than due date")

    def _synchronize_reminder_disposition(
        self,
        row: CreditCardStatementModel,
        *,
        changed_at: datetime,
    ) -> None:
        disposition, reason = reminder_disposition_from_user_controls(
            carry_forward_disabled=bool(row.carry_forward_disabled),
            manual_close_date=row.manual_close_date,
        )
        row.reminder_disposition = disposition
        row.reminder_suppression_reason = reason
        row.reminder_disposition_updated_at = changed_at
        row.reminder_suppressed_by_actor = (
            self._owner_user_id if disposition == "user_suppressed" else None
        )

    @staticmethod
    def _validate_confirmed_statement_input(
        *,
        statement_balance: Decimal,
        due_date: date,
        closing_date: date,
        minimum_payment_due: Decimal,
    ) -> None:
        if statement_balance < Decimal("0.00"):
            raise ValueError("Statement balance cannot be negative")
        if minimum_payment_due < Decimal("0.00"):
            raise ValueError("Minimum payment due cannot be negative")
        if minimum_payment_due > statement_balance:
            raise ValueError("Minimum payment due cannot exceed statement balance")
        if due_date <= closing_date:
            raise ValueError("Statement due date must be after closing date")

    async def _load_credit_card_account(
        self,
        session,
        account_id: str,
    ) -> AccountModel | None:
        stmt = (
            select(AccountModel)
            .options(selectinload(AccountModel.credit_card_profile))
            .join(LedgerModel, LedgerModel.id == AccountModel.ledger_id)
            .where(
                AccountModel.id == self._coerce_uuid(account_id),
                AccountModel.type == "credit_card",
                AccountModel.is_system.is_(False),
            )
        )
        if self._owner_user_id:
            stmt = stmt.where(LedgerModel.owner_user_id == self._owner_user_id)
        return (await session.execute(stmt)).scalars().first()

    async def _build_drafts(
        self,
        session,
        account: AccountModel,
        as_of: date,
    ) -> list[DraftStatement]:
        profile = account.credit_card_profile
        rows = list(
            (
                await session.scalars(
                    select(CreditCardStatementModel)
                    .where(CreditCardStatementModel.account_id == account.id)
                    .order_by(CreditCardStatementModel.closing_date.desc())
                )
            ).all()
        )
        scheduled = (
            profile is not None
            and profile.statement_day is not None
            and profile.payment_due_day is not None
        )
        anchor = (
            self._select_schedule_anchor(
                [row for row in rows if not self._row_is_open(row, as_of)], profile
            )
            if scheduled
            else None
        )
        preserved = [
            CardCycle(row.cycle_start_date, row.closing_date, row.due_date)
            for row in reversed(rows)
            if (anchor is not None and row.closing_date <= anchor.closing_date)
            or (not scheduled and row.confirmed_balance is not None)
        ]
        if not scheduled and not preserved:
            raise ValueError(
                "Credit card statement_day and payment_due_day are required"
            )
        starts = [
            row.cycle_start_date
            for row in rows
            if row.confirmed_balance is not None or not self._row_is_open(row, as_of)
        ]
        if scheduled:
            starts.append(self._first_cycle_start(account, profile))
        first_cycle_start = min(starts)
        flows = await self._flows_for_account(
            session,
            account=account,
            start_date=first_cycle_start,
            end_date=as_of,
        )
        return build_statement_drafts(
            statement_day=profile.statement_day if scheduled else None,
            payment_due_day=profile.payment_due_day if scheduled else None,
            opening_owed=-self._money(
                account.opening_balance, currency=account.currency
            ),
            minimum_payment_fixed_amount=profile.minimum_payment_fixed_amount
            if profile
            else None,
            as_of=as_of,
            flows=flows,
            first_cycle_start=first_cycle_start,
            minimum_payment_rule=profile.minimum_payment_rule if profile else None,
            carry_forward_disabled_closing_dates={
                row.closing_date for row in rows if row.carry_forward_disabled
            },
            manual_close_dates_by_closing_date={
                row.closing_date: row.manual_close_date
                for row in rows
                if row.manual_close_date is not None
            },
            confirmed_balances_by_closing_date={
                row.closing_date: row.confirmed_balance
                for row in rows
                if row.confirmed_balance is not None
            },
            confirmed_minimums_by_closing_date={
                row.closing_date: row.confirmed_minimum_payment_due
                for row in rows
                if row.confirmed_minimum_payment_due is not None
            },
            preserved_cycles=preserved,
            currency=account.currency,
        )

    async def _flows_for_account(
        self,
        session,
        *,
        account: AccountModel,
        start_date: date,
        end_date: date,
    ) -> list[dict[str, Any]]:
        correction_statement = aliased(CreditCardStatementModel)
        stmt = (
            select(
                CurrentTransactionModel.id.label("transaction_id"),
                correction_statement.closing_date.label("correction_closing_date"),
                CurrentTransactionModel.date,
                CurrentTransactionModel.entry_kind,
                CurrentTransactionModel.source_type,
                PostingModel.amount_signed,
                PostingModel.currency,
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
            .outerjoin(
                AccountReconciliationModel,
                (
                    AccountReconciliationModel.correction_transaction_id
                    == CurrentTransactionModel.id
                )
                & (AccountReconciliationModel.account_id == account.id)
                & (AccountReconciliationModel.ledger_id == account.ledger_id),
            )
            .outerjoin(
                correction_statement,
                (correction_statement.id == AccountReconciliationModel.statement_id)
                & (correction_statement.account_id == account.id)
                & (correction_statement.ledger_id == account.ledger_id),
            )
            .where(
                CurrentTransactionModel.ledger_id == account.ledger_id,
                CurrentTransactionModel.date >= start_date,
                CurrentTransactionModel.date <= end_date,
                PostingModel.account_id == account.id,
            )
        )
        rows = (await session.execute(stmt)).all()
        return [
            {
                "transaction_id": str(row.transaction_id),
                "correction_closing_date": row.correction_closing_date,
                "date": row.date,
                "card_amount_signed": row.amount_signed,
                "card_currency": row.currency,
                "entry_kind": row.entry_kind,
                "source_type": row.source_type,
                "payment_closing_date": row.payment_closing_date,
            }
            for row in rows
        ]

    async def _upsert_statement(
        self,
        session,
        account: AccountModel,
        draft: DraftStatement,
        as_of: date,
    ) -> CreditCardStatementModel:
        row = (
            (
                await session.execute(
                    select(CreditCardStatementModel).where(
                        CreditCardStatementModel.account_id == account.id,
                        CreditCardStatementModel.closing_date
                        == draft.cycle.closing_date,
                    )
                )
            )
            .scalars()
            .first()
        )
        if row is None:
            row = CreditCardStatementModel(
                account_id=account.id,
                ledger_id=account.ledger_id,
                cycle_start_date=draft.cycle.cycle_start,
                closing_date=draft.cycle.closing_date,
                due_date=draft.cycle.due_date,
                previous_balance=draft.previous_balance,
                new_charges=draft.new_charges,
                payments_credits=draft.payments_credits,
                statement_balance=draft.statement_balance,
                minimum_payment_due=draft.minimum_payment_due,
                paid_amount=draft.paid_amount,
                cash_paid_amount=draft.cash_payments,
                statement_credit_amount=draft.statement_credits,
                balance_correction_amount=draft.balance_correction_amount,
                status=self._status_for_draft(draft, as_of),
                source="derived",
                is_confirmed=False,
            )
            session.add(row)
            return row
        projection = {
            "cycle_start_date": draft.cycle.cycle_start,
            "due_date": draft.cycle.due_date,
            "previous_balance": draft.previous_balance,
            "new_charges": draft.new_charges,
            "payments_credits": draft.payments_credits,
            "statement_balance": draft.statement_balance,
            "minimum_payment_due": draft.minimum_payment_due,
            "paid_amount": draft.paid_amount,
            "cash_paid_amount": draft.cash_payments,
            "statement_credit_amount": draft.statement_credits,
            "balance_correction_amount": draft.balance_correction_amount,
            "status": self._status_for_draft(draft, as_of),
        }
        changed = False
        for field_name, value in projection.items():
            if getattr(row, field_name) == value:
                continue
            setattr(row, field_name, value)
            changed = True
        if changed:
            row.updated_at = datetime.now()
        return row

    @staticmethod
    def _is_stale_derived(
        row: CreditCardStatementModel,
        current_closings: set[date],
        *,
        as_of: date,
        has_payments: bool = False,
    ) -> bool:
        """Prune superseded open projections without deleting closed history."""
        if has_payments:
            return False
        return CreditCardStatementRepository._is_superseded_open_projection(
            row,
            current_closings,
            as_of=as_of,
        )

    @staticmethod
    def _is_superseded_open_projection(
        row: CreditCardStatementModel,
        current_closings: set[date],
        *,
        as_of: date,
    ) -> bool:
        if row.confirmed_balance is not None:
            return False
        if row.closing_date <= as_of:
            return False
        if row.manual_close_date is not None and row.manual_close_date <= as_of:
            return False
        return row.closing_date not in current_closings

    def _status_for_draft(self, draft: DraftStatement, as_of: date) -> str:
        # The open cycle persists as a real row but stays labelled "open" until it
        # closes; once closed, the same derived logic applies on the next refresh.
        if draft.is_open:
            return "open"
        return self._derived_status(draft, as_of)

    @staticmethod
    def _row_is_open(row: CreditCardStatementModel, as_of: date) -> bool:
        # Mirror DraftStatement.is_open (cycle.closing_date > as_of) so a row that
        # was persisted as the open cycle self-heals into a closed status once its
        # closing date passes.
        if row.manual_close_date is not None and row.manual_close_date <= as_of:
            return False
        return row.closing_date > as_of

    @staticmethod
    def _manual_close_actionable(
        row: CreditCardStatementModel,
        as_of: date,
    ) -> bool:
        return row.cycle_start_date <= as_of <= row.due_date

    @staticmethod
    def _timeline_segment_states(
        rows: list[CreditCardStatementModel],
        as_of: date,
    ) -> list[str | None]:
        def is_settled_past_due(row: CreditCardStatementModel) -> bool:
            remaining = row.statement_balance - row.paid_amount
            return as_of > row.due_date and remaining <= Decimal("0.00")

        active_index = next(
            (index for index, row in enumerate(rows[:-1]) if as_of >= row.closing_date),
            None,
        )
        # A closed statement past its due date and fully settled is finished
        # business: the active marker advances to the next (newer) cycle,
        # which may be the still-open one.
        while (
            active_index is not None
            and active_index > 0
            and is_settled_past_due(rows[active_index])
        ):
            active_index -= 1
        states: list[str | None] = []
        for index, row in enumerate(rows):
            if index >= len(rows) - 1:
                states.append("inactive")
            elif active_index is None:
                states.append("pending" if as_of <= row.due_date else "inactive")
            elif index < active_index:
                states.append("pending")
            elif index == active_index:
                states.append("active")
            else:
                states.append("inactive")
        return states

    @staticmethod
    def _timeline_node_states(segment_states: list[str | None]) -> list[str]:
        active_index = next(
            (index for index, state in enumerate(segment_states) if state == "active"),
            None,
        )
        states: list[str] = []
        for index, segment_state in enumerate(segment_states):
            if active_index is None:
                states.append(
                    "pending"
                    if index == 0 and segment_state == "pending"
                    else "inactive"
                )
            elif index < active_index:
                states.append("pending")
            elif index == active_index:
                states.append("active")
            else:
                states.append("inactive")
        return states

    @staticmethod
    def _derived_status(draft: DraftStatement, as_of: date) -> str:
        # Evaluate remaining first so a settled (empty/paid) statement and an
        # unpaid-but-closed statement are not both labelled the same.
        remaining = draft.statement_balance - draft.paid_amount
        if remaining <= Decimal("0.00"):
            return "paid"
        if as_of > draft.cycle.due_date:
            return "overdue"
        if draft.paid_amount <= Decimal("0.00"):
            return "unpaid"
        return "partially_paid"

    def _first_cycle_start(
        self,
        account: AccountModel,
        profile: CreditCardProfileModel,
    ) -> date:
        created = (
            account.created_at.date()
            if isinstance(account.created_at, datetime)
            else ledger_business_date()
        )
        # Shared helper keeps this in lockstep with the account-summary path.
        return first_statement_cycle_start(created, profile.statement_day)

    @staticmethod
    def _row_matches_profile_schedule(
        row: CreditCardStatementModel,
        profile: CreditCardProfileModel,
    ) -> bool:
        if profile.statement_day is None or profile.payment_due_day is None:
            return False
        expected_closing = _day_in_month(
            row.closing_date.year,
            row.closing_date.month,
            profile.statement_day,
        )
        if row.closing_date != expected_closing:
            return False
        return row.due_date == compute_due_date(
            row.closing_date,
            profile.payment_due_day,
        )

    @classmethod
    def _select_schedule_anchor(
        cls,
        rows: list[CreditCardStatementModel],
        profile: CreditCardProfileModel,
    ) -> CreditCardStatementModel | None:
        """Pick the latest immutable row created by an earlier schedule."""
        return next(
            (
                row
                for row in rows
                if not cls._row_matches_profile_schedule(row, profile)
            ),
            None,
        )

    @staticmethod
    def _previous_statement_date(closing_date: date, statement_day: int) -> date:
        year, month = _month_with_delta(closing_date.year, closing_date.month, -1)
        return _day_in_month(year, month, statement_day)

    @staticmethod
    def _money(
        value: Decimal | float | int | str | None,
        *,
        currency: str,
        validate: bool = False,
    ) -> Decimal:
        if value is None:
            value = Decimal("0")
        if not isinstance(value, Decimal):
            value = Decimal(str(value))
        if validate:
            return validate_currency_amount_precision(value, currency)
        return quantize_currency_amount(value, currency)

    def _statement_to_dict(
        self,
        row: CreditCardStatementModel,
        *,
        is_open: bool,
        activity: DraftStatement | None = None,
        timeline_node_state: str | None = None,
        timeline_segment_state: str | None = None,
        as_of: date | None = None,
        currency: str,
    ) -> dict[str, Any]:
        today = as_of or ledger_business_date()
        cash_paid = self._money(row.cash_paid_amount, currency=currency)
        effective_paid = self._money(row.paid_amount, currency=currency)
        signed_remainder = self._money(
            (
                row.confirmed_balance
                if row.confirmed_balance is not None
                else row.previous_balance
                + row.new_charges
                - row.statement_credit_amount
            )
            - row.balance_correction_amount
            - row.cash_paid_amount,
            currency=currency,
        )
        remaining_due = max(
            self._money(row.statement_balance, currency=currency) - effective_paid,
            Decimal("0"),
        )
        progress = payment_progress(
            paid_amount=effective_paid,
            statement_balance=row.statement_balance,
            currency=currency,
        )
        reminder_projection = project_credit_card_statement(
            statement_balance=self._money(row.statement_balance, currency=currency),
            effective_paid_amount=effective_paid,
            closing_date=row.closing_date,
            due_date=row.due_date,
            manual_close_date=row.manual_close_date,
            reminder_disposition=row.reminder_disposition,
            as_of=today,
            currency=currency,
        )
        return {
            "id": self._uuid_str(row.id),
            "account_id": self._uuid_str(row.account_id),
            "ledger_id": self._uuid_str(row.ledger_id),
            "cycle_start_date": row.cycle_start_date.isoformat(),
            "closing_date": row.closing_date.isoformat(),
            "due_date": row.due_date.isoformat(),
            "confirmed_balance": row.confirmed_balance,
            "previous_balance": row.previous_balance,
            "new_charges": row.new_charges,
            "new_charges_display": -row.new_charges,
            "payments_credits": row.payments_credits,
            "statement_balance": row.statement_balance,
            "minimum_payment_due": row.minimum_payment_due,
            "minimum_remaining_due": min(
                remaining_due,
                max(row.minimum_payment_due - effective_paid, Decimal("0")),
            ),
            "full_payment_available": remaining_due > 0,
            "minimum_payment_available": 0
            < row.minimum_payment_due - effective_paid
            < remaining_due,
            "later_applied_amount": max(effective_paid - cash_paid, Decimal("0")),
            "previous_balance_display": -row.previous_balance,
            "carry_forward_balance": -signed_remainder,
            "carry_forward_kind": "owing"
            if signed_remainder > 0
            else "overpaid"
            if signed_remainder < 0
            else "settled",
            "activity_amounts": activity.activity_amounts if activity else {},
            "credit_activity_total": activity.payments_credits
            if activity
            else Decimal("0"),
            "correction_activity_total": activity.correction_activity_total
            if activity
            else Decimal("0"),
            "charge_transaction_ids": list(activity.charge_transaction_ids)
            if activity
            else [],
            "credit_transaction_ids": list(activity.credit_transaction_ids)
            if activity
            else [],
            "correction_transaction_ids": list(activity.correction_transaction_ids)
            if activity
            else [],
            "paid_amount": effective_paid,
            "cash_paid_amount": cash_paid,
            "effective_paid_amount": effective_paid,
            "statement_credit_amount": row.statement_credit_amount,
            "balance_correction_amount": row.balance_correction_amount,
            "signed_remainder": signed_remainder,
            "remaining_due": remaining_due,
            "settlement_remaining_due": reminder_projection.remaining_due,
            "payment_progress_label": progress.label,
            "payment_progress_kind": progress.kind,
            "payment_progress_paid_percent": progress.paid_percent,
            "payment_progress_overpaid_percent": progress.overpaid_percent,
            "status": row.status,
            "timeline_node_state": timeline_node_state,
            "timeline_segment_state": timeline_segment_state,
            "source": "confirmed" if row.confirmed_balance is not None else "derived",
            "is_confirmed": row.confirmed_balance is not None,
            "is_open": is_open,
            "carry_forward_disabled": bool(row.carry_forward_disabled),
            "carry_forward_note": row.carry_forward_note,
            "carry_forward_updated_at": (
                row.carry_forward_updated_at.isoformat()
                if row.carry_forward_updated_at is not None
                else None
            ),
            "manually_closed": row.manual_close_date is not None,
            "manual_close_date": (
                row.manual_close_date.isoformat()
                if row.manual_close_date is not None
                else None
            ),
            "manual_close_note": row.manual_close_note,
            "manual_close_updated_at": (
                row.manual_close_updated_at.isoformat()
                if row.manual_close_updated_at is not None
                else None
            ),
            "manual_close_actionable": self._manual_close_actionable(row, today),
            "cycle_state": reminder_projection.cycle_state,
            "obligation_state": reminder_projection.obligation_state,
            "payment_attribution_basis": (
                reminder_projection.payment_attribution_basis
            ),
            "reminder_disposition": row.reminder_disposition,
            "reminder_suppression_reason": row.reminder_suppression_reason,
            "reminder_disposition_updated_at": (
                row.reminder_disposition_updated_at.isoformat()
                if row.reminder_disposition_updated_at is not None
                else None
            ),
            "reminder_suppressed_by_actor": row.reminder_suppressed_by_actor,
            "reminder_state": reminder_projection.reminder_state,
            "reminder_reason": reminder_projection.reminder_reason,
            "recommendation_allowed": reminder_projection.recommendation_allowed,
            "notes": row.notes,
        }
