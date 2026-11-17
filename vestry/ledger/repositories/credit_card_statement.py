"""Statement identities and bank inputs; monetary values are read-time projections."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import String, cast, delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from vestry.ledger.budget_plan_progress import budget_plan_progress
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
    quantize_currency_amount,
    validate_currency_amount_precision,
)
from vestry.ledger.db import session_scope
from vestry.ledger.installment_postings import conversion_occurrence
from vestry.ledger.models import (
    AccountModel,
    AccountReconciliationModel,
    CreditCardStatementModel,
    CreditCardStatementPaymentModel,
    CurrentTransactionModel,
    InstallmentModel,
    LedgerModel,
    PostingModel,
    TransactionSourceIdentityModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.services.account_balance import compute_account_balance_series
from vestry.ledger.services.credit_card_statement_projection import (
    project_credit_card_statement,
)
from vestry.ledger.services.credit_card_statements import (
    CardCycle,
    DraftStatement,
    _day_in_month,
    _month_with_delta,
    build_statement_drafts,
    compute_due_date,
    current_statement,
    enumerate_closed_cycles,
    first_statement_cycle_start,
    resolve_payment_amount,
    statement_cycles,
)
from vestry.ledger.set_operations import insert_records, update_records
from vestry.query_session import read_source


@dataclass
class StatementProjectionPlan:
    rows: list[CreditCardStatementModel]
    row_cycles: dict[Any, CardCycle]
    flows: list[dict[str, Any]]
    cycles: list[CardCycle]
    first_cycle_start: date

    @property
    def opening_date(self):
        return self.first_cycle_start - timedelta(days=1)


def statement_control_snapshot(row: dict[str, Any], control: str) -> dict[str, Any]:
    """The exact calendar and control revision a user approves."""
    if control not in {"reminders", "carry_forward"}:
        raise ValueError("Unknown statement control")
    return {
        "cycle_start_date": row["cycle_start_date"],
        "closing_date": row["closing_date"],
        "due_date": row["due_date"],
        "enabled": not row[
            "manually_closed" if control == "reminders" else "carry_forward_disabled"
        ],
        "updated_at": row[
            "manual_close_updated_at"
            if control == "reminders"
            else "carry_forward_updated_at"
        ],
    }


class CreditCardStatementRepository(LedgerRepositoryBase):
    """Persist cycle identities and project amounts from ledger and bank facts."""

    async def update_current_cycle(
        self,
        account_id: str,
        *,
        closing_date: date,
        due_date: date,
        expected_closing_date: date,
        expected_due_date: date,
    ) -> list[dict[str, Any]]:
        async with session_scope() as session:
            account = await self._load_credit_card_account(session, account_id)
            if account is None:
                raise ValueError("Credit card account not found")
            await self.set_cycle_in_session(
                session,
                account,
                closing_date=closing_date,
                due_date=due_date,
                expected=(expected_closing_date, expected_due_date),
            )
            return await self._list_in_session(session, account, ledger_business_date())

    async def set_cycle_in_session(
        self,
        session: AsyncSession,
        account: AccountModel,
        *,
        closing_date: date,
        due_date: date,
        expected: tuple[date, date] | None = None,
    ) -> None:
        if due_date <= closing_date:
            raise ValueError("Payment due date must follow the statement date")
        today = ledger_business_date()
        drafts = (await self.project_statements(session, [account], today))[account.id]
        current = current_statement(drafts, today)
        if expected is not None:
            current = next(
                (
                    d
                    for d in drafts
                    if (d.cycle.closing_date, d.cycle.due_date) == expected
                ),
                None,
            )
            if current is None:
                raise ValueError("The cycle has changed. Refresh and try again.")
        if current is None:
            raise ValueError("No statement schedule is configured")
        if (current.cycle.closing_date, current.cycle.due_date) == (
            closing_date,
            due_date,
        ):
            return
        previous = [
            d for d in drafts if d.cycle.closing_date < current.cycle.closing_date
        ]
        # Only the two statement dates are user input. Accrual boundaries are
        # derived from the preceding statement and must remain strictly ordered.
        start = current.cycle.cycle_start
        if closing_date <= start:
            raise ValueError("Statement date must follow the preceding statement date")
        later_rows = list(
            (
                await session.scalars(
                    select(CreditCardStatementModel).where(
                        CreditCardStatementModel.account_id == account.id,
                        CreditCardStatementModel.closing_date
                        > current.cycle.closing_date,
                    )
                )
            ).all()
        )
        paid_ids = set(
            (
                await session.scalars(
                    select(CreditCardStatementPaymentModel.statement_id).where(
                        CreditCardStatementPaymentModel.statement_id.in_(
                            [r.id for r in later_rows]
                        )
                    )
                )
            ).all()
        )
        for later in later_rows:
            if later.closing_date <= today or self._has_recorded_history(
                later, has_payments=later.id in paid_ids
            ):
                if closing_date >= later.closing_date:
                    raise ValueError(
                        "Statement date must precede the next recorded statement date"
                    )
            elif later.closing_date <= closing_date:
                # Remove only a superseded generated boundary that would
                # collide with this edit. Other identities survive projection.
                await session.delete(later)
        await session.flush()
        stored = list(
            await session.scalars(
                select(CreditCardStatementModel).where(
                    CreditCardStatementModel.account_id == account.id
                )
            )
        )
        by_id = {str(row.id): row for row in stored}
        by_closing = {row.closing_date: row for row in stored}
        for draft in [*previous, current]:
            existing = (
                by_id.get(draft.statement_id)
                if draft.statement_id
                else by_closing.get(draft.cycle.closing_date)
            )
            row = self._statement_record(existing, account, draft)
            if existing is None:
                session.add(row)
        row.closing_date = closing_date
        row.due_date = due_date
        profile = account.credit_card_profile
        profile.cycle_start_date = start
        profile.closing_date = closing_date
        profile.due_date = due_date
        # Compatibility columns only; all anchored projections use exact dates.
        profile.statement_day = closing_date.day
        profile.payment_due_day = due_date.day
        await session.flush()

    async def materialize_closed_statements(
        self,
        account_id: str,
        *,
        as_of: date | None = None,
    ) -> list[dict[str, Any]]:
        return [
            row
            for row in await self.list_statements(account_id, as_of=as_of)
            if not row["is_open"]
        ]

    async def list_statements(
        self,
        account_id: str,
        *,
        as_of: date | None = None,
    ) -> list[dict[str, Any]]:
        today = as_of or ledger_business_date()

        async def load():
            async with session_scope() as session:
                account = await self._load_credit_card_account(session, account_id)
                if account is None:
                    raise ValueError("Credit card account not found")
                return await self._list_in_session(session, account, today)

        records, _ = await read_source(
            ("card_statements", self._owner_user_id, account_id, today), load
        )
        return deepcopy(records)

    async def _list_in_session(self, session, account, today) -> list[dict[str, Any]]:
        return (await self._list_accounts_in_session(session, [account], today))[
            account.id
        ]

    async def list_statements_many(self, account_ids, *, as_of=None):
        today = as_of or ledger_business_date()
        identifiers = tuple(
            sorted(self._coerce_uuid(identifier) for identifier in account_ids)
        )
        if not identifiers:
            return {}
        async with session_scope() as session:
            statement = (
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .join(LedgerModel, LedgerModel.id == AccountModel.ledger_id)
                .where(
                    AccountModel.id.in_(identifiers),
                    AccountModel.type == "credit_card",
                    AccountModel.is_system.is_(False),
                )
                .order_by(AccountModel.id)
                .with_for_update(of=AccountModel)
            )
            if self._owner_user_id:
                statement = statement.where(
                    LedgerModel.owner_user_id == self._owner_user_id
                )
            accounts = list(await session.scalars(statement))
            if len(accounts) != len(identifiers):
                raise ValueError("Credit card account not found")
            records = await self._list_accounts_in_session(session, accounts, today)
        return {str(identifier): rows for identifier, rows in records.items()}

    async def _list_accounts_in_session(self, session, accounts, today):
        """Project and maintain statement identities for a set of accounts once."""
        drafts_by_account = await self.project_statements(session, accounts, today)
        ids = [account.id for account in accounts]
        existing = [
            CreditCardStatementModel(**row)
            for row in (
                await session.execute(
                    select(CreditCardStatementModel.__table__).where(
                        CreditCardStatementModel.account_id.in_(ids)
                    )
                )
            ).mappings()
        ]
        rows_by_account = {identifier: [] for identifier in ids}
        for row in existing:
            rows_by_account[row.account_id].append(row)
        new, updates = [], []
        for account in accounts:
            rows = rows_by_account[account.id]
            by_id = {str(row.id): row for row in rows}
            by_closing = {row.closing_date: row for row in rows}
            for draft in drafts_by_account[account.id]:
                previous = (
                    by_id.get(draft.statement_id)
                    if draft.statement_id is not None
                    else by_closing.get(draft.cycle.closing_date)
                )
                old = (
                    (
                        previous.cycle_start_date,
                        previous.closing_date,
                        previous.due_date,
                    )
                    if previous is not None
                    else None
                )
                row = self._statement_record(previous, account, draft)
                if previous is None:
                    row.id = uuid4()
                    new.append(
                        {
                            "id": row.id,
                            "account_id": row.account_id,
                            "ledger_id": row.ledger_id,
                            "cycle_start_date": row.cycle_start_date,
                            "closing_date": row.closing_date,
                            "due_date": row.due_date,
                        }
                    )
                    rows.append(row)
                elif old != (row.cycle_start_date, row.closing_date, row.due_date):
                    updates.append(
                        {
                            "id": row.id,
                            "cycle_start_date": row.cycle_start_date,
                            "closing_date": row.closing_date,
                            "due_date": row.due_date,
                            "updated_at": row.updated_at,
                        }
                    )
        inserted = await insert_records(session, CreditCardStatementModel, new)
        returned = {row["id"]: CreditCardStatementModel(**row) for row in inserted}
        await update_records(session, CreditCardStatementModel, updates)
        payment_ids = set(
            await session.scalars(
                select(CreditCardStatementPaymentModel.statement_id).where(
                    CreditCardStatementPaymentModel.statement_id.in_(
                        select(CreditCardStatementModel.id).where(
                            CreditCardStatementModel.account_id.in_(ids)
                        )
                    )
                )
            )
        )
        output, stale_ids = {}, []
        for account in accounts:
            drafts = {
                draft.cycle.closing_date: draft
                for draft in drafts_by_account[account.id]
            }
            rows = sorted(
                (returned.get(row.id, row) for row in rows_by_account[account.id]),
                key=lambda row: row.closing_date,
                reverse=True,
            )
            kept = []
            for row in rows:
                if self._is_stale_derived(
                    row, set(drafts), has_payments=row.id in payment_ids
                ):
                    stale_ids.append(row.id)
                else:
                    kept.append(row)
            segments = self._timeline_segment_states(
                [drafts[row.closing_date] for row in kept], today
            )
            nodes = self._timeline_node_states(segments)
            output[account.id] = [
                self._statement_to_dict(
                    row,
                    is_open=self._row_is_open(row, today),
                    activity=drafts[row.closing_date],
                    timeline_node_state=nodes[index],
                    timeline_segment_state=segments[index],
                    as_of=today,
                    currency=account.currency,
                    credit_limit=account.credit_card_profile.credit_limit
                    if account.credit_card_profile
                    else None,
                )
                for index, row in enumerate(kept)
            ]
        if stale_ids:
            await session.execute(
                delete(CreditCardStatementModel).where(
                    CreditCardStatementModel.id.in_(stale_ids)
                )
            )
        return output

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
        existing = list(
            (
                await session.scalars(
                    select(CreditCardStatementModel).where(
                        CreditCardStatementModel.account_id == account.id,
                    )
                )
            ).all()
        )
        row = next((r for r in existing if r.closing_date == closing_date), None)
        if row is None:
            row = next(
                (
                    r
                    for r in existing
                    if r.confirmed_balance is None
                    and (r.closing_date.year, r.closing_date.month)
                    == (closing_date.year, closing_date.month)
                ),
                None,
            )
        if row is None:
            row = CreditCardStatementModel(
                account_id=account.id,
                ledger_id=account.ledger_id,
                cycle_start_date=cycle_start,
                closing_date=closing_date,
                due_date=due_date,
                confirmed_previous_balance=normalized_previous_balance,
                confirmed_balance=normalized_statement_balance,
                confirmed_minimum_payment_due=normalized_minimum_due,
                notes=notes,
            )
            session.add(row)
        else:
            row.cycle_start_date = cycle_start
            row.closing_date = closing_date
            row.due_date = due_date
            if previous_balance is not None:
                row.confirmed_previous_balance = normalized_previous_balance
            row.confirmed_balance = normalized_statement_balance
            row.confirmed_minimum_payment_due = normalized_minimum_due
            row.notes = notes
        await session.flush()
        return next(
            item
            for item in await self._list_in_session(session, account, as_of)
            if item["id"] == str(row.id)
        )

    async def update_carry_forward(
        self,
        *,
        account_id: str,
        statement_id: str,
        disabled: bool,
        note: str | None = None,
        as_of: date | None = None,
        expected_snapshot: dict[str, Any] | None = None,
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
            if expected_snapshot is not None:
                current = next(
                    item
                    for item in await self._list_in_session(session, account, today)
                    if item["id"] == str(row.id)
                )
                if (
                    statement_control_snapshot(current, "carry_forward")
                    != expected_snapshot
                ):
                    raise ValueError(
                        "Statement control changed; refresh and prepare a new proposal"
                    )

            normalized_note = (note or "").strip() or None
            changed_at = datetime.now(UTC)
            row.carry_forward_disabled = bool(disabled)
            row.carry_forward_note = normalized_note if disabled else None
            row.carry_forward_updated_at = changed_at
            await session.flush()
            return next(
                item
                for item in await self._list_in_session(session, account, today)
                if item["id"] == str(row.id)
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
        expected_snapshot: dict[str, Any] | None = None,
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
            if expected_snapshot is not None:
                current = next(
                    item
                    for item in await self._list_in_session(session, account, today)
                    if item["id"] == str(row.id)
                )
                if (
                    statement_control_snapshot(current, "reminders")
                    != expected_snapshot
                ):
                    raise ValueError(
                        "Statement control changed; refresh and prepare a new proposal"
                    )
            if closed:
                # Account settings may have changed since this identity was
                # last listed. Validate against the same live cycle projection
                # used by the response, never the previously stored boundary.
                projected = next(
                    draft
                    for draft in (
                        await self.project_statements(session, [account], today)
                    )[account.id]
                    if draft.statement_id == str(row.id)
                )
                self._validate_manual_close_date(
                    projected.cycle.cycle_start,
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
            await session.flush()
            return next(
                item
                for item in await self._list_in_session(session, account, today)
                if item["id"] == str(row.id)
            )

    @staticmethod
    def _validate_manual_close_date(
        cycle_start: date,
        close_date: date,
        *,
        as_of: date | None = None,
    ) -> None:
        if close_date < cycle_start:
            raise ValueError("Manual close date cannot precede cycle start")
        if as_of is not None and close_date > as_of:
            raise ValueError("Manual close date cannot be in the future")

    @staticmethod
    def _validate_confirmed_statement_input(
        *,
        statement_balance: Decimal,
        due_date: date,
        closing_date: date,
        minimum_payment_due: Decimal,
    ) -> None:
        if minimum_payment_due < Decimal("0.00"):
            raise ValueError("Minimum payment due cannot be negative")
        if minimum_payment_due > max(statement_balance, Decimal(0)):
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
        stmt = stmt.with_for_update(of=AccountModel)
        return (await session.execute(stmt)).scalars().first()

    async def project_statements(
        self,
        session,
        accounts: list[AccountModel],
        as_of: date,
    ) -> dict[Any, list[DraftStatement]]:
        """Project all selected cards from one shared statement and posting basis."""
        if not accounts:
            return {}

        async def load():
            projected = await self._project_statements(session, accounts, as_of)
            return tuple(
                (identifier, tuple(rows)) for identifier, rows in projected.items()
            )

        captured, _ = await read_source(
            (
                "card_statement_projection",
                accounts[0].ledger_id,
                tuple(sorted(account.id for account in accounts)),
                as_of,
            ),
            load,
        )
        return {
            identifier: [
                replace(draft, activity_amounts=dict(draft.activity_amounts))
                for draft in drafts
            ]
            for identifier, drafts in captured
        }

    async def _project_statements(self, session, accounts, as_of):
        account_ids = [account.id for account in accounts]
        rows_by_account = {identifier: [] for identifier in account_ids}
        for row in await session.scalars(
            select(CreditCardStatementModel)
            .where(CreditCardStatementModel.account_id.in_(account_ids))
            .order_by(CreditCardStatementModel.closing_date.desc())
        ):
            rows_by_account[row.account_id].append(row)
        payment_ids = set(
            (
                await session.scalars(
                    select(CreditCardStatementPaymentModel.statement_id)
                    .join(
                        CreditCardStatementModel,
                        CreditCardStatementModel.id
                        == CreditCardStatementPaymentModel.statement_id,
                    )
                    .where(CreditCardStatementModel.account_id.in_(account_ids))
                )
            ).all()
        )
        flows = await self._flows_for_accounts(
            session, accounts=accounts, start_date=date.min, end_date=as_of
        )
        plans = {
            account.id: self._statement_projection_plan(
                account,
                rows_by_account[account.id],
                payment_ids,
                flows[account.id],
                as_of,
            )
            for account in accounts
        }
        dates = {
            day
            for plan in plans.values()
            if plan is not None
            for day in (
                plan.opening_date,
                *(min(c.closing_date, as_of) for c in plan.cycles),
            )
        }
        balances = await compute_account_balance_series(
            session=session,
            ledger_id=accounts[0].ledger_id,
            accounts=accounts,
            as_of_dates=sorted(dates),
        )
        return {
            account.id: self._project_statement_plan(
                account,
                plan,
                as_of,
                {day: values.get(account.id) for day, values in balances.items()},
            )
            if (plan := plans[account.id]) is not None
            else []
            for account in accounts
        }

    def _statement_projection_plan(self, account, rows, payment_ids, flows, as_of):
        profile = account.credit_card_profile
        schedule_anchor = (
            CardCycle(profile.cycle_start_date, profile.closing_date, profile.due_date)
            if profile is not None and profile.cycle_start_date is not None
            else None
        )
        scheduled = (
            profile is not None
            and profile.statement_day is not None
            and profile.payment_due_day is not None
        )
        # Project dates without modifying ORM rows: account summaries share this
        # calculation and must never write a stale calendar back to PostgreSQL.
        confirmed_months = {
            (r.closing_date.year, r.closing_date.month)
            for r in rows
            if r.confirmed_balance is not None
        }
        row_cycles = {}
        for row in rows:
            cycle = CardCycle(row.cycle_start_date, row.closing_date, row.due_date)
            if (
                scheduled
                and schedule_anchor is None
                and row.confirmed_balance is None
                and (row.closing_date.year, row.closing_date.month)
                not in confirmed_months
            ):
                closing = _day_in_month(
                    row.closing_date.year, row.closing_date.month, profile.statement_day
                )
                cycle = CardCycle(
                    self._previous_statement_date(closing, profile.statement_day),
                    closing,
                    compute_due_date(closing, profile.payment_due_day),
                )
            row_cycles[row.id] = cycle
        rows.sort(key=lambda row: row_cycles[row.id].closing_date, reverse=True)
        retained = [
            row
            for row in rows
            if row_cycles[row.id].closing_date <= as_of
            or not scheduled
            or self._has_recorded_history(row, has_payments=row.id in payment_ids)
        ]
        anchor = max(
            (row_cycles[row.id].closing_date for row in retained), default=None
        )
        preserved = [
            row_cycles[row.id]
            for row in reversed(rows)
            if anchor is not None and row_cycles[row.id].closing_date <= anchor
        ]
        if not scheduled and not preserved:
            # No calendar means no derived cycles, not an unreadable account.
            # Recorded cycles above remain readable without inventing dates.
            return None
        starts = [
            row_cycles[row.id].cycle_start
            for row in rows
            if not scheduled
            or self._has_recorded_history(row, has_payments=row.id in payment_ids)
        ]
        if schedule_anchor is not None:
            starts = [
                schedule_anchor.cycle_start,
                *(
                    c.cycle_start
                    for c in preserved
                    if c.closing_date <= schedule_anchor.cycle_start
                ),
            ]
        elif scheduled:
            baseline_date = account.opening_balance_as_of
            history_start = baseline_date or min(
                (flow["date"] for flow in flows),
                default=account.created_at.date(),
            )
            starts.append(
                first_statement_cycle_start(history_start, profile.statement_day)
            )
        first_cycle_start = min(starts)
        preserved = [
            cycle for cycle in preserved if cycle.closing_date > first_cycle_start
        ]
        if (
            preserved
            and first_cycle_start < preserved[0].cycle_start
            and scheduled
            and schedule_anchor is None
        ):
            preserved = (
                enumerate_closed_cycles(
                    statement_day=profile.statement_day,
                    payment_due_day=profile.payment_due_day,
                    first_cycle_start=first_cycle_start,
                    as_of=preserved[0].cycle_start,
                )
                + preserved
            )
        flows = [flow for flow in flows if flow["date"] >= first_cycle_start]
        payment_closings = {
            str(row.id): row_cycles[row.id].closing_date for row in rows
        }
        flows = [
            {
                **flow,
                "payment_closing_date": payment_closings.get(
                    flow.get("payment_statement_id")
                ),
            }
            for flow in flows
        ]
        cycles = statement_cycles(
            statement_day=profile.statement_day if scheduled else None,
            payment_due_day=profile.payment_due_day if scheduled else None,
            first_cycle_start=first_cycle_start,
            as_of=as_of,
            preserved_cycles=preserved,
            schedule_anchor=schedule_anchor,
        )
        return StatementProjectionPlan(
            rows=rows,
            row_cycles=row_cycles,
            flows=flows,
            cycles=cycles,
            first_cycle_start=first_cycle_start,
        )

    def _project_statement_plan(self, account, plan, as_of, ledger_balances):
        drafts = build_statement_drafts(
            cycles=plan.cycles,
            opening_owed=-(ledger_balances[plan.opening_date] or Decimal(0)),
            ledger_balances_by_date=ledger_balances,
            as_of=as_of,
            flows=plan.flows,
            carry_forward_disabled_closing_dates={
                plan.row_cycles[row.id].closing_date
                for row in plan.rows
                if row.carry_forward_disabled
            },
            confirmed_balances_by_closing_date={
                row.closing_date: row.confirmed_balance
                for row in plan.rows
                if row.confirmed_balance is not None
            },
            confirmed_minimums_by_closing_date={
                row.closing_date: row.confirmed_minimum_payment_due
                for row in plan.rows
                if row.confirmed_minimum_payment_due is not None
            },
            currency=account.currency,
        )

        rows_by_closing = {
            plan.row_cycles[row.id].closing_date: row for row in plan.rows
        }
        return [
            replace(
                draft, statement_id=str(rows_by_closing[draft.cycle.closing_date].id)
            )
            if draft.cycle.closing_date in rows_by_closing
            else draft
            for draft in drafts
        ]

    async def _flows_for_accounts(
        self,
        session,
        *,
        accounts: list[AccountModel],
        start_date: date,
        end_date: date,
    ) -> dict[Any, list[dict[str, Any]]]:
        account_ids = [account.id for account in accounts]
        ledger_id = accounts[0].ledger_id
        payment_statement = aliased(CreditCardStatementModel)
        converted_purchase = aliased(CurrentTransactionModel)
        stmt = (
            select(
                PostingModel.account_id,
                CurrentTransactionModel.id.label("transaction_id"),
                CurrentTransactionModel.date,
                CurrentTransactionModel.entry_kind,
                CurrentTransactionModel.source_type,
                TransactionSourceIdentityModel.record_kind,
                CreditCardStatementModel.closing_date.label("settlement_closing_date"),
                payment_statement.id.label("payment_statement_id"),
                converted_purchase.date.label("converted_purchase_date"),
                PostingModel.amount_signed,
                PostingModel.currency,
            )
            .select_from(CurrentTransactionModel)
            .join(
                PostingModel,
                (PostingModel.ledger_id == CurrentTransactionModel.ledger_id)
                & (
                    PostingModel.journal_entry_id
                    == CurrentTransactionModel.journal_entry_id
                ),
            )
            .outerjoin(
                TransactionSourceIdentityModel,
                (
                    TransactionSourceIdentityModel.transaction_id
                    == CurrentTransactionModel.id
                )
                & (
                    TransactionSourceIdentityModel.ledger_id
                    == CurrentTransactionModel.ledger_id
                )
                & TransactionSourceIdentityModel.is_primary.is_(True),
            )
            .outerjoin(
                InstallmentModel,
                (
                    cast(InstallmentModel.id, String)
                    == TransactionSourceIdentityModel.entity_id
                )
                & (InstallmentModel.ledger_id == ledger_id)
                & (InstallmentModel.account_id == PostingModel.account_id)
                & (TransactionSourceIdentityModel.provider == "installment")
                & conversion_occurrence(
                    InstallmentModel.id, TransactionSourceIdentityModel.external_id
                ),
            )
            .outerjoin(
                converted_purchase,
                (converted_purchase.id == InstallmentModel.source_transaction_id)
                & (converted_purchase.ledger_id == ledger_id)
                & (converted_purchase.account_id == PostingModel.account_id),
            )
            .outerjoin(
                AccountReconciliationModel,
                (
                    AccountReconciliationModel.correction_transaction_id
                    == CurrentTransactionModel.id
                )
                & (
                    AccountReconciliationModel.ledger_id
                    == CurrentTransactionModel.ledger_id
                )
                & (AccountReconciliationModel.status == "posted"),
            )
            .outerjoin(
                CreditCardStatementModel,
                (CreditCardStatementModel.id == AccountReconciliationModel.statement_id)
                & (CreditCardStatementModel.account_id == PostingModel.account_id)
                & (CreditCardStatementModel.ledger_id == ledger_id),
            )
            .outerjoin(
                CreditCardStatementPaymentModel,
                CreditCardStatementPaymentModel.transaction_id
                == CurrentTransactionModel.id,
            )
            .outerjoin(
                payment_statement,
                (payment_statement.id == CreditCardStatementPaymentModel.statement_id)
                & (payment_statement.account_id == PostingModel.account_id)
                & (payment_statement.ledger_id == ledger_id),
            )
            .where(
                CurrentTransactionModel.ledger_id == ledger_id,
                CurrentTransactionModel.date >= start_date,
                CurrentTransactionModel.date <= end_date,
                PostingModel.account_id.in_(account_ids),
            )
        )
        rows = (await session.execute(stmt)).all()
        result = {identifier: [] for identifier in account_ids}
        for row in rows:
            result[row.account_id].append(
                {
                    "transaction_id": str(row.transaction_id),
                    "date": row.date,
                    "card_amount_signed": row.amount_signed,
                    "card_currency": row.currency,
                    "entry_kind": row.entry_kind,
                    "source_type": row.source_type,
                    "record_kind": row.record_kind,
                    "settlement_closing_date": row.settlement_closing_date,
                    "payment_statement_id": self._uuid_str(row.payment_statement_id),
                    "converted_purchase_date": row.converted_purchase_date,
                }
            )
        return result

    @staticmethod
    def _statement_record(
        row: CreditCardStatementModel | None,
        account: AccountModel,
        draft: DraftStatement,
    ) -> CreditCardStatementModel:
        if row is None:
            row = CreditCardStatementModel(
                account_id=account.id,
                ledger_id=account.ledger_id,
                cycle_start_date=draft.cycle.cycle_start,
                closing_date=draft.cycle.closing_date,
                due_date=draft.cycle.due_date,
            )
            return row
        projection = {
            "closing_date": draft.cycle.closing_date,
            "cycle_start_date": draft.cycle.cycle_start,
            "due_date": draft.cycle.due_date,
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
    def _has_recorded_history(
        row: CreditCardStatementModel, *, has_payments: bool = False
    ) -> bool:
        return (
            row.confirmed_balance is not None
            or row.manual_close_updated_at is not None
            or row.manual_close_date is not None
            or row.carry_forward_updated_at is not None
            or bool(row.carry_forward_disabled)
            or has_payments
        )

    @staticmethod
    def _is_stale_derived(
        row: CreditCardStatementModel,
        current_closings: set[date],
        *,
        has_payments: bool = False,
    ) -> bool:
        """Discard stale generated dates while preserving explicit user records."""
        return (
            row.closing_date not in current_closings
            and not CreditCardStatementRepository._has_recorded_history(
                row, has_payments=has_payments
            )
        )

    @staticmethod
    def _status_for_draft(draft: DraftStatement, as_of: date, *, currency: str) -> str:
        projection = project_credit_card_statement(
            statement_balance=draft.statement_balance,
            settled_amount=draft.settled_amount,
            closing_date=draft.cycle.closing_date,
            due_date=draft.cycle.due_date,
            manual_close_date=None,
            as_of=as_of,
            currency=currency,
        )
        if projection.cycle_state == "open":
            return "open"
        if projection.reminder_state == "overdue":
            return "overdue"
        return projection.obligation_state

    @staticmethod
    def _row_is_open(row: CreditCardStatementModel, as_of: date) -> bool:
        # Mirror DraftStatement.is_open (cycle.closing_date > as_of) so a row that
        # was persisted as the open cycle self-heals into a closed status once its
        # closing date passes.
        return row.closing_date > as_of

    @staticmethod
    def _manual_close_actionable(
        row: CreditCardStatementModel,
        as_of: date,
    ) -> bool:
        return row.cycle_start_date <= as_of

    @staticmethod
    def _timeline_segment_states(
        drafts: list[DraftStatement],
        as_of: date,
    ) -> list[str | None]:
        def is_settled_past_due(draft: DraftStatement) -> bool:
            remaining = draft.statement_balance - draft.settled_amount
            return as_of > draft.cycle.due_date and remaining <= Decimal("0.00")

        active_index = next(
            (
                index
                for index, draft in enumerate(drafts[:-1])
                if as_of >= draft.cycle.closing_date
            ),
            None,
        )
        # A closed statement past its due date and fully settled is finished
        # business: the active marker advances to the next (newer) cycle,
        # which may be the still-open one.
        while (
            active_index is not None
            and active_index > 0
            and is_settled_past_due(drafts[active_index])
        ):
            active_index -= 1
        states: list[str | None] = []
        for index, draft in enumerate(drafts):
            if index >= len(drafts) - 1:
                states.append("inactive")
            elif active_index is None:
                states.append(
                    "pending" if as_of <= draft.cycle.due_date else "inactive"
                )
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
        activity: DraftStatement,
        timeline_node_state: str | None = None,
        timeline_segment_state: str | None = None,
        as_of: date | None = None,
        currency: str,
        credit_limit: Decimal | None = None,
    ) -> dict[str, Any]:
        today = as_of or ledger_business_date()
        previous_balance = (
            row.confirmed_previous_balance
            if row.confirmed_previous_balance is not None
            else activity.previous_balance
        )
        cash_paid = self._money(activity.cash_paid_amount, currency=currency)
        settled_amount = self._money(activity.settled_amount, currency=currency)
        reminder_projection = project_credit_card_statement(
            statement_balance=self._money(
                activity.statement_balance, currency=currency
            ),
            settled_amount=settled_amount,
            closing_date=row.closing_date,
            due_date=row.due_date,
            manual_close_date=row.manual_close_date,
            as_of=today,
            currency=currency,
        )
        remaining_due = reminder_projection.remaining_due
        minimum_remaining = resolve_payment_amount(
            mode="minimum",
            custom_amount=None,
            minimum_due=activity.minimum_payment_due,
            statement_balance=activity.statement_balance,
            settled_amount=settled_amount,
            cash_paid_amount=cash_paid,
            currency=currency,
        )
        cycle_progress = None
        if activity.daily_charges is not None:
            observed = len(activity.daily_charges)
            days = (activity.cycle.due_date - activity.cycle.cycle_start).days + 1
            completed = max(0, observed - 1) if is_open else observed
            rate = (
                sum(activity.daily_charges[:completed], Decimal(0)) / completed
                if completed > 0
                else None
            )
            projected = (
                self._money(
                    activity.new_charges + rate * (days - observed), currency=currency
                )
                if today <= activity.cycle.due_date and rate is not None
                else None
            )
            payment_total = Decimal(0)
            cumulative_payments = []
            for amount in activity.daily_payments or ():
                payment_total += amount
                cumulative_payments.append(
                    float(self._money(payment_total, currency=currency))
                )
            cycle_progress = {
                "daily_statement_balances": [
                    float(amount) if amount is not None else None
                    for amount in activity.daily_statement_balances
                ]
                if activity.daily_statement_balances is not None
                else None,
                "daily_payments": [float(amount) for amount in activity.daily_payments]
                if activity.daily_payments is not None
                else None,
                "cumulative_payments": cumulative_payments
                if activity.daily_payments is not None
                else None,
                **budget_plan_progress(
                    period_start=activity.cycle.cycle_start,
                    period_end=activity.cycle.due_date,
                    as_of_date=min(today, activity.cycle.closing_date),
                    budget=credit_limit or Decimal(0),
                    spent=activity.new_charges,
                    daily_spend=activity.daily_charges,
                    projected_amount=float(projected)
                    if projected is not None
                    else None,
                    currency=currency,
                ),
                "as_of_date": today.isoformat(),
                "period_day_count": days,
                "closing_day": (
                    activity.cycle.closing_date - activity.cycle.cycle_start
                ).days
                + 1,
                "credit_limit": float(credit_limit)
                if credit_limit is not None
                else None,
                "projected_due_date_amount": float(projected)
                if projected is not None
                else None,
                "daily_average_amount": float(
                    self._money(activity.new_charges / observed, currency=currency)
                )
                if observed
                else None,
            }
        excluded = activity.excluded_carry_amount
        return {
            "id": self._uuid_str(row.id),
            "account_id": self._uuid_str(row.account_id),
            "ledger_id": self._uuid_str(row.ledger_id),
            "cycle_start_date": row.cycle_start_date.isoformat(),
            "closing_date": row.closing_date.isoformat(),
            "due_date": row.due_date.isoformat(),
            "confirmed_balance": row.confirmed_balance,
            "previous_balance": previous_balance,
            "new_charges": activity.new_charges,
            "new_charges_display": -activity.new_charges,
            "payments_credits": activity.payments_credits,
            "statement_balance": activity.statement_balance,
            "minimum_payment_due": activity.minimum_payment_due,
            "minimum_remaining_due": minimum_remaining,
            "full_payment_available": remaining_due > 0,
            "minimum_payment_available": 0 < minimum_remaining < remaining_due,
            "previous_balance_display": -previous_balance,
            "closing_balance_display": -activity.statement_balance,
            "closing_balance_kind": "owing"
            if activity.statement_balance > 0
            else "overpaid"
            if activity.statement_balance < 0
            else "settled",
            "spending_progress": cycle_progress,
            "activity_amounts": activity.activity_amounts,
            "credit_activity_total": sum(
                (
                    activity.activity_amounts[tx_id]
                    for tx_id in activity.credit_transaction_ids
                ),
                Decimal(0),
            ),
            "correction_activity_total": activity.correction_activity_total,
            "charge_transaction_ids": list(activity.charge_transaction_ids),
            "credit_transaction_ids": list(activity.credit_transaction_ids),
            "correction_transaction_ids": list(activity.correction_transaction_ids),
            "settled_amount": settled_amount,
            "cash_paid_amount": cash_paid,
            "cycle_cash_payments": activity.cycle_cash_payments,
            "balance_basis_adjustment": activity.balance_basis_adjustment,
            "ledger_difference": activity.ledger_difference,
            "statement_credit_amount": activity.statement_credits,
            "balance_correction_amount": activity.balance_correction_amount,
            "remaining_due": remaining_due,
            "status": self._status_for_draft(activity, today, currency=currency),
            "timeline_node_state": timeline_node_state,
            "timeline_segment_state": timeline_segment_state,
            "source": "confirmed" if row.confirmed_balance is not None else "derived",
            "is_confirmed": row.confirmed_balance is not None,
            "is_open": is_open,
            "carry_forward_disabled": bool(row.carry_forward_disabled),
            "carry_forward_note": row.carry_forward_note,
            "carry_forward_updated_at": row.carry_forward_updated_at.isoformat()
            if row.carry_forward_updated_at
            else None,
            "excluded_carry_amount": excluded,
            "excluded_carry_settlement_amount": (
                activity.excluded_carry_settlement_amount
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
            "reminder_disposition": "user_suppressed"
            if reminder_projection.reminder_state == "suppressed"
            else "active",
            "reminder_suppression_reason": "manual_close"
            if reminder_projection.reminder_state == "suppressed"
            else None,
            "reminder_disposition_updated_at": row.manual_close_updated_at.isoformat()
            if row.manual_close_updated_at
            else None,
            "reminder_suppressed_by_actor": None,
            "reminder_state": reminder_projection.reminder_state,
            "reminder_reason": reminder_projection.reminder_reason,
            "recommendation_allowed": reminder_projection.recommendation_allowed,
            "notes": row.notes,
        }
