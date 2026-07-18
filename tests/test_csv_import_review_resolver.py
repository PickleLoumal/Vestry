from __future__ import annotations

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
from vestry.imports.matching import ExistingAccount, ExistingCategory
from vestry.imports.reconcile import reconcile_row_issues
from vestry.imports.review_resolver import (
    ReviewResolutionCapacityError,
    resolve_selected_review_rows,
    row_basis_fingerprint,
)
from vestry.imports.store import InMemoryCsvImportStore


class RecordingResolverLlm:
    def __init__(self, decisions: list[dict[str, Any]]) -> None:
        self.decisions = decisions
        self.payloads: list[dict[str, Any]] = []

    async def complete(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.payloads.append(payload)
        return {"decisions": self.decisions}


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


async def test_resolver_sends_only_selected_unresolved_rows_and_chooses_leaf_id(
) -> None:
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
    llm = RecordingResolverLlm(
        [{"row": "r0", "category": "c0", "confidence": 0.94}]
    )

    items, statuses = await resolve_selected_review_rows(
        run_id=UUID(int=1),
        session_id=UUID(int=2),
        rows=(missing, complete),
        context=_context(),
        llm=llm,
    )

    assert len(llm.payloads) == 1
    assert [row["r"] for row in llm.payloads[0]["rows"]] == ["r0"]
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
    llm = RecordingResolverLlm(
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
        llm=llm,
    )

    assert [item.field for item in items] == ["transaction_type", "category"]
    assert items[1].proposed_value["id"] == "category-income"


async def test_resolver_keeps_deterministic_settlement_confirmation_out_of_llm(
) -> None:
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
    llm = RecordingResolverLlm([])

    items, statuses = await resolve_selected_review_rows(
        run_id=UUID(int=1),
        session_id=UUID(int=2),
        rows=(row,),
        context=_context(),
        llm=llm,
    )

    assert llm.payloads == []
    assert len(items) == 1
    assert items[0].source == "deterministic"
    assert items[0].field == "settlement_confirmation"
    assert statuses[str(row.id)] == "ready"


async def test_resolver_rejects_a_selection_larger_than_one_model_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.imports import review_resolver

    monkeypatch.setattr(review_resolver, "MAX_REVIEW_RESOLVER_ESTIMATED_TOKENS", 1)
    row = _row(
        1,
        issues=({"code": "missing_category", "field": "category"},),
    )

    with pytest.raises(ReviewResolutionCapacityError):
        await resolve_selected_review_rows(
            run_id=UUID(int=1),
            session_id=UUID(int=2),
            rows=(row,),
            context=_context(),
            llm=RecordingResolverLlm([]),
        )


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
    run = await store.create_review_resolution_run(
        session_id=session.id,
        owner_user_id="owner",
        version=4,
        row_ids=(row.id,),
    )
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
    await store.complete_review_resolution_run(
        run_id=run.id,
        owner_user_id="owner",
        items=(item,),
        row_statuses={str(row.id): "ready"},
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

    assert accepted_session.version == 5
    assert (
        store._rows[session.id][0].normalized_data["category"]["id"]
        == "category-expense"
    )
    assert accepted_run.items[0].status is CsvReviewResolutionItemStatus.ACCEPTED
