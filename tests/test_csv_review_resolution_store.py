from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

import vestry.imports.store as csv_store_module
from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from vestry.imports.contracts import (
    CsvImportProgress,
    CsvImportRow,
    CsvImportSession,
    CsvImportStatus,
    CsvReviewResolutionItem,
    CsvReviewResolutionItemStatus,
    CsvReviewResolutionRun,
    CsvReviewResolutionRunStatus,
)
from vestry.imports.errors import (
    CsvImportStateError,
    CsvReviewResolutionLeaseConflict,
)
from vestry.imports.models import CsvReviewResolutionBatchReceiptModel
from vestry.imports.parser import parse_csv
from vestry.imports.recurring import recurring_candidate_id
from vestry.imports.review_action_engine import (
    build_review_basis,
    review_basis_is_current,
)
from vestry.imports.review_actions import (
    CSV_REVIEW_ACTION_CONTRACT_VERSION,
    AccountReference,
    CategoryReference,
    ClassifyRowAction,
    ConfirmEntitiesAction,
    CsvReviewAction,
    DecideDuplicateAction,
    EntityAssignment,
    PendingAccountReference,
    PendingCategoryReference,
    ReviewRequiredInput,
    ReviewScope,
    SetCurrencyAction,
    SetDispositionAction,
    SetSettlementAction,
    UpdateMappingAction,
    build_review_recurring_action,
)
from vestry.imports.service import CsvImportService
from vestry.imports.store import (
    InMemoryCsvImportStore,
    PostgresCsvImportStore,
    _duplicate_candidate_records_match,
    _duplicate_candidate_snapshots,
    _review_action_catalog_records_match,
    _review_action_catalog_references,
)
from vestry.presentation.schemas.csv_imports import CsvReviewResolutionResultResponse

OWNER = "owner-1"
LEDGER_ID = UUID("00000000-0000-0000-0000-000000000222")
ACCOUNT_MATCHES = (
    {
        "source_value": "Cash",
        "entity_id": "account-cash",
        "entity_name": "Cash",
        "currency": "CNY",
        "resolution": "reuse",
    },
)
CATEGORY_MATCHES = (
    {
        "source_value": "Dining",
        "entity_id": "category-dining",
        "entity_name": "Dining",
        "path": ["Expense", "Dining"],
        "category_type": "expense",
        "resolution": "reuse",
    },
)


def _row(row_number: int) -> CsvImportRow:
    return CsvImportRow(
        id=uuid4(),
        row_number=row_number,
        raw_data={
            "Date": f"2026-08-{row_number:02d}",
            "Description": f"Coffee {row_number}",
            "Amount": "-42.00",
        },
        normalized_data={
            "date": f"2026-08-{row_number:02d}",
            "description": f"Coffee {row_number}",
            "amount": Decimal("42.00"),
            "transaction_type": "expense",
            "account": {
                "id": "account-manual",
                "name": "Cash",
            },
            "category": {
                "id": "category-dining",
                "name": "Dining",
                "path": ["Expense", "Dining"],
                "type": "expense",
            },
        },
        confidence=1.0,
        decision="include",
        issues=(
            {
                "code": "currency_confirmation_required",
                "field": "currency",
                "message": "Confirm the row currency.",
            },
        ),
        duplicate=None,
        relationship=None,
        fingerprint=f"{row_number}" * 64,
        transaction_id=None,
    )


async def _seed_store(
    *rows: CsvImportRow,
) -> tuple[InMemoryCsvImportStore, CsvImportSession]:
    store = InMemoryCsvImportStore()
    now = datetime.now(UTC)
    raw_bytes = (
        b"Date,Description,Amount\n"
        + b"\n".join(
            f"2026-08-{row.row_number:02d},Coffee {row.row_number},-42.00".encode()
            for row in rows
        )
        + b"\n"
    )
    session = CsvImportSession(
        id=uuid4(),
        owner_user_id=OWNER,
        ledger_id=LEDGER_ID,
        status=CsvImportStatus.QUEUED,
        filename="review.csv",
        content_type="text/csv",
        file_size_bytes=len(raw_bytes),
        file_sha256="a" * 64,
        schema_fingerprint=None,
        encoding=None,
        delimiter=None,
        header_row=None,
        version=1,
        progress=CsvImportProgress(stage="queued", completed=0, total=4),
        task_id=None,
        counts={},
        mapping={
            "date": {"column": "Date"},
            "description": {"column": "Description"},
            "amount": {"column": "Amount"},
        },
        account_matches=ACCOUNT_MATCHES,
        category_matches=CATEGORY_MATCHES,
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=7),
        created_at=now,
        updated_at=now,
        entity_setup={
            "accounts_confirmed_at": now.isoformat(),
            "categories_confirmed_at": now.isoformat(),
        },
    )
    await store.create_session(session, raw_bytes=raw_bytes)
    analyzed = await store.complete_analysis(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        profile=parse_csv(raw_bytes, filename=session.filename),
        schema_fingerprint="b" * 64,
        mapping=session.mapping,
        status=CsvImportStatus.NEEDS_INPUT,
        rows=tuple(rows),
        account_matches=ACCOUNT_MATCHES,
        category_matches=CATEGORY_MATCHES,
    )
    return store, analyzed


def _action_item(
    *,
    run: CsvReviewResolutionRun,
    session: CsvImportSession,
    scope: ReviewScope,
    basis_rows: tuple[CsvImportRow, ...],
    action: CsvReviewAction,
    atomic_group_id: str | None = None,
    capability_id: str | None = None,
) -> CsvReviewResolutionItem:
    now = datetime.now(UTC)
    return CsvReviewResolutionItem(
        id=uuid4(),
        run_id=run.id,
        session_id=session.id,
        row_id=None if scope.kind == "session" else scope.row_ids[0],
        capability_id=capability_id
        or ("mapping_parser" if scope.kind == "session" else "source_account_currency"),
        scope=scope,
        action=action,
        required_input=None,
        source="deterministic",
        confidence=1.0,
        evidence="Exact CSV review evidence.",
        basis=build_review_basis(
            session_version=session.version,
            mapping=session.mapping,
            rows=basis_rows,
            account_matches=session.account_matches,
            category_matches=session.category_matches,
        ),
        contract_version=CSV_REVIEW_ACTION_CONTRACT_VERSION,
        idempotency_key=f"item:{uuid4()}",
        atomic_group_id=atomic_group_id,
        status=CsvReviewResolutionItemStatus.RESOLVED,
        created_at=now,
        updated_at=now,
    )


def _needs_user_item(
    *,
    run: CsvReviewResolutionRun,
    session: CsvImportSession,
    row: CsvImportRow,
) -> CsvReviewResolutionItem:
    now = datetime.now(UTC)
    return CsvReviewResolutionItem(
        id=uuid4(),
        run_id=run.id,
        session_id=session.id,
        row_id=row.id,
        capability_id="mapping_parser",
        scope=ReviewScope(kind="row", row_ids=(row.id,), target_id=None),
        action=None,
        required_input=ReviewRequiredInput(
            reason_code="missing_currency",
            fields=("currency",),
            prompt="Choose the exact row currency.",
        ),
        source="deterministic",
        confidence=None,
        evidence="The source has no currency fact.",
        basis=build_review_basis(
            session_version=session.version,
            mapping=session.mapping,
            rows=(row,),
            account_matches=session.account_matches,
            category_matches=session.category_matches,
        ),
        contract_version=CSV_REVIEW_ACTION_CONTRACT_VERSION,
        idempotency_key=f"needs:{uuid4()}",
        atomic_group_id=None,
        status=CsvReviewResolutionItemStatus.NEEDS_USER,
        created_at=now,
        updated_at=now,
    )


async def _terminal_run(
    store: InMemoryCsvImportStore,
    session: CsvImportSession,
    *,
    selected_rows: tuple[CsvImportRow, ...],
    item_factory,
    row_status: str = "ready",
) -> tuple[CsvReviewResolutionRun, tuple[CsvReviewResolutionItem, ...]]:
    claim = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=tuple(row.id for row in selected_rows),
        provider="deepseek",
        model="deepseek-chat",
        provider_mode="direct",
        prompt_version="csv-review-v1",
    )
    run = await store.mark_review_resolution_working(
        run_id=claim.run.id,
        owner_user_id=OWNER,
        lease_owner=str(claim.run.id),
    )
    items = tuple(item_factory(run))
    statuses = {str(row.id): row_status for row in selected_rows}
    await store.record_review_resolution_result(
        run_id=run.id,
        owner_user_id=OWNER,
        affected_row_ids=tuple(row.id for row in selected_rows),
        items=items,
        row_statuses=statuses,
    )
    completed = await store.complete_review_resolution_run(
        run_id=run.id,
        owner_user_id=OWNER,
        row_statuses=statuses,
        token_usage={},
    )
    return completed, items


async def test_accept_applies_typed_action_once_and_retry_returns_same_result() -> None:
    row = _row(1)
    store, session = await _seed_store(row)
    _run, items = await _terminal_run(
        store,
        session,
        selected_rows=(row,),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(row.id,), target_id=None),
                basis_rows=(row,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            ),
        ),
    )

    (
        accepted_session,
        accepted_update,
        newly_accepted,
    ) = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=items[0].id,
        owner_user_id=OWNER,
        version=session.version,
    )
    (accepted_row,) = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={row.id},
    )
    assert accepted_row.normalized_data["currency"] == "CNY"
    assert accepted_row.normalized_data["_currency_provenance"] == ("review_resolution")
    assert newly_accepted
    assert accepted_update.items[0].status is CsvReviewResolutionItemStatus.ACCEPTED

    (
        retried_session,
        retried_update,
        newly_accepted,
    ) = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=items[0].id,
        owner_user_id=OWNER,
        version=session.version,
    )

    assert retried_session.version == accepted_session.version
    assert retried_update == accepted_update
    assert not newly_accepted


async def test_batch_accepts_resolved_items_from_a_partially_failed_run_once() -> None:
    first = _row(1)
    second = _row(2)
    failed = _row(3)
    store, session = await _seed_store(first, second, failed)
    claim = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(first.id, second.id, failed.id),
        provider="deepseek",
        model="deepseek-chat",
        provider_mode="direct",
        prompt_version="csv-review-v1",
    )
    run = await store.mark_review_resolution_working(
        run_id=claim.run.id,
        owner_user_id=OWNER,
        lease_owner=str(claim.run.id),
    )
    first_item = _action_item(
        run=run,
        session=session,
        scope=ReviewScope(kind="row", row_ids=(first.id,), target_id=None),
        basis_rows=(first,),
        action=SetCurrencyAction(kind="set_currency", currency="CNY"),
    )
    second_item = _action_item(
        run=run,
        session=session,
        scope=ReviewScope(kind="row", row_ids=(second.id,), target_id=None),
        basis_rows=(second,),
        action=SetCurrencyAction(kind="set_currency", currency="CNY"),
    )
    await store.record_review_resolution_result(
        run_id=run.id,
        owner_user_id=OWNER,
        affected_row_ids=(first.id,),
        items=(first_item,),
        row_statuses={str(first.id): "ready"},
    )
    await store.record_review_resolution_result(
        run_id=run.id,
        owner_user_id=OWNER,
        affected_row_ids=(second.id,),
        items=(second_item,),
        row_statuses={str(second.id): "ready"},
    )
    await store.fail_review_resolution_run(
        run_id=run.id,
        owner_user_id=OWNER,
        error="The third row could not be resolved",
    )

    accepted_session, receipt = await store.accept_review_resolution_items(
        session_id=session.id,
        item_ids=(first_item.id, second_item.id),
        owner_user_id=OWNER,
        version=session.version,
        idempotency_key="apply-ready-rows-1",
    )

    assert accepted_session.version == session.version + 1
    assert receipt.before_version == session.version
    assert receipt.after_version == accepted_session.version
    assert [unit.status.value for unit in receipt.units] == ["accepted", "accepted"]
    assert {item.id for unit in receipt.units for item in unit.result.items} == {
        first_item.id,
        second_item.id,
    }
    accepted_rows = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={first.id, second.id},
    )
    assert {row.normalized_data["currency"] for row in accepted_rows} == {"CNY"}

    replayed_session, replayed_receipt = await store.accept_review_resolution_items(
        session_id=session.id,
        item_ids=(first_item.id, second_item.id),
        owner_user_id=OWNER,
        version=session.version,
        idempotency_key="apply-ready-rows-1",
    )

    assert replayed_session == accepted_session
    assert replayed_receipt == receipt

    persisted = CsvReviewResolutionBatchReceiptModel(
        id=receipt.id,
        session_id=receipt.session_id,
        owner_user_id=OWNER,
        idempotency_key=receipt.idempotency_key,
        requested_item_ids=[str(item_id) for item_id in receipt.requested_item_ids],
        before_version=receipt.before_version,
        after_version=receipt.after_version,
        units=PostgresCsvImportStore._batch_receipt_units_to_json(receipt.units),
        created_at=receipt.created_at,
    )
    assert persisted.units[0]["result"]["row_statuses"] == (
        receipt.units[0].result.row_statuses
    )
    assert "basis" not in persisted.units[0]["result"]


async def test_batch_keeps_groups_whole_and_mapping_as_a_barrier() -> None:
    first = _row(1)
    second = _row(2)
    store, session = await _seed_store(first, second)
    _run, items = await _terminal_run(
        store,
        session,
        selected_rows=(first, second),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(first.id,), target_id=None),
                basis_rows=(first,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
                atomic_group_id="currency-pair",
            ),
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(second.id,), target_id=None),
                basis_rows=(second,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
                atomic_group_id="currency-pair",
            ),
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="session", row_ids=(), target_id=None),
                basis_rows=(first, second),
                action=UpdateMappingAction(
                    kind="update_mapping",
                    mapping={
                        **session.mapping,
                        "currency": {"column": "Currency"},
                    },
                    reanalyze=True,
                ),
            ),
        ),
    )

    accepted_session, receipt = await store.accept_review_resolution_items(
        session_id=session.id,
        item_ids=(items[0].id, items[2].id),
        owner_user_id=OWNER,
        version=session.version,
        idempotency_key="atomic-and-mapping-barrier",
    )

    assert accepted_session.version == session.version + 1
    assert [unit.status.value for unit in receipt.units] == [
        "accepted",
        "requires_individual_action",
    ]
    assert receipt.units[0].item_ids == (items[0].id, items[1].id)
    assert receipt.units[1].item_ids == (items[2].id,)
    assert "currency" not in accepted_session.mapping
    assert store._review_resolution_items[items[2].id].status is (
        CsvReviewResolutionItemStatus.RESOLVED
    )


async def test_batch_isolates_a_stale_unit_and_accepts_its_valid_sibling() -> None:
    stale_row = _row(1)
    valid_row = _row(2)
    store, session = await _seed_store(stale_row, valid_row)
    _run, items = await _terminal_run(
        store,
        session,
        selected_rows=(stale_row, valid_row),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(stale_row.id,), target_id=None),
                basis_rows=(stale_row,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            ),
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(valid_row.id,), target_id=None),
                basis_rows=(valid_row,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            ),
        ),
    )
    store._rows[session.id] = [
        replace(
            stale_row,
            raw_data={**stale_row.raw_data, "Description": "Changed after resolve"},
        ),
        valid_row,
    ]

    accepted_session, receipt = await store.accept_review_resolution_items(
        session_id=session.id,
        item_ids=(items[0].id, items[1].id),
        owner_user_id=OWNER,
        version=session.version,
        idempotency_key="isolate-one-stale-unit",
    )

    assert accepted_session.version == session.version + 1
    assert [unit.status.value for unit in receipt.units] == ["stale", "accepted"]
    current_rows = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={stale_row.id, valid_row.id},
    )
    rows_by_id = {row.id: row for row in current_rows}
    assert "currency" not in rows_by_id[stale_row.id].normalized_data
    assert rows_by_id[valid_row.id].normalized_data["currency"] == "CNY"


async def test_batch_accepts_exact_items_across_resolution_runs_once() -> None:
    first = _row(1)
    second = _row(2)
    store, session = await _seed_store(first, second)
    _first_run, first_items = await _terminal_run(
        store,
        session,
        selected_rows=(first,),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(first.id,), target_id=None),
                basis_rows=(first,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            ),
        ),
    )
    _second_run, second_items = await _terminal_run(
        store,
        session,
        selected_rows=(second,),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(second.id,), target_id=None),
                basis_rows=(second,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            ),
        ),
    )

    accepted_session, receipt = await store.accept_review_resolution_items(
        session_id=session.id,
        item_ids=(first_items[0].id, second_items[0].id),
        owner_user_id=OWNER,
        version=session.version,
        idempotency_key="cross-run-ready-items",
    )

    assert accepted_session.version == session.version + 1
    assert [unit.result.run_id for unit in receipt.units if unit.result] == [
        first_items[0].run_id,
        second_items[0].run_id,
    ]


async def test_accepts_a_result_while_the_same_run_is_still_streaming() -> None:
    first = _row(1)
    second = _row(2)
    store, session = await _seed_store(first, second)
    claim = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(first.id, second.id),
        provider="deepseek",
        model="deepseek-chat",
        provider_mode="direct",
        prompt_version="csv-review-v1",
    )
    run = await store.mark_review_resolution_working(
        run_id=claim.run.id,
        owner_user_id=OWNER,
        lease_owner=str(claim.run.id),
    )
    first_item = _action_item(
        run=run,
        session=session,
        scope=ReviewScope(kind="row", row_ids=(first.id,), target_id=None),
        basis_rows=(first,),
        action=SetCurrencyAction(kind="set_currency", currency="CNY"),
    )
    await store.record_review_resolution_result(
        run_id=run.id,
        owner_user_id=OWNER,
        affected_row_ids=(first.id,),
        items=(first_item,),
        row_statuses={str(first.id): "ready"},
    )

    (
        accepted_session,
        accepted_update,
        newly_accepted,
    ) = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=first_item.id,
        owner_user_id=OWNER,
        version=session.version,
    )

    assert newly_accepted
    assert accepted_session.version == session.version + 1
    assert accepted_update.row_statuses == {str(first.id): "accepted"}

    second_item = _action_item(
        run=run,
        session=session,
        scope=ReviewScope(kind="row", row_ids=(second.id,), target_id=None),
        basis_rows=(second,),
        action=SetCurrencyAction(kind="set_currency", currency="CNY"),
    )
    await store.record_review_resolution_result(
        run_id=run.id,
        owner_user_id=OWNER,
        affected_row_ids=(second.id,),
        items=(second_item,),
        row_statuses={str(second.id): "ready"},
    )
    completed = await store.complete_review_resolution_run(
        run_id=run.id,
        owner_user_id=OWNER,
        row_statuses={str(first.id): "ready", str(second.id): "ready"},
        token_usage={},
    )

    assert completed.status is CsvReviewResolutionRunStatus.READY
    assert completed.row_statuses == {
        str(first.id): "accepted",
        str(second.id): "ready",
    }


async def test_accept_applies_only_the_exact_non_atomic_item() -> None:
    row = _row(1)
    store, session = await _seed_store(row)
    run, items = await _terminal_run(
        store,
        session,
        selected_rows=(row,),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(row.id,), target_id=None),
                basis_rows=(row,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            ),
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(row.id,), target_id=None),
                basis_rows=(row,),
                action=SetDispositionAction(kind="set_disposition", decision="exclude"),
                capability_id="type_semantic",
            ),
        ),
    )

    (
        accepted_session,
        update,
        newly_accepted,
    ) = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=items[0].id,
        owner_user_id=OWNER,
        version=session.version,
    )

    current = await store.get_review_resolution_run(
        session_id=session.id,
        run_id=run.id,
        owner_user_id=OWNER,
    )
    assert newly_accepted
    assert [item.id for item in update.items] == [items[0].id]
    assert current is not None
    assert [item.status for item in current.items] == [
        CsvReviewResolutionItemStatus.ACCEPTED,
        CsvReviewResolutionItemStatus.RESOLVED,
    ]
    assert current.row_statuses[str(row.id)] == "ready"
    (current_row,) = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={row.id},
    )
    assert current_row.normalized_data["currency"] == "CNY"
    assert current_row.decision == "include"

    (
        second_session,
        second_update,
        newly_accepted,
    ) = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=items[1].id,
        owner_user_id=OWNER,
        version=accepted_session.version,
    )
    assert newly_accepted
    assert second_session.version == accepted_session.version + 1
    assert [item.id for item in second_update.items] == [items[1].id]
    assert second_update.items[0].status is CsvReviewResolutionItemStatus.ACCEPTED
    (final_row,) = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={row.id},
    )
    assert final_row.decision == "exclude"


async def test_dependency_drift_marks_the_whole_accept_stale_without_writing() -> None:
    selected = _row(1)
    dependency = _row(2)
    store, session = await _seed_store(selected, dependency)
    run, items = await _terminal_run(
        store,
        session,
        selected_rows=(selected,),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(selected.id,), target_id=None),
                basis_rows=(selected, dependency),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            ),
        ),
    )
    store._rows[session.id] = [
        selected,
        replace(
            dependency,
            raw_data={**dependency.raw_data, "Description": "Changed dependency"},
        ),
    ]

    with pytest.raises(CsvImportStateError, match="no longer current"):
        await store.accept_review_resolution_item(
            session_id=session.id,
            item_id=items[0].id,
            owner_user_id=OWNER,
            version=session.version,
        )

    current_run = await store.get_review_resolution_run(
        session_id=session.id,
        run_id=run.id,
        owner_user_id=OWNER,
    )
    assert current_run is not None
    assert current_run.items[0].status is CsvReviewResolutionItemStatus.STALE
    assert current_run.row_statuses[str(selected.id)] == "stale"
    (current_row,) = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={selected.id},
    )
    assert "currency" not in current_row.normalized_data
    replacement = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(selected.id,),
        provider=run.provider,
        model=run.model,
        provider_mode=run.provider_mode,
        prompt_version=run.prompt_version,
    )
    assert replacement.should_dispatch
    assert replacement.run.id != run.id


async def test_sequential_accepts_from_one_run_rebase_across_different_rows() -> None:
    first = _row(1)
    second = _row(2)
    store, session = await _seed_store(first, second)
    run, items = await _terminal_run(
        store,
        session,
        selected_rows=(first, second),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(first.id,), target_id=None),
                basis_rows=(first,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            ),
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(second.id,), target_id=None),
                basis_rows=(second,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            ),
        ),
    )

    first_session, _first_update, first_new = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=items[0].id,
        owner_user_id=OWNER,
        version=session.version,
    )
    (
        second_session,
        _second_update,
        second_new,
    ) = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=items[1].id,
        owner_user_id=OWNER,
        version=first_session.version,
    )

    assert first_new and second_new
    assert second_session.version == first_session.version + 1
    current = await store.get_review_resolution_run(
        session_id=session.id,
        run_id=run.id,
        owner_user_id=OWNER,
    )
    assert current is not None
    assert {item.status for item in current.items} == {
        CsvReviewResolutionItemStatus.ACCEPTED
    }
    current_rows = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={first.id, second.id},
    )
    assert all(row.normalized_data["currency"] == "CNY" for row in current_rows)


async def test_accept_from_one_run_survives_unrelated_run_accept() -> None:
    first = _row(1)
    second = _row(2)
    store, session = await _seed_store(first, second)
    _first_run, first_items = await _terminal_run(
        store,
        session,
        selected_rows=(first,),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(first.id,), target_id=None),
                basis_rows=(first,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            ),
        ),
    )
    _second_run, second_items = await _terminal_run(
        store,
        session,
        selected_rows=(second,),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(second.id,), target_id=None),
                basis_rows=(second,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            ),
        ),
    )

    (
        advanced_session,
        _second_update,
        second_new,
    ) = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=second_items[0].id,
        owner_user_id=OWNER,
        version=session.version,
    )
    final_session, _first_update, first_new = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=first_items[0].id,
        owner_user_id=OWNER,
        version=advanced_session.version,
    )

    assert first_new and second_new
    assert final_session.version == advanced_session.version + 1
    current_rows = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={first.id, second.id},
    )
    assert all(row.normalized_data["currency"] == "CNY" for row in current_rows)


async def test_cumulative_accept_still_rejects_external_row_drift() -> None:
    first = _row(1)
    second = _row(2)
    store, session = await _seed_store(first, second)
    run, items = await _terminal_run(
        store,
        session,
        selected_rows=(first, second),
        item_factory=lambda current_run: tuple(
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(row.id,), target_id=None),
                basis_rows=(row,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            )
            for row in (first, second)
        ),
    )
    first_session, _update, _new = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=items[0].id,
        owner_user_id=OWNER,
        version=session.version,
    )
    stored_rows = store._rows[session.id]
    store._rows[session.id] = [
        replace(
            row,
            raw_data={**row.raw_data, "Description": "Externally changed"},
        )
        if row.id == second.id
        else row
        for row in stored_rows
    ]

    with pytest.raises(CsvImportStateError, match="no longer current"):
        await store.accept_review_resolution_item(
            session_id=session.id,
            item_id=items[1].id,
            owner_user_id=OWNER,
            version=first_session.version,
        )

    current = await store.get_review_resolution_run(
        session_id=session.id,
        run_id=run.id,
        owner_user_id=OWNER,
    )
    assert current is not None
    assert [item.status for item in current.items] == [
        CsvReviewResolutionItemStatus.ACCEPTED,
        CsvReviewResolutionItemStatus.STALE,
    ]


async def test_typed_entity_references_require_exact_live_catalog_identity() -> None:
    row = _row(1)
    store, session = await _seed_store(row)
    account_id = UUID("00000000-0000-0000-0000-000000000301")
    category_root_id = UUID("00000000-0000-0000-0000-000000000302")
    category_id = UUID("00000000-0000-0000-0000-000000000303")
    run, items = await _terminal_run(
        store,
        session,
        selected_rows=(row,),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(row.id,), target_id=None),
                basis_rows=(row,),
                action=ClassifyRowAction(
                    kind="classify_row",
                    transaction_type="expense",
                    source_account=AccountReference(
                        reference_kind="existing_account",
                        id=str(account_id),
                        name="Cash",
                        currency="CNY",
                    ),
                    category=CategoryReference(
                        reference_kind="existing_category",
                        id=str(category_id),
                        name="Dining",
                        path=("Expense", "Dining"),
                        transaction_type="expense",
                    ),
                ),
            ),
        ),
    )
    assert run.status is CsvReviewResolutionRunStatus.READY
    account_references, category_references = _review_action_catalog_references(items)
    accounts = {account_id: ("Cash", "CNY", None)}
    categories = {
        category_root_id: (None, "Expense", "expense"),
        category_id: (category_root_id, "Dining", "expense"),
    }

    assert _review_action_catalog_records_match(
        account_references=account_references,
        category_references=category_references,
        account_records=accounts,
        category_records=categories,
    )
    assert not _review_action_catalog_records_match(
        account_references=account_references,
        category_references=category_references,
        account_records={account_id: ("Cash", "CNY", datetime.now(UTC))},
        category_records=categories,
    )
    assert not _review_action_catalog_records_match(
        account_references=account_references,
        category_references=category_references,
        account_records=accounts,
        category_records={
            category_root_id: (None, "Spending", "expense"),
            category_id: (category_root_id, "Dining", "expense"),
        },
    )


async def test_pending_entities_materialize_atomically_with_immutable_proposal() -> (
    None
):
    row = _row(1)
    store, session = await _seed_store(row)
    _run, items = await _terminal_run(
        store,
        session,
        selected_rows=(row,),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(row.id,), target_id=None),
                basis_rows=(row,),
                action=ConfirmEntitiesAction(
                    kind="confirm_entities",
                    entity_kind="account",
                    assignments=(
                        EntityAssignment(
                            row_id=row.id,
                            field="account",
                            source_value="Cash",
                            entity=PendingAccountReference(
                                reference_kind="pending_account",
                                proposal_key="account:cash",
                                name="Cash Wallet",
                                currency="CNY",
                                account_type="asset",
                            ),
                        ),
                    ),
                ),
                atomic_group_id="entity-group-1",
            ),
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(row.id,), target_id=None),
                basis_rows=(row,),
                action=ConfirmEntitiesAction(
                    kind="confirm_entities",
                    entity_kind="category",
                    assignments=(
                        EntityAssignment(
                            row_id=row.id,
                            field="category",
                            source_value="Dining",
                            entity=PendingCategoryReference(
                                reference_kind="pending_category",
                                proposal_key="category:dining",
                                name="Dining",
                                path=("Expense", "Dining"),
                                transaction_type="expense",
                            ),
                        ),
                    ),
                ),
                atomic_group_id="entity-group-1",
                capability_id="category",
            ),
        ),
    )

    (
        accepted_session,
        accepted_update,
        newly_accepted,
    ) = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=items[0].id,
        owner_user_id=OWNER,
        version=session.version,
    )
    (accepted_row,) = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={row.id},
    )

    expected_account_id = str(
        csv_store_module._pending_entity_identity(
            ledger_id=session.ledger_id,
            reference_kind="pending_account",
            proposal_key="account:cash",
        )
    )
    assert accepted_row.normalized_data["account"]["id"] == expected_account_id
    assert accepted_row.normalized_data["account"]["name"] == "Cash Wallet"
    assert accepted_session.account_matches[0]["entity_id"] == expected_account_id
    assert accepted_session.entity_setup["accounts_confirmed_at"]
    assert accepted_session.entity_setup["categories_confirmed_at"]
    assert newly_accepted
    assert {item.id for item in accepted_update.items} == {item.id for item in items}
    assert all(
        isinstance(
            item.action.assignments[0].entity,
            (PendingAccountReference, PendingCategoryReference),
        )
        for item in accepted_update.items
        if isinstance(item.action, ConfirmEntitiesAction)
    )


async def test_conflicting_pending_entity_key_fails_without_draft_writes() -> None:
    row = _row(1)
    store, session = await _seed_store(row)
    run, items = await _terminal_run(
        store,
        session,
        selected_rows=(row,),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(row.id,), target_id=None),
                basis_rows=(row,),
                action=ConfirmEntitiesAction(
                    kind="confirm_entities",
                    entity_kind="account",
                    assignments=(
                        EntityAssignment(
                            row_id=row.id,
                            field="account",
                            source_value="Cash",
                            entity=PendingAccountReference(
                                reference_kind="pending_account",
                                proposal_key="account:conflict",
                                name="Cash Wallet",
                                currency="CNY",
                                account_type="asset",
                            ),
                        ),
                        EntityAssignment(
                            row_id=row.id,
                            field="account",
                            source_value="Wallet",
                            entity=PendingAccountReference(
                                reference_kind="pending_account",
                                proposal_key="account:conflict",
                                name="Different Wallet",
                                currency="USD",
                                account_type="asset",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    with pytest.raises(CsvImportStateError, match="conflicting definitions"):
        await store.accept_review_resolution_item(
            session_id=session.id,
            item_id=items[0].id,
            owner_user_id=OWNER,
            version=session.version,
        )

    (unchanged,) = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={row.id},
    )
    current_run = await store.get_review_resolution_run(
        session_id=session.id,
        run_id=run.id,
        owner_user_id=OWNER,
    )
    assert unchanged.normalized_data == row.normalized_data
    assert current_run is not None
    assert {item.status for item in current_run.items} == {
        CsvReviewResolutionItemStatus.RESOLVED
    }


async def test_duplicate_live_snapshot_drift_is_rejected() -> None:
    row = _row(1)
    store, session = await _seed_store(row)
    transaction_id = UUID("00000000-0000-0000-0000-000000000401")
    account_id = UUID("00000000-0000-0000-0000-000000000402")
    category_id = UUID("00000000-0000-0000-0000-000000000403")
    run, _items = await _terminal_run(
        store,
        session,
        selected_rows=(row,),
        item_factory=lambda current_run: (
            replace(
                _action_item(
                    run=current_run,
                    session=session,
                    scope=ReviewScope(
                        kind="duplicate_match",
                        row_ids=(row.id,),
                        target_id=str(transaction_id),
                    ),
                    basis_rows=(row,),
                    action=DecideDuplicateAction(
                        kind="decide_duplicate",
                        match_transaction_id=str(transaction_id),
                        decision="not_duplicate",
                    ),
                ),
                basis=build_review_basis(
                    session_version=session.version,
                    mapping=session.mapping,
                    rows=(row,),
                    account_matches=session.account_matches,
                    category_matches=session.category_matches,
                    target={
                        "duplicate_candidate": {
                            "transaction_id": str(transaction_id),
                            "date": "2026-08-01",
                            "amount": "42.00",
                            "currency": "CNY",
                            "description": "Coffee 1",
                            "account_id": str(account_id),
                            "category_id": str(category_id),
                            "transaction_type": "expense",
                        }
                    },
                ),
            ),
        ),
    )
    snapshots = _duplicate_candidate_snapshots(run.items)
    assert snapshots is not None
    records = {
        transaction_id: (
            account_id,
            "2026-08-01",
            Decimal("42.0000"),
            "CNY",
            "Coffee 1",
            category_id,
            "expense",
        )
    }
    assert _duplicate_candidate_records_match(
        snapshots=snapshots,
        records=records,
    )
    assert not _duplicate_candidate_records_match(
        snapshots=snapshots,
        records={
            transaction_id: (
                account_id,
                "2026-08-01",
                Decimal("43.0000"),
                "CNY",
                "Coffee 1",
                category_id,
                "expense",
            )
        },
    )


async def test_atomic_group_validation_failure_rolls_back_every_action() -> None:
    first = _row(1)
    second = _row(2)
    store, session = await _seed_store(first, second)
    run, items = await _terminal_run(
        store,
        session,
        selected_rows=(first, second),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(first.id,), target_id=None),
                basis_rows=(first, second),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
                atomic_group_id="transfer-group-1",
            ),
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(second.id,), target_id=None),
                basis_rows=(first, second),
                action=SetSettlementAction(
                    kind="set_settlement",
                    settled_amount=Decimal("42.00"),
                    settled_currency="CNY",
                    confirmed=True,
                ),
                atomic_group_id="transfer-group-1",
                capability_id="fx_settlement",
            ),
        ),
    )

    with pytest.raises(CsvImportStateError, match="no longer current"):
        await store.accept_review_resolution_item(
            session_id=session.id,
            item_id=items[0].id,
            owner_user_id=OWNER,
            version=session.version,
        )

    current_run = await store.get_review_resolution_run(
        session_id=session.id,
        run_id=run.id,
        owner_user_id=OWNER,
    )
    assert current_run is not None
    assert {item.status for item in current_run.items} == {
        CsvReviewResolutionItemStatus.STALE
    }
    assert set(current_run.row_statuses.values()) == {"stale"}
    current_rows = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={first.id, second.id},
    )
    assert all("currency" not in row.normalized_data for row in current_rows)
    assert all("settled_amount" not in row.normalized_data for row in current_rows)


async def test_needs_user_outcome_cannot_be_accepted() -> None:
    row = _row(1)
    store, session = await _seed_store(row)
    _run, items = await _terminal_run(
        store,
        session,
        selected_rows=(row,),
        item_factory=lambda current_run: (
            _needs_user_item(run=current_run, session=session, row=row),
        ),
        row_status="needs_user",
    )

    with pytest.raises(CsvImportStateError, match="Only resolved review proposals"):
        await store.accept_review_resolution_item(
            session_id=session.id,
            item_id=items[0].id,
            owner_user_id=OWNER,
            version=session.version,
        )


async def test_reject_is_idempotent_and_never_applies_the_action() -> None:
    row = _row(1)
    store, session = await _seed_store(row)
    run, items = await _terminal_run(
        store,
        session,
        selected_rows=(row,),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(row.id,), target_id=None),
                basis_rows=(row,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            ),
        ),
    )

    rejected = await store.reject_review_resolution_item(
        session_id=session.id,
        item_id=items[0].id,
        owner_user_id=OWNER,
    )
    retried = await store.reject_review_resolution_item(
        session_id=session.id,
        item_id=items[0].id,
        owner_user_id=OWNER,
    )

    assert rejected.items[0].status is CsvReviewResolutionItemStatus.REJECTED
    assert retried == rejected
    assert rejected.affected_row_ids == (row.id,)
    assert rejected.row_statuses == {str(row.id): "needs_user"}
    payload = CsvReviewResolutionResultResponse.from_domain(rejected).model_dump(
        mode="json"
    )
    assert payload["event"] == "resolution_result"
    assert payload["affected_row_ids"] == [str(row.id)]
    assert payload["items"][0]["status"] == "rejected"
    assert payload["published_at"] is None
    current_run = await store.get_review_resolution_run(
        session_id=session.id,
        run_id=run.id,
        owner_user_id=OWNER,
    )
    assert current_run is not None
    assert current_run.row_statuses[str(row.id)] == "needs_user"
    (current_row,) = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={row.id},
    )
    assert "currency" not in current_row.normalized_data


async def test_fully_rejected_ready_run_does_not_block_same_selection_retry() -> None:
    row = _row(1)
    store, session = await _seed_store(row)
    first_run, items = await _terminal_run(
        store,
        session,
        selected_rows=(row,),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(row.id,), target_id=None),
                basis_rows=(row,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            ),
        ),
    )
    await store.reject_review_resolution_item(
        session_id=session.id,
        item_id=items[0].id,
        owner_user_id=OWNER,
    )

    retried = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(row.id,),
        provider=first_run.provider,
        model=first_run.model,
        provider_mode=first_run.provider_mode,
        prompt_version=first_run.prompt_version,
    )

    assert retried.should_dispatch
    assert retried.run.id != first_run.id
    terminalized = await store.get_review_resolution_run(
        session_id=session.id,
        run_id=first_run.id,
        owner_user_id=OWNER,
    )
    assert terminalized is not None
    assert terminalized.status is CsvReviewResolutionRunStatus.FAILED


async def test_ready_run_with_needs_user_outcome_is_reused() -> None:
    row = _row(1)
    store, session = await _seed_store(row)
    first_run, _items = await _terminal_run(
        store,
        session,
        selected_rows=(row,),
        item_factory=lambda current_run: (
            _needs_user_item(run=current_run, session=session, row=row),
        ),
        row_status="needs_user",
    )

    reused = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(row.id,),
        provider=first_run.provider,
        model=first_run.model,
        provider_mode=first_run.provider_mode,
        prompt_version=first_run.prompt_version,
    )

    assert not reused.should_dispatch
    assert reused.run.id == first_run.id


async def test_rejecting_one_atomic_item_rejects_the_whole_group() -> None:
    first = _row(1)
    second = _row(2)
    store, session = await _seed_store(first, second)
    run, items = await _terminal_run(
        store,
        session,
        selected_rows=(first, second),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(first.id,), target_id=None),
                basis_rows=(first, second),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
                atomic_group_id="transfer-group-1",
            ),
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(second.id,), target_id=None),
                basis_rows=(first, second),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
                atomic_group_id="transfer-group-1",
            ),
        ),
    )

    rejected = await store.reject_review_resolution_item(
        session_id=session.id,
        item_id=items[0].id,
        owner_user_id=OWNER,
    )

    current_run = await store.get_review_resolution_run(
        session_id=session.id,
        run_id=run.id,
        owner_user_id=OWNER,
    )
    assert current_run is not None
    assert set(rejected.affected_row_ids) == {first.id, second.id}
    assert {item.status for item in rejected.items} == {
        CsvReviewResolutionItemStatus.REJECTED
    }
    assert {item.status for item in current_run.items} == {
        CsvReviewResolutionItemStatus.REJECTED
    }
    assert set(current_run.row_statuses.values()) == {"needs_user"}


async def test_active_run_reuse_is_pinned_and_expired_lease_is_terminated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = _row(1)
    store, session = await _seed_store(row)
    clock = datetime(2026, 8, 4, 10, 0, tzinfo=UTC)

    class TestClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock if tz is not None else clock.replace(tzinfo=None)

    monkeypatch.setattr(csv_store_module, "datetime", TestClock)
    first = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(row.id,),
        provider="deepseek",
        model="deepseek-chat",
        provider_mode="direct",
        prompt_version="csv-review-v1",
    )
    reused = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(row.id,),
        provider="deepseek",
        model="deepseek-chat",
        provider_mode="direct",
        prompt_version="csv-review-v1",
    )
    assert reused.run.id == first.run.id
    assert reused.should_dispatch is False

    pinned_elsewhere = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(row.id,),
        provider="qwen",
        model="qwen3.5-plus",
        provider_mode="direct",
        prompt_version="csv-review-v1",
    )
    assert pinned_elsewhere.run.id != first.run.id
    assert pinned_elsewhere.run.provider == "qwen"
    assert pinned_elsewhere.run.model == "qwen3.5-plus"

    clock = clock + timedelta(minutes=3)
    replacement = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(row.id,),
        provider="deepseek",
        model="deepseek-chat",
        provider_mode="direct",
        prompt_version="csv-review-v1",
    )
    assert replacement.run.id != first.run.id
    assert replacement.should_dispatch is True
    expired = await store.get_review_resolution_run(
        session_id=session.id,
        run_id=first.run.id,
        owner_user_id=OWNER,
    )
    assert expired is not None
    assert expired.status is CsvReviewResolutionRunStatus.FAILED
    assert expired.stage == "failed"
    assert expired.lease_owner is None
    assert expired.lease_expires_at is None


async def test_only_one_physical_delivery_can_claim_a_logical_run() -> None:
    row = _row(1)
    store, session = await _seed_store(row)
    claim = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(row.id,),
        provider="deepseek",
        model="deepseek-chat",
        provider_mode="direct",
        prompt_version="csv-review-v1",
    )

    claimed = await store.mark_review_resolution_working(
        run_id=claim.run.id,
        owner_user_id=OWNER,
        lease_owner="delivery-1",
    )
    with pytest.raises(CsvReviewResolutionLeaseConflict):
        await store.mark_review_resolution_working(
            run_id=claim.run.id,
            owner_user_id=OWNER,
            lease_owner="delivery-2",
        )

    current = await store.get_review_resolution_run(
        session_id=session.id,
        run_id=claim.run.id,
        owner_user_id=OWNER,
    )
    assert current is not None
    assert current.status is CsvReviewResolutionRunStatus.WORKING
    assert current.lease_owner == claimed.lease_owner == "delivery-1"


async def test_failure_preserves_rows_that_already_reached_a_terminal_state() -> None:
    first = _row(1)
    second = _row(2)
    store, session = await _seed_store(first, second)
    claim = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(first.id, second.id),
        provider="deepseek",
        model="deepseek-chat",
        provider_mode="direct",
        prompt_version="csv-review-v1",
    )
    await store.mark_review_resolution_working(
        run_id=claim.run.id,
        owner_user_id=OWNER,
        lease_owner="delivery-1",
    )
    await store.record_review_resolution_result(
        run_id=claim.run.id,
        owner_user_id=OWNER,
        affected_row_ids=(first.id,),
        items=(),
        row_statuses={str(first.id): "ready"},
    )

    failed = await store.fail_review_resolution_run(
        run_id=claim.run.id,
        owner_user_id=OWNER,
        error="Redis publish timed out",
        failure_stage="transport_failed",
    )
    retried = await store.fail_review_resolution_run(
        run_id=claim.run.id,
        owner_user_id=OWNER,
        error="Redis publish timed out",
        failure_stage="transport_failed",
    )

    assert failed.row_statuses == {
        str(first.id): "ready",
        str(second.id): "failed",
    }
    assert retried.row_statuses == failed.row_statuses
    assert failed.resolution_status_counts["resolved"] == 1
    assert failed.resolution_status_counts["failed"] == 1


async def test_accepts_a_resolved_item_after_another_row_fails_the_run() -> None:
    resolved_row = _row(1)
    failed_row = _row(2)
    store, session = await _seed_store(resolved_row, failed_row)
    claim = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(resolved_row.id, failed_row.id),
        provider="deepseek",
        model="deepseek-chat",
        provider_mode="direct",
        prompt_version="csv-review-v1",
    )
    run = await store.mark_review_resolution_working(
        run_id=claim.run.id,
        owner_user_id=OWNER,
        lease_owner="delivery-1",
    )
    resolved_item = _action_item(
        run=run,
        session=session,
        scope=ReviewScope(
            kind="row",
            row_ids=(resolved_row.id,),
            target_id=None,
        ),
        basis_rows=(resolved_row,),
        action=SetCurrencyAction(kind="set_currency", currency="CNY"),
    )
    await store.record_review_resolution_result(
        run_id=run.id,
        owner_user_id=OWNER,
        affected_row_ids=(resolved_row.id,),
        items=(resolved_item,),
        row_statuses={str(resolved_row.id): "ready"},
    )
    failed = await store.fail_review_resolution_run(
        run_id=run.id,
        owner_user_id=OWNER,
        error="One row could not be resolved",
    )

    assert failed.status is CsvReviewResolutionRunStatus.FAILED
    assert failed.row_statuses == {
        str(resolved_row.id): "ready",
        str(failed_row.id): "failed",
    }

    (
        accepted_session,
        accepted_update,
        newly_accepted,
    ) = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=resolved_item.id,
        owner_user_id=OWNER,
        version=session.version,
    )

    assert newly_accepted
    assert accepted_session.version == session.version + 1
    assert accepted_update.items[0].status is CsvReviewResolutionItemStatus.ACCEPTED
    assert accepted_update.row_statuses == {str(resolved_row.id): "accepted"}
    (updated_row,) = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={resolved_row.id},
    )
    assert updated_row.normalized_data["currency"] == "CNY"


async def test_accepts_multiple_recurring_items_after_a_partial_run_failure() -> None:
    first = _row(1)
    second = _row(2)
    third = _row(3)
    failed_row = _row(4)
    store, session = await _seed_store(first, second, third, failed_row)
    first, second, third, failed_row = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={first.id, second.id, third.id, failed_row.id},
    )
    candidates = (
        {
            "merchant": "Subscription 1",
            "currency": "CNY",
            "amount": "42.00",
            "cadence": "monthly",
            "row_indexes": [0],
            "row_numbers": [1],
        },
        {
            "merchant": "Subscription 2",
            "currency": "CNY",
            "amount": "42.00",
            "cadence": "monthly",
            "row_indexes": [1],
            "row_numbers": [2],
        },
        {
            "merchant": "Subscription 3",
            "currency": "CNY",
            "amount": "42.00",
            "cadence": "monthly",
            "row_indexes": [2],
            "row_numbers": [3],
        },
    )
    session = replace(
        session,
        mapping={
            **session.mapping,
            "candidate_proposals": {"subscriptions": list(candidates)},
        },
    )
    store._sessions[session.id] = session
    claim = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(first.id, second.id, third.id, failed_row.id),
        provider="deepseek",
        model="deepseek-chat",
        provider_mode="direct",
        prompt_version="csv-review-v1",
    )
    run = await store.mark_review_resolution_working(
        run_id=claim.run.id,
        owner_user_id=OWNER,
        lease_owner="delivery-recurring",
    )

    def recurring_item(row: CsvImportRow, candidate_id: str) -> CsvReviewResolutionItem:
        return _action_item(
            run=run,
            session=session,
            scope=ReviewScope(
                kind="recurring_candidate",
                row_ids=(row.id,),
                target_id=candidate_id,
            ),
            basis_rows=(row,),
            action=build_review_recurring_action(
                candidate_id=candidate_id,
                classification="subscription",
                details={
                    "name": f"Subscription {row.row_number}",
                    "currency": "CNY",
                    "amount": "42.00",
                    "schedule": {
                        "frequency": "monthly",
                        "effective_from": f"2026-08-{row.row_number:02d}",
                        "timezone": "Asia/Hong_Kong",
                    },
                },
                confirmed_fields=("recurring_type", "schedule"),
            ),
            capability_id="recurring",
        )

    first_candidate_id = recurring_candidate_id("subscription", candidates[0])
    second_candidate_id = recurring_candidate_id("subscription", candidates[1])
    third_candidate_id = recurring_candidate_id("subscription", candidates[2])
    first_item = recurring_item(first, first_candidate_id)
    second_item = recurring_item(second, second_candidate_id)
    third_item = recurring_item(third, third_candidate_id)
    await store.record_review_resolution_result(
        run_id=run.id,
        owner_user_id=OWNER,
        affected_row_ids=(first.id,),
        items=(first_item,),
        row_statuses={str(first.id): "ready"},
    )
    await store.record_review_resolution_result(
        run_id=run.id,
        owner_user_id=OWNER,
        affected_row_ids=(second.id,),
        items=(second_item,),
        row_statuses={str(second.id): "ready"},
    )
    await store.record_review_resolution_result(
        run_id=run.id,
        owner_user_id=OWNER,
        affected_row_ids=(third.id,),
        items=(third_item,),
        row_statuses={str(third.id): "ready"},
    )
    await store.fail_review_resolution_run(
        run_id=run.id,
        owner_user_id=OWNER,
        error="One row could not be resolved",
    )

    (current_first,) = await store.get_rows_by_ids(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={first.id},
    )
    assert review_basis_is_current(
        first_item.basis,
        session_version=session.version,
        mapping=session.mapping,
        rows=(current_first,),
        account_matches=session.account_matches,
        category_matches=session.category_matches,
    )

    first_session, _, first_accepted = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=first_item.id,
        owner_user_id=OWNER,
        version=session.version,
    )
    (
        second_session,
        second_update,
        second_accepted,
    ) = await store.accept_review_resolution_item(
        session_id=session.id,
        item_id=second_item.id,
        owner_user_id=OWNER,
        version=first_session.version,
    )

    assert first_accepted
    assert second_accepted
    assert second_session.version == first_session.version + 1
    assert second_update.items[0].status is CsvReviewResolutionItemStatus.ACCEPTED
    assert set(second_session.mapping["recurring_reviews"]) == {
        first_candidate_id,
        second_candidate_id,
    }

    externally_edited = replace(
        second_session,
        version=second_session.version + 1,
        mapping={**second_session.mapping, "external_mapping_edit": True},
    )
    store._sessions[session.id] = externally_edited
    with pytest.raises(CsvImportStateError, match="no longer current"):
        await store.accept_review_resolution_item(
            session_id=session.id,
            item_id=third_item.id,
            owner_user_id=OWNER,
            version=externally_edited.version,
        )


async def test_expired_queued_and_working_leases_cannot_be_revived(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = _row(1)
    store, session = await _seed_store(row)
    clock = datetime(2026, 8, 4, 10, 0, tzinfo=UTC)

    class TestClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock if tz is not None else clock.replace(tzinfo=None)

    monkeypatch.setattr(csv_store_module, "datetime", TestClock)
    queued = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(row.id,),
        provider="deepseek",
        model="deepseek-chat",
        provider_mode="direct",
        prompt_version="csv-review-v1",
    )
    clock += timedelta(minutes=3)
    with pytest.raises(CsvReviewResolutionLeaseConflict, match="expired"):
        await store.mark_review_resolution_working(
            run_id=queued.run.id,
            owner_user_id=OWNER,
            lease_owner="late-delivery",
        )
    expired_queued = await store.get_review_resolution_run(
        session_id=session.id,
        run_id=queued.run.id,
        owner_user_id=OWNER,
    )
    assert expired_queued is not None
    assert expired_queued.status is CsvReviewResolutionRunStatus.FAILED

    working = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id=OWNER,
        version=session.version,
        row_ids=(row.id,),
        provider="deepseek",
        model="deepseek-chat",
        provider_mode="direct",
        prompt_version="csv-review-v1",
    )
    claimed = await store.mark_review_resolution_working(
        run_id=working.run.id,
        owner_user_id=OWNER,
        lease_owner="delivery-2",
    )
    assert claimed.lease_expires_at is not None
    clock += timedelta(minutes=3)
    with pytest.raises(CsvReviewResolutionLeaseConflict, match="expired"):
        await store.heartbeat_review_resolution_run(
            run_id=working.run.id,
            owner_user_id=OWNER,
            lease_owner="delivery-2",
        )
    expired_working = await store.get_review_resolution_run(
        session_id=session.id,
        run_id=working.run.id,
        owner_user_id=OWNER,
    )
    assert expired_working is not None
    assert expired_working.status is CsvReviewResolutionRunStatus.FAILED


class _AnalysisDispatcher:
    def __init__(self) -> None:
        self.analysis_versions: list[int] = []

    async def enqueue_analysis(
        self,
        _session_id: str,
        version: int,
        _owner_user_id: str,
    ) -> str:
        self.analysis_versions.append(version)
        return f"analysis-{version}"


async def _ledger_id(_owner_user_id: str) -> UUID:
    return LEDGER_ID


async def test_session_action_overlay_stays_on_its_evidence_rows() -> None:
    first = _row(1)
    second = _row(2)
    store, session = await _seed_store(first, second)
    next_mapping = {
        **session.mapping,
        "currency": {"constant": "CNY"},
    }
    _run, items = await _terminal_run(
        store,
        session,
        selected_rows=(first, second),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="session", row_ids=(), target_id=None),
                basis_rows=(first,),
                action=UpdateMappingAction(
                    kind="update_mapping",
                    mapping=next_mapping,
                    reanalyze=True,
                ),
            ),
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="row", row_ids=(second.id,), target_id=None),
                basis_rows=(second,),
                action=SetCurrencyAction(kind="set_currency", currency="CNY"),
            ),
        ),
    )

    statuses, by_row = await store.get_review_resolution_overlay(
        session_id=session.id,
        owner_user_id=OWNER,
        row_ids={first.id, second.id},
    )

    assert statuses == {first.id: "ready", second.id: "ready"}
    assert {item.id for item in by_row[first.id]} == {items[0].id}
    assert {item.id for item in by_row[second.id]} == {items[1].id}


async def test_mapping_accept_reanalyzes_once_and_retry_reuses_the_acceptance() -> None:
    row = _row(1)
    store, session = await _seed_store(row)
    next_mapping = {
        **session.mapping,
        "currency": {"constant": "CNY"},
    }
    _run, items = await _terminal_run(
        store,
        session,
        selected_rows=(row,),
        item_factory=lambda current_run: (
            _action_item(
                run=current_run,
                session=session,
                scope=ReviewScope(kind="session", row_ids=(), target_id=None),
                basis_rows=(row,),
                action=UpdateMappingAction(
                    kind="update_mapping",
                    mapping=next_mapping,
                    reanalyze=True,
                ),
            ),
        ),
    )
    dispatcher = _AnalysisDispatcher()
    service = CsvImportService(
        store=store,
        task_dispatcher=dispatcher,
        ledger_id_resolver=_ledger_id,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )

    queued, accepted_update = await service.accept_review_resolution_item(
        owner_user_id=OWNER,
        session_id=session.id,
        item_id=items[0].id,
        version=session.version,
    )

    assert queued.status is CsvImportStatus.QUEUED
    assert queued.mapping["currency"] == {"constant": "CNY"}
    assert accepted_update.items[0].status is CsvReviewResolutionItemStatus.ACCEPTED
    assert dispatcher.analysis_versions == [queued.version]

    retried, retried_update = await service.accept_review_resolution_item(
        owner_user_id=OWNER,
        session_id=session.id,
        item_id=items[0].id,
        version=session.version,
    )

    assert retried.version == queued.version
    assert retried_update == accepted_update
    assert dispatcher.analysis_versions == [queued.version]
