"""Persistence interfaces for CSV import sessions."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Protocol
from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select, update

from vestry.imports.contracts import (
    CsvImportCommitClaim,
    CsvImportRow,
    CsvImportRowPage,
    CsvImportSession,
    CsvImportStatus,
)
from vestry.imports.errors import (
    CsvImportNotFoundError,
    CsvImportStateError,
    CsvImportVersionConflictError,
)
from vestry.imports.fx_preflight import cross_currency_transfer_issue
from vestry.imports.ledger_precheck import (
    apply_ledger_precheck,
    ledger_rejected_issue,
)
from vestry.imports.matching import ExistingAccount
from vestry.imports.reconcile import reconcile_row_issues
from vestry.imports.row_readiness import count_rows_to_review, row_needs_status_review
from vestry.imports.models import (
    CsvImportAuditModel,
    CsvImportBlobModel,
    CsvImportProfileModel,
    CsvImportRowModel,
    CsvImportSessionModel,
)
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, CategoryModel, CreditCardProfileModel
from vestry.logging import get_logger

if TYPE_CHECKING:
    from vestry.imports.parser import CsvProfile

logger = get_logger(__name__)


_HIGH_CONFIDENCE_THRESHOLD = 0.90
_MEDIUM_CONFIDENCE_THRESHOLD = 0.70
_TRANSACTION_TYPES = ("expense", "income", "transfer")
_STALE_PROCESSING_ERROR = (
    "Background processing was interrupted. Retry this import to continue."
)
_IN_PROGRESS_STATUSES = frozenset(
    {
        CsvImportStatus.QUEUED,
        CsvImportStatus.PARSING,
        CsvImportStatus.ANALYZING,
        CsvImportStatus.COMMITTING,
    }
)
_ANALYSIS_IN_PROGRESS_STATUSES = frozenset(
    {
        CsvImportStatus.QUEUED,
        CsvImportStatus.PARSING,
        CsvImportStatus.ANALYZING,
    }
)


def _row_transaction_type(row: CsvImportRow) -> str:
    return str(row.normalized_data.get("transaction_type") or "expense")


def _transaction_type_counts(rows: Iterable[CsvImportRow]) -> dict[str, int]:
    counts = dict.fromkeys(_TRANSACTION_TYPES, 0)
    for row in rows:
        transaction_type = _row_transaction_type(row)
        if transaction_type in counts:
            counts[transaction_type] += 1
    return counts


def _in_progress_statuses_for_operation(
    operation: str,
) -> frozenset[CsvImportStatus]:
    if operation == "analysis":
        return _ANALYSIS_IN_PROGRESS_STATUSES
    if operation == "commit":
        return frozenset({CsvImportStatus.COMMITTING})
    raise ValueError(f"Unsupported CSV import operation: {operation}")


def _validate_row_assignment(
    rows: list[CsvImportRow],
    *,
    field: str,
    entity: dict[str, Any],
) -> None:
    if field not in {"account", "counter_account", "category"}:
        raise ValueError("Unsupported CSV row assignment field")
    has_identity = bool(
        str(entity.get("id") or "").strip()
        or str(entity.get("proposal_key") or "").strip()
    )
    if not has_identity or not str(entity.get("name") or "").strip():
        raise ValueError(
            "Assigned entity must include an id or proposal key and a name"
        )
    if field == "counter_account":
        for row in rows:
            transaction_type = str(
                row.normalized_data.get("transaction_type") or ""
            ).strip()
            if transaction_type != "transfer":
                raise CsvImportStateError(
                    "Only transfer rows can be assigned a destination account"
                )
        return
    if field != "category":
        return
    category_type = str(entity.get("type") or "").strip()
    for row in rows:
        transaction_type = str(
            row.normalized_data.get("transaction_type") or ""
        ).strip()
        if transaction_type == "transfer":
            raise CsvImportStateError("Transfer rows cannot be assigned a category")
        if (
            category_type in {"income", "expense"}
            and transaction_type in {"income", "expense"}
            and transaction_type != category_type
        ):
            raise CsvImportStateError(
                f"{category_type.title()} categories cannot be assigned to "
                f"{transaction_type} rows"
            )


def _needs_currency_confirmation(issues: tuple[dict[str, Any], ...]) -> bool:
    return any(
        issue.get("code") == "currency_confirmation_required" for issue in issues
    )


VALID_ROW_TRANSACTION_TYPES = frozenset({"expense", "income", "transfer"})
DUPLICATE_DECISIONS = frozenset({"not_duplicate", "confirmed_duplicate"})


def _normalized_data_with_transaction_type(
    normalized_data: Mapping[str, Any],
    transaction_type: str,
) -> dict[str, Any]:
    """Apply a user-decided direction to one row's normalized data.

    Normalized amounts are stored as absolute values for every
    ``amount_direction`` mode (signed / debit_credit / absolute_with_direction
    all pass through ``abs()`` at normalization time) — direction lives only in
    ``transaction_type``, so no sign flip is needed here. Entity fields that no
    longer apply to the new direction are dropped, mirroring the analysis
    pipeline (transfers carry no category; only transfers carry a
    counter account).
    """

    if transaction_type not in VALID_ROW_TRANSACTION_TYPES:
        raise ValueError(f"Unsupported transaction type: {transaction_type}")
    data = dict(normalized_data)
    data["transaction_type"] = transaction_type
    amount = data.get("amount")
    if isinstance(amount, (int, float)) and not isinstance(amount, bool):
        data["amount"] = abs(float(amount))
    if transaction_type == "transfer":
        data.pop("category", None)
    else:
        data.pop("counter_account", None)
        category = data.get("category")
        category_type = (
            str(category.get("type") or "") if isinstance(category, dict) else ""
        )
        if category_type in {"expense", "income"} and (
            category_type != transaction_type
        ):
            data.pop("category", None)
    return data


def _duplicate_with_decision(
    duplicate: Mapping[str, Any] | None,
    decision: str,
    *,
    match_transaction_id: str | None = None,
) -> dict[str, Any] | None:
    """Record a duplicate decision without erasing the detection.

    When ``match_transaction_id`` is set, only that match is updated; otherwise
    the decision applies to every match (bulk / legacy row-level action).
    The row-level ``decision`` is the rollup of per-match decisions.
    """

    from vestry.imports.row_readiness import rollup_duplicate_decision

    if decision not in DUPLICATE_DECISIONS:
        raise ValueError(f"Unsupported duplicate decision: {decision}")
    if not isinstance(duplicate, Mapping):
        return None
    data = dict(duplicate)
    raw_matches = data.get("matches")
    matches = (
        [dict(item) for item in raw_matches if isinstance(item, dict)]
        if isinstance(raw_matches, list)
        else []
    )
    if matches:
        next_matches: list[dict[str, Any]] = []
        for match in matches:
            updated = dict(match)
            target = str(updated.get("transaction_id") or "")
            if match_transaction_id is None or target == match_transaction_id:
                updated["decision"] = decision
            next_matches.append(updated)
        data["matches"] = next_matches
        data["decision"] = rollup_duplicate_decision(data)
    else:
        data["decision"] = decision
    return data


def _reconcile_row_model(
    row: CsvImportRowModel,
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> None:
    """Re-derive a persisted row's issues (and suggestion patches) after a mutation."""

    reconciled = reconcile_row_issues(
        _row_to_domain(row), account_matches=tuple(account_matches)
    )
    if list(reconciled.issues) != list(row.issues or []):
        row.issues = list(reconciled.issues)
    if dict(reconciled.normalized_data) != dict(row.normalized_data or {}):
        row.normalized_data = dict(reconciled.normalized_data)


def _resolution_keys(
    value: Mapping[str, Any],
    *,
    include_name: bool = False,
) -> tuple[str, ...]:
    """Lookup keys identifying one detected entity across matches and rows."""

    keys: list[str] = []
    proposal_key = str(value.get("proposal_key") or "").strip()
    if proposal_key:
        keys.append(f"pk:{proposal_key}")
    fields = ("source_value", "name") if include_name else ("source_value",)
    for field in fields:
        text = str(value.get(field) or "").strip().casefold()
        if text:
            keys.append(f"sv:{text}")
    return tuple(keys)


def _apply_match_resolutions(
    matches: tuple[dict, ...] | list[dict],
    resolutions: dict[str, dict[str, Any]],
) -> list[dict]:
    """Rewrite entity matches to reuse confirmed ledger entities.

    Also registers each resolved match's proposal key as an alias so rows that
    reference only the proposal key can be rewritten afterwards.
    """

    updated: list[dict] = []
    for raw_match in matches:
        match = dict(raw_match)
        keys = _resolution_keys(match)
        resolved = next(
            (resolutions[key] for key in keys if key in resolutions),
            None,
        )
        if resolved is not None and not match.get("entity_id"):
            match["entity_id"] = resolved["id"]
            if resolved.get("name"):
                match["entity_name"] = resolved["name"]
            if resolved.get("path"):
                match["path"] = list(resolved["path"])
            match["resolution"] = "reuse"
            for key in keys:
                resolutions.setdefault(key, resolved)
        updated.append(match)
    return updated


def _rewrite_row_entity_references(
    normalized_data: Mapping[str, Any],
    *,
    account_resolutions: Mapping[str, dict[str, Any]],
    category_resolutions: Mapping[str, dict[str, Any]],
) -> dict | None:
    """Return normalized data with resolved entity ids, or None if unchanged."""

    updated: dict | None = None
    for field, resolutions in (
        ("account", account_resolutions),
        ("counter_account", account_resolutions),
        ("category", category_resolutions),
    ):
        entity = normalized_data.get(field)
        if not isinstance(entity, dict) or entity.get("id") or not resolutions:
            continue
        resolved = next(
            (
                resolutions[key]
                for key in _resolution_keys(entity, include_name=True)
                if key in resolutions
            ),
            None,
        )
        if resolved is None:
            continue
        if updated is None:
            updated = dict(normalized_data)
        merged = {**entity, "id": resolved["id"]}
        if resolved.get("name"):
            merged["name"] = resolved["name"]
        if resolved.get("path"):
            merged["path"] = list(resolved["path"])
        updated[field] = merged
    return updated


def _confirmed_entity_setup(
    entity_setup: Mapping[str, Any] | None,
    **updates: Any,
) -> dict[str, Any]:
    setup = dict(entity_setup or {})
    setup.update(updates)
    return setup


def _validate_confirmed_account_assignment(assignment: Mapping[str, Any]) -> None:
    if assignment.get("entity_id"):
        return
    if not str(assignment.get("name") or assignment.get("source_value") or "").strip():
        raise CsvImportStateError("Confirmed accounts need a name or an entity id")


class CsvImportStore(Protocol):
    async def create_session(
        self,
        session: CsvImportSession,
        *,
        raw_bytes: bytes,
    ) -> CsvImportSession: ...

    async def set_task_id(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        operation: str,
        task_id: str,
    ) -> CsvImportSession: ...

    async def get_session(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> CsvImportSession | None: ...

    async def list_sessions(
        self,
        *,
        owner_user_id: str,
        limit: int,
    ) -> tuple[CsvImportSession, ...]: ...

    async def get_raw_bytes(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bytes | None: ...

    async def get_learned_mapping(
        self,
        *,
        owner_user_id: str,
        ledger_id: UUID,
        schema_fingerprint: str,
    ) -> dict | None: ...

    async def complete_analysis(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        profile: CsvProfile,
        schema_fingerprint: str,
        mapping: dict,
        status: CsvImportStatus,
        rows: tuple[CsvImportRow, ...] | None = None,
        account_matches: tuple[dict, ...] = (),
        category_matches: tuple[dict, ...] = (),
    ) -> CsvImportSession: ...

    async def list_rows(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        page: int,
        page_size: int,
        decision: str | None = None,
        attention: str | None = None,
        transaction_type: str | None = None,
        confidence: str | None = None,
        account_id: UUID | None = None,
        category_id: UUID | None = None,
    ) -> CsvImportRowPage | None: ...

    async def get_rows_by_numbers(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_numbers: set[int],
    ) -> dict[int, CsvImportRow]: ...

    async def record_post_commit_proposals(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        proposal_groups: list[dict],
        warnings: list[str],
    ) -> CsvImportSession: ...

    async def delete_raw_data(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bool: ...

    async def delete_session(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bool: ...

    async def mark_failed(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        operation: str,
        error: str,
    ) -> CsvImportSession: ...

    async def fail_stale_in_progress(self, *, stale_before: datetime) -> int: ...

    async def purge_expired_raw_data(self, *, now: datetime) -> int: ...

    async def apply_row_decisions(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        decisions: dict[UUID, str],
    ) -> CsvImportSession: ...

    async def update_row_description(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        description: str,
    ) -> CsvImportSession: ...

    async def update_row_currency(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        currency: str,
    ) -> CsvImportSession: ...

    async def update_row_settlement(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        settled_amount: float,
        settled_currency: str,
    ) -> CsvImportSession: ...

    async def update_row_transaction_type(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        transaction_type: str,
    ) -> CsvImportSession: ...

    async def apply_duplicate_decisions(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: set[UUID],
        decision: str,
        match_transaction_id: str | None = None,
    ) -> CsvImportSession: ...

    async def assign_rows(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: set[UUID],
        field: str,
        entity: dict[str, Any],
    ) -> CsvImportSession: ...

    async def confirm_accounts(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        assignments: list[dict[str, Any]],
    ) -> CsvImportSession: ...

    async def confirm_categories(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        source: str,
        strategy_id: str | None,
        tree: list[dict[str, Any]],
    ) -> CsvImportSession: ...

    async def update_mapping(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        mapping: dict,
    ) -> CsvImportSession: ...

    async def queue_analysis(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> CsvImportSession: ...

    async def begin_commit(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        idempotency_key: str,
    ) -> CsvImportCommitClaim: ...

    async def commit_import(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        idempotency_key: str,
        transaction_writer: Any,
    ) -> CsvImportSession: ...


class InMemoryCsvImportStore:
    """Small real store used by API contract tests and local compositions."""

    def __init__(self) -> None:
        self._sessions: dict[UUID, CsvImportSession] = {}
        self._blobs: dict[UUID, bytes] = {}
        self._rows: dict[UUID, list[CsvImportRow]] = {}
        self._commit_keys: dict[UUID, str] = {}
        self._learned_mappings: dict[tuple[str, UUID, str], dict] = {}

    async def create_session(
        self,
        session: CsvImportSession,
        *,
        raw_bytes: bytes,
    ) -> CsvImportSession:
        self._sessions[session.id] = session
        self._blobs[session.id] = bytes(raw_bytes)
        return session

    async def set_task_id(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        operation: str,
        task_id: str,
    ) -> CsvImportSession:
        current = self._sessions[session_id]
        if current.owner_user_id != owner_user_id:
            raise KeyError(session_id)
        if (
            current.version != version
            or current.status not in _in_progress_statuses_for_operation(operation)
        ):
            return current
        updated = replace(current, task_id=task_id)
        self._sessions[session_id] = updated
        return updated

    async def begin_commit(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        idempotency_key: str,
    ) -> CsvImportCommitClaim:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        existing_key = self._commit_keys.get(session_id)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            if existing_key == idempotency_key:
                return CsvImportCommitClaim(current, should_dispatch=False)
            raise CsvImportStateError("CSV import is already being committed")
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status is not CsvImportStatus.READY:
            raise CsvImportStateError("CSV import must be ready before approval")
        if int(current.counts.get("included", 0)) <= 0:
            raise CsvImportStateError("CSV import has no included rows")
        included = max(1, int(current.counts.get("included", 0)))
        updated = replace(
            current,
            status=CsvImportStatus.COMMITTING,
            version=current.version + 1,
            task_id=None,
            progress=replace(
                current.progress,
                stage="committing",
                completed=0,
                total=included,
            ),
            allowed_actions=("view",),
        )
        self._sessions[session_id] = updated
        self._commit_keys[session_id] = idempotency_key
        return CsvImportCommitClaim(updated, should_dispatch=True)

    async def get_session(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> CsvImportSession | None:
        session = self._sessions.get(session_id)
        if session is None or session.owner_user_id != owner_user_id:
            return None
        rows = self._rows.get(session_id, [])
        counts = _with_to_review_count(
            session.counts, rows, account_matches=session.account_matches
        )
        if counts.get("to_review") != session.counts.get("to_review"):
            session = replace(session, counts=counts)
            self._sessions[session_id] = session
        return session

    async def list_sessions(
        self,
        *,
        owner_user_id: str,
        limit: int,
    ) -> tuple[CsvImportSession, ...]:
        sessions = [
            session
            for session in self._sessions.values()
            if session.owner_user_id == owner_user_id
        ]
        sessions.sort(
            key=lambda session: (
                session.updated_at,
                session.created_at,
                str(session.id),
            ),
            reverse=True,
        )
        return tuple(sessions[:limit])

    async def commit_import(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        idempotency_key: str,
        transaction_writer: Any,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            return current
        if self._commit_keys.get(session_id) != idempotency_key:
            raise CsvImportStateError("CSV import approval key does not match")
        if current.status is CsvImportStatus.COMMITTED:
            return current
        if current.status is not CsvImportStatus.COMMITTING:
            raise CsvImportStateError("CSV import is not being committed")
        guarded_rows, blocked = _guard_cross_currency_transfers(
            self._rows.get(session_id, []),
            account_matches=current.account_matches,
        )
        guarded_rows, precheck_blocked = apply_ledger_precheck(guarded_rows)
        blocked += precheck_blocked
        if blocked:
            self._rows[session_id] = guarded_rows
            counts = _with_to_review_count(
                {
                    **dict(current.counts),
                    "included": sum(
                        row.decision == "include" for row in guarded_rows
                    ),
                    "issues": sum(
                        _row_has_non_duplicate_issue(row) for row in guarded_rows
                    ),
                },
                guarded_rows,
                account_matches=current.account_matches,
            )
            mapping = _mapping_with_row_review_question(current.mapping)
            updated = replace(
                current,
                status=CsvImportStatus.NEEDS_INPUT,
                counts=counts,
                mapping=mapping,
                progress=replace(
                    current.progress,
                    stage=CsvImportStatus.NEEDS_INPUT.value,
                    completed=4,
                    total=4,
                ),
                task_id=None,
                last_error=None,
                allowed_actions=_analysis_actions(
                    status=CsvImportStatus.NEEDS_INPUT,
                    included=counts["included"],
                ),
            )
            self._sessions[session_id] = updated
            self._commit_keys.pop(session_id, None)
            return updated
        rows = list(guarded_rows)
        self._rows[session_id] = rows
        already_committed = sum(
            1
            for row in rows
            if row.decision == "include" and row.transaction_id is not None
        )
        pending_count = sum(
            1
            for row in rows
            if row.decision == "include" and row.transaction_id is None
        )
        total = max(1, already_committed + pending_count)
        current = replace(
            current,
            progress=replace(
                current.progress,
                stage="committing",
                completed=already_committed,
                total=total,
            ),
        )
        self._sessions[session_id] = current
        committed = already_committed
        failed = 0
        next_rows = []
        for row in rows:
            if row.decision != "include" or row.transaction_id is not None:
                next_rows.append(row)
                continue
            try:
                result = await transaction_writer.create_transaction(
                    _transaction_payload(session_id, row)
                )
                if not isinstance(result.get("transaction"), dict):
                    raise ValueError(
                        str(result.get("message") or "Ledger rejected this row")
                    )
                transaction_id = UUID(str(result["transaction"]["id"]))
            except Exception as exc:  # noqa: BLE001 — isolate per-row failures
                # One bad row must not fail the whole import: keep posting the
                # rest, then hand the failures back to review for a re-fix.
                # The row stays included — the ledger_rejected issue alone
                # puts it back into "to review" and blocks the next approve.
                next_rows.append(
                    replace(
                        row,
                        issues=(
                            *_without_ledger_rejected(row.issues),
                            ledger_rejected_issue(str(exc)),
                        ),
                    )
                )
                failed += 1
                continue
            next_rows.append(replace(row, transaction_id=transaction_id))
            committed += 1
            current = replace(
                current,
                progress=replace(
                    current.progress,
                    stage="committing",
                    completed=committed,
                    total=total,
                ),
            )
            self._sessions[session_id] = current
        self._rows[session_id] = next_rows
        counts = dict(current.counts)
        counts["committed"] = committed
        if failed:
            counts = _with_to_review_count(
                {
                    **counts,
                    "included": sum(
                        row.decision == "include" for row in next_rows
                    ),
                    "issues": sum(
                        _row_has_non_duplicate_issue(row) for row in next_rows
                    ),
                },
                next_rows,
                account_matches=current.account_matches,
            )
            updated = replace(
                current,
                status=CsvImportStatus.NEEDS_INPUT,
                counts=counts,
                mapping=_mapping_with_row_review_question(current.mapping),
                progress=replace(
                    current.progress,
                    stage=CsvImportStatus.NEEDS_INPUT.value,
                    completed=4,
                    total=4,
                ),
                task_id=None,
                last_error=None,
                allowed_actions=_analysis_actions(
                    status=CsvImportStatus.NEEDS_INPUT,
                    included=int(counts["included"]),
                ),
            )
            self._sessions[session_id] = updated
            self._commit_keys.pop(session_id, None)
            return updated
        updated = replace(
            current,
            status=CsvImportStatus.COMMITTED,
            counts=counts,
            progress=replace(
                current.progress,
                stage="committed",
                completed=committed,
                total=total,
            ),
            allowed_actions=("view", "delete_raw_data"),
        )
        self._sessions[session_id] = updated
        if current.schema_fingerprint:
            self._learned_mappings[
                (
                    current.owner_user_id,
                    current.ledger_id,
                    current.schema_fingerprint,
                )
            ] = dict(current.mapping)
        return updated

    async def get_raw_bytes(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bytes | None:
        session = await self.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        return self._blobs.get(session_id) if session is not None else None

    async def get_learned_mapping(
        self,
        *,
        owner_user_id: str,
        ledger_id: UUID,
        schema_fingerprint: str,
    ) -> dict | None:
        value = self._learned_mappings.get(
            (owner_user_id, ledger_id, schema_fingerprint)
        )
        return dict(value) if value is not None else None

    async def complete_analysis(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        profile: CsvProfile,
        schema_fingerprint: str,
        mapping: dict,
        status: CsvImportStatus,
        rows: tuple[CsvImportRow, ...] | None = None,
        account_matches: tuple[dict, ...] = (),
        category_matches: tuple[dict, ...] = (),
    ) -> CsvImportSession:
        current = self._sessions[session_id]
        if current.owner_user_id != owner_user_id:
            raise KeyError(session_id)
        if (
            current.version != version
            or current.status not in _ANALYSIS_IN_PROGRESS_STATUSES
        ):
            return current
        staged_rows: list[CsvImportRow] = list(rows or ())
        if rows is None:
            for index, parsed_row in enumerate(profile.rows, start=1):
                staged_rows.append(
                    CsvImportRow(
                        id=UUID(int=index),
                        row_number=index,
                        raw_data=dict(
                            zip(profile.headers, parsed_row.values, strict=False)
                        ),
                        normalized_data={},
                        confidence=None,
                        decision="include",
                        issues=(),
                        duplicate=None,
                        relationship=None,
                        fingerprint=None,
                        transaction_id=None,
                    )
                )
        self._rows[session_id] = staged_rows
        included = sum(row.decision == "include" for row in staged_rows)
        excluded = sum(row.decision == "exclude" for row in staged_rows)
        duplicates = sum(row.duplicate is not None for row in staged_rows)
        issues = sum(_row_has_non_duplicate_issue(row) for row in staged_rows)
        updated = replace(
            current,
            status=status,
            schema_fingerprint=schema_fingerprint,
            encoding=profile.encoding,
            delimiter=profile.delimiter,
            header_row=profile.header_row_index,
            mapping=mapping,
            counts=_with_to_review_count(
                {
                    "total": profile.row_count,
                    "included": included,
                    "excluded": excluded,
                    "duplicates": duplicates,
                    "issues": issues,
                },
                staged_rows,
                account_matches=account_matches,
            ),
            account_matches=account_matches,
            category_matches=category_matches,
            progress=replace(
                current.progress, stage=status.value, completed=4, total=4
            ),
            allowed_actions=_analysis_actions(
                status=status,
                included=included,
            ),
        )
        self._sessions[session_id] = updated
        return updated

    async def list_rows(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        page: int,
        page_size: int,
        decision: str | None = None,
        attention: str | None = None,
        transaction_type: str | None = None,
        confidence: str | None = None,
        account_id: UUID | None = None,
        category_id: UUID | None = None,
    ) -> CsvImportRowPage | None:
        session = await self.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if session is None:
            return None
        rows = self._rows.get(session_id, [])
        if attention == "incomplete":
            rows = [
                row
                for row in rows
                if row_needs_status_review(
                    row, account_matches=session.account_matches
                )
            ]
        elif decision is not None:
            rows = [row for row in rows if row.decision == decision]
        if confidence is not None:
            rows = [
                row for row in rows if _confidence_matches(row.confidence, confidence)
            ]
        if account_id is not None:
            rows = [
                row
                for row in rows
                if str((row.normalized_data.get("account") or {}).get("id"))
                == str(account_id)
            ]
        if category_id is not None:
            rows = [
                row
                for row in rows
                if str((row.normalized_data.get("category") or {}).get("id"))
                == str(category_id)
            ]
        transaction_type_counts = _transaction_type_counts(rows)
        if transaction_type is not None:
            rows = [
                row for row in rows if _row_transaction_type(row) == transaction_type
            ]
        total = len(rows)
        start = (page - 1) * page_size
        page_rows = rows[start : start + page_size]
        matches = tuple(session.account_matches)
        return CsvImportRowPage(
            items=tuple(
                _present_row(row, account_matches=matches) for row in page_rows
            ),
            page=page,
            page_size=page_size,
            total=total,
            pages=max(1, (total + page_size - 1) // page_size),
            transaction_type_counts=transaction_type_counts,
        )

    async def get_rows_by_numbers(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_numbers: set[int],
    ) -> dict[int, CsvImportRow]:
        session = await self.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if session is None:
            raise CsvImportNotFoundError(session_id)
        matches = tuple(session.account_matches)
        return {
            row.row_number: _present_row(row, account_matches=matches)
            for row in self._rows.get(session_id, [])
            if row.row_number in row_numbers
        }

    async def record_post_commit_proposals(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        proposal_groups: list[dict],
        warnings: list[str],
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        mapping = dict(current.mapping)
        mapping["proposal_groups"] = [dict(value) for value in proposal_groups]
        mapping["proposal_generation_warnings"] = list(warnings)
        updated = replace(current, mapping=mapping)
        self._sessions[session_id] = updated
        return updated

    async def delete_raw_data(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bool:
        session = await self.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if session is None:
            return False
        self._blobs.pop(session_id, None)
        self._rows[session_id] = [
            replace(row, raw_data={}) for row in self._rows.get(session_id, [])
        ]
        return True

    async def delete_session(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bool:
        session = await self.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if session is None:
            return False
        self._sessions.pop(session_id, None)
        self._blobs.pop(session_id, None)
        self._rows.pop(session_id, None)
        return True

    async def mark_failed(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        operation: str,
        error: str,
    ) -> CsvImportSession:
        current = self._sessions[session_id]
        if current.owner_user_id != owner_user_id:
            raise KeyError(session_id)
        if (
            current.version != version
            or current.status not in _in_progress_statuses_for_operation(operation)
        ):
            return current
        updated = replace(
            current,
            status=CsvImportStatus.FAILED,
            task_id=None,
            progress=replace(
                current.progress,
                stage=CsvImportStatus.FAILED.value,
            ),
            last_error=error,
            allowed_actions=("retry", "delete_raw_data"),
            updated_at=datetime.now(tz=current.updated_at.tzinfo),
        )
        self._sessions[session_id] = updated
        return updated

    async def fail_stale_in_progress(self, *, stale_before: datetime) -> int:
        recovered = 0
        for session_id, current in tuple(self._sessions.items()):
            if (
                current.status not in _IN_PROGRESS_STATUSES
                or current.updated_at > stale_before
            ):
                continue
            self._sessions[session_id] = replace(
                current,
                status=CsvImportStatus.FAILED,
                version=current.version + 1,
                task_id=None,
                progress=replace(
                    current.progress,
                    stage=CsvImportStatus.FAILED.value,
                ),
                last_error=_STALE_PROCESSING_ERROR,
                allowed_actions=("retry", "delete_raw_data"),
                updated_at=datetime.now(tz=current.updated_at.tzinfo),
            )
            recovered += 1
        return recovered

    async def purge_expired_raw_data(self, *, now: datetime) -> int:
        expired_ids = [
            session_id
            for session_id, session in self._sessions.items()
            if session.raw_expires_at <= now and session_id in self._blobs
        ]
        for session_id in expired_ids:
            self._blobs.pop(session_id, None)
        return len(expired_ids)

    async def apply_row_decisions(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        decisions: dict[UUID, str],
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        known_ids = {row.id for row in rows}
        if not decisions.keys() <= known_ids:
            raise CsvImportNotFoundError("CSV import row not found")
        updated_rows = [
            replace(row, decision=decisions.get(row.id, row.decision)) for row in rows
        ]
        self._rows[session_id] = updated_rows
        updated = _apply_review_session_state(current, updated_rows)
        self._sessions[session_id] = updated
        return updated

    async def update_row_description(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        description: str,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        if not any(row.id == row_id for row in rows):
            raise CsvImportNotFoundError("CSV import row not found")
        self._rows[session_id] = [
            replace(
                row,
                normalized_data={
                    **row.normalized_data,
                    "description": description,
                },
            )
            if row.id == row_id
            else row
            for row in rows
        ]
        updated = replace(
            current,
            version=current.version + 1,
            updated_at=datetime.now(tz=current.updated_at.tzinfo),
        )
        self._sessions[session_id] = updated
        return updated

    async def update_row_currency(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        currency: str,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        target = next((row for row in rows if row.id == row_id), None)
        if target is None:
            raise CsvImportNotFoundError("CSV import row not found")
        # Confirming a session-level currency guess resolves every row that
        # inherited the same unconfirmed default, not just the edited row.
        propagate = _needs_currency_confirmation(target.issues)
        next_rows = [
            reconcile_row_issues(
                replace(
                    row,
                    normalized_data={
                        **row.normalized_data,
                        "currency": currency,
                        "currency_confirmed": True,
                    },
                ),
                account_matches=current.account_matches,
            )
            if row.id == row_id
            or (propagate and _needs_currency_confirmation(row.issues))
            else row
            for row in rows
        ]
        self._rows[session_id] = next_rows
        mapping = dict(current.mapping)
        if propagate:
            mapping["default_currency"] = currency
            mapping.pop("currency_requires_confirmation", None)
        updated = _apply_review_session_state(
            replace(current, mapping=mapping), next_rows
        )
        self._sessions[session_id] = updated
        return updated

    async def update_row_settlement(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        settled_amount: float,
        settled_currency: str,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        if not any(row.id == row_id for row in rows):
            raise CsvImportNotFoundError("CSV import row not found")
        next_rows = [
            reconcile_row_issues(
                replace(
                    row,
                    normalized_data={
                        **row.normalized_data,
                        "settled_amount": settled_amount,
                        "settled_currency": settled_currency,
                        "settlement_confirmed": True,
                    },
                ),
                account_matches=current.account_matches,
            )
            if row.id == row_id
            else row
            for row in rows
        ]
        self._rows[session_id] = next_rows
        updated = _apply_review_session_state(current, next_rows)
        self._sessions[session_id] = updated
        return updated

    async def update_row_transaction_type(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        transaction_type: str,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        if not any(row.id == row_id for row in rows):
            raise CsvImportNotFoundError("CSV import row not found")
        next_rows = [
            reconcile_row_issues(
                replace(
                    row,
                    normalized_data=_normalized_data_with_transaction_type(
                        row.normalized_data, transaction_type
                    ),
                ),
                account_matches=current.account_matches,
            )
            if row.id == row_id
            else row
            for row in rows
        ]
        self._rows[session_id] = next_rows
        updated = _apply_review_session_state(current, next_rows)
        self._sessions[session_id] = updated
        return updated

    async def apply_duplicate_decisions(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: set[UUID],
        decision: str,
        match_transaction_id: str | None = None,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        known_ids = {row.id for row in rows}
        if not row_ids <= known_ids:
            raise CsvImportNotFoundError("CSV import row not found")
        next_rows: list[CsvImportRow] = []
        for row in rows:
            if row.id not in row_ids:
                next_rows.append(row)
                continue
            duplicate = _duplicate_with_decision(
                row.duplicate,
                decision,
                match_transaction_id=match_transaction_id,
            )
            if duplicate is None:
                next_rows.append(row)
                continue
            updated_row = replace(row, duplicate=duplicate)
            if duplicate.get("decision") == "confirmed_duplicate":
                updated_row = replace(updated_row, decision="exclude")
            next_rows.append(updated_row)
        self._rows[session_id] = next_rows
        updated = _apply_review_session_state(current, next_rows)
        self._sessions[session_id] = updated
        return updated

    async def assign_rows(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: set[UUID],
        field: str,
        entity: dict[str, Any],
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        selected = [row for row in rows if row.id in row_ids]
        if len(selected) != len(row_ids):
            raise CsvImportNotFoundError("CSV import row not found")
        _validate_row_assignment(selected, field=field, entity=entity)
        next_rows = [
            reconcile_row_issues(
                replace(
                    row,
                    normalized_data={
                        **row.normalized_data,
                        field: dict(entity),
                    },
                ),
                account_matches=current.account_matches,
            )
            if row.id in row_ids
            else row
            for row in rows
        ]
        self._rows[session_id] = next_rows
        updated = _apply_review_session_state(current, next_rows)
        self._sessions[session_id] = updated
        return updated

    def _editable_session(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in _ANALYSIS_IN_PROGRESS_STATUSES:
            raise CsvImportStateError("CSV import is still being analyzed")
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        return current

    def _rewrite_rows(
        self,
        session_id: UUID,
        *,
        account_resolutions: dict[str, dict[str, Any]],
        category_resolutions: dict[str, dict[str, Any]],
    ) -> None:
        rewritten = []
        for row in self._rows.get(session_id, []):
            normalized_data = _rewrite_row_entity_references(
                row.normalized_data,
                account_resolutions=account_resolutions,
                category_resolutions=category_resolutions,
            )
            rewritten.append(
                row
                if normalized_data is None
                else replace(row, normalized_data=normalized_data)
            )
        self._rows[session_id] = rewritten

    async def confirm_accounts(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        assignments: list[dict[str, Any]],
    ) -> CsvImportSession:
        current = self._editable_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
        )
        resolutions: dict[str, dict[str, Any]] = {}
        for assignment in assignments:
            _validate_confirmed_account_assignment(assignment)
            entity_id = assignment.get("entity_id")
            name = str(
                assignment.get("name") or assignment.get("source_value") or ""
            ).strip()
            resolution = {
                "id": str(entity_id) if entity_id else str(uuid.uuid4()),
                "name": name,
            }
            for key in _resolution_keys(assignment, include_name=True):
                resolutions[key] = resolution
        account_matches = _apply_match_resolutions(
            current.account_matches, resolutions
        )
        self._rewrite_rows(
            session_id,
            account_resolutions=resolutions,
            category_resolutions={},
        )
        next_rows = [
            reconcile_row_issues(row, account_matches=tuple(account_matches))
            for row in self._rows.get(session_id, [])
        ]
        self._rows[session_id] = next_rows
        updated = _apply_review_session_state(
            replace(
                current,
                account_matches=tuple(account_matches),
                entity_setup=_confirmed_entity_setup(
                    current.entity_setup,
                    accounts_confirmed_at=datetime.now(timezone.utc).isoformat(),
                ),
            ),
            next_rows,
        )
        self._sessions[session_id] = updated
        return updated

    async def confirm_categories(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        source: str,
        strategy_id: str | None,
        tree: list[dict[str, Any]],
    ) -> CsvImportSession:
        current = self._editable_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
        )
        if not current.entity_setup.get("accounts_confirmed_at"):
            raise CsvImportStateError(
                "Confirm accounts before confirming categories"
            )
        resolutions: dict[str, dict[str, Any]] = {}

        def walk(nodes: list[dict[str, Any]], parent_path: tuple[str, ...]) -> None:
            for node in nodes:
                name = str(node.get("name") or "").strip()
                if not name:
                    raise CsvImportStateError("Confirmed category name is empty")
                entity_id = node.get("entity_id")
                path = (*parent_path, name)
                resolution = {
                    "id": str(entity_id) if entity_id else str(uuid.uuid4()),
                    "name": name,
                    "path": list(path),
                }
                for source_value in node.get("source_values") or []:
                    text = str(source_value).strip().casefold()
                    if text:
                        resolutions[f"sv:{text}"] = resolution
                walk(list(node.get("children") or []), path)

        walk(tree, ())
        category_matches = _apply_match_resolutions(
            current.category_matches, resolutions
        )
        self._rewrite_rows(
            session_id,
            account_resolutions={},
            category_resolutions=resolutions,
        )
        next_rows = [
            reconcile_row_issues(row, account_matches=current.account_matches)
            for row in self._rows.get(session_id, [])
        ]
        self._rows[session_id] = next_rows
        updated = _apply_review_session_state(
            replace(
                current,
                category_matches=tuple(category_matches),
                entity_setup=_confirmed_entity_setup(
                    current.entity_setup,
                    categories_confirmed_at=datetime.now(timezone.utc).isoformat(),
                    category_source=source,
                    strategy_id=strategy_id,
                ),
            ),
            next_rows,
        )
        self._sessions[session_id] = updated
        return updated

    async def update_mapping(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        mapping: dict,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        updated = replace(
            current,
            status=CsvImportStatus.NEEDS_INPUT,
            version=current.version + 1,
            mapping=dict(mapping),
            progress=replace(
                current.progress,
                stage=CsvImportStatus.NEEDS_INPUT.value,
            ),
            allowed_actions=("view", "reanalyze", "delete_raw_data"),
        )
        self._sessions[session_id] = updated
        return updated

    async def queue_analysis(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in _ANALYSIS_IN_PROGRESS_STATUSES:
            raise CsvImportStateError("CSV import is already being analyzed")
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("Committed CSV imports cannot be reanalyzed")
        updated = replace(
            current,
            status=CsvImportStatus.QUEUED,
            version=current.version + 1,
            task_id=None,
            progress=replace(current.progress, stage="queued", completed=0, total=4),
            last_error=None,
            allowed_actions=("view", "delete_raw_data"),
        )
        self._sessions[session_id] = updated
        return updated


class PostgresCsvImportStore:
    """Owner-scoped PostgreSQL persistence used by API and Celery workers."""

    @staticmethod
    def _to_domain(row: CsvImportSessionModel) -> CsvImportSession:
        from vestry.imports.contracts import CsvImportProgress, CsvImportStatus

        return CsvImportSession(
            id=row.id,
            owner_user_id=row.owner_user_id,
            ledger_id=row.ledger_id,
            status=CsvImportStatus(row.status),
            filename=row.filename,
            content_type=row.content_type,
            file_size_bytes=row.file_size_bytes,
            file_sha256=row.file_sha256,
            schema_fingerprint=row.schema_fingerprint,
            encoding=row.encoding,
            delimiter=row.delimiter,
            header_row=row.header_row,
            version=row.version,
            progress=CsvImportProgress(
                stage=row.progress_stage,
                completed=row.progress_completed,
                total=row.progress_total,
            ),
            task_id=row.task_id,
            counts={str(key): int(value) for key, value in row.counts.items()},
            mapping=dict(row.mapping),
            account_matches=tuple(row.account_matches),
            category_matches=tuple(row.category_matches),
            allowed_actions=tuple(str(value) for value in row.allowed_actions),
            last_error=row.last_error,
            raw_expires_at=row.raw_expires_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
            entity_setup=dict(row.entity_setup or {}),
        )

    async def create_session(
        self,
        session: CsvImportSession,
        *,
        raw_bytes: bytes,
    ) -> CsvImportSession:
        async with session_scope() as db:
            row = CsvImportSessionModel(
                id=session.id,
                owner_user_id=session.owner_user_id,
                ledger_id=session.ledger_id,
                status=session.status.value,
                filename=session.filename,
                content_type=session.content_type,
                file_size_bytes=session.file_size_bytes,
                file_sha256=session.file_sha256,
                mapping=session.mapping,
                source_profile={},
                counts=session.counts,
                account_matches=list(session.account_matches),
                category_matches=list(session.category_matches),
                entity_setup=dict(session.entity_setup),
                allowed_actions=list(session.allowed_actions),
                progress_stage=session.progress.stage,
                progress_completed=session.progress.completed,
                progress_total=session.progress.total,
                task_id=session.task_id,
                version=session.version,
                last_error=session.last_error,
                raw_expires_at=session.raw_expires_at,
                created_at=session.created_at,
                updated_at=session.updated_at,
            )
            db.add(row)
            await db.flush()
            db.add(CsvImportBlobModel(session_id=session.id, payload=raw_bytes))
            await db.flush()
            return self._to_domain(row)

    async def set_task_id(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        operation: str,
        task_id: str,
    ) -> CsvImportSession:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise KeyError(session_id)
            if (
                row.version != version
                or CsvImportStatus(row.status)
                not in _in_progress_statuses_for_operation(operation)
            ):
                return self._to_domain(row)
            row.task_id = task_id
            await db.flush()
            await db.refresh(row)
            return self._to_domain(row)

    async def get_session(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> CsvImportSession | None:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel).where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            return self._to_domain(row) if row is not None else None

    async def list_sessions(
        self,
        *,
        owner_user_id: str,
        limit: int,
    ) -> tuple[CsvImportSession, ...]:
        async with session_scope() as db:
            rows = (
                (
                    await db.execute(
                        select(CsvImportSessionModel)
                        .where(CsvImportSessionModel.owner_user_id == owner_user_id)
                        .order_by(
                            CsvImportSessionModel.updated_at.desc(),
                            CsvImportSessionModel.created_at.desc(),
                            CsvImportSessionModel.id.desc(),
                        )
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
            return tuple(self._to_domain(row) for row in rows)

    async def get_raw_bytes(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bytes | None:
        async with session_scope() as db:
            payload = await db.scalar(
                select(CsvImportBlobModel.payload)
                .join(
                    CsvImportSessionModel,
                    CsvImportSessionModel.id == CsvImportBlobModel.session_id,
                )
                .where(
                    CsvImportBlobModel.session_id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            return bytes(payload) if payload is not None else None

    async def get_learned_mapping(
        self,
        *,
        owner_user_id: str,
        ledger_id: UUID,
        schema_fingerprint: str,
    ) -> dict | None:
        async with session_scope() as db:
            mapping = await db.scalar(
                select(CsvImportProfileModel.mapping).where(
                    CsvImportProfileModel.owner_user_id == owner_user_id,
                    CsvImportProfileModel.ledger_id == ledger_id,
                    CsvImportProfileModel.schema_fingerprint == schema_fingerprint,
                )
            )
            return dict(mapping) if mapping is not None else None

    async def complete_analysis(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        profile: CsvProfile,
        schema_fingerprint: str,
        mapping: dict,
        status: CsvImportStatus,
        rows: tuple[CsvImportRow, ...] | None = None,
        account_matches: tuple[dict, ...] = (),
        category_matches: tuple[dict, ...] = (),
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise KeyError(session_id)
            if (
                session_row.version != version
                or CsvImportStatus(session_row.status)
                not in _ANALYSIS_IN_PROGRESS_STATUSES
            ):
                return self._to_domain(session_row)

            await db.execute(
                delete(CsvImportRowModel).where(
                    CsvImportRowModel.session_id == session_id
                )
            )
            staged_rows = rows
            if staged_rows is None:
                staged_rows = tuple(
                    CsvImportRow(
                        id=UUID(int=index),
                        row_number=index,
                        raw_data=dict(
                            zip(profile.headers, parsed.values, strict=False)
                        ),
                        normalized_data={},
                        confidence=None,
                        decision="include",
                        issues=(),
                        duplicate=None,
                        relationship=None,
                        fingerprint=None,
                        transaction_id=None,
                    )
                    for index, parsed in enumerate(profile.rows, start=1)
                )
            for offset in range(0, len(staged_rows), 1000):
                batch = staged_rows[offset : offset + 1000]
                db.add_all(
                    [
                        CsvImportRowModel(
                            id=staged.id,
                            session_id=session_id,
                            row_number=staged.row_number,
                            raw_data=staged.raw_data,
                            normalized_data=staged.normalized_data,
                            confidence=staged.confidence,
                            decision=staged.decision,
                            issues=list(staged.issues),
                            duplicate=staged.duplicate,
                            relationship=staged.relationship,
                            fingerprint=staged.fingerprint,
                        )
                        for staged in batch
                    ]
                )
                await db.flush()

            session_row.status = status.value
            session_row.schema_fingerprint = schema_fingerprint
            session_row.encoding = profile.encoding
            session_row.delimiter = profile.delimiter
            session_row.header_row = profile.header_row_index
            session_row.mapping = mapping
            session_row.account_matches = list(account_matches)
            session_row.category_matches = list(category_matches)
            session_row.source_profile = _serialize_profile(profile)
            session_row.counts = _with_to_review_count(
                {
                    "total": profile.row_count,
                    "included": sum(row.decision == "include" for row in staged_rows),
                    "excluded": sum(row.decision == "exclude" for row in staged_rows),
                    "duplicates": sum(row.duplicate is not None for row in staged_rows),
                    "issues": sum(
                        _row_has_non_duplicate_issue(row) for row in staged_rows
                    ),
                },
                staged_rows,
                account_matches=account_matches,
            )
            session_row.progress_stage = status.value
            session_row.progress_completed = 4
            session_row.progress_total = 4
            session_row.allowed_actions = list(
                _analysis_actions(
                    status=status,
                    included=int(session_row.counts["included"]),
                )
            )
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def list_rows(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        page: int,
        page_size: int,
        decision: str | None = None,
        attention: str | None = None,
        transaction_type: str | None = None,
        confidence: str | None = None,
        account_id: UUID | None = None,
        category_id: UUID | None = None,
    ) -> CsvImportRowPage | None:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel).where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            if session_row is None:
                return None
            account_matches = tuple(session_row.account_matches or [])
            filters = [CsvImportRowModel.session_id == session_id]
            if attention != "incomplete" and decision is not None:
                if decision == "include":
                    # Legacy sessions persisted "pending" (normalized to
                    # include at read time) — keep those rows visible.
                    filters.append(
                        CsvImportRowModel.decision.in_(["include", "pending"])
                    )
                else:
                    filters.append(CsvImportRowModel.decision == decision)
            if confidence == "high":
                filters.append(
                    CsvImportRowModel.confidence >= _HIGH_CONFIDENCE_THRESHOLD
                )
            elif confidence == "medium":
                filters.extend(
                    (
                        CsvImportRowModel.confidence >= _MEDIUM_CONFIDENCE_THRESHOLD,
                        CsvImportRowModel.confidence < _HIGH_CONFIDENCE_THRESHOLD,
                    )
                )
            elif confidence == "low":
                filters.append(
                    (CsvImportRowModel.confidence < _MEDIUM_CONFIDENCE_THRESHOLD)
                    | CsvImportRowModel.confidence.is_(None)
                )
            if account_id is not None:
                filters.append(
                    CsvImportRowModel.normalized_data["account"]["id"].astext
                    == str(account_id)
                )
            if category_id is not None:
                filters.append(
                    CsvImportRowModel.normalized_data["category"]["id"].astext
                    == str(category_id)
                )
            transaction_type_expression = func.coalesce(
                CsvImportRowModel.normalized_data["transaction_type"].astext,
                "expense",
            )

            if attention == "incomplete":
                # Readiness is JSON-shaped; filter in Python then paginate.
                candidate_rows = (
                    (
                        await db.execute(
                            select(CsvImportRowModel)
                            .where(*filters)
                            .order_by(CsvImportRowModel.row_number.asc())
                        )
                    )
                    .scalars()
                    .all()
                )
                domain_rows = [
                    row
                    for row in (
                        _present_row(
                            _row_to_domain(model), account_matches=account_matches
                        )
                        for model in candidate_rows
                    )
                    if row_needs_status_review(row, account_matches=account_matches)
                ]
                transaction_type_counts = _transaction_type_counts(domain_rows)
                if transaction_type is not None:
                    domain_rows = [
                        row
                        for row in domain_rows
                        if _row_transaction_type(row) == transaction_type
                    ]
                total = len(domain_rows)
                start = (page - 1) * page_size
                page_items = domain_rows[start : start + page_size]
                return CsvImportRowPage(
                    items=tuple(page_items),
                    page=page,
                    page_size=page_size,
                    total=total,
                    pages=max(1, (total + page_size - 1) // page_size),
                    transaction_type_counts=transaction_type_counts,
                )

            type_count_rows = (
                await db.execute(
                    select(
                        transaction_type_expression,
                        func.count(CsvImportRowModel.id),
                    )
                    .where(*filters)
                    .group_by(transaction_type_expression)
                )
            ).all()
            transaction_type_counts = dict.fromkeys(_TRANSACTION_TYPES, 0)
            for raw_transaction_type, count in type_count_rows:
                if raw_transaction_type in transaction_type_counts:
                    transaction_type_counts[raw_transaction_type] = int(count)
            if transaction_type is not None:
                filters.append(transaction_type_expression == transaction_type)

            total = int(
                await db.scalar(
                    select(func.count(CsvImportRowModel.id)).where(*filters)
                )
                or 0
            )
            rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel)
                        .where(*filters)
                        .order_by(CsvImportRowModel.row_number.asc())
                        .offset((page - 1) * page_size)
                        .limit(page_size)
                    )
                )
                .scalars()
                .all()
            )
            return CsvImportRowPage(
                items=tuple(
                    _present_row(
                        _row_to_domain(row), account_matches=account_matches
                    )
                    for row in rows
                ),
                page=page,
                page_size=page_size,
                total=total,
                pages=max(1, (total + page_size - 1) // page_size),
                transaction_type_counts=transaction_type_counts,
            )

    async def get_rows_by_numbers(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_numbers: set[int],
    ) -> dict[int, CsvImportRow]:
        if not row_numbers:
            return {}
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel).where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            account_matches = tuple(session_row.account_matches or [])
            rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id,
                            CsvImportRowModel.row_number.in_(row_numbers),
                        )
                    )
                )
                .scalars()
                .all()
            )
            return {
                row.row_number: _present_row(
                    _row_to_domain(row), account_matches=account_matches
                )
                for row in rows
            }

    async def record_post_commit_proposals(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        proposal_groups: list[dict],
        warnings: list[str],
    ) -> CsvImportSession:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError(session_id)
            mapping = dict(row.mapping)
            mapping["proposal_groups"] = [dict(value) for value in proposal_groups]
            mapping["proposal_generation_warnings"] = list(warnings)
            row.mapping = mapping
            await db.flush()
            await db.refresh(row)
            return self._to_domain(row)

    async def delete_raw_data(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bool:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                return False
            await db.execute(
                delete(CsvImportBlobModel).where(
                    CsvImportBlobModel.session_id == session_id
                )
            )
            await db.execute(
                update(CsvImportRowModel)
                .where(CsvImportRowModel.session_id == session_id)
                .values(raw_data=None)
            )
            session_row.source_profile = _redact_source_profile(
                session_row.source_profile
            )
            return True

    async def delete_session(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bool:
        async with session_scope() as db:
            result = await db.execute(
                delete(CsvImportSessionModel).where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            return bool(result.rowcount)

    async def mark_failed(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        operation: str,
        error: str,
    ) -> CsvImportSession:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise KeyError(session_id)
            if (
                row.version != version
                or CsvImportStatus(row.status)
                not in _in_progress_statuses_for_operation(operation)
            ):
                return self._to_domain(row)
            row.status = CsvImportStatus.FAILED.value
            row.task_id = None
            row.progress_stage = CsvImportStatus.FAILED.value
            row.last_error = error
            row.allowed_actions = ["retry", "delete_raw_data"]
            await db.flush()
            await db.refresh(row)
            return self._to_domain(row)

    async def fail_stale_in_progress(self, *, stale_before: datetime) -> int:
        async with session_scope() as db:
            result = await db.execute(
                update(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.status.in_(
                        status.value for status in _IN_PROGRESS_STATUSES
                    ),
                    CsvImportSessionModel.updated_at <= stale_before,
                )
                .values(
                    status=CsvImportStatus.FAILED.value,
                    version=CsvImportSessionModel.version + 1,
                    task_id=None,
                    progress_stage=CsvImportStatus.FAILED.value,
                    last_error=_STALE_PROCESSING_ERROR,
                    allowed_actions=["retry", "delete_raw_data"],
                    updated_at=func.now(),
                )
            )
            return int(result.rowcount or 0)

    async def purge_expired_raw_data(self, *, now: datetime) -> int:
        async with session_scope() as db:
            expired_sessions = list(
                (
                    await db.execute(
                        select(CsvImportSessionModel).where(
                            CsvImportSessionModel.raw_expires_at <= now
                        )
                    )
                )
                .scalars()
                .all()
            )
            if not expired_sessions:
                return 0
            expired_ids = [row.id for row in expired_sessions]
            for session_row in expired_sessions:
                session_row.source_profile = _redact_source_profile(
                    session_row.source_profile
                )
            result = await db.execute(
                delete(CsvImportBlobModel).where(
                    CsvImportBlobModel.session_id.in_(expired_ids)
                )
            )
            await db.execute(
                update(CsvImportRowModel)
                .where(CsvImportRowModel.session_id.in_(expired_ids))
                .values(raw_data=None)
            )
            return int(result.rowcount or 0)

    async def apply_row_decisions(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        decisions: dict[UUID, str],
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            if session_row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id,
                            CsvImportRowModel.id.in_(decisions),
                        )
                    )
                )
                .scalars()
                .all()
            )
            if len(rows) != len(decisions):
                raise CsvImportNotFoundError("CSV import row not found")
            for row in rows:
                row.decision = decisions[row.id]
            await db.flush()
            all_rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            _set_session_to_review_count(session_row, all_rows)
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def update_row_description(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        description: str,
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            if session_row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            row = await db.scalar(
                select(CsvImportRowModel)
                .where(
                    CsvImportRowModel.session_id == session_id,
                    CsvImportRowModel.id == row_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError("CSV import row not found")
            row.normalized_data = {
                **row.normalized_data,
                "description": description,
            }
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def update_row_currency(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        currency: str,
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            if session_row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            row = await db.scalar(
                select(CsvImportRowModel)
                .where(
                    CsvImportRowModel.session_id == session_id,
                    CsvImportRowModel.id == row_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError("CSV import row not found")
            # Confirming a session-level currency guess resolves every row
            # that inherited the same unconfirmed default, not just this row.
            propagate = _needs_currency_confirmation(tuple(row.issues or []))
            account_matches = tuple(session_row.account_matches or [])
            row.normalized_data = {
                **row.normalized_data,
                "currency": currency,
                "currency_confirmed": True,
            }
            _reconcile_row_model(row, account_matches=account_matches)
            if propagate:
                siblings = (
                    await db.scalars(
                        select(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.session_id == session_id,
                            CsvImportRowModel.id != row_id,
                        )
                        .with_for_update()
                    )
                ).all()
                for sibling in siblings:
                    issues = tuple(sibling.issues or [])
                    if not _needs_currency_confirmation(issues):
                        continue
                    sibling.normalized_data = {
                        **sibling.normalized_data,
                        "currency": currency,
                        "currency_confirmed": True,
                    }
                    _reconcile_row_model(sibling, account_matches=account_matches)
                mapping = dict(session_row.mapping or {})
                mapping["default_currency"] = currency
                mapping.pop("currency_requires_confirmation", None)
                session_row.mapping = mapping
            all_rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            _set_session_to_review_count(session_row, all_rows)
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def update_row_settlement(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        settled_amount: float,
        settled_currency: str,
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            if session_row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            row = await db.scalar(
                select(CsvImportRowModel)
                .where(
                    CsvImportRowModel.session_id == session_id,
                    CsvImportRowModel.id == row_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError("CSV import row not found")
            row.normalized_data = {
                **row.normalized_data,
                "settled_amount": settled_amount,
                "settled_currency": settled_currency,
                "settlement_confirmed": True,
            }
            _reconcile_row_model(
                row, account_matches=tuple(session_row.account_matches or [])
            )
            all_rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            _set_session_to_review_count(session_row, all_rows)
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def update_row_transaction_type(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        transaction_type: str,
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            if session_row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            row = await db.scalar(
                select(CsvImportRowModel)
                .where(
                    CsvImportRowModel.session_id == session_id,
                    CsvImportRowModel.id == row_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError("CSV import row not found")
            row.normalized_data = _normalized_data_with_transaction_type(
                row.normalized_data, transaction_type
            )
            _reconcile_row_model(
                row, account_matches=tuple(session_row.account_matches or [])
            )
            all_rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            _set_session_to_review_count(session_row, all_rows)
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def apply_duplicate_decisions(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: set[UUID],
        decision: str,
        match_transaction_id: str | None = None,
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            if session_row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.session_id == session_id,
                            CsvImportRowModel.id.in_(row_ids),
                        )
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            if len(rows) != len(row_ids):
                raise CsvImportNotFoundError("CSV import row not found")
            for row in rows:
                duplicate = _duplicate_with_decision(
                    row.duplicate,
                    decision,
                    match_transaction_id=match_transaction_id,
                )
                if duplicate is None:
                    continue
                row.duplicate = duplicate
                if duplicate.get("decision") == "confirmed_duplicate":
                    row.decision = "exclude"
            await db.flush()
            decision_counts = dict(
                (
                    await db.execute(
                        select(
                            CsvImportRowModel.decision,
                            func.count(CsvImportRowModel.id),
                        )
                        .where(CsvImportRowModel.session_id == session_id)
                        .group_by(CsvImportRowModel.decision)
                    )
                ).all()
            )
            all_rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            session_row.counts = {
                **dict(session_row.counts),
                "included": int(decision_counts.get("include", 0)),
                "excluded": int(decision_counts.get("exclude", 0)),
            }
            _set_session_to_review_count(session_row, all_rows)
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def assign_rows(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: set[UUID],
        field: str,
        entity: dict[str, Any],
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            if session_row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.session_id == session_id,
                            CsvImportRowModel.id.in_(row_ids),
                        )
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            if len(rows) != len(row_ids):
                raise CsvImportNotFoundError("CSV import row not found")
            domain_rows = [_row_to_domain(row) for row in rows]
            _validate_row_assignment(domain_rows, field=field, entity=entity)
            account_matches = tuple(session_row.account_matches or [])
            for row in rows:
                row.normalized_data = {
                    **row.normalized_data,
                    field: dict(entity),
                }
                _reconcile_row_model(row, account_matches=account_matches)
            all_rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            _set_session_to_review_count(session_row, all_rows)
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    @staticmethod
    async def _editable_session_row(
        db: Any,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> CsvImportSessionModel:
        session_row = await db.scalar(
            select(CsvImportSessionModel)
            .where(
                CsvImportSessionModel.id == session_id,
                CsvImportSessionModel.owner_user_id == owner_user_id,
            )
            .with_for_update()
        )
        if session_row is None:
            raise CsvImportNotFoundError(session_id)
        if session_row.version != version:
            raise CsvImportVersionConflictError(session_row.version)
        if CsvImportStatus(session_row.status) in _ANALYSIS_IN_PROGRESS_STATUSES:
            raise CsvImportStateError("CSV import is still being analyzed")
        if session_row.status in {
            CsvImportStatus.COMMITTING.value,
            CsvImportStatus.COMMITTED.value,
        }:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        return session_row

    @staticmethod
    async def _rewrite_session_rows(
        db: Any,
        *,
        session_row: CsvImportSessionModel,
        account_resolutions: dict[str, dict[str, Any]],
        category_resolutions: dict[str, dict[str, Any]],
    ) -> None:
        rows = (
            (
                await db.execute(
                    select(CsvImportRowModel)
                    .where(CsvImportRowModel.session_id == session_row.id)
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        account_matches = tuple(session_row.account_matches or [])
        for row in rows:
            normalized_data = _rewrite_row_entity_references(
                row.normalized_data,
                account_resolutions=account_resolutions,
                category_resolutions=category_resolutions,
            )
            if normalized_data is not None:
                row.normalized_data = normalized_data
            _reconcile_row_model(row, account_matches=account_matches)
        _set_session_to_review_count(session_row, rows)

    async def confirm_accounts(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        assignments: list[dict[str, Any]],
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await self._editable_session_row(
                db,
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=version,
            )
            resolutions: dict[str, dict[str, Any]] = {}
            for assignment in assignments:
                _validate_confirmed_account_assignment(assignment)
                account = await _resolve_confirmed_account(
                    db,
                    ledger_id=session_row.ledger_id,
                    assignment=assignment,
                )
                resolution = {"id": str(account.id), "name": account.name}
                for key in _resolution_keys(assignment, include_name=True):
                    resolutions[key] = resolution
            session_row.account_matches = _apply_match_resolutions(
                tuple(session_row.account_matches), resolutions
            )
            await self._rewrite_session_rows(
                db,
                session_row=session_row,
                account_resolutions=resolutions,
                category_resolutions={},
            )
            mapping = dict(session_row.mapping)
            default_proposal = mapping.get("default_account_proposal")
            if isinstance(default_proposal, dict):
                resolved = next(
                    (
                        resolutions[key]
                        for key in _resolution_keys(
                            default_proposal, include_name=True
                        )
                        if key in resolutions
                    ),
                    None,
                )
                if resolved is not None:
                    mapping["default_account_id"] = resolved["id"]
                    default_proposal = dict(default_proposal)
                    default_proposal["entity_id"] = resolved["id"]
                    mapping["default_account_proposal"] = default_proposal
                    session_row.mapping = mapping
            session_row.entity_setup = _confirmed_entity_setup(
                session_row.entity_setup,
                accounts_confirmed_at=datetime.now(timezone.utc).isoformat(),
            )
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def confirm_categories(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        source: str,
        strategy_id: str | None,
        tree: list[dict[str, Any]],
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await self._editable_session_row(
                db,
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=version,
            )
            if not (session_row.entity_setup or {}).get("accounts_confirmed_at"):
                raise CsvImportStateError(
                    "Confirm accounts before confirming categories"
                )
            resolutions: dict[str, dict[str, Any]] = {}
            await _walk_confirmed_category_tree(
                db,
                ledger_id=session_row.ledger_id,
                nodes=tree,
                parent_id=None,
                parent_path=(),
                resolutions=resolutions,
            )
            session_row.category_matches = _apply_match_resolutions(
                tuple(session_row.category_matches), resolutions
            )
            await self._rewrite_session_rows(
                db,
                session_row=session_row,
                account_resolutions={},
                category_resolutions=resolutions,
            )
            session_row.entity_setup = _confirmed_entity_setup(
                session_row.entity_setup,
                categories_confirmed_at=datetime.now(timezone.utc).isoformat(),
                category_source=source,
                strategy_id=strategy_id,
            )
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def update_mapping(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        mapping: dict,
    ) -> CsvImportSession:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError(session_id)
            if row.version != version:
                raise CsvImportVersionConflictError(row.version)
            if CsvImportStatus(row.status) in _ANALYSIS_IN_PROGRESS_STATUSES:
                raise CsvImportStateError("CSV import is already being analyzed")
            if row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            row.mapping = mapping
            row.version += 1
            row.status = CsvImportStatus.NEEDS_INPUT.value
            row.progress_stage = CsvImportStatus.NEEDS_INPUT.value
            row.allowed_actions = ["view", "reanalyze", "delete_raw_data"]
            await db.flush()
            await db.refresh(row)
            return self._to_domain(row)

    async def queue_analysis(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> CsvImportSession:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError(session_id)
            if row.version != version:
                raise CsvImportVersionConflictError(row.version)
            if CsvImportStatus(row.status) in _ANALYSIS_IN_PROGRESS_STATUSES:
                raise CsvImportStateError("CSV import is already being analyzed")
            if row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("Committed CSV imports cannot be reanalyzed")
            row.status = CsvImportStatus.QUEUED.value
            row.version += 1
            row.task_id = None
            row.progress_stage = "queued"
            row.progress_completed = 0
            row.progress_total = 4
            row.last_error = None
            row.allowed_actions = ["view", "delete_raw_data"]
            await db.flush()
            await db.refresh(row)
            return self._to_domain(row)

    async def begin_commit(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        idempotency_key: str,
    ) -> CsvImportCommitClaim:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError(session_id)
            if row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                if row.commit_idempotency_key == idempotency_key:
                    return CsvImportCommitClaim(
                        self._to_domain(row), should_dispatch=False
                    )
                raise CsvImportStateError("CSV import is already being committed")
            if row.version != version:
                raise CsvImportVersionConflictError(row.version)
            if row.status != CsvImportStatus.READY.value:
                raise CsvImportStateError("CSV import must be ready before approval")
            if int(row.counts.get("included", 0)) <= 0:
                raise CsvImportStateError("CSV import has no included rows")
            row.status = CsvImportStatus.COMMITTING.value
            row.version += 1
            row.task_id = None
            row.progress_stage = "committing"
            row.progress_completed = 0
            row.progress_total = max(1, int(row.counts.get("included", 0)))
            row.allowed_actions = ["view"]
            row.commit_idempotency_key = idempotency_key
            await db.flush()
            await db.refresh(row)
            return CsvImportCommitClaim(self._to_domain(row), should_dispatch=True)

    async def commit_import(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        idempotency_key: str,
        transaction_writer: Any,
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                return self._to_domain(session_row)
            if session_row.commit_idempotency_key != idempotency_key:
                raise CsvImportStateError("CSV import approval key does not match")
            if session_row.status == CsvImportStatus.COMMITTED.value:
                return self._to_domain(session_row)
            if session_row.status != CsvImportStatus.COMMITTING.value:
                raise CsvImportStateError("CSV import is not being committed")
            rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.session_id == session_id,
                        )
                        .order_by(CsvImportRowModel.row_number)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            account_ids = {
                account_id
                for row in rows
                for field in ("account", "counter_account")
                if (
                    account_id := _entity_uuid(
                        (row.normalized_data.get(field) or {}).get("id")
                        if isinstance(row.normalized_data.get(field), dict)
                        else None
                    )
                )
            }
            existing_accounts = tuple(
                ExistingAccount(
                    account_id=str(account.id),
                    name=account.name,
                    currency=account.currency,
                    institution=None,
                    account_type=account.type,
                    card_last4=account.card_last4,
                )
                for account in (
                    (
                        await db.execute(
                            select(AccountModel).where(
                                AccountModel.ledger_id == session_row.ledger_id,
                                AccountModel.id.in_(account_ids),
                            ).with_for_update()
                        )
                    )
                    .scalars()
                    .all()
                    if account_ids
                    else ()
                )
            )
            guarded_rows, blocked = _guard_cross_currency_transfers(
                [_row_to_domain(row) for row in rows],
                account_matches=tuple(session_row.account_matches),
                accounts=existing_accounts,
            )
            guarded_rows, precheck_blocked = apply_ledger_precheck(guarded_rows)
            blocked += precheck_blocked
            for row, guarded in zip(rows, guarded_rows, strict=True):
                row.decision = guarded.decision
                row.issues = list(guarded.issues)
            if blocked:
                counts = dict(session_row.counts)
                counts["included"] = sum(
                    row.decision == "include" for row in guarded_rows
                )
                counts["issues"] = sum(
                    _row_has_non_duplicate_issue(row) for row in guarded_rows
                )
                session_row.counts = counts
                session_row.mapping = _mapping_with_row_review_question(
                    session_row.mapping
                )
                session_row.status = CsvImportStatus.NEEDS_INPUT.value
                session_row.progress_stage = CsvImportStatus.NEEDS_INPUT.value
                session_row.progress_completed = 4
                session_row.progress_total = 4
                session_row.task_id = None
                session_row.last_error = None
                session_row.allowed_actions = list(
                    _analysis_actions(
                        status=CsvImportStatus.NEEDS_INPUT,
                        included=counts["included"],
                    )
                )
                session_row.commit_idempotency_key = None
                await db.flush()
                await db.refresh(session_row)
                return self._to_domain(session_row)
            await _materialize_entity_proposals(
                db=db,
                session_row=session_row,
                rows=rows,
            )
            already_committed = sum(
                1
                for row in rows
                if row.decision == "include" and row.transaction_id is not None
            )
            pending_count = sum(
                1
                for row in rows
                if row.decision == "include" and row.transaction_id is None
            )
            progress_total = max(1, already_committed + pending_count)
            session_row.progress_stage = "committing"
            session_row.progress_completed = already_committed
            session_row.progress_total = progress_total
            for row in rows:
                if row.decision == "include":
                    continue
                duplicate_status = (
                    str(row.duplicate.get("status"))
                    if isinstance(row.duplicate, dict)
                    else None
                )
                db.add(
                    CsvImportAuditModel(
                        session_id=session_id,
                        row_number=row.row_number,
                        fingerprint=row.fingerprint or "",
                        outcome=(
                            "duplicate_skipped"
                            if duplicate_status in {"exact", "possible"}
                            else "excluded"
                        ),
                        mapping_version=session_row.version,
                        target_refs={
                            "account_id": (
                                row.normalized_data.get("account") or {}
                            ).get("id"),
                            "category_id": (
                                row.normalized_data.get("category") or {}
                            ).get("id"),
                            "duplicate_status": duplicate_status,
                        },
                        transaction_id=None,
                    )
                )
            # Publish baseline so pollers can show 0/N (or resume offset)
            # immediately; a later per-row rollback must not lose these audits.
            await db.commit()
            committed = already_committed
            failed = 0
            for row in rows:
                if row.decision != "include" or row.transaction_id is not None:
                    continue
                try:
                    # SAVEPOINT isolation: a rejected row must discard only its
                    # staged journal writes. A full session.rollback() expires
                    # every ORM instance and the next sync attribute touch
                    # raises MissingGreenlet (sqlalchemy xd2s), which used to
                    # escalate a single ledger rejection into Import paused.
                    async with db.begin_nested():
                        result = await transaction_writer.create_transaction(
                            _transaction_payload(session_id, _row_to_domain(row)),
                            session=db,
                            ledger_id=session_row.ledger_id,
                        )
                        if not result.get("success") or not isinstance(
                            result.get("transaction"), dict
                        ):
                            raise ValueError(
                                str(
                                    result.get("message")
                                    or "Ledger rejected this row"
                                )
                            )
                        transaction_id = UUID(str(result["transaction"]["id"]))
                        row.transaction_id = transaction_id
                        db.add(
                            CsvImportAuditModel(
                                session_id=session_id,
                                row_number=row.row_number,
                                fingerprint=row.fingerprint or "",
                                outcome="committed",
                                mapping_version=session_row.version,
                                target_refs={
                                    "account_id": (
                                        row.normalized_data.get("account") or {}
                                    ).get("id"),
                                    "category_id": (
                                        row.normalized_data.get("category") or {}
                                    ).get("id"),
                                    "source_external_id": row.normalized_data.get(
                                        "external_id"
                                    ),
                                },
                                transaction_id=transaction_id,
                            )
                        )
                        committed += 1
                        session_row.progress_completed = committed
                        session_row.progress_total = progress_total
                except Exception as exc:  # noqa: BLE001 — isolate per-row failures
                    # Nested savepoint already rolled back; instances stay live.
                    logger.warning(
                        "csv_import_row_commit_failed",
                        session_id=str(session_id),
                        row_number=row.row_number,
                        error=str(exc),
                    )
                    # Keep the row included: the ledger_rejected issue alone
                    # returns it to "to review" and blocks the next approve.
                    row.issues = [
                        *_without_ledger_rejected(list(row.issues or [])),
                        ledger_rejected_issue(str(exc)),
                    ]
                    failed += 1
                    session_row.progress_completed = committed
                    session_row.progress_total = progress_total
                    await db.commit()
                    continue
                # Commit each posted row so GET /imports can observe real progress.
                await db.commit()
            counts = dict(session_row.counts)
            counts["committed"] = committed
            if failed:
                counts["included"] = sum(
                    row.decision == "include" for row in rows
                )
                counts["issues"] = sum(
                    _row_has_non_duplicate_issue(_row_to_domain(row))
                    for row in rows
                )
                session_row.counts = counts
                _set_session_to_review_count(session_row, rows)
                session_row.mapping = _mapping_with_row_review_question(
                    session_row.mapping
                )
                session_row.status = CsvImportStatus.NEEDS_INPUT.value
                session_row.progress_stage = CsvImportStatus.NEEDS_INPUT.value
                session_row.progress_completed = 4
                session_row.progress_total = 4
                session_row.task_id = None
                session_row.last_error = None
                session_row.allowed_actions = list(
                    _analysis_actions(
                        status=CsvImportStatus.NEEDS_INPUT,
                        included=int(counts["included"]),
                    )
                )
                session_row.commit_idempotency_key = None
                await db.flush()
                await db.refresh(session_row)
                return self._to_domain(session_row)
            session_row.counts = counts
            session_row.status = CsvImportStatus.COMMITTED.value
            session_row.committed_at = func.now()
            session_row.progress_stage = "committed"
            session_row.progress_completed = committed
            session_row.progress_total = progress_total
            session_row.allowed_actions = ["view", "delete_raw_data"]
            await _learn_approved_mapping(db=db, session_row=session_row)
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)


async def _resolve_confirmed_account(
    db: Any,
    *,
    ledger_id: UUID,
    assignment: Mapping[str, Any],
) -> AccountModel:
    """Link an existing account or create the confirmed one immediately."""

    entity_id = _entity_uuid(assignment.get("entity_id"))
    if entity_id is not None:
        account = await db.scalar(
            select(AccountModel).where(
                AccountModel.ledger_id == ledger_id,
                AccountModel.id == entity_id,
            )
        )
        if account is None:
            raise CsvImportStateError("Linked account no longer exists")
        return account
    name = str(assignment.get("name") or assignment.get("source_value") or "").strip()
    currency = str(assignment.get("currency") or "HKD").upper()
    subtype = str(assignment.get("subtype") or "") or None
    account_type = str(assignment.get("account_type") or "asset")
    if subtype == "credit_card":
        account_type = "liability"
    existing = await db.scalar(
        select(AccountModel).where(
            AccountModel.ledger_id == ledger_id,
            AccountModel.is_system.is_(False),
            func.lower(func.btrim(AccountModel.name)) == name.casefold(),
            func.upper(AccountModel.currency) == currency,
        )
    )
    if existing is not None:
        return existing
    account = AccountModel(
        ledger_id=ledger_id,
        name=name,
        type=account_type,
        subtype=subtype,
        currency=currency,
        opening_balance=0,
        include_in_net_worth=True,
        card_network=str(assignment.get("card_network") or "generic"),
        card_last4=(
            str(assignment["card_last4"]) if assignment.get("card_last4") else None
        ),
    )
    db.add(account)
    await db.flush()
    if subtype == "credit_card":
        db.add(
            CreditCardProfileModel(
                account_id=account.id,
                statement_day=assignment.get("statement_day"),
                payment_due_day=assignment.get("payment_due_day"),
            )
        )
        await db.flush()
    return account


async def _walk_confirmed_category_tree(
    db: Any,
    *,
    ledger_id: UUID,
    nodes: list[dict[str, Any]],
    parent_id: UUID | None,
    parent_path: tuple[str, ...],
    resolutions: dict[str, dict[str, Any]],
) -> None:
    """Find-or-create the confirmed category tree and collect resolutions."""

    for node in nodes:
        name = str(node.get("name") or "").strip()
        if not name:
            raise CsvImportStateError("Confirmed category name is empty")
        category_type = str(node.get("category_type") or "expense")
        entity_id = _entity_uuid(node.get("entity_id"))
        if entity_id is not None:
            category = await db.scalar(
                select(CategoryModel).where(
                    CategoryModel.ledger_id == ledger_id,
                    CategoryModel.id == entity_id,
                )
            )
            if category is None:
                raise CsvImportStateError("Linked category no longer exists")
        else:
            parent_filter = (
                CategoryModel.parent_id.is_(None)
                if parent_id is None
                else CategoryModel.parent_id == parent_id
            )
            category = await db.scalar(
                select(CategoryModel).where(
                    CategoryModel.ledger_id == ledger_id,
                    CategoryModel.type == category_type,
                    parent_filter,
                    func.lower(func.btrim(CategoryModel.name)) == name.casefold(),
                )
            )
            if category is None:
                category = CategoryModel(
                    ledger_id=ledger_id,
                    parent_id=parent_id,
                    name=name,
                    type=category_type,
                    is_budgetable=category_type == "expense",
                )
                db.add(category)
                await db.flush()
        path = (*parent_path, category.name)
        resolution = {
            "id": str(category.id),
            "name": category.name,
            "path": list(path),
        }
        for source_value in node.get("source_values") or []:
            text = str(source_value).strip().casefold()
            if text:
                resolutions[f"sv:{text}"] = resolution
        await _walk_confirmed_category_tree(
            db,
            ledger_id=ledger_id,
            nodes=list(node.get("children") or []),
            parent_id=category.id,
            parent_path=path,
            resolutions=resolutions,
        )


async def _materialize_entity_proposals(
    *,
    db: Any,
    session_row: CsvImportSessionModel,
    rows: list[CsvImportRowModel],
) -> None:
    """Create approved account/category proposals in the commit transaction."""

    included_rows = [row for row in rows if row.decision == "include"]
    account_keys = {
        str(account["proposal_key"])
        for row in included_rows
        for account in (
            row.normalized_data.get("account"),
            row.normalized_data.get("counter_account"),
        )
        if isinstance(account, dict) and account.get("proposal_key")
    }
    category_keys = {
        str(category["proposal_key"])
        for row in included_rows
        if isinstance((category := row.normalized_data.get("category")), dict)
        and category.get("proposal_key")
    }

    account_ids: dict[str, UUID] = {}
    account_matches: list[dict] = []
    reconciliation_accounts: list[dict[str, str]] = []
    for raw_match in session_row.account_matches:
        match = dict(raw_match)
        proposal_key = str(match.get("proposal_key") or "")
        if match.get("resolution") == "create" and proposal_key in account_keys:
            name = str(
                match.get("entity_name") or match.get("source_value") or ""
            ).strip()
            if not name:
                raise ValueError("Proposed CSV account name is empty")
            currency = str(match.get("currency") or "HKD").upper()
            existing = await db.scalar(
                select(AccountModel).where(
                    AccountModel.ledger_id == session_row.ledger_id,
                    AccountModel.is_system.is_(False),
                    func.lower(func.btrim(AccountModel.name)) == name.casefold(),
                    func.upper(AccountModel.currency) == currency,
                )
            )
            if existing is None:
                existing = AccountModel(
                    ledger_id=session_row.ledger_id,
                    name=name,
                    type=str(match.get("account_type") or "asset"),
                    subtype=(str(match["subtype"]) if match.get("subtype") else None),
                    currency=currency,
                    opening_balance=0,
                    include_in_net_worth=True,
                    card_last4=(
                        str(match["card_last4"]) if match.get("card_last4") else None
                    ),
                )
                db.add(existing)
                await db.flush()
                reconciliation_accounts.append(
                    {"account_id": str(existing.id), "name": existing.name}
                )
            account_ids[proposal_key] = existing.id
            match["entity_id"] = str(existing.id)
        account_matches.append(match)

    category_ids: dict[str, UUID] = {}
    category_matches: list[dict] = []
    for raw_match in session_row.category_matches:
        match = dict(raw_match)
        proposal_key = str(match.get("proposal_key") or "")
        if match.get("resolution") == "create" and proposal_key in category_keys:
            path = [
                str(value).strip()
                for value in match.get("path", [])
                if str(value).strip()
            ]
            if not path:
                raise ValueError("Proposed CSV category path is empty")
            category_type = str(match.get("category_type") or "expense")
            parent_id: UUID | None = None
            leaf: CategoryModel | None = None
            for name in path:
                parent_filter = (
                    CategoryModel.parent_id.is_(None)
                    if parent_id is None
                    else CategoryModel.parent_id == parent_id
                )
                leaf = await db.scalar(
                    select(CategoryModel).where(
                        CategoryModel.ledger_id == session_row.ledger_id,
                        CategoryModel.type == category_type,
                        parent_filter,
                        func.lower(func.btrim(CategoryModel.name)) == name.casefold(),
                    )
                )
                if leaf is None:
                    leaf = CategoryModel(
                        ledger_id=session_row.ledger_id,
                        parent_id=parent_id,
                        name=name,
                        type=category_type,
                        is_budgetable=category_type == "expense",
                    )
                    db.add(leaf)
                    await db.flush()
                parent_id = leaf.id
            assert leaf is not None
            category_ids[proposal_key] = leaf.id
            match["entity_id"] = str(leaf.id)
        category_matches.append(match)

    account_resolutions = {
        f"pk:{proposal_key}": {"id": str(account_id)}
        for proposal_key, account_id in account_ids.items()
    }
    category_resolutions = {
        f"pk:{proposal_key}": {"id": str(category_id)}
        for proposal_key, category_id in category_ids.items()
    }
    for row in included_rows:
        normalized_data = _rewrite_row_entity_references(
            row.normalized_data,
            account_resolutions=account_resolutions,
            category_resolutions=category_resolutions,
        ) or dict(row.normalized_data)
        account = normalized_data.get("account") or {}
        if not account.get("id"):
            raise ValueError(f"CSV row {row.row_number} has no approved account")

        if normalized_data.get("transaction_type") == "transfer":
            counter_account = normalized_data.get("counter_account") or {}
            if not counter_account.get("id"):
                raise ValueError(
                    f"CSV transfer row {row.row_number} has no approved "
                    "destination account"
                )
            if str(account.get("id")) == str(counter_account.get("id")):
                raise ValueError(
                    f"CSV transfer row {row.row_number} uses the same account twice"
                )
        row.normalized_data = normalized_data

    mapping = dict(session_row.mapping)
    default_proposal = mapping.get("default_account_proposal")
    if isinstance(default_proposal, dict):
        account_id = account_ids.get(str(default_proposal.get("proposal_key") or ""))
        if account_id is not None:
            mapping["default_account_id"] = str(account_id)
            default_proposal = dict(default_proposal)
            default_proposal["entity_id"] = str(account_id)
            mapping["default_account_proposal"] = default_proposal
    session_row.mapping = mapping
    if reconciliation_accounts:
        mapping["reconciliation_accounts"] = reconciliation_accounts
        session_row.mapping = mapping
    session_row.account_matches = account_matches
    session_row.category_matches = category_matches
    await db.flush()


async def _learn_approved_mapping(
    *,
    db: Any,
    session_row: CsvImportSessionModel,
) -> None:
    if not session_row.schema_fingerprint:
        return
    profile = await db.scalar(
        select(CsvImportProfileModel).where(
            CsvImportProfileModel.owner_user_id == session_row.owner_user_id,
            CsvImportProfileModel.ledger_id == session_row.ledger_id,
            CsvImportProfileModel.schema_fingerprint == session_row.schema_fingerprint,
        )
    )
    account_aliases = {
        str(match.get("source_value")): str(match.get("entity_id"))
        for match in session_row.account_matches
        if match.get("source_value") and match.get("entity_id")
    }
    category_aliases = {
        str(match.get("source_value")): {
            "category_id": str(match.get("entity_id")),
            "path": list(match.get("path") or []),
        }
        for match in session_row.category_matches
        if match.get("source_value") and match.get("entity_id")
    }
    source_metadata = {
        "last_filename": session_row.filename,
        "last_import_session_id": str(session_row.id),
    }
    learned_mapping = _learnable_mapping(session_row.mapping)
    if profile is None:
        profile = CsvImportProfileModel(
            owner_user_id=session_row.owner_user_id,
            ledger_id=session_row.ledger_id,
            schema_fingerprint=session_row.schema_fingerprint,
            mapping=learned_mapping,
            account_aliases=account_aliases,
            category_aliases=category_aliases,
            merchant_aliases={},
            source_metadata=source_metadata,
        )
        db.add(profile)
    else:
        profile.mapping = learned_mapping
        profile.account_aliases = account_aliases
        profile.category_aliases = category_aliases
        profile.source_metadata = source_metadata


def _serialize_profile(profile: CsvProfile) -> dict:
    return {
        "filename": profile.filename,
        "encoding": profile.encoding,
        "delimiter": profile.delimiter,
        "header_row_index": profile.header_row_index,
        "headers": list(profile.headers),
        "row_count": profile.row_count,
        "sampled_rows": [list(row.values) for row in profile.sampled_rows],
        "columns": [
            {
                "index": column.index,
                "header": column.header,
                "inferred_kind": column.inferred_kind.value,
                "non_empty_count": column.non_empty_count,
                "empty_count": column.empty_count,
                "distinct_count": column.distinct_count,
                "sample_values": list(column.sample_values),
                "minimum": column.minimum,
                "maximum": column.maximum,
            }
            for column in profile.columns
        ],
    }


def _learnable_mapping(mapping: dict) -> dict:
    """Retain only reusable mapping rules, never session review artifacts."""

    learned: dict = {}
    for key in (
        "date",
        "description",
        "amount",
        "currency",
        "account",
        "category",
        "external_id",
        "balance",
        "currency_aliases",
    ):
        value = mapping.get(key)
        if isinstance(value, dict):
            learned[key] = dict(value)
    for key in (
        "date_format",
        "decimal_separator",
        "default_currency",
        "default_account_id",
        "default_category_id",
    ):
        value = mapping.get(key)
        if value is not None:
            learned[key] = value
    return learned


def _redact_source_profile(source_profile: dict | None) -> dict:
    """Remove raw cell values while retaining structural parsing metadata."""

    redacted = dict(source_profile or {})
    redacted.pop("sampled_rows", None)
    columns = []
    for value in redacted.get("columns", []):
        if not isinstance(value, dict):
            continue
        column = dict(value)
        for key in ("sample_values", "minimum", "maximum"):
            column.pop(key, None)
        columns.append(column)
    redacted["columns"] = columns
    return redacted


def _row_to_domain(row: CsvImportRowModel) -> CsvImportRow:
    return CsvImportRow(
        id=row.id,
        row_number=row.row_number,
        raw_data=dict(row.raw_data or {}),
        normalized_data=dict(row.normalized_data or {}),
        confidence=float(row.confidence) if row.confidence is not None else None,
        # Legacy sessions persisted a third "pending" decision (a review
        # state, since removed): normalize to include — open issues alone
        # keep such rows in "to review".
        decision="include" if row.decision == "pending" else row.decision,
        issues=tuple(row.issues or []),
        duplicate=dict(row.duplicate) if row.duplicate is not None else None,
        relationship=(dict(row.relationship) if row.relationship is not None else None),
        fingerprint=row.fingerprint,
        transaction_id=row.transaction_id,
    )


def _present_row(
    row: CsvImportRow,
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
) -> CsvImportRow:
    """Hydrate a row for API/Review: collapse stale overlapping gate issues.

    ``edited=False`` — reads must keep commit-rejection (``ledger_rejected``)
    issues; only a real mutation invalidates that snapshot.
    """

    return reconcile_row_issues(
        row, account_matches=tuple(account_matches), edited=False
    )


def _confidence_matches(value: float | None, band: str) -> bool:
    if band == "high":
        return value is not None and value >= _HIGH_CONFIDENCE_THRESHOLD
    if band == "medium":
        return (
            value is not None
            and _MEDIUM_CONFIDENCE_THRESHOLD <= value < _HIGH_CONFIDENCE_THRESHOLD
        )
    return value is None or value < _MEDIUM_CONFIDENCE_THRESHOLD


def _with_to_review_count(
    counts: Mapping[str, Any] | dict[str, Any],
    rows: list[CsvImportRow] | tuple[CsvImportRow, ...],
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
) -> dict[str, Any]:
    next_counts = {str(key): value for key, value in dict(counts).items()}
    next_counts["included"] = sum(row.decision == "include" for row in rows)
    next_counts["excluded"] = sum(row.decision == "exclude" for row in rows)
    next_counts["to_review"] = count_rows_to_review(
        rows, account_matches=account_matches
    )
    return next_counts


def _review_session_state(
    *,
    mapping: Mapping[str, Any] | dict[str, Any],
    counts: Mapping[str, Any] | dict[str, Any],
    rows: list[CsvImportRow] | tuple[CsvImportRow, ...],
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
) -> tuple[CsvImportStatus, dict[str, Any], dict[str, Any], tuple[str, ...]]:
    """Recompute status / counts / mapping questions / allowed_actions.

    Call after every row edit — not only decision patches — so clearing the
    last Status blocker (or Include decision) can flip the session to ready
    and expose ``approve``.
    """
    next_counts = _with_to_review_count(
        counts, rows, account_matches=account_matches
    )
    next_mapping = dict(mapping)
    ready = _rows_are_commit_ready(list(rows), account_matches=account_matches)
    if ready:
        next_mapping["questions"] = [
            question
            for question in next_mapping.get("questions", [])
            if not isinstance(question, dict) or question.get("field") != "rows"
        ]
    ready = ready and not next_mapping.get("questions")
    next_status = CsvImportStatus.READY if ready else CsvImportStatus.NEEDS_INPUT
    actions = _analysis_actions(
        status=next_status,
        included=int(next_counts.get("included", 0)),
    )
    return next_status, next_counts, next_mapping, actions


def _apply_review_session_state(
    current: CsvImportSession,
    rows: list[CsvImportRow] | tuple[CsvImportRow, ...],
) -> CsvImportSession:
    next_status, next_counts, next_mapping, actions = _review_session_state(
        mapping=current.mapping,
        counts=current.counts,
        rows=rows,
        account_matches=current.account_matches,
    )
    return replace(
        current,
        status=next_status,
        version=current.version + 1,
        counts=next_counts,
        mapping=next_mapping,
        progress=replace(current.progress, stage=next_status.value),
        allowed_actions=actions,
        updated_at=datetime.now(tz=current.updated_at.tzinfo),
    )


def _set_session_to_review_count(
    session_row: CsvImportSessionModel,
    row_models: list[CsvImportRowModel] | tuple[CsvImportRowModel, ...],
) -> None:
    """Refresh counts **and** ready/approve state after Postgres row edits."""
    domain_rows = [_row_to_domain(row) for row in row_models]
    next_status, next_counts, next_mapping, actions = _review_session_state(
        mapping=session_row.mapping or {},
        counts=session_row.counts or {},
        rows=domain_rows,
        account_matches=tuple(session_row.account_matches or []),
    )
    session_row.counts = next_counts
    session_row.mapping = next_mapping
    session_row.status = next_status.value
    session_row.progress_stage = next_status.value
    session_row.allowed_actions = list(actions)


def _row_has_non_duplicate_issue(row: CsvImportRow) -> bool:
    return any(
        not isinstance(issue, dict) or issue.get("code") != "possible_duplicate"
        for issue in row.issues
    )


def _without_ledger_rejected(
    issues: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> tuple[dict[str, Any], ...]:
    return tuple(
        issue
        for issue in issues
        if not isinstance(issue, dict) or issue.get("code") != "ledger_rejected"
    )


def _mapping_with_row_review_question(mapping: dict) -> dict:
    updated = dict(mapping)
    questions = [
        question
        for question in mapping.get("questions", [])
        if not isinstance(question, dict) or question.get("field") != "rows"
    ]
    questions.append(
        {
            "field": "rows",
            "question": "Resolve the issues on rows that need review before import.",
        }
    )
    updated["questions"] = questions
    return updated


def _entity_uuid(value: object) -> UUID | None:
    try:
        return UUID(str(value)) if value else None
    except (TypeError, ValueError):
        return None


def _guard_cross_currency_transfers(
    rows: list[CsvImportRow],
    *,
    account_matches: tuple[dict, ...],
    accounts: tuple[ExistingAccount, ...] = (),
) -> tuple[list[CsvImportRow], int]:
    """Attach the missing-settlement issue; never touch the decision."""

    guarded: list[CsvImportRow] = []
    blocked = 0
    for row in rows:
        if row.decision != "include" or row.transaction_id is not None:
            guarded.append(row)
            continue
        issue = cross_currency_transfer_issue(
            row.normalized_data,
            accounts=accounts,
            account_matches=account_matches,
        )
        if issue is None:
            guarded.append(row)
            continue
        issue_code = issue["code"]
        issues = (
            *(
                item
                for item in row.issues
                if not isinstance(item, dict) or item.get("code") != issue_code
            ),
            issue,
        )
        guarded.append(replace(row, issues=issues))
        blocked += 1
    return guarded, blocked


def _rows_are_commit_ready(
    rows: list[CsvImportRow],
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
) -> bool:
    """Single import gate: nothing left to review.

    Row readiness (Status checklist) is the strict and only requirement.
    Include/exclude never blocks the pipeline — an included row with open
    issues simply counts as "to review" and holds approve until fixed or
    excluded.
    """

    return count_rows_to_review(rows, account_matches=account_matches) == 0


def _analysis_actions(
    *,
    status: CsvImportStatus,
    included: int,
) -> tuple[str, ...]:
    actions = [
        "view",
        "edit_mapping",
        "edit_decisions",
        "reanalyze",
        "delete_raw_data",
    ]
    if status is CsvImportStatus.READY and included > 0:
        actions.insert(3, "approve")
    return tuple(actions)


def _transaction_payload(session_id: UUID, row: CsvImportRow) -> dict[str, Any]:
    data = row.normalized_data
    account = data.get("account") or {}
    counter_account = data.get("counter_account") or {}
    category = data.get("category") or {}
    source_external_id = str(data.get("external_id") or "").strip()
    payload = {
        "transaction_type": data.get("transaction_type") or "expense",
        "transaction_date": data.get("date"),
        "amount": data.get("amount"),
        "currency": data.get("currency"),
        "description": data.get("description") or "",
        "source_account_id": account.get("id"),
        "destination_account_id": counter_account.get("id"),
        "category_id": category.get("id"),
        "external_ref": source_external_id
        or f"csv_import:{session_id}:{row.row_number}",
        "source_type": "csv_import",
        "source_id": f"{session_id}:{row.row_number}",
    }
    for field in (
        "original_amount",
        "original_currency",
        "settled_amount",
        "settled_currency",
    ):
        if data.get(field) is not None:
            payload[field] = data[field]
    return payload
