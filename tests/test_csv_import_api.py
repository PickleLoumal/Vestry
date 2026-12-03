from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from vestry.imports.analysis import CsvImportAnalysisContext, CsvImportAnalysisService
from vestry.imports.contracts import (
    CsvImportRow,
    CsvImportStatus,
    CsvReviewResolutionItem,
    CsvReviewResolutionItemStatus,
)
from vestry.imports.matching import ExistingAccount
from vestry.imports.review_action_engine import build_review_basis
from vestry.imports.review_actions import (
    CSV_REVIEW_ACTION_CONTRACT_VERSION,
    CategoryReference,
    ClassifyRowAction,
    ReviewScope,
)
from vestry.imports.service import CsvImportService
from vestry.imports.store import InMemoryCsvImportStore
from vestry.presentation import app as app_module
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.routers.csv_imports import (
    get_csv_import_service,
    router,
)
from vestry.presentation.schemas.csv_imports import CsvImportMappingUpdateRequest

USER_ID = UUID("00000000-0000-0000-0000-000000000901")
LEDGER_ID = UUID("00000000-0000-0000-0000-000000000902")
STATEMENT_ACCOUNT_ID = "00000000-0000-0000-0000-000000000903"
OPAQUE_ACCOUNT_ID = "00000000-0000-0000-0000-000000000904"


class RecordingTaskDispatcher:
    def __init__(self) -> None:
        self.analysis_jobs: list[tuple[str, int, str]] = []
        self.commit_jobs: list[tuple[str, int, str, str]] = []
        self.review_resolution_jobs: list[tuple[str, str, str, str]] = []

    async def enqueue_analysis(
        self,
        session_id: str,
        version: int,
        owner_user_id: str,
    ) -> str:
        self.analysis_jobs.append((session_id, version, owner_user_id))
        return "task-analysis-1"

    async def enqueue_commit(
        self,
        session_id: str,
        version: int,
        owner_user_id: str,
        idempotency_key: str,
    ) -> str:
        self.commit_jobs.append((session_id, version, owner_user_id, idempotency_key))
        return "task-commit-1"

    async def enqueue_review_resolution(
        self,
        run_id: str,
        session_id: str,
        owner_user_id: str,
        task_id: str,
    ) -> str:
        self.review_resolution_jobs.append((run_id, session_id, owner_user_id, task_id))
        return task_id


async def _resolve_ledger_id(_user_id: str) -> UUID:
    return LEDGER_ID


async def _analysis_context(
    _owner_user_id: str,
    _ledger_id: UUID,
) -> CsvImportAnalysisContext:
    return CsvImportAnalysisContext(
        accounts=(
            ExistingAccount(STATEMENT_ACCOUNT_ID, "statement", "HKD"),
            ExistingAccount(OPAQUE_ACCOUNT_ID, "opaque", "HKD"),
        )
    )


def _analysis_service(store: InMemoryCsvImportStore) -> CsvImportAnalysisService:
    return CsvImportAnalysisService(
        store=store,
        context_provider=_analysis_context,
    )


def _app() -> tuple[
    FastAPI,
    RecordingTaskDispatcher,
    CsvImportService,
    InMemoryCsvImportStore,
]:
    store = InMemoryCsvImportStore()
    dispatcher = RecordingTaskDispatcher()
    service = CsvImportService(
        store=store,
        task_dispatcher=dispatcher,
        ledger_id_resolver=_resolve_ledger_id,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=USER_ID,
        username="csv-owner",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_csv_import_service] = lambda: service
    return app, dispatcher, service, store


def test_upload_csv_creates_queued_import_session() -> None:
    app, dispatcher, _service, _store = _app()

    response = TestClient(app).post(
        "/imports/csv",
        data={"ai_enabled": "true"},
        files={
            "file": (
                "hsbc-july.csv",
                "Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
                "text/csv",
            )
        },
    )

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["filename"] == "hsbc-july.csv"
    assert body["file_size"] > 0
    assert body["version"] == 1
    assert body["ai_enabled"] is True
    assert body["ai_used"] is False
    assert body["progress"] == {
        "stage": "upload",
        "completed": 0,
        "total": 1,
        "percent": 0.0,
        "message": "Queued",
    }
    assert dispatcher.analysis_jobs == [(body["id"], 1, str(USER_ID))]


def test_get_import_only_returns_the_authenticated_users_session() -> None:
    app, _dispatcher, service, _store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={"file": ("wallet.csv", "date,amount\n2026-07-01,-9\n", "text/csv")},
    ).json()

    response = client.get(f"/imports/{created['id']}")

    assert response.status_code == 200
    assert response.json()["id"] == created["id"]

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID("00000000-0000-0000-0000-000000000999"),
        username="other-user",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_csv_import_service] = lambda: service

    hidden = client.get(f"/imports/{created['id']}")
    assert hidden.status_code == 404


def test_main_app_exposes_csv_import_routes() -> None:
    paths = app_module.create_app().openapi()["paths"]

    assert "post" in paths["/imports/csv"]
    assert "get" in paths["/imports/{session_id}"]
    assert "/imports/{session_id}/review-resolution-items/{item_id}/accept" in paths
    assert "/imports/{session_id}/review-resolution-items/accept-batch" in paths
    assert "/imports/{session_id}/review-resolution-runs/{run_id}/accept" not in paths
    assert "/imports/{session_id}/review-resolution-rows/accept" not in paths


def test_analysis_profiles_mapping_and_keeps_incomplete_row_in_review() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                "Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
                "text/csv",
            )
        },
    ).json()

    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )

    analyzed = client.get(f"/imports/{created['id']}").json()
    assert analyzed["status"] == "needs_input"
    assert analyzed["counts"]["total"] == 1
    mappings = {item["canonical_field"]: item for item in analyzed["mapping"]["fields"]}
    assert mappings["date"]["source_columns"] == ["Date"]
    assert mappings["description"]["source_columns"] == ["Description"]
    assert mappings["amount"]["source_columns"] == ["Amount"]
    assert mappings["amount"]["transformation"] == "signed"

    rows = client.get(f"/imports/{created['id']}/rows?page=1&page_size=25")
    assert rows.status_code == 200, rows.text
    assert rows.json() == {
        "items": [
            {
                "id": rows.json()["items"][0]["id"],
                "row_number": 1,
                "date": "2026-07-01",
                "description": "Coffee",
                "amount": "42.0",
                "currency": "HKD",
                "settled_amount": None,
                "settled_currency": None,
                "account": {
                    "id": STATEMENT_ACCOUNT_ID,
                    "name": "statement",
                    "path": None,
                },
                "counter_account": None,
                "category": None,
                "tags": [],
                "transaction_type": "expense",
                "semantic": None,
                "recurring": None,
                "decision": "include",
                "duplicate_status": "none",
                "duplicate_decision": "none",
                "duplicate_matches": [],
                "confidence": 1.0,
                "issues": ["Choose a category for this row."],
                "issue_details": [
                    {
                        "code": "missing_category",
                        "message": "Choose a category for this row.",
                        "field": "category",
                    }
                ],
                "readiness": {
                    "complete": False,
                    "blockers": [
                        {"code": "missing_category", "label": "a category"},
                        {"code": "missing_budget_tag", "label": "a budget tag"},
                    ],
                    "checklist": [
                        {"id": "date", "label": "Date", "done": True},
                        {"id": "amount", "label": "Amount", "done": True},
                        {"id": "currency", "label": "Currency", "done": True},
                        {"id": "account", "label": "Account", "done": True},
                        {"id": "type", "label": "Type", "done": True},
                        {"id": "category", "label": "Category", "done": False},
                        {"id": "budget_tag", "label": "Budget tag", "done": False},
                    ],
                },
                "raw": {
                    "Date": "2026-07-01",
                    "Description": "Coffee",
                    "Amount": "-42.00",
                },
            }
        ],
        "page": 1,
        "page_size": 25,
        "total": 1,
        "pages": 1,
        "transaction_type_counts": {"expense": 1, "income": 0, "transfer": 0},
        "recurring_count": 0,
        "resolution_status_counts": {
            "unprocessed": 1,
            "resolved": 0,
            "applied": 0,
            "needs_user": 0,
            "failed": 0,
        },
    }


def test_user_can_exclude_staged_rows_with_optimistic_versioning() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                (
                    "Date,Description,Amount\n"
                    "2026-07-01,Coffee,-42.00\n"
                    "2026-07-02,Rent,-1200.00\n"
                ),
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    ready = client.get(f"/imports/{created['id']}").json()
    rows = client.get(f"/imports/{created['id']}/rows").json()["items"]

    response = client.patch(
        f"/imports/{created['id']}/rows/decisions",
        json={
            "version": ready["version"],
            "decisions": [{"row_id": rows[0]["id"], "decision": "exclude"}],
        },
    )

    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["version"] == ready["version"] + 1
    assert updated["counts"]["included"] == 1
    assert updated["counts"]["excluded"] == 1
    excluded = client.get(f"/imports/{created['id']}/rows?decision=exclude").json()
    assert excluded["total"] == 1
    assert excluded["items"][0]["raw"]["Description"] == "Coffee"

    stale = client.patch(
        f"/imports/{created['id']}/rows/decisions",
        json={
            "version": ready["version"],
            "decisions": [{"row_id": rows[1]["id"], "decision": "exclude"}],
        },
    )
    assert stale.status_code == 409


def test_user_can_filter_staged_rows_by_transaction_type() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                (
                    "Date,Description,Amount\n"
                    "2026-07-01,Coffee,-42.00\n"
                    "2026-07-02,Salary,5000.00\n"
                ),
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )

    expenses = client.get(f"/imports/{created['id']}/rows?transaction_type=expense")
    incomes = client.get(f"/imports/{created['id']}/rows?transaction_type=income")

    assert expenses.status_code == 200, expenses.text
    assert expenses.json()["total"] == 1
    assert expenses.json()["transaction_type_counts"] == {
        "expense": 1,
        "income": 1,
        "transfer": 0,
    }
    assert expenses.json()["items"][0]["description"] == "Coffee"
    assert incomes.status_code == 200, incomes.text
    assert incomes.json()["total"] == 1
    assert incomes.json()["transaction_type_counts"] == {
        "expense": 1,
        "income": 1,
        "transfer": 0,
    }
    assert incomes.json()["items"][0]["description"] == "Salary"


def test_user_can_filter_and_confirm_detected_recurring_rows() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                (
                    "Date,Description,Amount,Currency,Account,Category,Tag\n"
                    "2026-01-12,Netflix Premium,-88.00,HKD,Daily card,Subscriptions,Daily Expenses\n"
                    "2026-02-12,Netflix Premium,-88.00,HKD,Daily card,Subscriptions,Daily Expenses\n"
                    "2026-03-12,Netflix Premium,-88.00,HKD,Daily card,Subscriptions,Daily Expenses\n"
                    "2026-03-13,Coffee,-42.00,HKD,Daily card,Dining,Daily Expenses\n"
                ),
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )

    session = client.get(f"/imports/{created['id']}").json()
    recurring = client.get(f"/imports/{created['id']}/rows?recurring_only=true")
    to_review = client.get(f"/imports/{created['id']}/rows?attention=incomplete")
    recurring_to_review = client.get(
        f"/imports/{created['id']}/rows?attention=incomplete&recurring_only=true"
    )

    assert len(session["recurring_candidates"]) == 1
    assert session["counts"]["to_review"] == 1
    candidate = session["recurring_candidates"][0]
    assert candidate["id"].startswith("recurring-")
    assert candidate["detected_kind"] == "subscription"
    assert candidate["review_status"] == "pending"
    assert candidate["classification"] == "subscription"
    assert candidate["merchant"] == "Netflix Premium"
    assert candidate["cadence"] == "monthly"
    assert candidate["amount"] == "88.0"
    assert candidate["currency"] == "HKD"
    assert candidate["occurrences"] == 3
    assert candidate["row_numbers"] == [3, 2, 1]
    assert candidate["confirmed_fields"] == []
    assert candidate["required_fields"] == [
        "recurring_type",
        "schedule",
    ]
    assert candidate["details"] == {
        "name": "Netflix Premium",
        "currency": "HKD",
        "amount": "88.0",
        "schedule": {
            "frequency": "monthly",
            "subscription_date": "2026-01-12",
            "timezone": "Asia/Hong_Kong",
        },
    }
    assert candidate["confidence"] >= 0.9
    assert recurring.status_code == 200, recurring.text
    assert recurring.json()["total"] == 1
    assert recurring.json()["recurring_count"] == 1
    assert len(recurring.json()["items"]) == 1
    assert recurring.json()["items"][0]["row_number"] == 3
    assert {item["description"] for item in recurring.json()["items"]} == {
        "Netflix Premium"
    }
    assert all(
        item["recurring"]["cadence"] == "monthly" for item in recurring.json()["items"]
    )
    assert to_review.status_code == 200, to_review.text
    assert to_review.json()["total"] == 1
    assert to_review.json()["items"][0]["row_number"] == 3
    assert to_review.json()["items"][0]["readiness"]["complete"] is False
    assert {
        item["id"] for item in to_review.json()["items"][0]["readiness"]["checklist"]
    }.issuperset(
        {
            "recurring_type",
            "recurring_schedule",
        }
    )
    assert {
        item["code"] for item in to_review.json()["items"][0]["issue_details"]
    }.issuperset(
        {
            "recurring_type",
            "recurring_schedule",
        }
    )
    assert any(
        item["message"] == "Confirm recurring type."
        for item in to_review.json()["items"][0]["issue_details"]
    )
    assert recurring_to_review.status_code == 200, recurring_to_review.text
    assert recurring_to_review.json()["total"] == 1

    for confirmed_fields in (["recurring_type"], ["recurring_type", "schedule"]):
        response = client.patch(
            f"/imports/{created['id']}/recurring/{candidate['id']}",
            json={
                "version": session["version"],
                "classification": "subscription",
                "details": candidate["details"],
                "confirmed_fields": confirmed_fields,
            },
        )
        assert response.status_code == 200, response.text
        session = response.json()
        reviewed = session["recurring_candidates"][0]
        assert reviewed["confirmed_fields"] == confirmed_fields
        assert reviewed["details"]["schedule"] == candidate["details"]["schedule"]
    assert reviewed["review_status"] == "confirmed"
    assert session["counts"]["to_review"] == 0


def test_user_confirms_recurring_candidate_as_installment_before_import() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                (
                    "Date,Description,Amount,Currency,Account,Category,Tag\n"
                    "2026-01-12,Laptop plan,-432.31,CNY,Daily card,Shopping,Daily Expenses\n"
                    "2026-02-12,Laptop plan,-432.31,CNY,Daily card,Shopping,Daily Expenses\n"
                    "2026-03-12,Laptop plan,-432.31,CNY,Daily card,Shopping,Daily Expenses\n"
                ),
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    session = client.get(f"/imports/{created['id']}").json()
    candidate = session["recurring_candidates"][0]

    domain_session = store._sessions[UUID(created["id"])]
    store._sessions[domain_session.id] = replace(
        domain_session,
        entity_setup={
            "accounts_confirmed_at": "2026-07-19T00:00:00Z",
            "categories_confirmed_at": "2026-07-19T00:00:01Z",
        },
    )
    blocked = client.post(
        f"/imports/{created['id']}/approve",
        json={
            "version": session["version"],
            "idempotency_key": "recurring-review-required",
        },
    )
    assert blocked.status_code == 409
    assert "Review all recurring candidates" in blocked.json()["detail"]

    partial = client.patch(
        f"/imports/{created['id']}/recurring/{candidate['id']}",
        json={
            "version": session["version"],
            "classification": "installment",
            "details": {},
            "confirmed_fields": ["recurring_type"],
        },
    )
    assert partial.status_code == 200, partial.text
    partial_candidate = partial.json()["recurring_candidates"][0]
    assert partial_candidate["review_status"] == "pending"
    assert partial_candidate["confirmed_fields"] == ["recurring_type"]
    assert partial_candidate["details"]["amount_basis"] == "repayment_per_period"
    assert partial_candidate["details"]["amount"] == "432.31"
    assert {
        "installments_total",
        "installments_paid",
        "fee_basis",
    }.isdisjoint(partial_candidate["details"])
    assert partial.json()["counts"]["to_review"] == 1

    response = client.patch(
        f"/imports/{created['id']}/recurring/{candidate['id']}",
        json={
            "version": partial.json()["version"],
            "classification": "installment",
            "details": {
                "name": "MacBook Air and LG 4k",
                "currency": "CNY",
                "frequency": "monthly",
                "installments_total": 12,
                "installments_paid": 3,
                "amount_basis": "repayment_total",
                "amount": "5187.72",
                "fee_basis": "total",
                "fee_amount": "188.72",
                "start_date": "2026-01-12",
            },
            "confirmed_fields": [
                "recurring_type",
                "frequency",
                "amount_basis",
                "amount",
                "fee_basis",
                "fee_amount",
                "installments_total",
                "installments_paid",
            ],
        },
    )

    assert response.status_code == 200, response.text
    reviewed = response.json()["recurring_candidates"][0]
    assert reviewed["review_status"] == "confirmed"
    assert reviewed["classification"] == "installment"
    assert reviewed["details"]["installments_total"] == 12
    assert reviewed["details"]["installments_paid"] == 3
    assert reviewed["details"]["fee_amount"] == "188.72"
    assert response.json()["counts"]["to_review"] == 0
    assert response.json()["status"] == "ready"

    no_longer_pending = client.get(
        f"/imports/{created['id']}/rows",
        params={"attention": "incomplete"},
    )
    assert no_longer_pending.status_code == 200, no_longer_pending.text
    assert no_longer_pending.json()["total"] == 0

    # Old sessions can contain a stale review snapshot even though the recurring
    # review in the mapping is complete. Reading the session must derive the
    # current count/status from the authoritative rows + mapping so approval is
    # not permanently blocked by a ghost "1 to review".
    reviewed_session = store._sessions[UUID(created["id"])]
    store._sessions[reviewed_session.id] = replace(
        reviewed_session,
        status=CsvImportStatus.NEEDS_INPUT,
        counts={**reviewed_session.counts, "to_review": 1},
        progress=replace(reviewed_session.progress, stage="needs_input"),
        allowed_actions=("view", "edit_mapping", "reanalyze", "delete_raw_data"),
    )
    healed = client.get(f"/imports/{created['id']}")
    assert healed.status_code == 200, healed.text
    assert healed.json()["counts"]["to_review"] == 0
    assert healed.json()["status"] == "ready"
    assert "approve" in healed.json()["allowed_actions"]

    stale = client.patch(
        f"/imports/{created['id']}/recurring/{candidate['id']}",
        json={
            "version": session["version"],
            "classification": "not_recurring",
            "details": {},
            "confirmed_fields": ["recurring_type"],
        },
    )
    assert stale.status_code == 409


def test_recurring_review_api_requires_the_exact_canonical_contract() -> None:
    app, _dispatcher, _service, _store = _app()
    client = TestClient(app)
    endpoint = "/imports/00000000-0000-0000-0000-000000000999/recurring/recurring-test"
    base = {
        "version": 1,
        "classification": "installment",
        "details": {
            "amount_basis": "repayment_per_period",
            "amount": "1000",
        },
        "confirmed_fields": ["recurring_type", "amount_basis", "amount"],
    }

    invalid_payloads = [
        {key: value for key, value in base.items() if key != "confirmed_fields"},
        {
            **base,
            "confirmed_fields": ["recurring_type", "recurring_type"],
        },
        {
            **base,
            "confirmed_fields": ["recurring_type", "installment_amount"],
        },
        {
            **base,
            "details": {"amount_basis": "repayment_per_period", "amount": 1000.0},
        },
        {
            **base,
            "details": {
                "amount_basis": "repayment_per_period",
                "amount": "1000",
                "installment_amount": "1000",
            },
        },
    ]
    for payload in invalid_payloads:
        response = client.patch(endpoint, json=payload)
        assert response.status_code == 422, response.text

    request_schema = app.openapi()["paths"][
        "/imports/{session_id}/recurring/{candidate_id}"
    ]["patch"]["requestBody"]["content"]["application/json"]["schema"]
    if "$ref" in request_schema:
        request_schema = app.openapi()["components"]["schemas"][
            request_schema["$ref"].rsplit("/", 1)[-1]
        ]
    assert request_schema["discriminator"]["propertyName"] == "classification"
    assert len(request_schema["oneOf"]) == 3
    components = app.openapi()["components"]["schemas"]
    candidate_schema = components["CsvImportRecurringCandidateResponse"]
    assert candidate_schema["discriminator"]["propertyName"] == "classification"
    assert len(candidate_schema["oneOf"]) == 3
    detail_refs: set[str] = set()
    for reference in candidate_schema["oneOf"]:
        variant = components[reference["$ref"].rsplit("/", 1)[-1]]
        amount_schema = variant["properties"]["amount"]
        assert {item["type"] for item in amount_schema["anyOf"]} == {
            "string",
            "null",
        }
        detail_refs.add(variant["properties"]["details"]["$ref"])
    assert {reference.removesuffix("-Output") for reference in detail_refs} == {
        "#/components/schemas/SubscriptionRecurringReviewDetails",
        "#/components/schemas/InstallmentRecurringReviewDetails",
        "#/components/schemas/NotRecurringReviewDetails",
    }


def test_user_can_edit_staged_row_description_with_optimistic_versioning() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                "Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    ready = client.get(f"/imports/{created['id']}").json()
    row = client.get(f"/imports/{created['id']}/rows").json()["items"][0]

    response = client.patch(
        f"/imports/{created['id']}/rows/{row['id']}",
        json={"version": ready["version"], "description": "  Morning coffee  "},
    )

    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["version"] == ready["version"] + 1
    refreshed_row = client.get(f"/imports/{created['id']}/rows").json()["items"][0]
    assert refreshed_row["description"] == "Morning coffee"
    assert refreshed_row["raw"]["Description"] == "Coffee"

    stale = client.patch(
        f"/imports/{created['id']}/rows/{row['id']}",
        json={"version": ready["version"], "description": "Stale edit"},
    )
    assert stale.status_code == 409


def test_user_can_confirm_currency_on_one_staged_row() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                "Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    ready = client.get(f"/imports/{created['id']}").json()
    row = client.get(f"/imports/{created['id']}/rows").json()["items"][0]

    response = client.patch(
        f"/imports/{created['id']}/rows/{row['id']}/currency",
        json={"version": ready["version"], "currency": "cny"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["version"] == ready["version"] + 1
    refreshed = client.get(f"/imports/{created['id']}/rows").json()["items"][0]
    assert refreshed["currency"] == "CNY"
    assert all("Confirm the currency" not in issue for issue in refreshed["issues"])


def test_user_can_decide_transaction_type_on_a_neutral_row() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                "Date,Description,Amount\n2026-07-01,信用卡还款,-42.00\n",
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    session_id = UUID(created["id"])
    # Simulate a neutral direction row (WeChat/Alipay-style exports): the
    # analysis could not decide, so the type is unset and the issue is present.
    stored = store._rows[session_id][0]
    data = dict(stored.normalized_data)
    data.pop("transaction_type", None)
    store._rows[session_id] = [
        replace(
            stored,
            normalized_data=data,
            issues=(
                {
                    "code": "neutral_transaction",
                    "message": "Decide the direction for this row.",
                    "field": "direction",
                },
            ),
        )
    ]
    ready = client.get(f"/imports/{created['id']}").json()
    row = client.get(f"/imports/{created['id']}/rows").json()["items"][0]
    assert "neutral_transaction" in [issue["code"] for issue in row["issue_details"]]

    response = client.patch(
        f"/imports/{created['id']}/rows/{row['id']}",
        json={"version": ready["version"], "transaction_type": "income"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["version"] == ready["version"] + 1
    refreshed = client.get(f"/imports/{created['id']}/rows").json()["items"][0]
    assert refreshed["transaction_type"] == "income"
    assert refreshed["amount"] == "42.0"  # exact normalized amount stays absolute
    assert "neutral_transaction" not in [
        issue["code"] for issue in refreshed["issue_details"]
    ]

    invalid = client.patch(
        f"/imports/{created['id']}/rows/{row['id']}",
        json={"version": ready["version"] + 1, "transaction_type": "refund"},
    )
    assert invalid.status_code == 422

    empty = client.patch(
        f"/imports/{created['id']}/rows/{row['id']}",
        json={"version": ready["version"] + 1},
    )
    assert empty.status_code == 422


def test_transfer_type_decision_hands_over_to_destination_blockers() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                "Date,Description,Amount\n2026-07-01,零钱提现,-100.00\n",
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    session_id = UUID(created["id"])
    stored = store._rows[session_id][0]
    store._rows[session_id] = [
        replace(
            stored,
            normalized_data={
                **dict(stored.normalized_data),
                "category": {
                    "id": str(UUID(int=77)),
                    "name": "Fees",
                    "type": "expense",
                },
            },
        )
    ]
    ready = client.get(f"/imports/{created['id']}").json()
    row = client.get(f"/imports/{created['id']}/rows").json()["items"][0]

    response = client.patch(
        f"/imports/{created['id']}/rows/{row['id']}",
        json={"version": ready["version"], "transaction_type": "transfer"},
    )

    assert response.status_code == 200, response.text
    refreshed = client.get(f"/imports/{created['id']}/rows").json()["items"][0]
    assert refreshed["transaction_type"] == "transfer"
    assert refreshed["category"] is None  # transfers carry no category
    blocker_codes = [blocker["code"] for blocker in refreshed["readiness"]["blockers"]]
    assert "unresolved_destination_account" in blocker_codes


def test_user_can_decide_duplicates_in_bulk() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                (
                    "Date,Description,Amount\n"
                    "2026-07-01,Coffee,-42.00\n"
                    "2026-07-01,Coffee,-42.00\n"
                ),
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    session_id = UUID(created["id"])
    duplicate_issue = {
        "code": "possible_duplicate",
        "message": "A similar transaction already exists.",
        "field": "duplicate",
    }
    # Both duplicate kinds share the same decision lifecycle: one in-file
    # match (csv-row: prefix) and one match against a committed transaction.
    duplicates = [
        {
            "status": "possible",
            "matches": [
                {"transaction_id": "csv-row:2", "kind": "in_file", "confidence": 0.9}
            ],
        },
        {
            "status": "possible",
            "matches": [
                {
                    "transaction_id": str(UUID(int=55)),
                    "kind": "existing",
                    "confidence": 0.8,
                    # Pre-hydrated identity fields (as the analysis pipeline
                    # persists them) — no ledger lookup needed at read time.
                    "description": "Coffee",
                    "date": "2026-07-01",
                    "amount": -42.0,
                    "currency": "HKD",
                }
            ],
        },
    ]
    store._rows[session_id] = [
        replace(stored, duplicate=duplicate, issues=(duplicate_issue,))
        for stored, duplicate in zip(store._rows[session_id], duplicates, strict=True)
    ]
    ready = client.get(f"/imports/{created['id']}").json()
    rows = client.get(f"/imports/{created['id']}/rows").json()["items"]
    for row in rows:
        assert row["duplicate_decision"] == "none"
        issues_item = next(
            item for item in row["readiness"]["checklist"] if item["id"] == "issues"
        )
        assert issues_item["done"] is False

    kept = client.patch(
        f"/imports/{created['id']}/rows/duplicates",
        json={
            "version": ready["version"],
            "row_ids": [row["id"] for row in rows],
            "decision": "not_duplicate",
        },
    )

    assert kept.status_code == 200, kept.text
    assert kept.json()["version"] == ready["version"] + 1
    refreshed = client.get(f"/imports/{created['id']}/rows").json()["items"]
    for row in refreshed:
        assert row["decision"] == "include"
        assert row["duplicate_decision"] == "not_duplicate"
        assert row["duplicate_status"] == "possible"  # detection is kept
        assert row["duplicate_matches"]  # matches stay traceable
        issues_item = next(
            item for item in row["readiness"]["checklist"] if item["id"] == "issues"
        )
        assert issues_item["done"] is True

    confirmed = client.patch(
        f"/imports/{created['id']}/rows/duplicates",
        json={
            "version": ready["version"] + 1,
            "row_ids": [rows[0]["id"]],
            "decision": "confirmed_duplicate",
        },
    )

    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert body["counts"]["excluded"] == 1
    excluded = client.get(f"/imports/{created['id']}/rows?decision=exclude").json()
    assert excluded["total"] == 1
    assert excluded["items"][0]["duplicate_decision"] == "confirmed_duplicate"

    stale = client.patch(
        f"/imports/{created['id']}/rows/duplicates",
        json={
            "version": ready["version"],
            "row_ids": [rows[0]["id"]],
            "decision": "not_duplicate",
        },
    )
    assert stale.status_code == 409

    unknown = client.patch(
        f"/imports/{created['id']}/rows/duplicates",
        json={
            "version": ready["version"] + 2,
            "row_ids": [str(UUID(int=999))],
            "decision": "not_duplicate",
        },
    )
    assert unknown.status_code == 404


def test_user_mapping_correction_is_versioned_and_reanalyzed() -> None:
    app, dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "opaque.csv",
                "A,B,C\n2026-07-01,Coffee,-42.00\n",
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    first = client.get(f"/imports/{created['id']}").json()

    corrected = client.patch(
        f"/imports/{created['id']}/mapping",
        json={
            "version": first["version"],
            "mapping": {
                "fields": [
                    {
                        "canonical_field": "date",
                        "source_columns": ["A"],
                        "confidence": 1,
                    },
                    {
                        "canonical_field": "description",
                        "source_columns": ["B"],
                        "confidence": 1,
                    },
                    {
                        "canonical_field": "amount",
                        "source_columns": ["C"],
                        "transformation": "signed",
                        "confidence": 1,
                    },
                ],
                "amount_direction": "signed",
            },
        },
    )

    assert corrected.status_code == 200, corrected.text
    draft = corrected.json()
    assert draft["version"] == first["version"] + 1
    assert draft["status"] == "needs_input"

    queued = client.post(
        f"/imports/{created['id']}/reanalyze",
        json={"version": draft["version"]},
    )
    assert queued.status_code == 202, queued.text
    assert queued.json()["status"] == "queued"
    queued_version = queued.json()["version"]
    assert dispatcher.analysis_jobs[-1] == (
        created["id"],
        queued_version,
        str(USER_ID),
    )

    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=queued_version,
        )
    )
    reviewed = client.get(f"/imports/{created['id']}").json()
    assert reviewed["status"] == "needs_input"
    mappings = {item["canonical_field"]: item for item in reviewed["mapping"]["fields"]}
    assert mappings["date"]["source_columns"] == ["A"]
    assert mappings["amount"]["source_columns"] == ["C"]


def test_reanalysis_compiles_a_user_selected_direction_column() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                (
                    "transaction_time,transaction_type,description,direction,amount\n"
                    "2026-07-01 21:59:19,Transfer refund,Refund,income,50.00\n"
                    "2026-07-01 19:17:16,Merchant payment,Coffee,expense,24.90\n"
                    "2026-07-01 19:14:53,Transfer,Deposit,income,2500.00\n"
                ),
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    first = client.get(f"/imports/{created['id']}").json()

    corrected = client.patch(
        f"/imports/{created['id']}/mapping",
        json={
            "version": first["version"],
            "mapping": {
                "fields": [
                    {
                        "canonical_field": "date",
                        "source_columns": ["transaction_time"],
                        "confidence": 1,
                    },
                    {
                        "canonical_field": "description",
                        "source_columns": ["description"],
                        "confidence": 1,
                    },
                    {
                        "canonical_field": "amount",
                        "source_columns": ["amount"],
                        "transformation": "signed",
                        "confidence": 1,
                    },
                    {
                        "canonical_field": "direction",
                        "source_columns": ["direction"],
                        "transformation": "identity",
                        "confidence": 1,
                    },
                ],
                "amount_direction": "signed",
                "default_currency": "HKD",
                "default_account_id": STATEMENT_ACCOUNT_ID,
            },
        },
    )
    assert corrected.status_code == 200, corrected.text

    queued = client.post(
        f"/imports/{created['id']}/reanalyze",
        json={"version": corrected.json()["version"]},
    )
    assert queued.status_code == 202, queued.text
    queued_version = queued.json()["version"]
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=queued_version,
        )
    )

    rows = client.get(f"/imports/{created['id']}/rows?page=1&page_size=25")
    assert rows.status_code == 200, rows.text
    assert [item["transaction_type"] for item in rows.json()["items"]] == [
        "income",
        "expense",
        "income",
    ]
    assert not any(
        issue["code"] == "unknown_transaction_direction"
        for item in rows.json()["items"]
        for issue in item["issue_details"]
    )


def test_reanalysis_completes_a_partial_persisted_direction_domain() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                (
                    "date,description,direction,amount\n"
                    "2026-07-01,Refund,income,50.00\n"
                    "2026-07-02,Coffee,expense,24.90\n"
                ),
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    first = client.get(f"/imports/{created['id']}").json()

    persisted = client.patch(
        f"/imports/{created['id']}/mapping",
        json={
            "version": first["version"],
            "mapping": {
                "direction": {
                    "column": "direction",
                    "source_columns": ["direction"],
                    "values": {"income": "income"},
                    "confirmed": True,
                }
            },
        },
    )
    assert persisted.status_code == 200, persisted.text

    queued = client.post(
        f"/imports/{created['id']}/reanalyze",
        json={"version": persisted.json()["version"]},
    )
    assert queued.status_code == 202, queued.text
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=queued.json()["version"],
        )
    )

    rows = client.get(f"/imports/{created['id']}/rows?page=1&page_size=25")
    assert rows.status_code == 200, rows.text
    assert [item["transaction_type"] for item in rows.json()["items"]] == [
        "income",
        "expense",
    ]


def test_analysis_prefers_an_exact_canonical_header_over_an_alias() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                (
                    "transaction_time,transaction_type,description,direction,amount\n"
                    "2026-07-01 21:59:19,Transfer refund,Refund,income,50.00\n"
                    "2026-07-01 19:17:16,Merchant payment,Coffee,expense,24.90\n"
                ),
                "text/csv",
            )
        },
    ).json()

    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )

    analyzed = client.get(f"/imports/{created['id']}").json()
    mappings = {item["canonical_field"]: item for item in analyzed["mapping"]["fields"]}
    assert mappings["direction"]["source_columns"] == ["direction"]
    rows = client.get(f"/imports/{created['id']}/rows?page=1&page_size=25")
    assert [item["transaction_type"] for item in rows.json()["items"]] == [
        "income",
        "expense",
    ]


def test_analysis_prefers_an_executable_alias_over_an_invalid_exact_header() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                (
                    "transaction_time,transaction_type,description,direction,amount\n"
                    "2026-07-01 21:59:19,income,Refund,BUY,50.00\n"
                    "2026-07-01 19:17:16,expense,Coffee,SELL,24.90\n"
                ),
                "text/csv",
            )
        },
    ).json()

    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )

    analyzed = client.get(f"/imports/{created['id']}").json()
    mappings = {item["canonical_field"]: item for item in analyzed["mapping"]["fields"]}
    assert mappings["direction"]["source_columns"] == ["transaction_type"]
    rows = client.get(f"/imports/{created['id']}/rows?page=1&page_size=25")
    assert [item["transaction_type"] for item in rows.json()["items"]] == [
        "income",
        "expense",
    ]


def test_public_mapping_patch_preserves_domain_rules_and_analysis_metadata() -> None:
    app, _dispatcher, service, _store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "bank.csv",
                "Date,Memo,Money out,Money in,Reference\n",
                "text/csv",
            )
        },
    ).json()
    base_mapping = {
        "date": {
            "column": "Date",
            "source_columns": ["Date"],
            "confidence": 1.0,
            "confirmed": True,
        },
        "description": {
            "column": "Memo",
            "source_columns": ["Memo"],
            "confidence": 0.9,
            "confirmed": True,
            "strategy": "first_non_empty",
            "placeholders": ["", "--"],
            "value_aliases": {"latte": "Coffee"},
        },
        "amount": {
            "mode": "debit_credit",
            "debit_column": "Money out",
            "credit_column": "Money in",
            "source_columns": ["Money out", "Money in"],
            "confidence": 0.95,
            "confirmed": True,
            "strategy": "bank_statement_amount",
            "placeholders": ["", "-"],
        },
        "external_id": {
            "column": "Reference",
            "source_columns": ["Reference"],
            "confidence": 1.0,
            "confirmed": True,
        },
        "direction": {
            "column": "Flow",
            "source_columns": ["Flow"],
            "confidence": 0.8,
            "confirmed": True,
            "strategy": "direction_alias",
            "value_aliases": {"out": "expense", "in": "income"},
            "values": {"negative": ["out"], "positive": ["in"]},
        },
        "clarification_answers": {"currency": "HKD"},
        "analysis_strategy": {
            "name": "deterministic_plus_ai",
            "ai_used": True,
        },
        "semantic_analysis": {"ai_used": True, "provider": "test-provider"},
        "custom_metadata": {"nested": {"keep": True}},
        "default_currency": "HKD",
    }
    seeded = asyncio.run(
        service.update_mapping(
            owner_user_id=str(USER_ID),
            session_id=UUID(created["id"]),
            version=created["version"],
            mapping=base_mapping,
        )
    )

    public_session = client.get(f"/imports/{created['id']}").json()
    public_mapping = public_session["mapping"]
    for field in public_mapping["fields"]:
        if field["canonical_field"] == "description":
            field["canonical_field"] = "merchant"
            field["source_columns"] = ["Details"]
    public_mapping["answers"]["date-order"] = "year-first"

    response = client.patch(
        f"/imports/{created['id']}/mapping",
        json={"version": seeded.version, "mapping": public_mapping},
    )

    assert response.status_code == 200, response.text
    stored = asyncio.run(
        service.get_import(
            owner_user_id=str(USER_ID),
            session_id=UUID(created["id"]),
        )
    )
    assert stored is not None
    assert stored.mapping["description"] == {
        **base_mapping["description"],
        "column": "Details",
        "source_columns": ["Details"],
    }
    assert stored.mapping["amount"] == base_mapping["amount"]
    assert stored.mapping["external_id"] == base_mapping["external_id"]
    assert "transaction_id" not in stored.mapping
    assert stored.mapping["direction"] == base_mapping["direction"]
    assert stored.mapping["analysis_strategy"] == base_mapping["analysis_strategy"]
    assert stored.mapping["semantic_analysis"] == base_mapping["semantic_analysis"]
    assert stored.mapping["custom_metadata"] == base_mapping["custom_metadata"]
    assert stored.mapping["clarification_answers"] == {
        "currency": "HKD",
        "date-order": "year-first",
    }


def test_split_debit_credit_fields_update_amount_without_mutating_base() -> None:
    base_mapping = {
        "amount": {
            "mode": "debit_credit",
            "debit_column": "Old debit",
            "credit_column": "Old credit",
            "source_columns": ["Old debit", "Old credit"],
            "strategy": "bank_statement_amount",
            "placeholders": ["", "-"],
            "confirmed": True,
        },
        "custom_metadata": {"nested": ["keep"]},
    }
    request = CsvImportMappingUpdateRequest.model_validate(
        {
            "version": 3,
            "mapping": {
                "fields": [
                    {
                        "canonical_field": "debit",
                        "source_columns": ["Paid out"],
                        "confidence": 0.8,
                    },
                    {
                        "canonical_field": "credit",
                        "source_columns": ["Paid in"],
                        "confidence": 0.9,
                    },
                ]
            },
        }
    )

    updated = request.to_domain_mapping(base_mapping=base_mapping)

    assert updated["amount"] == {
        **base_mapping["amount"],
        "debit_column": "Paid out",
        "credit_column": "Paid in",
        "source_columns": ["Paid out", "Paid in"],
        "confidence": 0.8,
    }
    updated["amount"]["placeholders"].append("n/a")
    updated["custom_metadata"]["nested"].append("changed")
    assert base_mapping["amount"]["placeholders"] == ["", "-"]
    assert base_mapping["custom_metadata"] == {"nested": ["keep"]}


def test_public_mapping_can_assign_and_remove_transaction_type() -> None:
    base_mapping = {
        "direction": {
            "column": "Old type",
            "source_columns": ["Old type"],
            "values": {"Expense": "expense"},
        },
        "custom_metadata": {"keep": True},
    }
    assigned = CsvImportMappingUpdateRequest.model_validate(
        {
            "version": 3,
            "mapping": {
                "fields": [
                    {
                        "canonical_field": "direction",
                        "source_columns": ["Transaction type"],
                        "transformation": "identity",
                    }
                ]
            },
        }
    ).to_domain_mapping(base_mapping=base_mapping)

    assert assigned["direction"] == {
        "column": "Transaction type",
        "source_columns": ["Transaction type"],
        "strategy": "identity",
        "confidence": 1.0,
        "confirmed": True,
    }
    removed = CsvImportMappingUpdateRequest.model_validate(
        {"version": 4, "mapping": {"fields": []}}
    ).to_domain_mapping(base_mapping=assigned)
    assert "direction" not in removed
    assert removed["custom_metadata"] == {"keep": True}


def _confirm_entity_setup(
    client: TestClient,
    session_id: str,
    *,
    category_source_value: str | None = None,
) -> dict:
    """Walk the accounts + categories confirmation steps required to approve."""

    session = client.get(f"/imports/{session_id}").json()
    accounts = [
        {
            "source_value": match["source_value"],
            "proposal_key": match.get("proposal_key"),
            "entity_id": match.get("entity_id"),
            "name": match.get("entity_name") or match["source_value"],
            "currency": "HKD",
        }
        for match in session["account_matches"]
    ]
    accounts_confirmed = client.post(
        f"/imports/{session_id}/accounts/confirm",
        json={"version": session["version"], "accounts": accounts},
    )
    assert accounts_confirmed.status_code == 200, accounts_confirmed.text
    category_tree = (
        [
            {
                "name": "General expense",
                "category_type": "expense",
                "source_values": [category_source_value],
            }
        ]
        if category_source_value is not None
        else []
    )
    categories_confirmed = client.post(
        f"/imports/{session_id}/categories/confirm",
        json={
            "version": accounts_confirmed.json()["version"],
            "source": "csv",
            "tree": category_tree,
        },
    )
    assert categories_confirmed.status_code == 200, categories_confirmed.text
    return categories_confirmed.json()


def test_selected_review_rows_enqueue_one_ai_resolution_run() -> None:
    app, dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                "Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    confirmed = _confirm_entity_setup(client, created["id"])
    row = client.get(f"/imports/{created['id']}/rows").json()["items"][0]

    started = client.post(
        f"/imports/{created['id']}/review-resolution-runs",
        json={"version": confirmed["version"], "row_ids": [row["id"]]},
    )

    assert started.status_code == 202, started.text
    run = started.json()
    assert run["status"] == "queued"
    assert run["selected_row_ids"] == [row["id"]]
    assert len(run["selection_hash"]) == 64
    assert run["provider"] == "typesafe"
    assert run["model"] == "jev-1.13.0"
    assert run["provider_mode"] == "jev_choice"
    repeated = client.post(
        f"/imports/{created['id']}/review-resolution-runs",
        json={"version": confirmed["version"], "row_ids": [row["id"]]},
    )
    assert repeated.status_code == 202, repeated.text
    assert repeated.json()["id"] == run["id"]
    assert dispatcher.review_resolution_jobs == [
        (run["id"], created["id"], str(USER_ID), run["id"])
    ]
    active = client.get(f"/imports/{created['id']}/review-resolution-runs/active")
    assert active.status_code == 200, active.text
    assert active.json()["id"] == run["id"]
    overlay = client.get(f"/imports/{created['id']}/rows").json()["items"][0]
    assert overlay["ai_resolution_status"] == "queued"

    batch = client.post(
        f"/imports/{created['id']}/rows/batch",
        json={"row_ids": [row["id"]]},
    )
    assert batch.status_code == 200, batch.text
    assert [item["id"] for item in batch.json()] == [row["id"]]
    assert batch.json()[0]["ai_resolution_status"] == "queued"


def test_invalidated_resolution_409_keeps_incomplete_rows_readable() -> None:
    """VESTRY-SIDECAR-B: persisted unprocessed is a valid public row state."""

    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                "Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
                "text/csv",
            )
        },
    ).json()
    session_id = UUID(created["id"])
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=session_id,
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    confirmed = _confirm_entity_setup(client, created["id"])
    row = store._rows[session_id][0]
    started = client.post(
        f"/imports/{created['id']}/review-resolution-runs",
        json={"version": confirmed["version"], "row_ids": [str(row.id)]},
    )
    assert started.status_code == 202, started.text
    run_id = UUID(started.json()["id"])
    now = datetime.now(UTC)
    item = CsvReviewResolutionItem(
        id=UUID("00000000-0000-0000-0000-000000000919"),
        run_id=run_id,
        session_id=session_id,
        row_id=row.id,
        capability_id="category",
        scope=ReviewScope(kind="row", row_ids=(row.id,), target_id=None),
        action=ClassifyRowAction(
            kind="classify_row",
            transaction_type="expense",
            category=CategoryReference(
                reference_kind="existing_category",
                id="category-expense",
                name="Dining",
                path=("Dining",),
                transaction_type="expense",
            ),
        ),
        required_input=None,
        source="resolution_agent",
        confidence=0.94,
        evidence="Allowed leaf",
        basis=build_review_basis(
            session_version=confirmed["version"],
            mapping=store._sessions[session_id].mapping,
            rows=(row,),
            account_matches=store._sessions[session_id].account_matches,
            category_matches=store._sessions[session_id].category_matches,
        ),
        contract_version=CSV_REVIEW_ACTION_CONTRACT_VERSION,
        idempotency_key="category:row:919",
        atomic_group_id=None,
        status=CsvReviewResolutionItemStatus.RESOLVED,
        created_at=now,
        updated_at=now,
    )
    asyncio.run(
        store.mark_review_resolution_working(
            run_id=run_id,
            owner_user_id=str(USER_ID),
            lease_owner=str(run_id),
        )
    )
    asyncio.run(
        store.record_review_resolution_result(
            run_id=run_id,
            owner_user_id=str(USER_ID),
            affected_row_ids=(row.id,),
            items=(item,),
            row_statuses={str(row.id): "ready"},
        )
    )
    asyncio.run(
        store.complete_review_resolution_run(
            run_id=run_id,
            owner_user_id=str(USER_ID),
            row_statuses={str(row.id): "ready"},
            token_usage={},
        )
    )

    edited = client.patch(
        f"/imports/{created['id']}/rows/{row.id}",
        json={
            "version": confirmed["version"],
            "description": "Edited after resolve",
        },
    )
    assert edited.status_code == 200, edited.text
    accepted = client.post(
        f"/imports/{created['id']}/review-resolution-items/{item.id}/accept",
        json={"version": edited.json()["version"]},
    )

    assert accepted.status_code == 409, accepted.text
    assert accepted.json()["detail"] == (
        "One or more review proposals are no longer current; resolve them again"
    )

    incomplete = client.get(
        f"/imports/{created['id']}/rows",
        params={"page": 1, "page_size": 50, "attention": "incomplete"},
    )
    assert incomplete.status_code == 200, incomplete.text
    assert incomplete.json()["items"][0]["id"] == str(row.id)
    assert incomplete.json()["items"][0]["ai_resolution_status"] == "stale"


def test_approve_locks_the_ready_version_and_enqueues_one_idempotent_commit() -> None:
    app, dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                "Date,Description,Amount,Category,Tag\n2026-07-01,Coffee,-42.00,Dining,Daily Expenses\n",
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    ready = _confirm_entity_setup(client, created["id"], category_source_value="Dining")
    assert ready["status"] == "ready"
    approval = {
        "version": ready["version"],
        "idempotency_key": "approve-statement-2026-07",
    }

    response = client.post(f"/imports/{created['id']}/approve", json=approval)

    assert response.status_code == 202, response.text
    committing = response.json()
    assert committing["status"] == "committing"
    assert dispatcher.commit_jobs == [
        (
            created["id"],
            committing["version"],
            str(USER_ID),
            approval["idempotency_key"],
        )
    ]

    repeated = client.post(f"/imports/{created['id']}/approve", json=approval)
    assert repeated.status_code == 202
    assert repeated.json()["status"] == "committing"
    assert len(dispatcher.commit_jobs) == 1


def test_approved_imports_reject_row_and_mapping_edits() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                "Date,Description,Amount,Category,Tag\n2026-07-01,Coffee,-42.00,Dining,Daily Expenses\n",
                "text/csv",
            )
        },
    ).json()
    session_id = UUID(created["id"])
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=session_id,
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    ready = _confirm_entity_setup(client, created["id"], category_source_value="Dining")
    row = client.get(f"/imports/{created['id']}/rows").json()["items"][0]
    assert ready["status"] == "ready"
    approved = client.post(
        f"/imports/{created['id']}/approve",
        json={
            "version": ready["version"],
            "idempotency_key": "approved-edit-guard",
        },
    )
    assert approved.status_code == 202, approved.text
    approved_version = approved.json()["version"]

    for import_status in (
        CsvImportStatus.COMMITTING,
        CsvImportStatus.COMMITTED,
    ):
        store._sessions[session_id] = replace(
            store._sessions[session_id],
            status=import_status,
        )
        responses = (
            client.patch(
                f"/imports/{created['id']}/rows/decisions",
                json={
                    "version": approved_version,
                    "decisions": [{"row_id": row["id"], "decision": "exclude"}],
                },
            ),
            client.patch(
                f"/imports/{created['id']}/mapping",
                json={
                    "version": approved_version,
                    "mapping": ready["mapping"],
                },
            ),
        )

        for response in responses:
            assert response.status_code == 409, response.text
            assert response.json() == {
                "detail": "CSV import cannot be edited after approval"
            }

        stored = asyncio.run(
            store.get_session(
                session_id=session_id,
                owner_user_id=str(USER_ID),
            )
        )
        assert stored is not None
        assert stored.status is import_status
        assert stored.version == approved_version
        stored_row = store._rows[session_id][0]
        assert stored_row.decision == "include"


def test_rows_support_the_frontend_filter_contract() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                "Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )

    response = client.get(
        f"/imports/{created['id']}/rows",
        params={
            "decision": "include",
            "confidence": "low",
            "account_id": str(LEDGER_ID),
            "category_id": str(LEDGER_ID),
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["items"] == []


def test_failed_import_can_retry_and_owner_can_delete_raw_data() -> None:
    app, dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={"file": ("broken.csv", "not,a,transaction\n", "text/csv")},
    ).json()
    asyncio.run(
        store.mark_failed(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
            operation="analysis",
            error="Unable to map transaction fields",
        )
    )

    retried = client.post(f"/imports/{created['id']}/retry")
    deleted = client.delete(f"/imports/{created['id']}/raw-data")

    assert retried.status_code == 202, retried.text
    assert retried.json()["status"] == "queued"
    assert dispatcher.analysis_jobs[-1] == (
        created["id"],
        retried.json()["version"],
        str(USER_ID),
    )
    assert deleted.status_code == 204
    assert (
        asyncio.run(
            store.get_raw_bytes(
                session_id=UUID(created["id"]),
                owner_user_id=str(USER_ID),
            )
        )
        is None
    )


def test_failed_commit_retry_preserves_staged_rows_instead_of_reanalyzing() -> None:
    """Retrying a commit must never rebuild rows from the raw CSV.

    A full reanalysis loses manual settlement/type edits and committed row ids,
    then redetects those already-posted transactions as duplicates.
    """

    app, dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={"file": ("fx.csv", "date,amount\n2026-03-08,1\n", "text/csv")},
    ).json()
    session_id = UUID(created["id"])
    current = store._sessions[session_id]
    committed_transaction_id = UUID("00000000-0000-0000-0000-000000000911")
    pending_row = CsvImportRow(
        id=UUID("00000000-0000-0000-0000-000000000912"),
        row_number=424,
        raw_data={"settled_amount": "49,999.99"},
        normalized_data={
            "date": "2026-03-08",
            "description": "Transfer to cash",
            "amount": 2477.4,
            "currency": "HKD",
            "transaction_type": "transfer",
            "account": {"id": STATEMENT_ACCOUNT_ID, "name": "statement"},
            "counter_account": {"id": OPAQUE_ACCOUNT_ID, "name": "opaque"},
            "settled_amount": 50000.0,
            "settled_currency": "JPY",
            "settlement_confirmed": True,
        },
        confidence=1.0,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint="a" * 64,
        transaction_id=None,
    )
    posted_row = replace(
        pending_row,
        id=UUID("00000000-0000-0000-0000-000000000913"),
        row_number=423,
        transaction_id=committed_transaction_id,
    )
    store._rows[session_id] = [posted_row, pending_row]
    store._sessions[session_id] = replace(
        current,
        status=CsvImportStatus.COMMITTING,
        version=2,
        counts={
            "total": 2,
            "included": 2,
            "excluded": 0,
            "duplicates": 0,
            "issues": 0,
            # Simulate a worker crash after the row transaction committed but
            # before the denormalized session counter was flushed.
            "committed": 0,
        },
        mapping={},
        progress=replace(current.progress, stage="committing", completed=1, total=2),
    )
    failed_session = asyncio.run(
        store.mark_failed(
            session_id=session_id,
            owner_user_id=str(USER_ID),
            version=2,
            operation="commit",
            error="unexpected commit failure",
        )
    )
    assert failed_session.counts["committed"] == 1
    assert failed_session.counts["pending"] == 1

    failed = client.get(f"/imports/{session_id}")
    assert failed.status_code == 200, failed.text
    assert failed.json()["failed_operation"] == "commit"

    retried = client.post(f"/imports/{session_id}/retry")

    assert retried.status_code == 202, retried.text
    assert retried.json()["status"] == "ready"
    assert retried.json()["failed_operation"] is None
    assert retried.json()["counts"]["committed"] == 1
    assert retried.json()["counts"]["pending"] == 1
    assert "edit_mapping" not in retried.json()["allowed_actions"]
    assert "reanalyze" not in retried.json()["allowed_actions"]
    # The upload queued exactly one analysis; commit recovery queues no second one.
    assert len(dispatcher.analysis_jobs) == 1
    assert store._rows[session_id][0].transaction_id == committed_transaction_id
    assert store._rows[session_id][1].normalized_data["settled_amount"] == 50000.0


def test_failed_commit_retry_finalizes_when_every_included_row_was_posted() -> None:
    app, dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={"file": ("done.csv", "date,amount\n2026-07-01,25\n", "text/csv")},
    ).json()
    session_id = UUID(created["id"])
    current = store._sessions[session_id]
    posted = CsvImportRow(
        id=UUID("00000000-0000-0000-0000-000000000915"),
        row_number=2,
        raw_data={},
        normalized_data={
            "date": "2026-07-01",
            "description": "Already posted",
            "amount": 25.0,
            "currency": "HKD",
            "transaction_type": "expense",
            "account": {"id": STATEMENT_ACCOUNT_ID, "name": "statement"},
            "category": {"id": str(LEDGER_ID), "name": "Dining"},
        },
        confidence=1.0,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint="c" * 64,
        transaction_id=UUID("00000000-0000-0000-0000-000000000916"),
    )
    historical_posted = replace(
        posted,
        id=UUID("00000000-0000-0000-0000-000000000918"),
        row_number=1,
        transaction_id=UUID("00000000-0000-0000-0000-000000000919"),
    )
    store._rows[session_id] = [historical_posted, posted]
    store._sessions[session_id] = replace(
        current,
        status=CsvImportStatus.COMMITTING,
        version=2,
        counts={"total": 2, "included": 2, "excluded": 0, "committed": 1},
        # Only the second row belongs to this commit attempt.
        progress=replace(current.progress, stage="committing", completed=1, total=1),
    )
    asyncio.run(
        store.mark_failed(
            session_id=session_id,
            owner_user_id=str(USER_ID),
            version=2,
            operation="commit",
            error="final status write failed",
        )
    )

    retried = client.post(f"/imports/{session_id}/retry")

    assert retried.status_code == 202, retried.text
    assert retried.json()["status"] == "committed"
    assert retried.json()["counts"]["committed"] == 2
    assert retried.json()["counts"]["pending"] == 0
    assert retried.json()["progress"]["completed"] == 1
    assert retried.json()["progress"]["total"] == 1
    assert len(dispatcher.analysis_jobs) == 1


def test_legacy_failed_session_with_posted_rows_recovers_as_commit() -> None:
    app, dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={"file": ("legacy.csv", "date,amount\n2026-07-01,25\n", "text/csv")},
    ).json()
    session_id = UUID(created["id"])
    current = store._sessions[session_id]
    posted = CsvImportRow(
        id=UUID("00000000-0000-0000-0000-000000000917"),
        row_number=1,
        raw_data={},
        normalized_data={},
        confidence=1.0,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint="d" * 64,
        transaction_id=UUID("00000000-0000-0000-0000-000000000918"),
    )
    store._rows[session_id] = [posted]
    store._sessions[session_id] = replace(
        current,
        status=CsvImportStatus.FAILED,
        counts={"total": 1, "included": 1, "excluded": 0, "committed": 0},
        mapping={},
    )

    retried = client.post(f"/imports/{session_id}/retry")
    assert retried.status_code == 202, retried.text
    assert retried.json()["status"] == "committed"
    assert retried.json()["counts"]["committed"] == 1
    assert retried.json()["counts"]["pending"] == 0
    assert len(dispatcher.analysis_jobs) == 1
    assert store._rows[session_id][0].transaction_id == posted.transaction_id


def test_incomplete_rows_api_preserves_commit_rejection_for_review() -> None:
    """Serialization is a read: it must not clear the issue selected by the query."""

    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={"file": ("row.csv", "date,amount\n2026-07-01,25\n", "text/csv")},
    ).json()
    session_id = UUID(created["id"])
    current = store._sessions[session_id]
    row = CsvImportRow(
        id=UUID("00000000-0000-0000-0000-000000000914"),
        row_number=1,
        raw_data={},
        normalized_data={
            "date": "2026-07-01",
            "description": "Rejected row",
            "amount": 25.0,
            "currency": "HKD",
            "transaction_type": "expense",
            "account": {"id": STATEMENT_ACCOUNT_ID, "name": "statement"},
            "category": {"id": str(LEDGER_ID), "name": "Dining"},
        },
        confidence=1.0,
        decision="include",
        issues=(
            {
                "code": "ledger_rejected",
                "message": "Import failed for this row: account mismatch.",
                "field": "commit",
            },
        ),
        duplicate=None,
        relationship=None,
        fingerprint="b" * 64,
        transaction_id=None,
    )
    store._rows[session_id] = [row]
    store._sessions[session_id] = replace(
        current,
        status=CsvImportStatus.NEEDS_INPUT,
        counts={
            "total": 1,
            "included": 1,
            "excluded": 0,
            "duplicates": 0,
            "issues": 1,
            "to_review": 1,
        },
    )

    response = client.get(f"/imports/{session_id}/rows?attention=incomplete")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1
    assert [issue["code"] for issue in body["items"][0]["issue_details"]] == [
        "ledger_rejected"
    ]
    assert body["items"][0]["readiness"]["complete"] is False
    included = client.get(
        f"/imports/{session_id}/rows",
        params={"attention": "incomplete", "decision": "include"},
    )
    excluded = client.get(
        f"/imports/{session_id}/rows",
        params={"attention": "incomplete", "decision": "exclude"},
    )
    assert included.status_code == 200, included.text
    assert included.json()["total"] == 1
    assert excluded.status_code == 200, excluded.text
    assert excluded.json()["total"] == 0
    selected = client.get(f"/imports/{session_id}/rows/{row.id}")
    assert selected.status_code == 200, selected.text
    assert selected.json()["id"] == str(row.id)
    assert selected.json()["issue_details"][0]["code"] == "ledger_rejected"


def test_owner_can_delete_import_session_from_history() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={"file": ("history.csv", "Date,Amount\n2026-07-01,-42\n", "text/csv")},
    ).json()
    session_id = UUID(created["id"])

    deleted = client.delete(f"/imports/{created['id']}")
    missing = client.delete(f"/imports/{created['id']}")
    listed = client.get("/imports")

    assert deleted.status_code == 204
    assert missing.status_code == 404
    assert listed.status_code == 200
    assert listed.json() == []
    assert (
        asyncio.run(
            store.get_session(
                session_id=session_id,
                owner_user_id=str(USER_ID),
            )
        )
        is None
    )


def test_category_strategies_list_named_preset_trees() -> None:
    app, *_ = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                "Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
                "text/csv",
            )
        },
    ).json()

    response = client.get(f"/imports/{created['id']}/category-strategies")

    assert response.status_code == 200, response.text
    strategies = response.json()
    assert {item["id"] for item in strategies} == {"essentials", "detailed-lifestyle"}
    essentials = next(item for item in strategies if item["id"] == "essentials")
    assert essentials["name"] == "Essentials"
    assert essentials["tree"]
    assert all(
        "name" in node and "category_type" in node for node in essentials["tree"]
    )


def test_account_matches_expose_dominant_transaction_currency() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                "Date,Description,Amount,Currency,Account\n"
                "2026-07-01,Ramen,-1200,JPY,Sakura Card\n"
                "2026-07-02,Train,-300,JPY,Sakura Card\n"
                "2026-07-03,Duty free,-42.00,HKD,Sakura Card\n",
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )

    session = client.get(f"/imports/{created['id']}").json()

    match = next(
        item
        for item in session["account_matches"]
        if item["source_value"] == "Sakura Card"
    )
    assert match["resolution"] == "create"
    assert match["currency"] == "JPY"


def test_accounts_and_categories_confirm_gate_approve() -> None:
    app, _dispatcher, _service, store = _app()
    client = TestClient(app)
    created = client.post(
        "/imports/csv",
        files={
            "file": (
                "statement.csv",
                "Date,Description,Amount,Account\n"
                "2026-07-01,Coffee,-42.00,HSBC Current\n",
                "text/csv",
            )
        },
    ).json()
    asyncio.run(
        _analysis_service(store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    session = client.get(f"/imports/{created['id']}").json()
    assert session["entity_setup"]["accounts_confirmed_at"] is None
    assert session["entity_setup"]["categories_confirmed_at"] is None

    blocked = client.post(
        f"/imports/{created['id']}/approve",
        json={"version": session["version"], "idempotency_key": "gate-check"},
    )
    assert blocked.status_code == 409, blocked.text
    assert "accounts" in blocked.json()["detail"].lower()

    accounts = [
        {
            "source_value": match["source_value"],
            "proposal_key": match.get("proposal_key"),
            "name": match.get("entity_name") or match["source_value"],
            "account_type": "asset",
            "currency": "HKD",
            "card_network": "visa",
            "card_last4": "9934",
        }
        for match in session["account_matches"]
    ]
    accounts_confirmed = client.post(
        f"/imports/{created['id']}/accounts/confirm",
        json={"version": session["version"], "accounts": accounts},
    )
    assert accounts_confirmed.status_code == 200, accounts_confirmed.text
    accounts_body = accounts_confirmed.json()
    assert accounts_body["entity_setup"]["accounts_confirmed_at"]
    assert accounts_body["entity_setup"]["categories_confirmed_at"] is None
    assert all(
        match["resolution"] == "reuse" and match["entity_id"]
        for match in accounts_body["account_matches"]
    )

    still_blocked = client.post(
        f"/imports/{created['id']}/approve",
        json={
            "version": accounts_body["version"],
            "idempotency_key": "gate-check-categories",
        },
    )
    assert still_blocked.status_code == 409, still_blocked.text
    assert "categories" in still_blocked.json()["detail"].lower()

    categories_confirmed = client.post(
        f"/imports/{created['id']}/categories/confirm",
        json={
            "version": accounts_body["version"],
            "source": "strategy",
            "strategy_id": "essentials",
            "tree": [
                {
                    "name": "Food & drink",
                    "category_type": "expense",
                    "children": [
                        {
                            "name": "Coffee",
                            "category_type": "expense",
                            "source_values": ["Dining"],
                        }
                    ],
                }
            ],
        },
    )
    assert categories_confirmed.status_code == 200, categories_confirmed.text
    categories_body = categories_confirmed.json()
    assert categories_body["entity_setup"]["categories_confirmed_at"]
    assert categories_body["entity_setup"]["category_source"] == "strategy"
    assert categories_body["entity_setup"]["strategy_id"] == "essentials"
