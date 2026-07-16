from __future__ import annotations

import asyncio
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.imports.analysis import CsvImportAnalysisService
from vestry.imports.service import CsvImportService
from vestry.imports.store import InMemoryCsvImportStore
from vestry.presentation import app as app_module
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.routers.csv_imports import (
    get_csv_import_service,
    router,
)

USER_ID = UUID("00000000-0000-0000-0000-000000000901")
LEDGER_ID = UUID("00000000-0000-0000-0000-000000000902")


class RecordingTaskDispatcher:
    def __init__(self) -> None:
        self.analysis_jobs: list[tuple[str, int, str]] = []
        self.commit_jobs: list[tuple[str, int, str, str]] = []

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


async def _resolve_ledger_id(_user_id: str) -> UUID:
    return LEDGER_ID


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


def test_analysis_profiles_the_file_and_makes_a_complete_mapping_ready() -> None:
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
        CsvImportAnalysisService(store=store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )

    analyzed = client.get(f"/imports/{created['id']}").json()
    assert analyzed["status"] == "ready"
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
                "amount": 42.0,
                "currency": "HKD",
                "account": {"id": None, "name": "statement", "path": None},
                "counter_account": None,
                "category": None,
                "transaction_type": "expense",
                "semantic": None,
                "decision": "include",
                "duplicate_status": "none",
                "confidence": 1.0,
                "issues": [],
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
        CsvImportAnalysisService(store=store).analyze_import(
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
        CsvImportAnalysisService(store=store).analyze_import(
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
    assert dispatcher.analysis_jobs[-1] == (
        created["id"],
        draft["version"],
        str(USER_ID),
    )

    asyncio.run(
        CsvImportAnalysisService(store=store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=draft["version"],
        )
    )
    ready = client.get(f"/imports/{created['id']}").json()
    assert ready["status"] == "ready"
    mappings = {item["canonical_field"]: item for item in ready["mapping"]["fields"]}
    assert mappings["date"]["source_columns"] == ["A"]
    assert mappings["amount"]["source_columns"] == ["C"]


def test_approve_locks_the_ready_version_and_enqueues_one_idempotent_commit() -> None:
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
        CsvImportAnalysisService(store=store).analyze_import(
            session_id=UUID(created["id"]),
            owner_user_id=str(USER_ID),
            version=created["version"],
        )
    )
    ready = client.get(f"/imports/{created['id']}").json()
    approval = {
        "version": ready["version"],
        "idempotency_key": "approve-statement-2026-07",
    }

    response = client.post(f"/imports/{created['id']}/approve", json=approval)

    assert response.status_code == 202, response.text
    assert response.json()["status"] == "committing"
    assert dispatcher.commit_jobs == [
        (
            created["id"],
            ready["version"],
            str(USER_ID),
            approval["idempotency_key"],
        )
    ]

    repeated = client.post(f"/imports/{created['id']}/approve", json=approval)
    assert repeated.status_code == 202
    assert repeated.json()["status"] == "committing"
    assert len(dispatcher.commit_jobs) == 1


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
        CsvImportAnalysisService(store=store).analyze_import(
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
            error="Unable to map transaction fields",
        )
    )

    retried = client.post(f"/imports/{created['id']}/retry")
    deleted = client.delete(f"/imports/{created['id']}/raw-data")

    assert retried.status_code == 202, retried.text
    assert retried.json()["status"] == "queued"
    assert dispatcher.analysis_jobs[-1] == (
        created["id"],
        created["version"],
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
