"""Title completion and cancellation through the real services and PostgreSQL SQL."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace

import asyncpg
import pytest

from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from tests.support.responses import assistant_message_events
from vestry.application.services.session_titles import (
    ProviderSessionTitleGenerator,
    SessionTitleResult,
    SessionTitleService,
)
from vestry.config import get_settings
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.runtime.turn_coordinator import TurnCoordinator


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason,status,error",
    [
        ("length", "completed", "length"),
        ("content_filter", "completed", "content_filter"),
        ("insufficient_system_resource", "completed", "insufficient_system_resource"),
        (None, "incomplete", "incomplete"),
        (None, "error", "error"),
        (None, None, "missing completion"),
    ],
)
async def test_title_does_not_accept_partial_provider_completion(
    monkeypatch, reason, status, error
):
    class Client:
        enabled = True

        async def create(self, **kwargs):
            assert kwargs["stream"] is True

            async def stream():
                for event in assistant_message_events("A partial title"):
                    yield event
                if status is not None:
                    yield ResponseCompleted(
                        response_id="title-test", usage={},
                        finish_reason=reason, terminal_status=status,
                    )

            return stream()

    monkeypatch.setattr(
        "vestry.runtime.model_routing.resolve",
        lambda _: SimpleNamespace(
            provider="configured-provider", model="test", mode=None
        ),
    )
    generator = ProviderSessionTitleGenerator(
        provider_resolver=lambda **_: SimpleNamespace(client=Client(), model="test")
    )
    service = SessionTitleService(generator=generator)
    result = await service.generate_title(first_user_query="July cash flow analysis")
    assert result.source == "fallback"
    assert result.error.endswith(error)
    assert result.title != "A partial title"


@pytest.fixture
async def title_db():
    try:
        conn = await asyncpg.connect(
            os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN") or get_settings().runtime_dsn,
            timeout=3,
        )
    except (OSError, asyncpg.PostgresError) as exc:
        pytest.skip(f"PostgreSQL is unavailable: {type(exc).__name__}")
    # Session-local tables shadow the runtime names. No product rows or schema
    # are changed; closing this connection removes all test data and tables.
    await conn.execute("""CREATE TEMP TABLE rag_session_meta (
        session_id text, user_id text, title text, title_status text,
        title_source text, title_error text, title_updated_at timestamptz,
        updated_at timestamptz, PRIMARY KEY (session_id,user_id));
        CREATE TEMP TABLE rag_conversations (
        id text, session_id text, user_id text, query text,
        response_summary text, answer_plain_text text, interaction_kind text,
        success boolean, created_at timestamptz);""")
    store = RuntimeStore()

    @asynccontextmanager
    async def connection():
        yield conn

    store._connection = connection
    try:
        yield store, conn
    finally:
        await conn.close()


async def seed(conn, *, status="pending", source="auto", stale=False, title=""):
    await conn.execute(
        """INSERT INTO rag_session_meta VALUES
        ('session', 'owner', $1, $2, $3, NULL,
        NOW() - $4::interval, NOW())""",
        title,
        status,
        source,
        timedelta(minutes=6 if stale else 0),
    )
    await conn.execute("""INSERT INTO rag_conversations VALUES
        ('first','session','owner','Original July cash flow question',
        'The first answer is complete','','chat_turn',true,
        NOW()-INTERVAL '1 minute')""")


def coordinator(store, service):
    return TurnCoordinator(
        loop=object(),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=store,
        session_title_service=service,
        background_tasks=set(),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("answer_completed", [False, True])
async def test_initial_title_claim_is_independent_of_answer_completion(
    title_db, answer_completed
):
    store, conn = title_db
    await seed(conn)
    await conn.execute("UPDATE rag_session_meta SET title_updated_at=NULL")
    if not answer_completed:
        await conn.execute("DELETE FROM rag_conversations")
    assert await store.prepare_session_title_generation("session", user_id="owner")
    assert not await store.prepare_session_title_generation("session", user_id="owner")


@pytest.mark.asyncio
async def test_cancelled_title_can_reclaim_after_answer_completed(title_db):
    store, conn = title_db
    await seed(conn)
    started = asyncio.Event()

    class PausedTitle:
        async def generate_title(self, **_kwargs):
            started.set()
            await asyncio.Event().wait()

    owner = coordinator(store, PausedTitle())
    task = asyncio.create_task(
        owner._run_session_title_generation(
            run_id="run",
            session_id="session",
            user_id="owner",
            first_user_query="Follow up about retirement",
            assistant_response_excerpt="",
        )
    )
    await asyncio.wait_for(started.wait(), 3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    row = await conn.fetchrow("SELECT title_status,title_error FROM rag_session_meta")
    assert row["title_status"] == "failed"
    assert row["title_error"] == "title generation cancelled"
    assert await store.prepare_session_title_generation("session", user_id="owner")
    assert not await store.prepare_session_title_generation("session", user_id="owner")

    class CompleteTitle:
        async def generate_title(self, **kwargs):
            assert kwargs["first_user_query"] == "Original July cash flow question"
            assert (
                kwargs["assistant_response_excerpt"] == "The first answer is complete"
            )
            return SessionTitleResult("July cash flow", "ready", "auto")

    await coordinator(store, CompleteTitle())._run_session_title_generation(
        run_id="next-run",
        session_id="session",
        user_id="owner",
        first_user_query="Follow up about retirement",
        assistant_response_excerpt="",
    )
    row = await conn.fetchrow(
        "SELECT title,title_status,title_error FROM rag_session_meta"
    )
    assert dict(row) == {
        "title": "July cash flow",
        "title_status": "ready",
        "title_error": None,
    }
    assert not await store.prepare_session_title_generation("session", user_id="owner")


@pytest.mark.asyncio
async def test_abandoned_pending_title_is_reclaimable_after_completed_answer(title_db):
    store, conn = title_db
    await seed(conn, stale=True)
    assert await store.prepare_session_title_generation("session", user_id="owner")
    assert not await store.prepare_session_title_generation("session", user_id="owner")
    assert not await store.prepare_session_title_generation(
        "session", user_id="another-owner"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source,status,title",
    [
        ("manual", "ready", "My title"),
        ("auto", "ready", "Existing title"),
        ("manual", "failed", "My title"),
        ("auto", "pending", ""),
        ("", "", "Existing title without metadata"),
    ],
)
async def test_title_recovery_preserves_manual_ready_and_live_claims(
    title_db, source, status, title
):
    store, conn = title_db
    await seed(conn, source=source, status=status, title=title)
    assert not await store.prepare_session_title_generation("session", user_id="owner")
    assert await conn.fetchval("SELECT title FROM rag_session_meta") == title
