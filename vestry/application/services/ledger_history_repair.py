"""Approval-gated opening-basis repair with rollback-only PostgreSQL rehearsal."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select, text

from vestry.application.services.ledger_diagnostics import (
    LedgerDiagnosticsService,
    canonical_hash,
)
from vestry.application.services.proposals import require_proposal_execution_context
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.db import ledger_unit_of_work_scope, session_scope
from vestry.ledger.models import (
    AccountBalanceObservationModel,
    AccountModel,
    TransactionAggregateModel,
)
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.services.account_balance import (
    compute_account_balance_series,
    compute_account_balances,
)
from vestry.ledger.services.account_write_lock import lock_ledger_accounts_for_write


class LedgerRepairConflict(ValueError):
    """The approved data or action changed; a new preview is required."""


class _StoredQuotesOnly:
    async def get_historical_fx_pair_rates(self, *_args, **_kwargs):
        return {}

    async def get_fx_pair_rate(self, *_args, **_kwargs):
        raise ValueError("Repair replay requires stored currency quotes")


class LedgerHistoryRepairService(LedgerDiagnosticsService):
    def __init__(self, ledger_id=None, *, owner_user_id=None, market_data_provider):
        super().__init__(ledger_id, owner_user_id=owner_user_id)
        self.market = market_data_provider

    async def preview(
        self,
        *,
        as_of: date,
        coverage_start: date,
        expected_source_revision: str,
        candidate_set_id: str | None = None,
    ) -> dict[str, Any]:
        """Rehearse the real writer inside a savepoint and always roll it back.

        PostgreSQL hides uncommitted rows/outbox events from every other session.
        No provider or automation call runs in this path. The outer transaction
        owns account locks; only the small executable plan reaches approval.
        """
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            await self._lock_basis(session, ledger_id)
            snapshot = await self.snapshot(as_of=as_of, session=session)
            if snapshot["source_revision"] != expected_source_revision:
                raise LedgerRepairConflict(
                    "Ledger changed; read a fresh diagnostic snapshot"
                )
            accounts = list(
                (
                    await session.scalars(
                        select(AccountModel).where(
                            AccountModel.ledger_id == ledger_id,
                            AccountModel.is_system.is_(False),
                        )
                    )
                ).all()
            )
            balances = await compute_account_balances(
                session=session, ledger_id=ledger_id, accounts=accounts, as_of=as_of
            )
            plan = build_repair_plan(
                snapshot,
                balances,
                coverage_start=coverage_start,
                candidate_set_id=candidate_set_id,
            )
            dates = month_boundaries(coverage_start, as_of)
            repo = LedgerAnalyticsRepository(
                str(ledger_id),
                owner_user_id=self._owner_user_id,
                market_data_provider=_StoredQuotesOnly(),
            )
            with ledger_unit_of_work_scope(session):
                before = await repo.get_position_series(position_dates=dates)
                savepoint = await session.begin_nested()
                try:
                    verification = await self._apply_plan(
                        plan,
                        session=session,
                        _rehearsal_basis=(
                            snapshot,
                            {a.id: a for a in accounts},
                            balances,
                        ),
                    )
                    after = await repo.get_position_series(position_dates=dates)
                finally:
                    await savepoint.rollback()
                    session.expunge_all()
            restored = await self.snapshot(as_of=as_of, session=session)
            if restored["source_revision"] != snapshot["source_revision"]:
                raise RuntimeError(
                    "Repair rehearsal failed to restore its original snapshot"
                )
            return {
                "plan": plan,
                "verification": {**verification, "rollback_verified": True},
                "monthly_before": position_rows(before),
                "monthly_after": position_rows(after),
                "assumptions": [
                    "The user confirms current account balances are correct.",
                    "Imported movements are complete for the selected period.",
                    "Matched compensation candidates are reviewed in the approval.",
                    "Reconstructed history is not independent bank certification.",
                ],
                "replay_basis": "postgresql_savepoint_rollback",
                "writes_committed": False,
            }

    async def execute(self, payload: dict[str, Any]) -> dict[str, Any]:
        execution = require_proposal_execution_context()
        if execution.session is None or execution.actor != self._owner_user_id:
            raise ValueError(
                "Ledger history repair requires the owner's approval transaction"
            )
        return await self._apply_plan(payload, session=execution.session)

    async def _lock_basis(self, session, ledger_id):
        await session.execute(text("SET LOCAL lock_timeout = '3s'"))
        await session.execute(text("SET LOCAL statement_timeout = '30s'"))
        # Use the writer's aggregate-then-account order, including contra accounts.
        # Then lock the existing commit frontier so other financial families
        # cannot change the preview basis between validation and commit.
        await session.execute(
            select(TransactionAggregateModel.id)
            .where(TransactionAggregateModel.ledger_id == ledger_id)
            .order_by(TransactionAggregateModel.id)
            .with_for_update()
        )
        ids = list(
            (
                await session.scalars(
                    select(AccountModel.id).where(AccountModel.ledger_id == ledger_id)
                )
            ).all()
        )
        accounts = await lock_ledger_accounts_for_write(
            session,
            ledger_id=ledger_id,
            account_ids=ids,
        )
        await session.execute(
            text(
                "SELECT revision FROM ledger_mutation_frontiers "
                "WHERE ledger_id = :ledger_id FOR UPDATE"
            ),
            {"ledger_id": ledger_id},
        )
        return {aid: a for aid, a in accounts.items() if not a.is_system}

    async def _apply_plan(self, plan: dict, *, session, _rehearsal_basis=None) -> dict:
        ledger_id = await self._resolve_ledger_id(session)
        if str(ledger_id) != plan["ledger_id"]:
            raise ValueError("Repair ledger does not match the authenticated owner")
        as_of = date.fromisoformat(plan["as_of"])
        if _rehearsal_basis is None:
            accounts = await self._lock_basis(session, ledger_id)
            before = await self.snapshot(as_of=as_of, session=session)
            current = await compute_account_balances(
                session=session,
                ledger_id=ledger_id,
                accounts=list(accounts.values()),
                as_of=as_of,
            )
        else:
            # Only the rollback-only caller can reuse its already locked basis.
            before, accounts, current = _rehearsal_basis
        if before["source_revision"] != plan["source_revision"]:
            raise LedgerRepairConflict(
                "Ledger changed after preview; create a new proposal"
            )
        # Recompute the approved plan under locks. Never trust model-authored
        # opening amounts, omitted accounts or a changed deletion list.
        expected = build_repair_plan(
            before,
            current,
            coverage_start=date.fromisoformat(plan["coverage_start"]),
            candidate_set_id=plan["candidate_set_id"],
        )
        if canonical_hash(expected) != canonical_hash(plan):
            raise LedgerRepairConflict("Repair plan was modified after validation")
        for item in plan["accounts"]:
            account = accounts[UUID(item["account_id"])]
            account.opening_balance = Decimal(item["opening_after"])
            account.opening_balance_as_of = date.fromisoformat(item["date_after"])
            account.opening_balance_recorded_at = None
            session.add(
                AccountBalanceObservationModel(
                    ledger_id=ledger_id,
                    account_id=account.id,
                    as_of=as_of,
                    balance=current[account.id],
                    currency=account.currency,
                    source="history_repair",
                    source_ref=canonical_hash(plan),
                    details={
                        "opening_before": item,
                        "basis": "user_confirmed_posted_balance",
                    },
                )
            )
        await session.flush()
        writer = LedgerTransactionModule(
            str(ledger_id),
            owner_user_id=self._owner_user_id,
            market_data_provider=self.market,
        )
        await writer.void_many(
            expected_revisions={
                item["transaction_id"]: item["journal_id"]
                for item in plan["compensations"]
            },
            session=session,
            ledger_id=ledger_id,
        )
        await session.flush()
        after = await compute_account_balances(
            session=session,
            ledger_id=ledger_id,
            accounts=list(accounts.values()),
            as_of=as_of,
        )
        if after != current:
            raise RuntimeError("Repair would change current native account balances")
        records = (await self.snapshot(as_of=as_of, session=session))["records"]
        removed = {item["journal_id"] for item in plan["compensations"]}
        old_posted = {
            j["id"]: j for j in before["records"]["journals"] if j["status"] == "posted"
        }
        new_posted = {
            j["id"]: j for j in records["journals"] if j["status"] == "posted"
        }
        if new_posted != {k: v for k, v in old_posted.items() if k not in removed}:
            raise RuntimeError("Repair changed an unrelated posted transaction")
        if records["statements"] != before["records"]["statements"]:
            raise RuntimeError("Repair changed confirmed statement facts")
        if records["postings"] != before["records"]["postings"]:
            raise RuntimeError("Repair changed immutable journal postings")
        # The series and single-point functions must agree on the new basis.
        series = await compute_account_balance_series(
            session=session,
            ledger_id=ledger_id,
            accounts=list(accounts.values()),
            as_of_dates=[as_of],
        )
        if series[as_of] != after:
            raise RuntimeError("Single and batch account calculations disagree")
        return {
            "current_balances_preserved": True,
            "retained_posted_transactions_unchanged": True,
            "statement_facts_preserved": True,
            "posting_rows_preserved": True,
            "income_expense_inputs_preserved": True,
            "single_series_agree": True,
            "voided_transaction_count": len(removed),
            "account_count": len(accounts),
            "source_revision": before["source_revision"],
            "plan_hash": canonical_hash(plan),
            "account_opening_audit": plan["accounts"],
        }


def build_repair_plan(
    snapshot, balances, *, coverage_start: date, candidate_set_id: str | None
):
    records = snapshot["records"]
    as_of = date.fromisoformat(snapshot["query_scope"]["as_of"])
    if coverage_start > as_of:
        raise ValueError("History coverage must begin on or before the balance anchor")
    candidate = snapshot["repair_candidate"]
    if candidate_set_id is not None and (
        not candidate or candidate["candidate_set_id"] != candidate_set_id
    ):
        raise LedgerRepairConflict("Compensation candidate set changed")
    selected = set(candidate["transaction_ids"] if candidate_set_id else [])
    journals = {j["id"]: j for j in records["journals"] if j["status"] == "posted"}
    compensations = []
    for j in journals.values():
        if j["transaction_id"] not in selected:
            continue
        if date.fromisoformat(j["occurred_at"]) > as_of:
            raise ValueError("A selected compensation is later than the balance anchor")
        if (
            j["entry_kind"] != "reconciliation"
            or not j["exclude_from_ei"]
            or not j["exclude_from_budget"]
        ):
            raise ValueError("Only reviewed technical compensation can be removed")
        compensations.append(
            {
                "transaction_id": j["transaction_id"],
                "journal_id": j["id"],
                "description": j["description"],
                "date": j["occurred_at"],
                "postings": [
                    {
                        "account_id": p["account_id"],
                        "currency": p["currency"],
                        "amount_signed": p["amount_signed"],
                    }
                    for p in records["postings"]
                    if p["journal_entry_id"] == j["id"]
                ],
            }
        )
    if len(compensations) != len(selected):
        raise LedgerRepairConflict("A selected compensation is no longer posted")
    postings = defaultdict(list)
    for p in records["postings"]:
        j = journals.get(p["journal_entry_id"])
        if j and j["transaction_id"] not in selected:
            postings[p["account_id"]].append(
                (date.fromisoformat(j["occurred_at"]), Decimal(p["amount_signed"]))
            )
    changes = []
    for a in records["accounts"]:
        if a["is_system"]:
            continue
        aid = UUID(a["id"])
        if aid not in balances:
            raise ValueError("Current account balance is outside known coverage")
        flows = [(day, amount) for day, amount in postings[a["id"]] if day <= as_of]
        if flows and min(day for day, _ in flows) < coverage_start:
            raise ValueError("Coverage start would discard existing earlier movements")
        opening = balances[aid] - sum((amount for _, amount in flows), Decimal(0))
        first = min((day for day, _ in flows), default=coverage_start)
        boundary = (
            coverage_start - timedelta(days=1)
            if opening
            else max(coverage_start, first) - timedelta(days=1)
        )
        changes.append(
            {
                "account_id": a["id"],
                "name": a["name"],
                "currency": a["currency"],
                "opening_before": a["opening_balance"],
                "date_before": a["opening_balance_as_of"],
                "recorded_at_before": a["opening_balance_recorded_at"],
                "opening_after": str(opening),
                "date_after": boundary.isoformat(),
                "confirmed_current_balance": str(balances[aid]),
            }
        )
    return {
        "contract_version": 1,
        "ledger_id": snapshot["query_scope"]["ledger_id"],
        "source_revision": snapshot["source_revision"],
        "as_of": as_of.isoformat(),
        "coverage_start": coverage_start.isoformat(),
        "candidate_set_id": candidate_set_id,
        "accounts": changes,
        "compensations": sorted(compensations, key=lambda x: x["transaction_id"]),
    }


def month_boundaries(start: date, end: date) -> list[date]:
    result = []
    cursor = start.replace(day=1)
    while cursor <= end:
        next_month = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
        result.append(min(end, next_month - timedelta(days=1)))
        cursor = next_month
    return result


def position_rows(result):
    return [
        {"as_of": day.isoformat(), **position}
        for day, position in result["positions"].items()
    ]
