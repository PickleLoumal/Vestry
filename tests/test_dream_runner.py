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

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest

from vestry.config import Settings, get_settings
from vestry.infrastructure.rag.curated import CuratedMemoryService
from vestry.infrastructure.rag.dream import DreamGate, DreamResult, DreamRunner
from vestry.infrastructure.rag.memory import MemoryService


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
    memory._embedder = lambda texts: [[0.01] * dim for _ in texts]  # noqa: E731

    curated = CuratedMemoryService(memory_service=memory)

    client = MagicMock()
    client.enabled = True
    client.create = AsyncMock(return_value={
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": '{"ops": []}'}]}
        ]
    })

    resolved = MagicMock()
    resolved.client = client

    registry = MagicMock()
    registry.resolve = MagicMock(return_value=resolved)

    runner = DreamRunner(
        memory=memory,
        curated=curated,
        provider_registry=registry,
        settings=_settings_for_dream(),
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
    memory, curated, runner, user_id, client, _reg = dream_env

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
