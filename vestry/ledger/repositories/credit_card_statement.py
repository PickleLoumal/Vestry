"""Persistence boundary for credit-card statement snapshots."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
    quantize_currency_amount,
    validate_currency_amount_precision,
)
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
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
            payment_rows = (
                await session.execute(
                    select(
                        CreditCardStatementPaymentModel.statement_id,
                        CreditCardStatementPaymentModel.transaction_id,
                        CurrentTransactionModel.date,
                    )
                    .join(
                        CurrentTransactionModel,
                        CurrentTransactionModel.id
                        == CreditCardStatementPaymentModel.transaction_id,
                    )
                    .where(
                        CreditCardStatementPaymentModel.statement_id.in_(
                            [row.id for row in rows]
                        )
                    )
                )
            ).all()
            payment_statement_ids = {payment.statement_id for payment in payment_rows}
            cash_payment_ids: dict[Any, list[str]] = {}
            statements_by_id = {row.id: row for row in rows}
            for payment in payment_rows:
                target = statements_by_id[payment.statement_id]
                if target.cycle_start_date <= payment.date <= target.due_date:
                    cash_payment_ids.setdefault(target.id, []).append(
                        str(payment.transaction_id)
                    )
            # Prune derived snapshots left behind by a changed statement day /
            # cycle window so the list never shows two parallel cycle sets.
            # Confirmed/reconciled rows are authoritative and kept as-is.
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
                    cash_payment_transaction_ids=cash_payment_ids.get(row.id, []),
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
        if (
            profile is None
            or profile.statement_day is None
            or profile.payment_due_day is None
        ):
            raise ValueError(
                "Credit card statement_day and payment_due_day are required"
            )
        schedule_anchor = await self._schedule_anchor(
            session,
            account=account,
            profile=profile,
            as_of=as_of,
        )
        excluded_payment_transaction_ids: set[Any] = set()
        if schedule_anchor is None:
            first_cycle_start = self._first_cycle_start(account, profile)
            opening_owed = max(
                -self._money(account.opening_balance, currency=account.currency),
                Decimal("0"),
            )
            flow_start = first_cycle_start
        else:
            first_cycle_start = (
                schedule_anchor.manual_close_date or schedule_anchor.closing_date
            )
            opening_owed = (
                Decimal("0.00")
                if schedule_anchor.carry_forward_disabled
                else self._money(
                    schedule_anchor.statement_balance
                    - schedule_anchor.cash_paid_amount,
                    currency=account.currency,
                )
            )
            flow_start = first_cycle_start + timedelta(days=1)
            excluded_payment_transaction_ids = set(
                (
                    await session.execute(
                        select(CreditCardStatementPaymentModel.transaction_id).where(
                            CreditCardStatementPaymentModel.statement_id
                            == schedule_anchor.id
                        )
                    )
                )
                .scalars()
                .all()
            )
        flows = await self._flows_for_account(
            session,
            account=account,
            start_date=flow_start,
            end_date=as_of,
            excluded_transaction_ids=excluded_payment_transaction_ids,
        )
        no_carry_closings = await self._carry_forward_disabled_closings(
            session,
            account=account,
        )
        manual_close_dates = await self._manual_close_dates(
            session,
            account=account,
        )
        return build_statement_drafts(
            statement_day=profile.statement_day,
            payment_due_day=profile.payment_due_day,
            opening_owed=opening_owed,
            minimum_payment_fixed_amount=profile.minimum_payment_fixed_amount
            or Decimal("0.00"),
            as_of=as_of,
            flows=flows,
            first_cycle_start=first_cycle_start,
            minimum_payment_rule=profile.minimum_payment_rule,
            carry_forward_disabled_closing_dates=no_carry_closings,
            manual_close_dates_by_closing_date=manual_close_dates,
            currency=account.currency,
        )

    async def _carry_forward_disabled_closings(
        self,
        session,
        *,
        account: AccountModel,
    ) -> set[date]:
        rows = (
            await session.execute(
                select(CreditCardStatementModel.closing_date).where(
                    CreditCardStatementModel.account_id == account.id,
                    CreditCardStatementModel.carry_forward_disabled.is_(True),
                )
            )
        ).scalars()
        return set(rows.all())

    async def _manual_close_dates(
        self,
        session,
        *,
        account: AccountModel,
    ) -> dict[date, date]:
        rows = (
            await session.execute(
                select(
                    CreditCardStatementModel.closing_date,
                    CreditCardStatementModel.manual_close_date,
                ).where(
                    CreditCardStatementModel.account_id == account.id,
                    CreditCardStatementModel.manual_close_date.is_not(None),
                )
            )
        ).all()
        return {
            closing_date: manual_close_date
            for closing_date, manual_close_date in rows
            if manual_close_date is not None
        }

    async def _flows_for_account(
        self,
        session,
        *,
        account: AccountModel,
        start_date: date,
        end_date: date,
        excluded_transaction_ids: set[Any] | None = None,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(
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
            .where(
                CurrentTransactionModel.ledger_id == account.ledger_id,
                CurrentTransactionModel.date >= start_date,
                CurrentTransactionModel.date <= end_date,
                PostingModel.account_id == account.id,
            )
        )
        if excluded_transaction_ids:
            stmt = stmt.where(
                CurrentTransactionModel.id.not_in(excluded_transaction_ids)
            )
        rows = (await session.execute(stmt)).all()
        return [
            {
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
        # Confirmed/reconciled snapshots remain authoritative. A reopened derived
        # cycle is a projection again, regardless of its previously stored status.
        if (
            row.is_confirmed
            or row.source == "reconciled"
            or (row.status != "open" and not draft.is_open)
        ):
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
        if row.is_confirmed or row.source == "reconciled":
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
            remaining = row.statement_balance - row.cash_paid_amount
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

    async def _schedule_anchor(
        self,
        session,
        *,
        account: AccountModel,
        profile: CreditCardProfileModel,
        as_of: date,
    ) -> CreditCardStatementModel | None:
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
        closed_rows = [
            row
            for row in rows
            if (row.manual_close_date is not None and row.manual_close_date <= as_of)
            or (row.closing_date <= as_of and row.status != "open")
        ]
        return self._select_schedule_anchor(closed_rows, profile)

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
        cash_payment_transaction_ids: list[str] | None = None,
        timeline_node_state: str | None = None,
        timeline_segment_state: str | None = None,
        as_of: date | None = None,
        currency: str,
    ) -> dict[str, Any]:
        today = as_of or ledger_business_date()
        cash_paid = self._money(row.cash_paid_amount, currency=currency)
        effective_paid = self._money(row.paid_amount, currency=currency)
        signed_remainder = self._money(
            row.previous_balance
            + row.new_charges
            - row.statement_credit_amount
            - row.balance_correction_amount
            - row.cash_paid_amount,
            currency=currency,
        )
        remaining_due = max(
            self._money(row.statement_balance, currency=currency) - cash_paid,
            Decimal("0"),
        )
        progress = payment_progress(
            paid_amount=cash_paid,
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
            "previous_balance": row.previous_balance,
            "new_charges": row.new_charges,
            "payments_credits": row.payments_credits,
            "statement_balance": row.statement_balance,
            "minimum_payment_due": row.minimum_payment_due,
            "cash_payment_transaction_ids": cash_payment_transaction_ids or [],
            "paid_amount": cash_paid,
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
            "source": row.source,
            "is_confirmed": bool(row.is_confirmed),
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
