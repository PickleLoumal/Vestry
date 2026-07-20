from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi.testclient import TestClient

from tests.test_csv_import_api import LEDGER_ID, USER_ID, _app
from vestry.imports.contracts import (
    CsvImportProgress,
    CsvImportSession,
    CsvImportStatus,
)
from vestry.imports.store import InMemoryCsvImportStore


def _session(
    *,
    session_id: str,
    owner_user_id: str,
    status: CsvImportStatus,
    filename: str,
    created_at: datetime,
    updated_at: datetime,
) -> CsvImportSession:
    return CsvImportSession(
        id=UUID(session_id),
        owner_user_id=owner_user_id,
        ledger_id=LEDGER_ID,
        status=status,
        filename=filename,
        content_type="text/csv",
        file_size_bytes=24,
        file_sha256=session_id.replace("-", "").ljust(64, "0"),
        schema_fingerprint=None,
        encoding="utf-8",
        delimiter=",",
        header_row=1,
        version=2,
        progress=CsvImportProgress(stage=status.value, completed=1, total=1),
        task_id=None,
        counts={
            "total": 1,
            "included": 1,
            "excluded": 0,
            "duplicates": 0,
            "issues": 0,
            **({"committed": 1} if status is CsvImportStatus.COMMITTED else {}),
        },
        mapping={"ai_enabled": False},
        account_matches=(),
        category_matches=(),
        allowed_actions=("view", "delete_raw_data"),
        last_error="Import failed" if status is CsvImportStatus.FAILED else None,
        raw_expires_at=created_at + timedelta(days=7),
        created_at=created_at,
        updated_at=updated_at,
    )


async def _seed_sessions(store: InMemoryCsvImportStore) -> None:
    now = datetime(2026, 7, 17, 9, 0, tzinfo=timezone.utc)
    sessions = (
        _session(
            session_id="00000000-0000-0000-0000-000000000011",
            owner_user_id=str(USER_ID),
            status=CsvImportStatus.QUEUED,
            filename="older-in-progress.csv",
            created_at=now,
            updated_at=now,
        ),
        _session(
            session_id="00000000-0000-0000-0000-000000000012",
            owner_user_id=str(USER_ID),
            status=CsvImportStatus.FAILED,
            filename="middle-failed.csv",
            created_at=now + timedelta(minutes=1),
            updated_at=now + timedelta(minutes=2),
        ),
        _session(
            session_id="00000000-0000-0000-0000-000000000013",
            owner_user_id=str(USER_ID),
            status=CsvImportStatus.COMMITTED,
            filename="latest-committed.csv",
            created_at=now + timedelta(minutes=2),
            updated_at=now + timedelta(minutes=3),
        ),
        _session(
            session_id="00000000-0000-0000-0000-000000000014",
            owner_user_id="00000000-0000-0000-0000-000000000999",
            status=CsvImportStatus.COMMITTED,
            filename="other-owner.csv",
            created_at=now + timedelta(minutes=3),
            updated_at=now + timedelta(minutes=4),
        ),
    )
    for session in sessions:
        await store.create_session(session, raw_bytes=b"date,amount\n2026-07-01,1\n")


def test_list_imports_restores_owner_history_in_stable_recency_order() -> None:
    app, _dispatcher, _service, store = _app()
    asyncio.run(_seed_sessions(store))

    response = TestClient(app).get("/imports")

    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["filename"] for item in body] == [
        "latest-committed.csv",
        "middle-failed.csv",
        "older-in-progress.csv",
    ]
    assert [item["status"] for item in body] == [
        "committed",
        "failed",
        "queued",
    ]
    assert body[0]["counts"]["committed"] == 1
    assert all(item["filename"] != "other-owner.csv" for item in body)


def test_list_imports_applies_the_bounded_limit() -> None:
    app, _dispatcher, _service, store = _app()
    asyncio.run(_seed_sessions(store))

    response = TestClient(app).get("/imports?limit=2")

    assert response.status_code == 200, response.text
    assert [item["filename"] for item in response.json()] == [
        "latest-committed.csv",
        "middle-failed.csv",
    ]


def test_in_memory_list_uses_created_time_then_id_as_stable_tie_breakers() -> None:
    store = InMemoryCsvImportStore()
    updated_at = datetime(2026, 7, 17, 10, 0, tzinfo=timezone.utc)
    earlier = updated_at - timedelta(minutes=1)
    later = updated_at

    async def seed_and_list() -> tuple[CsvImportSession, ...]:
        for session_id, filename, created_at in (
            ("00000000-0000-0000-0000-000000000021", "earlier.csv", earlier),
            ("00000000-0000-0000-0000-000000000022", "lower-id.csv", later),
            ("00000000-0000-0000-0000-000000000023", "higher-id.csv", later),
        ):
            await store.create_session(
                _session(
                    session_id=session_id,
                    owner_user_id=str(USER_ID),
                    status=CsvImportStatus.READY,
                    filename=filename,
                    created_at=created_at,
                    updated_at=updated_at,
                ),
                raw_bytes=b"date,amount\n2026-07-01,1\n",
            )
        return await store.list_sessions(owner_user_id=str(USER_ID), limit=50)

    sessions = asyncio.run(seed_and_list())

    assert [session.filename for session in sessions] == [
        "higher-id.csv",
        "lower-id.csv",
        "earlier.csv",
    ]
