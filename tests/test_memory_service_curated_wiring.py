"""
PR2 — wiring tests between ``MemoryService`` and ``CuratedMemoryService``.

These tests deliberately do NOT require Postgres. They exercise the
*orchestration glue*:

- ``_retrieve_curated_for_context`` returns ``[]`` when no curated layer
  is wired (preserves all pre-PR2 behavior).
- When wired, it issues both a similarity read AND a profile read, and
  bumps ``last_referenced_at`` for everything it surfaces.
- Duplicates between the similarity/profile reads collapse, so a memory
  that's both "user_profile" *and* relevant doesn't appear twice in the
  prompt.
- ``retrieve_context_tiered`` plumbs the populated list into
  ``MemoryContext.curated_memories`` (and not into other tiers).

We stub Postgres-touching methods on a real ``MemoryService`` instance and
hand it a ``MagicMock``-backed curated service. The point is to lock in
the *seam contract* between the two services, which is what would break
silently if a future refactor moves the curated retrieval out of the
tiered path.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.config import get_settings
from vestry.infrastructure.rag.memory import MemoryService
from vestry.infrastructure.rag.models import CuratedMemory


def _make_curated(memory_type: str, title: str = "t") -> CuratedMemory:
    return CuratedMemory(
        id=uuid.uuid4(),
        user_id="alice",
        memory_type=memory_type,
        title=title,
        body="b",
        source="agent_inline",
    )


def _service_without_pool(**overrides: Any) -> MemoryService:
    """Build a MemoryService instance without ever touching Postgres.

    ``MemoryService.__init__`` reads from ``get_settings()``, picks up the
    rag DSN, but does not actually open a pool until ``initialize`` /
    ``_ensure_pool`` are called. The wiring tests below only call
    ``_retrieve_curated_for_context`` and ``retrieve_context_tiered``; we
    stub the Postgres-touching helpers so neither path needs a live pool.
    """
    return MemoryService(
        use_voyage_embeddings=False,
        use_tiered_memory=True,
        **overrides,
    )


# ------------------------------------------------------------------------
# _retrieve_curated_for_context
# ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_retrieve_curated_for_context_returns_empty_when_disabled() -> None:
    """No curated layer wired → no work, no calls, no surprise prompt growth."""
    svc = _service_without_pool()
    assert svc._curated is None

    result = await svc._retrieve_curated_for_context(
        user_id="alice", query="how is my runway?"
    )
    assert result == []


@pytest.mark.asyncio
async def test_retrieve_curated_for_context_merges_and_touches() -> None:
    """When wired, both similarity and profile reads run, results dedupe by
    id, and ``touch_referenced`` is invoked once with the full surfaced set.

    Order matters: similarity hits come *before* profile pins so query
    relevance wins ordering ties — this is what
    ``_retrieve_curated_for_context`` documents and what the prompt depends
    on for "freshest, most relevant first" rendering.
    """
    profile_pin = _make_curated("user_profile", "HK founder")
    similar_only = _make_curated("financial_state", "Runway 6 months")
    # This memory is BOTH similar and pinned — must collapse to one row.
    overlap = _make_curated("user_profile", "Pinned and similar")

    curated = MagicMock()
    curated.retrieve_similar = AsyncMock(return_value=[similar_only, overlap])
    curated.list_for_user = AsyncMock(return_value=[overlap, profile_pin])
    curated.touch_referenced = AsyncMock()

    svc = _service_without_pool(curated=curated, use_curated_memory=True)

    result = await svc._retrieve_curated_for_context(
        user_id="alice", query="runway"
    )

    # Both reads were issued with the right scoping.
    curated.retrieve_similar.assert_awaited_once()
    similar_kwargs = curated.retrieve_similar.await_args.kwargs
    assert similar_kwargs["user_id"] == "alice"
    assert similar_kwargs["query_text"] == "runway"

    curated.list_for_user.assert_awaited_once()
    profile_kwargs = curated.list_for_user.await_args.kwargs
    assert profile_kwargs["user_id"] == "alice"
    assert profile_kwargs["memory_type"] == "user_profile"

    # Dedup: overlap appears once, similarity-first ordering preserved.
    result_ids = [m.id for m in result]
    assert result_ids == [similar_only.id, overlap.id, profile_pin.id]

    # Touch is fired exactly once for the merged set, not per source.
    curated.touch_referenced.assert_awaited_once()
    touched_ids = list(curated.touch_referenced.await_args.args[0])
    assert touched_ids == result_ids


@pytest.mark.asyncio
async def test_retrieve_curated_for_context_skips_touch_when_empty() -> None:
    """No surfaced rows → no UPDATE round-trip. Keeps cold-start cheap."""
    curated = MagicMock()
    curated.retrieve_similar = AsyncMock(return_value=[])
    curated.list_for_user = AsyncMock(return_value=[])
    curated.touch_referenced = AsyncMock()

    svc = _service_without_pool(curated=curated, use_curated_memory=True)
    result = await svc._retrieve_curated_for_context(
        user_id="alice", query="anything"
    )
    assert result == []
    curated.touch_referenced.assert_not_awaited()


@pytest.mark.asyncio
async def test_retrieve_curated_for_context_runs_reads_concurrently() -> None:
    """Similarity and profile reads must be ``asyncio.gather``'d so latency
    is max(t_similar, t_profile), not their sum. Regression guard against a
    refactor that accidentally serializes them."""
    started = asyncio.Event()
    release = asyncio.Event()
    call_count = {"n": 0}

    async def slow_similar(**_kwargs: Any) -> list[CuratedMemory]:
        call_count["n"] += 1
        started.set()
        await release.wait()
        return []

    async def slow_profile(**_kwargs: Any) -> list[CuratedMemory]:
        call_count["n"] += 1
        started.set()
        await release.wait()
        return []

    curated = MagicMock()
    curated.retrieve_similar = AsyncMock(side_effect=slow_similar)
    curated.list_for_user = AsyncMock(side_effect=slow_profile)
    curated.touch_referenced = AsyncMock()

    svc = _service_without_pool(curated=curated, use_curated_memory=True)
    task = asyncio.create_task(
        svc._retrieve_curated_for_context(user_id="alice", query="x")
    )
    await started.wait()
    # Both reads should have been entered before we release either of
    # them; serial execution would have call_count == 1 here.
    assert call_count["n"] == 2
    release.set()
    await task


# ------------------------------------------------------------------------
# retrieve_context_tiered seam
# ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_retrieve_context_tiered_populates_curated_memories() -> None:
    """End-to-end seam: tiered retrieval surfaces the curated list into
    ``MemoryContext.curated_memories`` and uses ``default_user_id`` when
    the caller doesn't pass an explicit ``user_id``."""
    pinned = _make_curated("user_profile", "HK founder")

    curated = MagicMock()
    curated.retrieve_similar = AsyncMock(return_value=[])
    curated.list_for_user = AsyncMock(return_value=[pinned])
    curated.touch_referenced = AsyncMock()

    svc = _service_without_pool(
        curated=curated,
        use_curated_memory=True,
        default_user_id="single-tenant-default",
    )

    # Stub the four Postgres-backed retrieval steps — we are testing the
    # composition, not the SQL. Each returns an empty/no-op result so we
    # can isolate the curated tier.
    svc.retrieve_session_from_short = AsyncMock(return_value=[])
    svc.retrieve_session_history = AsyncMock(return_value=[])
    svc.retrieve_digests = AsyncMock(return_value=[])
    svc.retrieve_entities = AsyncMock(return_value=[])
    svc.retrieve_similar = AsyncMock(return_value=[])

    ctx = await svc.retrieve_context_tiered(
        session_id="sess-1",
        query="how am I doing?",
        similar_limit=0,
    )

    assert [m.id for m in ctx.curated_memories] == [pinned.id]
    # Other tiers stay untouched by the curated wiring.
    assert ctx.session_interactions == []
    assert ctx.session_digests == []
    assert ctx.known_entities == []

    # default_user_id propagated when caller omitted user_id.
    assert (
        curated.list_for_user.await_args.kwargs["user_id"]
        == "single-tenant-default"
    )


@pytest.mark.asyncio
async def test_retrieve_context_tiered_passes_explicit_user_id() -> None:
    """An explicit ``user_id`` overrides the configured default — required
    once auth wiring lands post-PR2."""
    curated = MagicMock()
    curated.retrieve_similar = AsyncMock(return_value=[])
    curated.list_for_user = AsyncMock(return_value=[])
    curated.touch_referenced = AsyncMock()

    svc = _service_without_pool(
        curated=curated,
        use_curated_memory=True,
        default_user_id="default",
    )
    svc.retrieve_session_from_short = AsyncMock(return_value=[])
    svc.retrieve_session_history = AsyncMock(return_value=[])
    svc.retrieve_digests = AsyncMock(return_value=[])
    svc.retrieve_entities = AsyncMock(return_value=[])
    svc.retrieve_similar = AsyncMock(return_value=[])

    await svc.retrieve_context_tiered(
        session_id="sess-1",
        query="q",
        similar_limit=0,
        user_id="alice",
    )

    assert curated.retrieve_similar.await_args.kwargs["user_id"] == "alice"
    assert curated.list_for_user.await_args.kwargs["user_id"] == "alice"


@pytest.mark.asyncio
async def test_retrieve_context_tiered_without_curated_keeps_list_empty() -> None:
    """Pre-PR2 behavior must be preserved when the flag is off."""
    svc = _service_without_pool()  # no curated, use_curated_memory defaults off
    assert svc._curated is None

    svc.retrieve_session_from_short = AsyncMock(return_value=[])
    svc.retrieve_session_history = AsyncMock(return_value=[])
    svc.retrieve_digests = AsyncMock(return_value=[])
    svc.retrieve_entities = AsyncMock(return_value=[])
    svc.retrieve_similar = AsyncMock(return_value=[])

    ctx = await svc.retrieve_context_tiered(
        session_id="sess-1", query="q", similar_limit=0
    )
    assert ctx.curated_memories == []


@pytest.mark.asyncio
async def test_tiered_context_runs_long_term_reads_concurrently() -> None:
    """Once branch-aware session history is resolved, the remaining tiers
    should overlap instead of paying one network/database round-trip at a time.
    """
    svc = _service_without_pool()
    svc.get_active_session_history = AsyncMock(return_value=[])
    svc.retrieve_session_history = AsyncMock(return_value=[])

    release = asyncio.Event()
    all_started = asyncio.Event()
    active = 0

    async def blocked_result(result):
        nonlocal active
        active += 1
        if active == 5:
            all_started.set()
        await release.wait()
        return result

    async def blocked_empty(*_args, **_kwargs):
        return await blocked_result([])

    async def blocked_profile(*_args, **_kwargs):
        return await blocked_result((None, None))

    svc.retrieve_digests = AsyncMock(side_effect=blocked_empty)
    svc.retrieve_entities = AsyncMock(side_effect=blocked_empty)
    svc.retrieve_similar = AsyncMock(side_effect=blocked_empty)
    svc._retrieve_curated_for_context = AsyncMock(side_effect=blocked_empty)
    svc._retrieve_dream_profile_for_context = AsyncMock(side_effect=blocked_profile)

    task = asyncio.create_task(
        svc.retrieve_context_tiered(
            session_id="sess-1",
            query="q",
            user_id="alice",
        )
    )
    try:
        await asyncio.wait_for(all_started.wait(), timeout=1.0)
    finally:
        release.set()
        await task

    assert active == 5


# ------------------------------------------------------------------------
# Constructor/flag interplay
# ------------------------------------------------------------------------


def test_default_user_id_is_settable_via_constructor() -> None:
    svc = _service_without_pool(default_user_id="tenant-42")
    assert svc._default_user_id == "tenant-42"


def test_use_curated_memory_flag_overrides_settings_default() -> None:
    """Constructor-level override beats the settings flag — useful in tests
    and in deployments that want to roll out per-process."""
    settings_default = getattr(get_settings(), "use_curated_memory", False)

    enabled = _service_without_pool(use_curated_memory=True)
    assert enabled._use_curated is True

    disabled = _service_without_pool(use_curated_memory=False)
    assert disabled._use_curated is False

    # Sanity: with no override we follow settings (whatever it says).
    inherited = _service_without_pool()
    assert inherited._use_curated is bool(settings_default)
