"""PR4 — DreamRunner consolidation contract.

This is the place where Vestry's curated memory tier is most likely
to silently corrupt itself: a hallucinated id, a half-applied delete,
or a parallel run can each take an otherwise-safe write surface and
turn it into a "memory rewrites itself wrongly" production bug.

So the suite covers the gate + apply contract end-to-end against a
real Postgres (mirrors ``test_curated_memory_service.py``'s
auto-skip), and uses a mocked xAI provider for the LLM call so we
can pin every code path:

- gate variants: ``empty_inventory`` / ``too_soon`` / ``too_few_sessions`` / ``ok``
- ``--force`` bypasses the time + session minima but still respects the
  empty-inventory check
- in-process per-user lock skips a parallel run with
  ``reason="in_process_inflight"``
- one-transaction apply commits *every* op atomically when valid
- a hallucinated supersede id rolls the *entire* batch back
- a delete op against ``user_profile`` rolls the entire batch back
- bookkeeping log row is updated on every terminal status
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest

from vestry.config import Settings, get_settings
from vestry.infrastructure.rag import dream as dream_module
from vestry.infrastructure.rag.curated import CuratedMemoryService
from vestry.infrastructure.rag.dream import DreamResult, DreamRunner
from vestry.infrastructure.rag.memory import MemoryService
from vestry.presentation.routers import admin

# ---------------------------------------------------------------------------
# PG fixture (same shape as test_curated_memory_service.py)
# ---------------------------------------------------------------------------


async def _rag_connect_or_skip() -> str:
    dsn = get_settings().rag_dsn
    try:
        conn = await asyncpg.connect(dsn, timeout=3.0)
        await conn.close()
    except Exception:
        pytest.skip("RAG PostgreSQL not available")
    return dsn


def _settings_for_dream(
    *,
    enabled: bool = True,
    min_hours: float = 24.0,
    min_sessions: int = 2,
) -> Settings:
    return Settings(
        use_curated_memory=True,
        dream_enabled=enabled,
        dream_min_hours=min_hours,
        dream_min_sessions=min_sessions,
        extract_memories_model="test-dream-model",
    )


@pytest.fixture
async def dream_env() -> AsyncIterator[
    tuple[MemoryService, CuratedMemoryService, DreamRunner, str, MagicMock, MagicMock]
]:
    """Live MemoryService + CuratedMemoryService with a stubbed provider
    registry whose xAI client returns a per-test mutable response.

    Yields ``(memory, curated, runner, user_id, client_mock, provider_registry)``.
    Each test installs its own canned LLM response by setting
    ``client_mock.create.return_value`` (or ``side_effect``) before
    calling ``runner.run(...)``.
    """
    dsn = await _rag_connect_or_skip()
    memory = MemoryService(
        dsn=dsn,
        use_voyage_embeddings=False,
        use_tiered_memory=True,
        use_curated_memory=True,
    )
    await memory.initialize()
    # No real Voyage in tests — but we still want the embedding column
    # populated so the dream apply path matches production behaviour.
    dim = get_settings().rag_embedding_dim
    memory._embedder = lambda texts: [[0.01] * dim for _ in texts]

    curated = CuratedMemoryService(memory_service=memory)

    client = MagicMock()
    client.enabled = True
    client.create = AsyncMock(
        return_value={
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": '{"ops": []}'}],
                }
            ]
        }
    )

    resolved = MagicMock()
    resolved.client = client

    registry = MagicMock()
    registry.resolve = MagicMock(return_value=resolved)
    transaction_repository = MagicMock()
    transaction_repository.get_page = AsyncMock(return_value=([], 0))
    memory.get_session_ids = AsyncMock(return_value=[])

    runner = DreamRunner(
        memory=memory,
        curated=curated,
        provider_registry=registry,
        settings=_settings_for_dream(),
        transaction_repository=transaction_repository,
    )

    user_id = f"dream-test-{uuid.uuid4().hex[:12]}"

    try:
        yield memory, curated, runner, user_id, client, registry
    finally:
        async with memory._connection() as conn:
            await conn.execute(
                "DELETE FROM rag_memory_curated WHERE user_id = $1", user_id
            )
            await conn.execute(
                "DELETE FROM rag_memory_consolidation_log WHERE user_id = $1",
                user_id,
            )
        await memory.close()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.skip(reason="legacy Dream run history migrated to Automation")
async def test_memory_service_backfills_legacy_consolidation_log_to_dream_runs(
) -> None:
    dsn = await _rag_connect_or_skip()
    user_id = f"dream-legacy-{uuid.uuid4().hex[:12]}"
    existing_run_user_id = f"dream-existing-{uuid.uuid4().hex[:12]}"
    legacy_time = datetime.now(timezone.utc) - timedelta(days=3)

    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_memory_consolidation_log (
                user_id TEXT PRIMARY KEY,
                last_consolidated_at TIMESTAMPTZ,
                last_run_status TEXT,
                last_run_ops_applied INTEGER NOT NULL DEFAULT 0,
                last_run_failure_reason TEXT,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        if await conn.fetchval(
            "SELECT to_regclass('public.rag_memory_dream_runs')"
        ):
            await conn.execute(
                "DELETE FROM rag_memory_dream_runs WHERE user_id = $1",
                user_id,
            )
        await conn.execute(
            """
            INSERT INTO rag_memory_consolidation_log (
                user_id, last_consolidated_at, last_run_status,
                last_run_ops_applied, last_run_failure_reason, updated_at
            ) VALUES ($1, $2, 'applied', 2, NULL, $2)
            ON CONFLICT (user_id) DO UPDATE
            SET last_consolidated_at = EXCLUDED.last_consolidated_at,
                last_run_status = EXCLUDED.last_run_status,
                last_run_ops_applied = EXCLUDED.last_run_ops_applied,
                last_run_failure_reason = EXCLUDED.last_run_failure_reason,
                updated_at = EXCLUDED.updated_at
            """,
            user_id,
            legacy_time,
        )
    finally:
        await conn.close()

    memory = MemoryService(
        dsn=dsn,
        use_voyage_embeddings=False,
        use_tiered_memory=True,
        use_curated_memory=True,
    )
    try:
        await memory.initialize()
        async with memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT id, user_id, trigger, status, current_phase,
                       ops_applied, started_at, completed_at,
                       created_at, updated_at
                FROM rag_memory_dream_runs
                WHERE user_id = $1
                """,
                user_id,
            )
            assert len(rows) == 1
            assert rows[0]["trigger"] == "legacy"
            assert rows[0]["status"] == "applied"
            assert rows[0]["current_phase"] == "legacy"
            assert rows[0]["ops_applied"] == 2
            assert rows[0]["started_at"] == legacy_time
            assert rows[0]["completed_at"] == legacy_time
            assert await conn.fetchval(
                "SELECT to_regclass('public.rag_memory_dream_run_events')"
            )
            assert await conn.fetchval(
                "SELECT to_regclass('public.idx_dream_runs_user_created')"
            )
            assert await conn.fetchval(
                "SELECT to_regclass('public.idx_dream_runs_active')"
            )
            assert await conn.fetchval(
                "SELECT to_regclass('public.idx_dream_run_events_run_seq')"
            )
            assert await conn.fetchval(
                "SELECT to_regclass('public.idx_dream_runs_one_legacy_per_user')"
            )

            with pytest.raises(asyncpg.UniqueViolationError):
                await conn.execute(
                    """
                    INSERT INTO rag_memory_dream_runs (
                        user_id, trigger, status
                    ) VALUES ($1, 'legacy', 'applied')
                    """,
                    user_id,
                )

            await conn.execute(
                """
                INSERT INTO rag_memory_dream_run_events (
                    run_id, seq, event, phase, message
                ) VALUES ($1, 1, 'legacy_backfilled', 'legacy', 'Legacy row')
                """,
                rows[0]["id"],
            )
            event = await conn.fetchrow(
                """
                SELECT run_id, seq, event, phase, message, payload
                FROM rag_memory_dream_run_events
                WHERE run_id = $1 AND seq = 1
                """,
                rows[0]["id"],
            )
            assert event is not None
            payload = event["payload"]
            if isinstance(payload, str):
                payload = json.loads(payload)
            assert payload == {}

            await memory._create_curated_table_if_needed(conn)
            count_after_second_ensure = await conn.fetchval(
                """
                SELECT COUNT(*)
                FROM rag_memory_dream_runs
                WHERE user_id = $1
                """,
                user_id,
            )
            assert count_after_second_ensure == 1

            await conn.execute(
                """
                INSERT INTO rag_memory_consolidation_log (
                    user_id, last_consolidated_at, last_run_status,
                    last_run_ops_applied, last_run_failure_reason, updated_at
                ) VALUES ($1, $2, 'applied', 1, NULL, $2)
                """,
                existing_run_user_id,
                legacy_time,
            )
            await conn.execute(
                """
                INSERT INTO rag_memory_dream_runs (
                    user_id, trigger, status
                ) VALUES ($1, 'manual', 'completed')
                """,
                existing_run_user_id,
            )
            await memory._create_curated_table_if_needed(conn)
            existing_run_rows = await conn.fetch(
                """
                SELECT trigger
                FROM rag_memory_dream_runs
                WHERE user_id = $1
                ORDER BY created_at ASC
                """,
                existing_run_user_id,
            )
            assert [row["trigger"] for row in existing_run_rows] == ["manual"]
    finally:
        async with memory._connection() as conn:
            await conn.execute(
                "DELETE FROM rag_memory_dream_runs WHERE user_id = $1",
                user_id,
            )
            await conn.execute(
                "DELETE FROM rag_memory_dream_runs WHERE user_id = $1",
                existing_run_user_id,
            )
            await conn.execute(
                "DELETE FROM rag_memory_consolidation_log WHERE user_id = $1",
                user_id,
            )
            await conn.execute(
                "DELETE FROM rag_memory_consolidation_log WHERE user_id = $1",
                existing_run_user_id,
            )
        await memory.close()


@pytest.mark.asyncio
@pytest.mark.skip(reason="legacy Dream run row mappers were removed")
async def test_admin_dream_row_mappers_decode_asyncpg_jsonb_rows() -> None:
    dsn = await _rag_connect_or_skip()
    user_id = f"dream-row-map-{uuid.uuid4().hex[:12]}"
    run_id = uuid.uuid4()

    memory = MemoryService(
        dsn=dsn,
        use_voyage_embeddings=False,
        use_tiered_memory=True,
        use_curated_memory=True,
    )
    try:
        await memory.initialize()
        async with memory._connection() as conn:
            await conn.execute(
                """
                INSERT INTO rag_memory_dream_runs (
                    id, user_id, trigger, force, status, current_phase,
                    validated_ops, usage
                ) VALUES (
                    $1, $2, 'manual', TRUE, 'running', 'apply',
                    $3::jsonb, $4::jsonb
                )
                """,
                run_id,
                user_id,
                json.dumps([{"op": "delete", "memory_id": str(uuid.uuid4())}]),
                json.dumps({"model": "test-model", "input_tokens": 42}),
            )
            await conn.execute(
                """
                INSERT INTO rag_memory_dream_run_events (
                    run_id, seq, event, phase, message, payload
                ) VALUES (
                    $1, 1, 'validated_ops', 'apply',
                    'Validated ops', $2::jsonb
                )
                """,
                run_id,
                json.dumps({"ops_count": 1, "nested": {"ok": True}}),
            )
            run_row = await conn.fetchrow(
                "SELECT * FROM rag_memory_dream_runs WHERE id = $1",
                run_id,
            )
            event_row = await conn.fetchrow(
                """
                SELECT run_id, seq, event, phase, message, payload, created_at
                FROM rag_memory_dream_run_events
                WHERE run_id = $1 AND seq = 1
                """,
                run_id,
            )

        assert run_row is not None
        assert event_row is not None
        run = admin._dream_run_summary_from_row(run_row)
        event = admin._dream_run_event_item_from_row(event_row)

        assert run.id == run_id
        assert run.user_id == user_id
        assert run.force is True
        assert run.validated_ops[0]["op"] == "delete"
        assert run.usage["model"] == "test-model"
        assert run.usage["input_tokens"] == 42
        assert event.run_id == run_id
        assert event.payload["ops_count"] == 1
        assert event.payload["nested"]["ok"] is True
    finally:
        async with memory._connection() as conn:
            await conn.execute(
                "DELETE FROM rag_memory_dream_runs WHERE user_id = $1",
                user_id,
            )
        await memory.close()


def _ops_response(ops: list[dict[str, Any]]) -> dict[str, Any]:
    """Build an xAI-shaped response wrapping ``{"ops": ops}``."""
    text = json.dumps({"ops": ops})
    return {
        "output": [
            {
                "type": "message",
                "content": [{"type": "output_text", "text": text}],
            }
        ]
    }


async def _set_consolidation_log(
    memory: MemoryService,
    *,
    user_id: str,
    last_consolidated_at: datetime,
) -> None:
    """Stamp a synthetic last-consolidation entry so the gate's
    too-soon / too-few-sessions branches can be exercised
    deterministically."""
    async with memory._connection() as conn:
        await conn.execute(
            """
            INSERT INTO rag_memory_consolidation_log (
                user_id, last_consolidated_at, last_run_status,
                last_run_ops_applied, last_run_failure_reason, updated_at
            ) VALUES ($1, $2, 'applied', 0, NULL, NOW())
            ON CONFLICT (user_id) DO UPDATE
            SET last_consolidated_at = EXCLUDED.last_consolidated_at,
                updated_at = NOW()
            """,
            user_id,
            last_consolidated_at,
        )


async def _seed_memory(
    curated: CuratedMemoryService,
    *,
    user_id: str,
    memory_type: str = "playbook",
    title: str = "T",
    body: str = "B",
    source_session_id: str | None = None,
):
    return await curated.write(
        user_id=user_id,
        memory_type=memory_type,
        title=title,
        body=body,
        source="agent_inline",
        source_session_id=source_session_id,
    )


async def _read_log(memory: MemoryService, user_id: str) -> dict[str, Any] | None:
    async with memory._connection() as conn:
        row = await conn.fetchrow(
            """
            SELECT last_consolidated_at, last_run_status,
                   last_run_ops_applied, last_run_failure_reason
            FROM rag_memory_consolidation_log
            WHERE user_id = $1
            """,
            user_id,
        )
    return dict(row) if row else None


def _event_names(events: list[dict[str, Any]]) -> list[str]:
    return [event["event"] for event in events]


# ---------------------------------------------------------------------------
# Gate variants
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gate_empty_inventory(dream_env) -> None:
    _memory, _curated, runner, user_id, *_ = dream_env
    gate = await runner.gate_check(user_id=user_id)
    assert gate.status == "empty_inventory"
    assert gate.inventory_size == 0


@pytest.mark.asyncio
async def test_gate_too_soon_when_recently_consolidated(dream_env) -> None:
    memory, curated, runner, user_id, *_ = dream_env
    await _seed_memory(curated, user_id=user_id, source_session_id="s-1")
    await _seed_memory(curated, user_id=user_id, source_session_id="s-2")
    await _set_consolidation_log(
        memory,
        user_id=user_id,
        last_consolidated_at=datetime.now(timezone.utc) - timedelta(hours=1),
    )

    gate = await runner.gate_check(user_id=user_id)
    assert gate.status == "too_soon"
    assert gate.last_consolidated_at is not None


@pytest.mark.asyncio
async def test_gate_too_few_sessions_after_min_hours_elapsed(dream_env) -> None:
    """Gate's session count is "distinct source_session_ids written
    *since* the last consolidation". One new session after a long
    enough wait must still be insufficient when min_sessions=2."""
    memory, curated, runner, user_id, *_ = dream_env

    # Stamp consolidation 30 days ago — well past dream_min_hours.
    long_ago = datetime.now(timezone.utc) - timedelta(days=30)
    await _set_consolidation_log(
        memory, user_id=user_id, last_consolidated_at=long_ago
    )

    # Then add only one session worth of memory after that point.
    await _seed_memory(curated, user_id=user_id, source_session_id="only-one")

    gate = await runner.gate_check(user_id=user_id)
    assert gate.status == "too_few_sessions"
    assert gate.sessions_since_last == 1


@pytest.mark.asyncio
async def test_gate_ok_when_min_hours_and_min_sessions_satisfied(
    dream_env,
) -> None:
    memory, curated, runner, user_id, *_ = dream_env

    long_ago = datetime.now(timezone.utc) - timedelta(days=30)
    await _set_consolidation_log(
        memory, user_id=user_id, last_consolidated_at=long_ago
    )
    await _seed_memory(curated, user_id=user_id, source_session_id="s-A")
    await _seed_memory(curated, user_id=user_id, source_session_id="s-B")

    gate = await runner.gate_check(user_id=user_id)
    assert gate.status == "ok"
    assert gate.sessions_since_last >= 2
    assert gate.inventory_size >= 2


@pytest.mark.asyncio
async def test_gate_ok_on_first_ever_run_with_inventory(dream_env) -> None:
    """No log row at all + non-empty inventory + enough distinct
    sessions => ``ok``. Without this branch the very first dream pass
    would be blocked forever — but the min_sessions floor still
    applies so a one-session brand-new user doesn't immediately
    consolidate."""
    _memory, curated, runner, user_id, *_ = dream_env
    await _seed_memory(curated, user_id=user_id, source_session_id="s-1")
    await _seed_memory(curated, user_id=user_id, source_session_id="s-2")

    gate = await runner.gate_check(user_id=user_id)
    assert gate.status == "ok"


@pytest.mark.asyncio
async def test_gate_too_few_sessions_on_first_ever_run(dream_env) -> None:
    """Mirror of the above: with only one session and no log row, the
    gate still enforces the ``dream_min_sessions`` floor. We don't
    want to consolidate after a single conversation."""
    _memory, curated, runner, user_id, *_ = dream_env
    await _seed_memory(curated, user_id=user_id, source_session_id="solo")

    gate = await runner.gate_check(user_id=user_id)
    assert gate.status == "too_few_sessions"
    assert gate.sessions_since_last == 1


# ---------------------------------------------------------------------------
# run() — basic skip paths
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_returns_error_for_missing_user_id(dream_env) -> None:
    *_rest, runner, _user, _client, _reg = dream_env
    result = await runner.run(user_id="")
    assert result.status == "error"
    assert result.reason == "missing_user_id"


@pytest.mark.asyncio
async def test_run_skipped_when_gate_not_ok(dream_env) -> None:
    memory, curated, runner, user_id, client, _reg = dream_env
    await _seed_memory(curated, user_id=user_id, source_session_id="s-1")
    await _set_consolidation_log(
        memory,
        user_id=user_id,
        last_consolidated_at=datetime.now(timezone.utc) - timedelta(minutes=5),
    )

    result = await runner.run(user_id=user_id)
    assert result.status == "skipped"
    assert result.reason == "too_soon"
    client.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_force_bypasses_too_soon_but_not_empty_inventory(
    dream_env,
) -> None:
    memory, _curated, runner, user_id, _client, _reg = dream_env
    await _set_consolidation_log(
        memory,
        user_id=user_id,
        last_consolidated_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )

    result = await runner.run(user_id=user_id, force=True)
    # No memories yet → empty inventory wins even with force.
    assert result.status == "skipped"
    assert result.reason == "empty_inventory"


@pytest.mark.asyncio
async def test_run_force_bypasses_too_few_sessions(dream_env) -> None:
    """force=True must reach the LLM call even if sessions_since < min."""
    memory, curated, runner, user_id, client, _reg = dream_env

    long_ago = datetime.now(timezone.utc) - timedelta(days=30)
    await _set_consolidation_log(
        memory, user_id=user_id, last_consolidated_at=long_ago
    )
    await _seed_memory(curated, user_id=user_id, source_session_id="only-one")

    client.create.return_value = _ops_response([])

    result = await runner.run(user_id=user_id, force=True)
    assert result.status == "no_op"
    client.create.assert_awaited_once()


# ---------------------------------------------------------------------------
# Single-flight in-process lock
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_skips_when_in_process_lock_already_held(dream_env) -> None:
    """The runner's per-user asyncio.Lock guards against the same
    process firing two concurrent dreams (loop + slash + admin can all
    race). Pre-acquiring the lock simulates an in-flight peer run."""
    _memory, curated, runner, user_id, client, _reg = dream_env
    await _seed_memory(curated, user_id=user_id, source_session_id="s-1")

    lock = await runner._user_lock(user_id)
    async with lock:
        result = await runner.run(user_id=user_id, force=True)

    assert result.status == "skipped"
    assert result.reason == "in_process_inflight"
    client.create.assert_not_awaited()


# ---------------------------------------------------------------------------
# Apply paths (LLM mocked)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_applies_supersede_in_single_transaction(dream_env) -> None:
    memory, curated, runner, user_id, client, _reg = dream_env

    target = await _seed_memory(
        curated,
        user_id=user_id,
        memory_type="financial_state",
        title="runway 4 months",
        body="rough estimate",
        source_session_id="s-A",
    )
    await _seed_memory(
        curated, user_id=user_id, memory_type="playbook", source_session_id="s-B"
    )

    client.create.return_value = _ops_response(
        [
            {
                "op": "supersede",
                "memory_id": str(target.id),
                "new_title": "runway 6 months",
                "new_body": "after collection update",
                "confidence": 0.85,
            }
        ]
    )

    result = await runner.run(user_id=user_id, force=True)
    assert result.status == "applied"
    assert result.ops_proposed == 1
    assert result.ops_applied == 1
    assert len(result.superseded_ids) == 1

    # Old row is now superseded; new row is active.
    old_after = await curated.fetch_by_ids(user_id=user_id, ids=[target.id])
    assert len(old_after) == 1
    assert old_after[0].superseded_by is not None

    # Bookkeeping log stamped.
    log = await _read_log(memory, user_id)
    assert log is not None
    assert log["last_run_status"] == "applied"
    assert log["last_run_ops_applied"] == 1
    assert log["last_consolidated_at"] is not None


@pytest.mark.asyncio
async def test_run_rolls_back_entire_batch_on_hallucinated_supersede_id(
    dream_env,
) -> None:
    """One bad id must roll *everything* in the batch back. Otherwise a
    single LLM hiccup could half-consolidate the user's memories."""
    memory, curated, runner, user_id, client, _reg = dream_env

    real = await _seed_memory(
        curated,
        user_id=user_id,
        memory_type="playbook",
        title="real op",
        body="should also roll back",
        source_session_id="s-A",
    )
    fake_id = uuid.uuid4()

    client.create.return_value = _ops_response(
        [
            {
                "op": "supersede",
                "memory_id": str(real.id),
                "new_title": "rewrite real",
                "new_body": "this would land if no fake id followed",
            },
            {
                "op": "supersede",
                "memory_id": str(fake_id),  # not in inventory
                "new_title": "ghost",
                "new_body": "ghost body",
            },
        ]
    )

    result = await runner.run(user_id=user_id, force=True)
    assert result.status == "error"
    assert result.reason == "apply_failed"
    assert result.ops_applied == 0

    # The first (real) op must NOT have landed.
    after = await curated.fetch_by_ids(user_id=user_id, ids=[real.id])
    assert len(after) == 1
    assert after[0].superseded_by is None, (
        "first op must roll back along with the bad second op"
    )

    # Log row records the failure but does NOT stamp last_consolidated_at.
    log = await _read_log(memory, user_id)
    assert log is not None
    assert log["last_run_status"] == "error"
    assert log["last_consolidated_at"] is None


@pytest.mark.asyncio
async def test_run_refuses_to_delete_user_profile_and_rolls_back(
    dream_env,
) -> None:
    """user_profile rows can be superseded but never *deleted*. A
    delete op against one must roll the whole batch back, same as a
    hallucinated id — the gardener never gets to drop profile facts."""
    _memory, curated, runner, user_id, client, _reg = dream_env

    profile = await _seed_memory(
        curated,
        user_id=user_id,
        memory_type="user_profile",
        title="HK founder",
        body="bootstrapped, runway-sensitive",
        source_session_id="s-A",
    )
    sibling = await _seed_memory(
        curated,
        user_id=user_id,
        memory_type="playbook",
        title="weekly runway check",
        body="every Monday",
        source_session_id="s-B",
    )

    client.create.return_value = _ops_response(
        [
            {
                "op": "supersede",
                "memory_id": str(sibling.id),
                "new_title": "biweekly runway check",
                "new_body": "every other Monday",
            },
            {"op": "delete", "memory_id": str(profile.id)},
        ]
    )

    result = await runner.run(user_id=user_id, force=True)
    assert result.status == "error"

    # Sibling supersede must NOT have landed because the batch rolled back.
    after_sibling = await curated.fetch_by_ids(
        user_id=user_id, ids=[sibling.id]
    )
    assert after_sibling[0].superseded_by is None

    # Profile must still exist exactly as written.
    after_profile = await curated.fetch_by_ids(
        user_id=user_id, ids=[profile.id]
    )
    assert len(after_profile) == 1
    assert after_profile[0].memory_type == "user_profile"


@pytest.mark.asyncio
async def test_run_applies_delete_for_non_protected_type(dream_env) -> None:
    """A delete against ``playbook`` is allowed and must commit + clear
    the row + record an applied log entry."""
    memory, curated, runner, user_id, client, _reg = dream_env

    drop = await _seed_memory(
        curated,
        user_id=user_id,
        memory_type="playbook",
        title="obsolete tactic",
        body="no longer relevant",
        source_session_id="s-A",
    )

    client.create.return_value = _ops_response(
        [{"op": "delete", "memory_id": str(drop.id)}]
    )

    result = await runner.run(user_id=user_id, force=True)
    assert result.status == "applied"
    assert result.ops_applied == 1
    assert drop.id in result.deleted_ids

    survivors = await curated.fetch_by_ids(user_id=user_id, ids=[drop.id])
    assert survivors == []

    log = await _read_log(memory, user_id)
    assert log is not None
    assert log["last_run_status"] == "applied"


@pytest.mark.asyncio
async def test_run_no_op_records_log_and_returns_no_op(dream_env) -> None:
    """The LLM is allowed to say "nothing to do". When that happens we
    must (a) return no_op, (b) stamp last_consolidated_at so the gate
    backs off, and (c) not touch any memory rows."""
    memory, curated, runner, user_id, client, _reg = dream_env
    seed = await _seed_memory(
        curated, user_id=user_id, source_session_id="s-A"
    )

    client.create.return_value = _ops_response([])

    result = await runner.run(user_id=user_id, force=True)
    assert result.status == "no_op"
    assert result.ops_proposed == 0
    assert result.ops_applied == 0

    rows = await curated.fetch_by_ids(user_id=user_id, ids=[seed.id])
    assert len(rows) == 1
    assert rows[0].superseded_by is None

    log = await _read_log(memory, user_id)
    assert log is not None
    assert log["last_run_status"] == "no_op"
    assert log["last_consolidated_at"] is not None


@pytest.mark.asyncio
async def test_progress_callback_failure_does_not_abort_run_or_bookkeeping(
    dream_env,
    monkeypatch,
) -> None:
    memory, curated, runner, user_id, client, _reg = dream_env
    await _seed_memory(curated, user_id=user_id, source_session_id="s-A")
    client.create.return_value = _ops_response([])
    warnings: list[dict[str, Any]] = []

    def capture_warning(event: str, **kwargs: Any) -> None:
        warnings.append({"event": event, **kwargs})

    async def progress(event: dict[str, Any]) -> None:
        if event["event"] == "apply_completed":
            raise RuntimeError("observer failed")

    monkeypatch.setattr(dream_module.logger, "warning", capture_warning)

    result = await runner.run(user_id=user_id, force=True, progress=progress)
    log = await _read_log(memory, user_id)

    assert result.status == "no_op"
    assert log is not None
    assert log["last_run_status"] == "no_op"
    assert any(
        warning["event"] == "dream_progress_callback_failed"
        and warning["phase"] == "apply"
        and warning["progress_event"] == "apply_completed"
        and "observer failed" in warning["error"]
        for warning in warnings
    )


@pytest.mark.asyncio
async def test_run_emits_ordered_progress_events_for_no_op_path(dream_env) -> None:
    _memory, curated, runner, user_id, client, _reg = dream_env
    await _seed_memory(curated, user_id=user_id, source_session_id="s-A")
    client.create.return_value = _ops_response([])
    events: list[dict[str, Any]] = []

    async def progress(event: dict[str, Any]) -> None:
        events.append(event)

    result = await runner.run(user_id=user_id, force=True, progress=progress)

    assert result.status == "no_op"
    assert _event_names(events) == [
        "gate_checked",
        "input_evidence_loaded",
        "inventory_loaded",
        "llm_started",
        "llm_completed",
        "validated_ops",
        "profile_planned",
        "apply_started",
        "apply_completed",
        "run_completed",
    ]
    assert events[0]["payload"]["status"] in {"ok", "too_few_sessions"}
    assert events[2]["payload"]["memory_count"] == 1
    assert events[-1]["payload"]["status"] == "no_op"


@pytest.mark.asyncio
async def test_run_cancelled_before_llm_returns_skipped_without_calling_provider(
    dream_env,
) -> None:
    _memory, curated, runner, user_id, client, _reg = dream_env
    await _seed_memory(curated, user_id=user_id, source_session_id="s-A")
    events: list[dict[str, Any]] = []
    checks = 0

    async def progress(event: dict[str, Any]) -> None:
        events.append(event)

    async def cancel_checker() -> bool:
        nonlocal checks
        checks += 1
        return checks == 2

    result = await runner.run(
        user_id=user_id,
        force=True,
        progress=progress,
        cancel_checker=cancel_checker,
    )

    assert result == DreamResult(status="skipped", reason="cancelled")
    assert _event_names(events) == [
        "gate_checked",
        "input_evidence_loaded",
        "inventory_loaded",
        "run_cancelled",
    ]
    client.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_cancelled_before_apply_does_not_apply_validated_ops(
    dream_env,
) -> None:
    _memory, curated, runner, user_id, client, _reg = dream_env
    target = await _seed_memory(
        curated,
        user_id=user_id,
        memory_type="playbook",
        title="old title",
        body="old body",
        source_session_id="s-A",
    )
    client.create.return_value = _ops_response(
        [
            {
                "op": "supersede",
                "memory_id": str(target.id),
                "new_title": "new title",
                "new_body": "new body",
                "reason": "merge stale context",
            }
        ]
    )
    events: list[dict[str, Any]] = []
    checks = 0

    async def progress(event: dict[str, Any]) -> None:
        events.append(event)

    async def cancel_checker() -> bool:
        nonlocal checks
        checks += 1
        return checks == 4

    result = await runner.run(
        user_id=user_id,
        force=True,
        progress=progress,
        cancel_checker=cancel_checker,
    )
    rows = await curated.fetch_by_ids(user_id=user_id, ids=[target.id])

    assert result == DreamResult(status="skipped", reason="cancelled")
    assert rows[0].superseded_by is None
    assert "apply_started" not in _event_names(events)
    assert _event_names(events)[-1] == "run_cancelled"


@pytest.mark.asyncio
async def test_run_llm_completed_event_includes_raw_usage_and_latency(
    dream_env,
) -> None:
    _memory, curated, runner, user_id, client, _reg = dream_env
    await _seed_memory(curated, user_id=user_id, source_session_id="s-A")
    client.create.return_value = {
        **_ops_response([]),
        "usage": {
            "input_tokens": 12,
            "output_tokens": 3,
            "provider_nested": {"cached_tokens": 2},
        },
    }
    events: list[dict[str, Any]] = []

    async def progress(event: dict[str, Any]) -> None:
        events.append(event)

    result = await runner.run(user_id=user_id, force=True, progress=progress)
    llm_completed = next(event for event in events if event["event"] == "llm_completed")

    assert result.status == "no_op"
    assert llm_completed["payload"]["usage"] == {
        "input_tokens": 12,
        "output_tokens": 3,
        "provider_nested": {"cached_tokens": 2},
    }
    assert llm_completed["payload"]["latency_ms"] >= 0


@pytest.mark.asyncio
async def test_validated_ops_payload_excludes_raw_prompts_but_includes_proposal(
    dream_env,
) -> None:
    _memory, curated, runner, user_id, client, _reg = dream_env
    target = await _seed_memory(curated, user_id=user_id, source_session_id="s-A")
    merged = await _seed_memory(
        curated,
        user_id=user_id,
        title="Duplicate",
        body="Duplicate body",
        source_session_id="s-B",
    )
    client.create.return_value = _ops_response(
        [
            {
                "op": "supersede",
                "memory_id": str(target.id),
                "merged_ids": [str(merged.id)],
                "new_title": "proposed title",
                "new_body": "proposed body",
                "reason": "deduplicate overlapping facts",
            }
        ]
    )
    events: list[dict[str, Any]] = []

    async def progress(event: dict[str, Any]) -> None:
        events.append(event)

    result = await runner.run(user_id=user_id, force=True, progress=progress)
    validated = next(event for event in events if event["event"] == "validated_ops")
    payload_text = json.dumps(validated["payload"])

    assert result.status == "applied"
    assert validated["payload"]["ops"][0] == {
        "op": "supersede",
        "target_id": str(target.id),
        "reason": "deduplicate overlapping facts",
        "proposed_title": "proposed title",
        "proposed_body": "proposed body",
        "validation_stage": "pre_apply",
        "structural_status": "checked",
        "apply_status": "pending",
        "merged_ids": [str(merged.id)],
        "target_memory": {
            "id": str(target.id),
            "memory_type": target.memory_type,
            "title": target.title,
            "body_excerpt": target.body,
        },
        "merged_memories": [
            {
                "id": str(merged.id),
                "memory_type": merged.memory_type,
                "title": merged.title,
                "body_excerpt": merged.body,
            }
        ],
    }
    assert "raw_prompt" not in payload_text
    assert "raw_completion" not in payload_text
    assert "output_text" not in payload_text


@pytest.mark.asyncio
async def test_run_records_input_evidence_event_and_uses_limit_15(
    dream_env,
) -> None:
    memory, curated, runner, user_id, client, _reg = dream_env
    await _seed_memory(curated, user_id=user_id, source_session_id="s-A")
    transaction = SimpleNamespace(
        id=uuid.uuid4(),
        ledger_id="ledger-1",
        date=datetime(2026, 5, 1, tzinfo=timezone.utc).date(),
        transaction_type="expense",
        amount=Decimal("42.50"),
        currency="HKD",
        description="Coffee subscription",
        category_path="Food > Coffee",
        category_name="Coffee",
        category="Coffee",
        category_id="cat-1",
        source_account="HSBC",
        destination_account="Cafe",
        tags=["daily"],
        created_at=datetime(2026, 5, 1, 8, 0, tzinfo=timezone.utc),
    )
    transaction_repository = MagicMock()
    transaction_repository.get_page = AsyncMock(return_value=([transaction], 1))
    runner._transaction_repository = transaction_repository
    memory.get_session_ids = AsyncMock(return_value=["session-1"])
    memory.get_active_session_history = AsyncMock(
        return_value=[
            SimpleNamespace(
                id="turn-1",
                query="帮我看看咖啡订阅",
                response_summary="Reviewed recurring coffee transaction.",
                tools_used=["ledger_lookup"],
                interaction_metadata={"language": "zh"},
                created_at=datetime(2026, 5, 2, tzinfo=timezone.utc),
            )
        ]
    )
    client.create.return_value = _ops_response([])
    events: list[dict[str, Any]] = []

    async def progress(event: dict[str, Any]) -> None:
        events.append(event)

    await runner.run(user_id=user_id, force=True, progress=progress)

    evidence = next(
        event for event in events if event["event"] == "input_evidence_loaded"
    )
    assert (
        evidence["payload"]["transactions"][0]["description"]
        == "Coffee subscription"
    )
    assert evidence["payload"]["sessions"][0]["interaction_id"] == "turn-1"
    transaction_repository.get_page.assert_awaited_once_with(
        page=1, limit=15, user_id=user_id
    )
    memory.get_session_ids.assert_awaited_once_with(limit=5, user_id=user_id)
    memory.get_active_session_history.assert_awaited_once_with(
        session_id="session-1",
        limit=4,
        user_id=user_id,
    )


@pytest.mark.asyncio
async def test_run_returns_error_when_xai_disabled_and_records_log(
    dream_env,
) -> None:
    """If the xAI client is disabled in dev, the runner must surface a
    structured ``error`` rather than crashing the loop. The log entry
    captures the failure but does NOT stamp last_consolidated_at —
    otherwise we'd starve the next real attempt."""
    memory, curated, runner, user_id, client, _reg = dream_env
    await _seed_memory(curated, user_id=user_id, source_session_id="s-A")
    client.enabled = False

    result = await runner.run(user_id=user_id, force=True)
    assert result.status == "error"
    assert result.error and "disabled" in result.error.lower()

    log = await _read_log(memory, user_id)
    assert log is not None
    assert log["last_run_status"] == "error"
    assert log["last_consolidated_at"] is None


@pytest.mark.asyncio
async def test_run_invalid_json_yields_no_op_after_filter(dream_env) -> None:
    """Invalid JSON from the LLM degrades to "no ops parsed", which the
    apply path treats as a clean no_op (gate stays satisfied so we
    don't re-call the broken LLM in a tight loop)."""
    memory, curated, runner, user_id, client, _reg = dream_env
    await _seed_memory(curated, user_id=user_id, source_session_id="s-A")

    client.create.return_value = {
        "output": [
            {
                "type": "message",
                "content": [{"type": "output_text", "text": "not JSON at all"}],
            }
        ]
    }

    result = await runner.run(user_id=user_id, force=True)
    assert result.status == "no_op"

    log = await _read_log(memory, user_id)
    assert log is not None
    assert log["last_run_status"] == "no_op"


@pytest.mark.asyncio
async def test_invalid_json_warning_omits_raw_completion_excerpt(
    dream_env,
    monkeypatch,
) -> None:
    _memory, curated, runner, user_id, client, _reg = dream_env
    await _seed_memory(curated, user_id=user_id, source_session_id="s-A")
    raw_completion = "not JSON at all with sensitive details"
    client.create.return_value = {
        "output": [
            {
                "type": "message",
                "content": [{"type": "output_text", "text": raw_completion}],
            }
        ]
    }
    warnings: list[dict[str, Any]] = []

    def capture_warning(event: str, **kwargs: Any) -> None:
        warnings.append({"event": event, **kwargs})

    monkeypatch.setattr(dream_module.logger, "warning", capture_warning)

    result = await runner.run(user_id=user_id, force=True)
    warning = next(
        item for item in warnings if item["event"] == "dream_invalid_json"
    )

    assert result.status == "no_op"
    assert "text_excerpt" not in warning
    assert warning["completion_text_omitted"] is True
    assert warning["completion_text_length"] == len(raw_completion)
