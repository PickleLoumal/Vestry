"""Persistence boundary for credit-card statement snapshots."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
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
from vestry.ledger.services.credit_card_statements import (
    DraftStatement,
    _day_in_month,
    _month_with_delta,
    build_statement_drafts,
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
        today = as_of or date.today()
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
                self._statement_to_dict(row, is_open=False, as_of=today) for row in rows
            ]

    async def list_statements(
        self,
        account_id: str,
        *,
        as_of: date | None = None,
    ) -> list[dict[str, Any]]:
        today = as_of or date.today()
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
            # Prune derived snapshots left behind by a changed statement day /
            # cycle window so the list never shows two parallel cycle sets.
            # Confirmed/reconciled rows are authoritative and kept as-is.
            kept: list[CreditCardStatementModel] = []
            for row in rows:
                if self._is_stale_derived(row, current_closings):
                    await session.delete(row)
                else:
                    kept.append(row)
            await session.flush()

            timeline_segment_states = self._timeline_segment_states(kept, today)
            timeline_node_states = self._timeline_node_states(timeline_segment_states)
            return [
                self._statement_to_dict(
                    row,
                    is_open=self._row_is_open(row, today),
                    timeline_node_state=timeline_node_states[index],
                    timeline_segment_state=timeline_segment_states[index],
                    as_of=today,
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
    ) -> dict[str, Any]:
        async with session_scope() as session:
            account = await self._load_credit_card_account(session, account_id)
            if account is None:
                raise ValueError("Credit card account not found")
            normalized_statement_balance = self._q2(statement_balance)
            normalized_minimum_due = self._q2(minimum_payment_due)
            normalized_previous_balance = self._q2(previous_balance or Decimal("0"))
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
                status="closed",
                source="confirmed",
                is_confirmed=True,
                notes=notes,
            )
            session.add(row)
            await session.flush()
            return self._statement_to_dict(row, is_open=False, as_of=date.today())

    async def update_carry_forward(
        self,
        *,
        account_id: str,
        statement_id: str,
        disabled: bool,
        note: str | None = None,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        today = as_of or date.today()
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
            row.carry_forward_disabled = bool(disabled)
            row.carry_forward_note = normalized_note if disabled else None
            row.carry_forward_updated_at = datetime.now()
            await session.flush()
            return self._statement_to_dict(
                row,
                is_open=self._row_is_open(row, today),
                as_of=today,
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
        today = as_of or date.today()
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
            row.manual_close_updated_at = datetime.now()
            await session.flush()
            return self._statement_to_dict(
                row,
                is_open=self._row_is_open(row, today),
                as_of=today,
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
        if due_date < closing_date:
            raise ValueError("Statement due date cannot precede closing date")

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
                AccountModel.subtype == "credit_card",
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
        first_cycle_start = self._first_cycle_start(account, profile)
        flows = await self._flows_for_account(
            session,
            account=account,
            start_date=first_cycle_start,
            end_date=as_of,
        )
        no_carry_closings = await self._carry_forward_disabled_closings(
            session,
            account=account,
        )
        manual_close_dates = await self._manual_close_dates(
            session,
            account=account,
        )
        opening_owed = max(-self._q2(account.opening_balance), Decimal("0.00"))
        return build_statement_drafts(
            statement_day=profile.statement_day,
            payment_due_day=profile.payment_due_day,
            opening_owed=opening_owed,
            minimum_payment_fixed_amount=profile.minimum_payment_fixed_amount
            or Decimal("0.00"),
            as_of=as_of,
            flows=flows,
            account_id=account.id,
            first_cycle_start=first_cycle_start,
            minimum_payment_rule=profile.minimum_payment_rule,
            carry_forward_disabled_closing_dates=no_carry_closings,
            manual_close_dates_by_closing_date=manual_close_dates,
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
    ) -> list[dict[str, Any]]:
        rows = (
            await session.execute(
                select(
                    TransactionModel.date,
                    TransactionModel.type,
                    TransactionModel.amount,
                    TransactionModel.account_id,
                    TransactionModel.counter_account_id,
                    JournalEntryModel.entry_kind,
                )
                .outerjoin(
                    JournalEntryModel,
                    JournalEntryModel.id == TransactionModel.journal_entry_id,
                )
                .where(
                    TransactionModel.ledger_id == account.ledger_id,
                    TransactionModel.date >= start_date,
                    TransactionModel.date <= end_date,
                    or_(
                        TransactionModel.account_id == account.id,
                        TransactionModel.counter_account_id == account.id,
                    ),
                )
            )
        ).all()
        return [
            {
                "date": row.date,
                "type": row.type,
                "amount": row.amount,
                "source_account_id": row.account_id,
                "destination_account_id": row.counter_account_id,
                "entry_kind": row.entry_kind,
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
                status=self._status_for_draft(draft, as_of),
                source="derived",
                is_confirmed=False,
            )
            session.add(row)
            return row
        # Only reconciled/confirmed snapshots are authoritative. Derived drafts
        # recompute everything from transactions (charges, in-cycle credits, and
        # grace-window payments), so manual payments are reflected here too — no
        # need to freeze rows just because a linked payment exists.
        if row.is_confirmed:
            return row
        row.cycle_start_date = draft.cycle.cycle_start
        row.due_date = draft.cycle.due_date
        row.previous_balance = draft.previous_balance
        row.new_charges = draft.new_charges
        row.payments_credits = draft.payments_credits
        row.statement_balance = draft.statement_balance
        row.minimum_payment_due = draft.minimum_payment_due
        row.paid_amount = draft.paid_amount
        row.status = self._status_for_draft(draft, as_of)
        row.updated_at = datetime.now()
        return row

    @staticmethod
    def _is_stale_derived(
        row: CreditCardStatementModel,
        current_closings: set[date],
    ) -> bool:
        """A derived snapshot whose closing date no longer maps to any current
        cycle (e.g. after the statement day changed). Confirmed/reconciled rows
        are authoritative history and never pruned."""
        if row.is_confirmed or row.source == "reconciled":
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
            (
                index
                for index, row in enumerate(rows[:-1])
                if as_of >= row.closing_date
            ),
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
            (
                index
                for index, state in enumerate(segment_states)
                if state == "active"
            ),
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
            else date.today()
        )
        # Shared helper keeps this in lockstep with the account-summary path.
        return first_statement_cycle_start(created, profile.statement_day)

    @staticmethod
    def _previous_statement_date(closing_date: date, statement_day: int) -> date:
        year, month = _month_with_delta(closing_date.year, closing_date.month, -1)
        return _day_in_month(year, month, statement_day)

    @staticmethod
    def _q2(value: Decimal | float | int | str | None) -> Decimal:
        if value is None:
            return Decimal("0.00")
        if not isinstance(value, Decimal):
            value = Decimal(str(value))
        return value.quantize(Decimal("0.01"))

    def _statement_to_dict(
        self,
        row: CreditCardStatementModel,
        *,
        is_open: bool,
        timeline_node_state: str | None = None,
        timeline_segment_state: str | None = None,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        today = as_of or date.today()
        progress = payment_progress(
            paid_amount=row.paid_amount,
            statement_balance=row.statement_balance,
        )
        return {
            "id": self._uuid_str(row.id),
            "account_id": self._uuid_str(row.account_id),
            "ledger_id": self._uuid_str(row.ledger_id),
            "cycle_start_date": row.cycle_start_date.isoformat(),
            "closing_date": row.closing_date.isoformat(),
            "due_date": row.due_date.isoformat(),
            "previous_balance": float(row.previous_balance),
            "new_charges": float(row.new_charges),
            "payments_credits": float(row.payments_credits),
            "statement_balance": float(row.statement_balance),
            "minimum_payment_due": float(row.minimum_payment_due),
            "paid_amount": float(row.paid_amount),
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
            "notes": row.notes,
        }
