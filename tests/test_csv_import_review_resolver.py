from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import pytest

from vestry.imports.analysis import CsvImportAnalysisContext
from vestry.imports.contracts import (
    CsvImportProgress,
    CsvImportRow,
    CsvImportSession,
    CsvImportStatus,
    CsvReviewResolutionItem,
    CsvReviewResolutionItemStatus,
)
from vestry.imports.errors import CsvImportStateError
from vestry.imports.matching import ExistingAccount, ExistingCategory
from vestry.imports.reconcile import reconcile_row_issues
from vestry.imports.review_resolution_agent import ConfiguredCsvResolutionRuntime
from vestry.imports.review_resolver import (
    ReviewResolutionCapacityError,
    resolve_selected_review_rows,
    row_basis_fingerprint,
)
from vestry.imports.store import InMemoryCsvImportStore
from vestry.runtime.loop.model_loop import RuntimeCompleted
from vestry.runtime.model_routing import (
    ModelSlot,
    SlotOverride,
    UserModelPreferences,
    preferences_scope,
)


class ScriptedResolverRuntime:
    provider = "test-provider"
    model = "test-model"

    def __init__(self, decisions: list[dict[str, Any]]) -> None:
        self.decisions = decisions
        self.requested_aliases: list[str] = []
        self.rows: list[dict[str, Any]] = []
        self.catalogs: dict[str, list[list[str]]] = {}
        self.tool_names: set[str] = set()

    async def stream(self, *, input_items, tool_registry, **_kwargs):
        request = json.loads(input_items[0]["content"])
        self.requested_aliases = [item["row"] for item in request["rows"]]
        self.tool_names = set(tool_registry.custom_tool_handlers)
        self.rows = request["rows"]
        self.catalogs = request["catalogs"]
        if self.decisions:
            if len(self.decisions) > 1 and all(
                decision.get("destination_account") for decision in self.decisions
            ):
                await tool_registry.custom_tool_handlers["submit_csv_transfer_group"](
                    {
                        "decisions": [
                            {**decision, "evidence": "test evidence"}
                            for decision in self.decisions
                        ]
                    }
                )
            else:
                for decision in self.decisions:
                    await tool_registry.custom_tool_handlers["submit_csv_resolution"](
                        {
                            "decision": {
                                **decision,
                                "evidence": "test evidence",
                            }
                        }
                    )
        yield RuntimeCompleted(response_id="test", usage={})


class NoopResolverRuntime(ScriptedResolverRuntime):
    def __init__(self) -> None:
        super().__init__([])


@pytest.mark.parametrize(
    ("provider", "model", "mode"),
    [
        ("deepseek", "deepseek-v4-flash", "deepseek-v4-flash-effort-high"),
        ("qwen", "Qwen3.6-27B", "qwen3.6-27b-thinking"),
        ("glm", "glm-5.1", "glm-5.1-thinking"),
    ],
)
async def test_configured_review_resolver_honors_csv_import_model_preference(
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    model: str,
    mode: str,
) -> None:
    calls: list[tuple[Any, Any]] = []

    def resolve_client(slot, *, provider_registry):
        from vestry.runtime.model_routing import resolve

        binding = resolve(slot)
        calls.append((binding, provider_registry))
        return object(), binding

    registry = object()
    monkeypatch.setattr(
        "vestry.imports.review_resolution_agent.resolve_provider_client",
        resolve_client,
    )
    monkeypatch.setattr(
        "vestry.imports.review_resolution_agent.get_runtime_provider_registry",
        lambda: registry,
    )
    preferences = UserModelPreferences(
        overrides={
            ModelSlot.CSV_IMPORT: SlotOverride(
                provider=provider,
                model=model,
                enabled=True,
                mode=mode,
            )
        }
    )

    with preferences_scope(preferences):
        runtime = ConfiguredCsvResolutionRuntime()

    assert runtime.provider == provider
    assert runtime.model == model
    assert calls[0][0].mode == mode
    assert calls[0][1] is registry


def _row(
    number: int,
    *,
    transaction_type: str = "expense",
    category: dict[str, Any] | None = None,
    issues: tuple[dict[str, Any], ...] = (),
    extra: dict[str, Any] | None = None,
) -> CsvImportRow:
    normalized = {
        "date": "2026-07-01",
        "description": f"Merchant {number}",
        "amount": 12.5,
        "currency": "HKD",
        "account": {"id": "account-1", "name": "Card"},
        "transaction_type": transaction_type,
        **(extra or {}),
    }
    if category is not None:
        normalized["category"] = category
    return CsvImportRow(
        id=UUID(int=100 + number),
        row_number=number,
        raw_data={"merchant": f"Merchant {number}"},
        normalized_data=normalized,
        confidence=0.8,
        decision="include",
        issues=issues,
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )


def _context() -> CsvImportAnalysisContext:
    return CsvImportAnalysisContext(
        accounts=(
            ExistingAccount("account-1", "Card", "HKD"),
            ExistingAccount("account-2", "Savings", "HKD"),
        ),
        categories=(
            ExistingCategory("category-expense", "Subscriptions", "expense"),
            ExistingCategory("category-income", "Salary", "income"),
        ),
    )


async def test_resolver_sends_only_selected_unresolved_rows_and_chooses_leaf_id() -> (
    None
):
    missing = _row(
        1,
        issues=({"code": "missing_category", "field": "category"},),
    )
    complete = _row(
        2,
        category={
            "id": "category-expense",
            "name": "Subscriptions",
            "type": "expense",
        },
    )
    runtime = ScriptedResolverRuntime(
        [{"row": "r0", "category": "c0", "confidence": 0.94}]
    )

    items, statuses = await resolve_selected_review_rows(
        run_id=UUID(int=1),
        session_id=UUID(int=2),
        rows=(missing, complete),
        context=_context(),
        runtime=runtime,
    )

    assert runtime.requested_aliases == ["r0"]
    assert set(runtime.tool_names) == {
        "submit_csv_resolution",
        "submit_csv_transfer_group",
    }
    assert runtime.catalogs["categories"] == [
        ["c0", "Subscriptions", "expense"],
        ["c1", "Salary", "income"],
    ]
    assert len(items) == 1
    assert items[0].row_id == missing.id
    assert items[0].field == "category"
    assert items[0].proposed_value["id"] == "category-expense"
    assert statuses[str(missing.id)] == "ready"
    assert statuses[str(complete.id)] == "needs_user"


async def test_resolver_validates_type_before_category() -> None:
    row = _row(
        1,
        issues=(
            {"code": "unknown_transaction_direction", "field": "direction"},
            {"code": "missing_category", "field": "category"},
        ),
    )
    runtime = ScriptedResolverRuntime(
        [
            {
                "row": "r0",
                "transaction_type": "income",
                "category": "c1",
                "confidence": 0.91,
            }
        ]
    )

    items, _ = await resolve_selected_review_rows(
        run_id=UUID(int=1),
        session_id=UUID(int=2),
        rows=(row,),
        context=_context(),
        runtime=runtime,
    )

    assert [item.field for item in items] == ["transaction_type", "category"]
    assert items[1].proposed_value["id"] == "category-income"


async def test_runtime_agent_gates_low_confidence_per_submitted_row() -> None:
    first = _row(
        1,
        issues=({"code": "missing_category", "field": "category"},),
    )
    second = _row(
        2,
        issues=({"code": "missing_category", "field": "category"},),
    )
    runtime = ScriptedResolverRuntime(
        [
            {
                "row": "r0",
                "category": "c0",
                "confidence": 0.95,
            },
            {
                "row": "r1",
                "category": "c0",
                "confidence": 0.4,
            },
        ]
    )

    result = await resolve_selected_review_rows(
        run_id=UUID(int=1),
        session_id=UUID(int=2),
        rows=(first, second),
        context=_context(),
        runtime=runtime,
        min_confidence=0.75,
    )
    items, statuses = result

    assert runtime.requested_aliases == ["r0", "r1"]
    assert [item.row_id for item in items] == [first.id]
    assert items[0].source == "resolution_agent"
    assert statuses[str(first.id)] == "ready"
    assert statuses[str(second.id)] == "needs_user"
    assert result.trajectory[-1]["reason"] == "confidence_below_threshold"


async def test_resolution_agent_exhaustion_records_an_explicit_needs_user_reason() -> (
    None
):
    row = _row(
        1,
        issues=({"code": "missing_category", "field": "category"},),
    )
    runtime = NoopResolverRuntime()

    result = await resolve_selected_review_rows(
        run_id=UUID(int=1),
        session_id=UUID(int=2),
        rows=(row,),
        context=_context(),
        runtime=runtime,
        min_confidence=0.75,
    )
    items, statuses = result

    assert items == ()
    assert statuses[str(row.id)] == "needs_user"
    assert result.trajectory[-1]["kind"] == "needs_user"
    assert result.trajectory[-1]["row"] == "r0"
    assert result.trajectory[-1]["reason"] == "review_resolution_requested"


async def test_resolution_agent_repairs_transfer_group_with_mirrored_destinations() -> (
    None
):
    first = replace(
        _row(
            1,
            transaction_type="transfer",
            issues=({"code": "unresolved_account", "field": "counter_account"},),
        ),
        relationship={"classification": "transfer", "related_row_numbers": [2]},
    )
    second = replace(
        _row(
            2,
            transaction_type="transfer",
            issues=({"code": "unresolved_account", "field": "counter_account"},),
            extra={"account": {"id": "account-2", "name": "Savings"}},
        ),
        relationship={"classification": "transfer", "related_row_numbers": [1]},
    )
    runtime = ScriptedResolverRuntime(
        [
            {
                "row": "r0",
                "destination_account": "a1",
                "confidence": 0.95,
            },
            {
                "row": "r1",
                "destination_account": "a0",
                "confidence": 0.95,
            },
        ]
    )

    result = await resolve_selected_review_rows(
        run_id=UUID(int=1),
        session_id=UUID(int=2),
        rows=(first, second),
        context=_context(),
        runtime=runtime,
    )
    items, statuses = result

    assert [
        item.proposed_value["id"] for item in items if item.field == "counter_account"
    ] == [
        "account-2",
        "account-1",
    ]
    assert {item.atomic_group_id for item in items} == {"transfer-rows:1:2"}
    assert statuses == {str(first.id): "ready", str(second.id): "ready"}


async def test_resolver_sends_only_allowlisted_active_mapping_evidence() -> None:
    row = replace(
        _row(
            1,
            issues=({"code": "unknown_transaction_direction", "field": "direction"},),
        ),
        raw_data={
            "direction": "支出",
            "amount": "-12.50",
            "private_note": "must not be sent",
        },
    )
    runtime = ScriptedResolverRuntime(
        [{"row": "r0", "transaction_type": "expense", "confidence": 0.9}]
    )

    await resolve_selected_review_rows(
        run_id=UUID(int=1),
        session_id=UUID(int=2),
        rows=(row,),
        context=_context(),
        runtime=runtime,
        mapping={
            "fields": [
                {
                    "canonical_field": "transaction_type",
                    "source_columns": ["direction"],
                    "strategy": "identity",
                },
                {
                    "canonical_field": "amount",
                    "source_columns": ["amount"],
                    "strategy": "signed_amount",
                },
            ],
            "direction": {
                "column": "direction",
                "values": {"支出": "expense"},
                "amount_sign": "signed",
            },
        },
    )

    evidence = runtime.rows[0]["mapped_evidence"]
    assert evidence["direction"] == {
        "column": "direction",
        "value": "支出",
        "mapped_value": "expense",
        "amount_sign": "signed",
    }
    assert evidence["amount"]["sources"] == [{"column": "amount", "value": "-12.50"}]
    assert "private_note" not in str(evidence)


async def test_resolver_exposes_upstream_category_evidence_for_type_mismatch() -> None:
    row = _row(
        1,
        transaction_type="income",
        category={
            "id": "category-expense",
            "name": "Subscriptions",
            "source_value": "Transfer",
            "type": "expense",
        },
        issues=(
            {
                "code": "category_type_mismatch",
                "field": "category",
                "message": "Choose an income category.",
            },
        ),
    )
    runtime = ScriptedResolverRuntime(
        [{"row": "r0", "category": "c1", "confidence": 0.93}]
    )

    items, statuses = await resolve_selected_review_rows(
        run_id=UUID(int=1),
        session_id=UUID(int=2),
        rows=(row,),
        context=_context(),
        runtime=runtime,
        category_matches=(
            {
                "source_value": "Transfer",
                "entity_id": "category-expense",
                "entity_name": "Subscriptions",
                "category_type": "expense",
                "confidence": 0.8,
            },
            {
                "source_value": "Transfer",
                "entity_id": "category-income",
                "entity_name": "Salary",
                "category_type": "income",
                "confidence": 0.91,
                "matched_via": "ai_suggestion",
            },
        ),
    )

    request = runtime.rows[0]
    assert request["review"][0]["code"] == "category_type_mismatch"
    assert request["current_category"]["type"] == "expense"
    assert {hint["category"] for hint in request["category_hints"]} == {"c0", "c1"}
    assert items[0].proposed_value == {
        "id": "category-income",
        "name": "Salary",
        "type": "income",
    }
    assert statuses[str(row.id)] == "ready"


async def test_resolver_keeps_deterministic_settlement_confirmation_out_of_llm() -> (
    None
):
    row = _row(
        1,
        transaction_type="transfer",
        issues=(
            {
                "code": "settlement_confirmation_required",
                "field": "settlement",
            },
        ),
        extra={
            "counter_account": {"id": "account-2", "name": "Savings"},
            "settled_amount": 12.5,
            "settled_currency": "HKD",
        },
    )
    runtime = NoopResolverRuntime()

    items, statuses = await resolve_selected_review_rows(
        run_id=UUID(int=1),
        session_id=UUID(int=2),
        rows=(row,),
        context=_context(),
        runtime=runtime,
    )

    assert runtime.requested_aliases == []
    assert len(items) == 1
    assert items[0].source == "deterministic"
    assert items[0].field == "settlement_confirmation"
    assert statuses[str(row.id)] == "ready"


async def test_resolver_rejects_more_than_the_product_selection_limit() -> None:
    rows = tuple(
        _row(
            number,
            issues=({"code": "missing_category", "field": "category"},),
        )
        for number in range(1, 502)
    )

    with pytest.raises(ReviewResolutionCapacityError):
        await resolve_selected_review_rows(
            run_id=UUID(int=1),
            session_id=UUID(int=2),
            rows=rows,
            context=_context(),
            runtime=NoopResolverRuntime(),
        )


async def test_resolution_dispatch_is_idempotent_and_recovers_stale_task() -> None:
    now = datetime.now(timezone.utc)
    session = CsvImportSession(
        id=UUID(int=90),
        owner_user_id="owner",
        ledger_id=UUID(int=2),
        status=CsvImportStatus.NEEDS_INPUT,
        filename="rows.csv",
        content_type="text/csv",
        file_size_bytes=1,
        file_sha256="a" * 64,
        schema_fingerprint=None,
        encoding="utf-8",
        delimiter=",",
        header_row=1,
        version=4,
        progress=CsvImportProgress("needs_input", 1, 1),
        task_id=None,
        counts={"total": 1, "included": 1, "excluded": 0},
        mapping={},
        account_matches=(),
        category_matches=(),
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=1),
        created_at=now,
        updated_at=now,
        entity_setup={
            "accounts_confirmed_at": now.isoformat(),
            "categories_confirmed_at": now.isoformat(),
        },
    )
    row = _row(90, issues=({"code": "missing_category", "field": "category"},))
    store = InMemoryCsvImportStore()
    await store.create_session(session, raw_bytes=b"x")
    store._rows[session.id] = [row]

    first = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id="owner",
        version=4,
        row_ids=(row.id,),
        provider="glm",
        model="glm-4.7-flash",
    )
    repeated = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id="owner",
        version=4,
        row_ids=(row.id,),
        provider="glm",
        model="glm-4.7-flash",
    )

    assert first.should_dispatch is True
    assert first.run.task_id == str(first.run.id)
    assert repeated.should_dispatch is False
    assert repeated.run.id == first.run.id

    await store.mark_review_resolution_working(
        run_id=first.run.id,
        owner_user_id="owner",
    )
    recovered = await store.fail_stale_in_progress(
        stale_before=now + timedelta(seconds=1)
    )

    assert recovered == 1
    assert (
        await store.get_latest_active_review_resolution_run(
            session_id=session.id,
            owner_user_id="owner",
        )
        is None
    )
    retry = await store.begin_review_resolution_run(
        session_id=session.id,
        owner_user_id="owner",
        version=4,
        row_ids=(row.id,),
        provider="glm",
        model="glm-4.7-flash",
    )
    assert retry.should_dispatch is True
    assert retry.run.id != first.run.id


async def test_accepting_a_run_applies_values_with_one_version_bump() -> None:
    now = datetime.now(timezone.utc)
    session = CsvImportSession(
        id=UUID(int=1),
        owner_user_id="owner",
        ledger_id=UUID(int=2),
        status=CsvImportStatus.NEEDS_INPUT,
        filename="rows.csv",
        content_type="text/csv",
        file_size_bytes=1,
        file_sha256="a" * 64,
        schema_fingerprint=None,
        encoding="utf-8",
        delimiter=",",
        header_row=1,
        version=4,
        progress=CsvImportProgress("needs_input", 1, 1),
        task_id=None,
        counts={"total": 1, "included": 1, "excluded": 0},
        mapping={},
        account_matches=(),
        category_matches=(),
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=1),
        created_at=now,
        updated_at=now,
        entity_setup={
            "accounts_confirmed_at": now.isoformat(),
            "categories_confirmed_at": now.isoformat(),
        },
    )
    row = _row(
        1,
        issues=({"code": "missing_category", "field": "category"},),
    )
    store = InMemoryCsvImportStore()
    await store.create_session(session, raw_bytes=b"x")
    store._rows[session.id] = [row]
    run = (
        await store.begin_review_resolution_run(
            session_id=session.id,
            owner_user_id="owner",
            version=4,
            row_ids=(row.id,),
            provider="glm",
            model="glm-4.7-flash",
        )
    ).run
    working = await store.mark_review_resolution_working(
        run_id=run.id,
        owner_user_id="owner",
    )
    assert working.status.value == "working"
    assert working.task_id == str(run.id)
    item = CsvReviewResolutionItem(
        id=UUID(int=9),
        run_id=run.id,
        session_id=session.id,
        row_id=row.id,
        checklist_id="category",
        field="category",
        proposed_value={
            "id": "category-expense",
            "name": "Subscriptions",
            "type": "expense",
        },
        source="ai",
        confidence=0.94,
        evidence="Allowed leaf",
        basis_fingerprint=row_basis_fingerprint(
            reconcile_row_issues(row, account_matches=(), edited=False)
        ),
        atomic_group_id=None,
        status=CsvReviewResolutionItemStatus.RESOLVED,
        created_at=now,
        updated_at=now,
    )
    progress = await store.record_review_resolution_row(
        run_id=run.id,
        owner_user_id="owner",
        row_id=row.id,
        items=(item,),
        status="ready",
    )
    assert progress.status.value == "working"
    assert progress.row_statuses[str(row.id)] == "ready"
    assert progress.items == (item,)
    await store.complete_review_resolution_run(
        run_id=run.id,
        owner_user_id="owner",
        items=(item,),
        row_statuses={str(row.id): "ready"},
        provider="glm",
        model="glm-4.7-flash",
        token_usage={},
        trajectory=(
            {
                "kind": "tool_observation",
                "row": "r0",
                "tool": "read_mapped_evidence",
            },
        ),
        prompt_version="csv-resolution-agent-test-v1",
    )
    completed = await store.get_review_resolution_run(
        session_id=session.id,
        run_id=run.id,
        owner_user_id="owner",
    )
    assert completed is not None
    assert completed.items == (item,)

    accepted_session, accepted_run = await store.accept_review_resolution_run(
        session_id=session.id,
        run_id=run.id,
        owner_user_id="owner",
        version=4,
    )

    assert accepted_session.version == 5
    assert (
        store._rows[session.id][0].normalized_data["category"]["id"]
        == "category-expense"
    )
    assert accepted_run.items[0].status is CsvReviewResolutionItemStatus.ACCEPTED
    assert accepted_run.trajectory[0]["tool"] == "read_mapped_evidence"
    assert accepted_run.prompt_version == "csv-resolution-agent-test-v1"


async def test_stale_selected_resolution_returns_row_to_unprocessed_for_rerun() -> None:
    now = datetime.now(timezone.utc)
    session = CsvImportSession(
        id=UUID(int=11),
        owner_user_id="owner",
        ledger_id=UUID(int=2),
        status=CsvImportStatus.NEEDS_INPUT,
        filename="rows.csv",
        content_type="text/csv",
        file_size_bytes=1,
        file_sha256="c" * 64,
        schema_fingerprint=None,
        encoding="utf-8",
        delimiter=",",
        header_row=1,
        version=4,
        progress=CsvImportProgress("needs_input", 1, 1),
        task_id=None,
        counts={"total": 1, "included": 1, "excluded": 0},
        mapping={},
        account_matches=(),
        category_matches=(),
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=1),
        created_at=now,
        updated_at=now,
        entity_setup={
            "accounts_confirmed_at": now.isoformat(),
            "categories_confirmed_at": now.isoformat(),
        },
    )
    row = _row(
        1,
        issues=({"code": "missing_category", "field": "category"},),
    )
    store = InMemoryCsvImportStore()
    await store.create_session(session, raw_bytes=b"x")
    store._rows[session.id] = [row]
    run = (
        await store.begin_review_resolution_run(
            session_id=session.id,
            owner_user_id="owner",
            version=4,
            row_ids=(row.id,),
            provider="glm",
            model="glm-4.7-flash",
        )
    ).run
    item = CsvReviewResolutionItem(
        id=UUID(int=19),
        run_id=run.id,
        session_id=session.id,
        row_id=row.id,
        checklist_id="category",
        field="category",
        proposed_value={
            "id": "category-expense",
            "name": "Subscriptions",
            "type": "expense",
        },
        source="ai",
        confidence=0.94,
        evidence="Allowed leaf",
        basis_fingerprint=row_basis_fingerprint(
            reconcile_row_issues(row, account_matches=(), edited=False)
        ),
        atomic_group_id=None,
        status=CsvReviewResolutionItemStatus.RESOLVED,
        created_at=now,
        updated_at=now,
    )
    await store.complete_review_resolution_run(
        run_id=run.id,
        owner_user_id="owner",
        items=(item,),
        row_statuses={str(row.id): "ready"},
        provider="glm",
        model="glm-4.7-flash",
        token_usage={},
    )

    edited_row = replace(
        row,
        normalized_data={**row.normalized_data, "description": "Edited after resolve"},
    )
    store._rows[session.id] = [edited_row]

    with pytest.raises(
        CsvImportStateError,
        match="no longer clears every review",
    ):
        await store.accept_review_resolution_rows(
            session_id=session.id,
            row_ids=(row.id,),
            owner_user_id="owner",
            version=4,
        )

    statuses, suggestions = await store.get_review_resolution_overlay(
        session_id=session.id,
        owner_user_id="owner",
        row_ids={row.id},
    )
    assert statuses[row.id] == "unprocessed"
    assert suggestions == {}

    rerun = (
        await store.begin_review_resolution_run(
            session_id=session.id,
            owner_user_id="owner",
            version=4,
            row_ids=(row.id,),
            provider="glm",
            model="glm-4.7-flash",
        )
    ).run
    assert rerun.id != run.id
    assert rerun.row_statuses[str(row.id)] == "queued"


async def test_intelligence_resolve_accepts_recurring_detector_prefill() -> None:
    now = datetime.now(timezone.utc)
    mapping = {
        "candidate_proposals": {
            "subscriptions": [
                {
                    "merchant": "Google One",
                    "cadence": "monthly",
                    "amount": "19.99",
                    "currency": "USD",
                    "row_indexes": [0],
                    "confidence": 0.76,
                    "evidence": {
                        "occurrences": 4,
                        "first_date": "2026-03-04",
                        "latest_date": "2026-06-04",
                    },
                }
            ],
            "installments": [],
        }
    }
    session = CsvImportSession(
        id=UUID(int=20),
        owner_user_id="owner",
        ledger_id=UUID(int=2),
        status=CsvImportStatus.NEEDS_INPUT,
        filename="recurring.csv",
        content_type="text/csv",
        file_size_bytes=1,
        file_sha256="b" * 64,
        schema_fingerprint=None,
        encoding="utf-8",
        delimiter=",",
        header_row=1,
        version=4,
        progress=CsvImportProgress("needs_input", 1, 1),
        task_id=None,
        counts={"total": 1, "included": 1, "excluded": 0, "to_review": 1},
        mapping=mapping,
        account_matches=(),
        category_matches=(),
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=1),
        created_at=now,
        updated_at=now,
        entity_setup={
            "accounts_confirmed_at": now.isoformat(),
            "categories_confirmed_at": now.isoformat(),
        },
    )
    row = _row(
        1,
        category={
            "id": "category-expense",
            "name": "Subscriptions",
            "type": "expense",
        },
    )
    store = InMemoryCsvImportStore()
    await store.create_session(session, raw_bytes=b"x")
    store._rows[session.id] = [row]
    run = (
        await store.begin_review_resolution_run(
            session_id=session.id,
            owner_user_id="owner",
            version=4,
            row_ids=(row.id,),
            provider="glm",
            model="glm-4.7-flash",
        )
    ).run
    runtime = NoopResolverRuntime()

    items, statuses = await resolve_selected_review_rows(
        run_id=run.id,
        session_id=session.id,
        rows=(row,),
        context=_context(),
        runtime=runtime,
        mapping=mapping,
    )

    assert runtime.requested_aliases == []
    assert len(items) == 1
    assert items[0].field == "recurring_review"
    assert items[0].source == "deterministic"
    assert items[0].proposed_value["classification"] == "subscription"
    assert items[0].proposed_value["confirmed_fields"] == ["recurring_type"]
    assert statuses[str(row.id)] == "needs_user"

    await store.complete_review_resolution_run(
        run_id=run.id,
        owner_user_id="owner",
        items=items,
        row_statuses=statuses,
        provider="glm",
        model="glm-4.7-flash",
        token_usage={},
    )
    accepted_session, accepted_run = await store.accept_review_resolution_run(
        session_id=session.id,
        run_id=run.id,
        owner_user_id="owner",
        version=4,
    )

    review = next(iter(accepted_session.mapping["recurring_reviews"].values()))
    assert review["classification"] == "subscription"
    assert set(review["confirmed_fields"]) == {
        "recurring_type",
    }
    assert accepted_session.counts["to_review"] == 1
    assert accepted_session.version == 5
    assert accepted_run.items[0].status is CsvReviewResolutionItemStatus.ACCEPTED
