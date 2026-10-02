from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.presentation.dependencies import (
    CurrentUser,
    get_current_user,
    get_runtime_store,
)
from vestry.presentation.routers import agents
from vestry.runtime.accounting_barrier import (
    ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT,
    AccountingBarrierNotFound,
    AccountingBarrierNotReady,
    AccountingJobKindSummary,
    AccountingJobSpec,
    AccountingJobTransitionError,
    RunAccountingBarrierSnapshot,
    RunAccountingBarrierStore,
    accounting_manifest_fingerprint,
)
from vestry.runtime.turn_coordinator import TurnCoordinator, _PostTerminalJobPlan

ROOT = Path(__file__).resolve().parents[1]


def _database_dsn(dsn: str, database: str) -> str:
    parsed = urlsplit(dsn)
    return urlunsplit(
        (parsed.scheme, parsed.netloc, f"/{database}", parsed.query, parsed.fragment)
    )


def test_contract_and_manifest_fingerprints_are_canonical() -> None:
    assert ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT.startswith("sha256:")


@pytest.mark.asyncio
async def test_coordinator_seals_all_post_terminal_jobs_before_dispatch() -> None:
    store = SimpleNamespace(
        open_after_terminal=AsyncMock(),
        register_job=AsyncMock(),
        seal=AsyncMock(),
        mark_job_running=AsyncMock(),
        complete_job=AsyncMock(),
        fail_job=AsyncMock(),
        cancel_job=AsyncMock(),
    )
    background: set[asyncio.Task[object]] = set()
    operations = {
        kind: AsyncMock(return_value=None)
        for kind in ("session_title", "memory_extractor", "shadow_evaluator")
    }
    coordinator = TurnCoordinator(
        loop=MagicMock(),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        accounting_barrier_store=store,  # type: ignore[arg-type]
        background_tasks=background,  # type: ignore[arg-type]
    )
    plans = tuple(
        _PostTerminalJobPlan(
            job_kind=kind,
            task_name=f"{kind}-run-1",
            operation=operation,
        )
        for kind, operation in operations.items()
    )

    await coordinator._dispatch_post_terminal_jobs(
        user_id="user-1",
        session_id="session-1",
        run_id="run-1",
        terminal_event="run_completed",
        plans=plans,
    )
    tasks = tuple(background)
    assert len(tasks) == 3
    store.open_after_terminal.assert_awaited_once()
    assert [
        call.kwargs["job"].job_kind for call in store.register_job.await_args_list
    ] == ["session_title", "memory_extractor", "shadow_evaluator"]
    store.seal.assert_awaited_once_with(user_id="user-1", run_id="run-1")
    assert all(operation.await_count == 0 for operation in operations.values())

    await asyncio.gather(*tasks)
    assert all(operation.await_count == 1 for operation in operations.values())
    assert store.mark_job_running.await_count == 3
    assert store.complete_job.await_count == 3
    assert len(ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT) == 71
    title = AccountingJobSpec(job_id="title:run-1", job_kind="session_title")
    memory = AccountingJobSpec(
        job_id="memory:run-1",
        job_kind="memory_extractor",
    )
    assert accounting_manifest_fingerprint([title, memory]) == (
        accounting_manifest_fingerprint([memory, title])
    )
    with pytest.raises(ValueError, match="duplicate"):
        accounting_manifest_fingerprint([title, title])
    with pytest.raises(ValueError, match="job_kind"):
        AccountingJobSpec(job_id="job-1", job_kind="Session Title")


def test_schema_is_payload_free_append_only_and_owner_scoped() -> None:
    migration = (
        ROOT / "supabase/migrations/20260722060000_run_accounting_barrier.sql"
    ).read_text()
    bootstrap = (ROOT / "supabase/bootstrap/002_memory_schema.sql").read_text()
    runtime = (ROOT / "vestry/runtime/accounting_barrier.py").read_text()

    for source in (migration, bootstrap, runtime):
        normalized = source.lower()
        assert "rag_run_accounting_barriers" in normalized
        assert "rag_run_accounting_jobs" in normalized
        assert "rag_run_accounting_events" in normalized
        assert "barrier_sealed" in normalized
        assert "terminal_observed" in normalized
    table = migration.lower().split("rag_run_accounting_events", 1)[1].split(");", 1)[0]
    assert "prompt" not in table
    assert "arguments" not in table
    assert "output" not in table
    assert "error" not in table
    assert "events are append-only" in migration.lower()
    assert "events_owner_select" in migration.lower()
    assert "events_owner_insert" in migration.lower()
    assert "revoke update, delete on rag_run_accounting_events" in migration.lower()


def _api_app(*, user_id: uuid.UUID, memory: object | None) -> FastAPI:
    app = FastAPI()
    app.include_router(agents.router, prefix="/agents")

    async def current_user() -> CurrentUser:
        return CurrentUser(
            id=user_id,
            username="owner",
            display_name=None,
            avatar_url=None,
            is_admin=False,
        )

    app.dependency_overrides[get_current_user] = current_user
    app.dependency_overrides[get_runtime_store] = lambda: memory
    return app


def test_accounting_barrier_api_is_owner_scoped_and_payload_free(monkeypatch) -> None:
    user_id = uuid.uuid4()
    calls: list[tuple[str, str]] = []
    snapshot = RunAccountingBarrierSnapshot(
        run_id="run-1",
        session_id="session-1",
        terminal_event="run_completed",
        sealed=True,
        expected_jobs=1,
        registered_jobs=1,
        terminal_jobs=1,
        failed_jobs=0,
        cancelled_jobs=0,
        manifest_fingerprint="sha256:" + "1" * 64,
        job_kind_summaries={
            "session_title": AccountingJobKindSummary(
                expected_jobs=1,
                registered_jobs=1,
                terminal_jobs=1,
                failed_jobs=0,
                cancelled_jobs=0,
            )
        },
        updated_at=datetime(2026, 7, 22, tzinfo=UTC),
    )

    class Store:
        async def get(self, *, user_id: str, run_id: str):
            calls.append((user_id, run_id))
            return snapshot

    monkeypatch.setattr(agents, "accounting_barrier_store_for", lambda _memory: Store())
    response = TestClient(_api_app(user_id=user_id, memory=object())).get(
        "/agents/runs/run-1/accounting-barrier"
    )

    assert response.status_code == 200
    assert calls == [(str(user_id), "run-1")]
    assert response.json() == {
        "contract_version": "vestry.run-accounting-barrier.v1",
        "contract_fingerprint": ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT,
        "run_id": "run-1",
        "session_id": "session-1",
        "terminal_event": "run_completed",
        "sealed": True,
        "quiescent": True,
        "expected_jobs": 1,
        "registered_jobs": 1,
        "terminal_jobs": 1,
        "failed_jobs": 0,
        "cancelled_jobs": 0,
        "manifest_fingerprint": "sha256:" + "1" * 64,
        "job_kind_summaries": {
            "session_title": {
                "expected_jobs": 1,
                "registered_jobs": 1,
                "terminal_jobs": 1,
                "failed_jobs": 0,
                "cancelled_jobs": 0,
            }
        },
        "updated_at": "2026-07-22T00:00:00Z",
    }


def test_accounting_barrier_api_distinguishes_missing_and_unavailable(
    monkeypatch,
) -> None:
    user_id = uuid.uuid4()

    class MissingStore:
        async def get(self, *, user_id: str, run_id: str):
            _ = (user_id, run_id)
            raise AccountingBarrierNotFound

    monkeypatch.setattr(
        agents,
        "accounting_barrier_store_for",
        lambda _memory: MissingStore(),
    )
    missing = TestClient(_api_app(user_id=user_id, memory=object())).get(
        "/agents/runs/unknown/accounting-barrier"
    )
    unavailable = TestClient(_api_app(user_id=user_id, memory=None)).get(
        "/agents/runs/unknown/accounting-barrier"
    )
    assert missing.status_code == 404
    assert unavailable.status_code == 503


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_accounting_barrier_enforces_monotonic_quiescence() -> None:
    admin_dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN", "").strip()
    if not admin_dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for accounting integration")

    database = f"vestry_accounting_{uuid.uuid4().hex}"
    admin = await asyncpg.connect(admin_dsn, timeout=5.0)
    service: RuntimeStore | None = None
    try:
        await admin.execute(f'CREATE DATABASE "{database}" TEMPLATE template0')
        service = RuntimeStore(
            dsn=_database_dsn(admin_dsn, database),
        )
        await service.initialize()
        await service.register_session("session-1", user_id="owner-1")
        async with service._connection() as conn:
            global_seq = await conn.fetchval(
                """
                INSERT INTO chat_run_events (
                    run_id, session_id, user_id, seq, item_kind, event
                ) VALUES (
                    'run-1', 'session-1', 'owner-1', 1,
                    'emitted_event', '{"event":"run_completed",
                      "final_response_identity":{"response_id":null,
                        "item_id":"answer-1","output_index":0,
                        "provider_turn":0,"phase":"final_answer"}}'::jsonb
                )
                RETURNING global_seq
                """
            )
        assert int(global_seq) > 0

        store = RunAccountingBarrierStore(memory=service)
        title = AccountingJobSpec(
            job_id="session-title:run-1",
            job_kind="session_title",
        )
        memory = AccountingJobSpec(
            job_id="memory-extractor:run-1",
            job_kind="memory_extractor",
        )
        opened = await store.open_after_terminal(
            user_id="owner-1",
            session_id="session-1",
            run_id="run-1",
            terminal_event="run_completed",
            expected_jobs=(title, memory),
        )
        assert opened.expected_jobs == 2
        assert opened.registered_jobs == 0
        assert opened.sealed is False
        await store.register_job(user_id="owner-1", run_id="run-1", job=title)
        with pytest.raises(AccountingBarrierNotReady):
            await store.seal(user_id="owner-1", run_id="run-1")
        await store.register_job(user_id="owner-1", run_id="run-1", job=memory)
        sealed = await store.seal(user_id="owner-1", run_id="run-1")
        assert sealed.sealed is True
        assert sealed.quiescent is False
        await store.mark_job_running(
            user_id="owner-1",
            run_id="run-1",
            job=title,
        )
        await store.complete_job(user_id="owner-1", run_id="run-1", job=title)
        failed = await store.fail_job(
            user_id="owner-1",
            run_id="run-1",
            job=memory,
        )
        assert failed.terminal_jobs == 2
        assert failed.failed_jobs == 1
        assert failed.quiescent is False
        with pytest.raises(AccountingJobTransitionError):
            await store.complete_job(
                user_id="owner-1",
                run_id="run-1",
                job=memory,
            )
        with pytest.raises(AccountingBarrierNotFound):
            await store.get(user_id="another-owner", run_id="run-1")

        async with service._connection() as conn:
            await conn.execute(
                """
                INSERT INTO chat_run_events (
                    run_id, session_id, user_id, seq, item_kind, event
                ) VALUES (
                    'run-2', 'session-1', 'owner-1', 1,
                    'emitted_event', '{"event":"run_completed",
                      "final_response_identity":{"response_id":null,
                        "item_id":"answer-2","output_index":0,
                        "provider_turn":0,"phase":"final_answer"}}'::jsonb
                )
                """
            )
        race_job = AccountingJobSpec(
            job_id="provider-usage:run-2",
            job_kind="provider_usage",
        )
        raced = await asyncio.gather(
            *(
                store.open_after_terminal(
                    user_id="owner-1",
                    session_id="session-1",
                    run_id="run-2",
                    terminal_event="run_completed",
                    expected_jobs=(race_job,),
                )
                for _ in range(2)
            )
        )
        assert all(snapshot.expected_jobs == 1 for snapshot in raced)
        async with service._connection() as conn:
            race_events = await conn.fetchval(
                """
                SELECT COUNT(*) FROM rag_run_accounting_events
                WHERE user_id = 'owner-1' AND run_id = 'run-2'
                """
            )
        assert int(race_events) == 2

        # The append-only trigger protects the audit even from a role that has
        # broader development-database grants.
        with pytest.raises(asyncpg.RaiseError):
            async with service._connection() as conn:
                await conn.execute(
                    "UPDATE rag_run_accounting_events SET event_type = event_type"
                )

        async with service._connection() as conn:
            events = await conn.fetch(
                """
                SELECT event_type
                FROM rag_run_accounting_events
                WHERE user_id = 'owner-1' AND run_id = 'run-1'
                ORDER BY event_seq
                """
            )
        assert [str(row["event_type"]) for row in events] == [
            "terminal_observed",
            "job_expected",
            "job_expected",
            "job_registered",
            "job_registered",
            "barrier_sealed",
            "job_started",
            "job_completed",
            "job_failed",
        ]
    finally:
        if service is not None:
            await service.close()
        await admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = $1 AND pid <> pg_backend_pid()",
            database,
        )
        await admin.execute(f'DROP DATABASE IF EXISTS "{database}"')
        await admin.close()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_cloud_accounting_migration_executes_in_memory_schema() -> None:
    admin_dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN", "").strip()
    if not admin_dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for accounting integration")

    database = f"vestry_accounting_migration_{uuid.uuid4().hex}"
    admin = await asyncpg.connect(admin_dsn, timeout=5.0)
    isolated: asyncpg.Connection | None = None
    try:
        await admin.execute(f'CREATE DATABASE "{database}" TEMPLATE template0')
        isolated = await asyncpg.connect(
            _database_dsn(admin_dsn, database),
            timeout=5.0,
        )
        await isolated.execute(
            """
            CREATE SCHEMA memory;
            SET search_path = memory, public;
            CREATE OR REPLACE FUNCTION current_memory_user_id()
            RETURNS text LANGUAGE sql STABLE AS $$
                SELECT nullif(current_setting('app.current_user_id', true), '')
            $$;
            CREATE TABLE chat_run_events (
                global_seq BIGSERIAL PRIMARY KEY,
                run_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                user_id TEXT,
                seq INTEGER NOT NULL,
                item_kind TEXT NOT NULL DEFAULT 'emitted_event',
                event JSONB NOT NULL DEFAULT '{}'::jsonb,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE rag_session_meta (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL
            );
            """
        )
        migration = (
            ROOT / "supabase/migrations/20260722060000_run_accounting_barrier.sql"
        ).read_text()
        await isolated.execute(migration)
        tables = await isolated.fetch(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'memory'
              AND table_name LIKE 'rag_run_accounting_%'
            ORDER BY table_name
            """
        )
        assert [str(row["table_name"]) for row in tables] == [
            "rag_run_accounting_barriers",
            "rag_run_accounting_events",
            "rag_run_accounting_jobs",
        ]
    finally:
        if isolated is not None:
            await isolated.close()
        await admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = $1 AND pid <> pg_backend_pid()",
            database,
        )
        await admin.execute(f'DROP DATABASE IF EXISTS "{database}"')
        await admin.close()
