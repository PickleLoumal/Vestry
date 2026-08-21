"""
PR2 — CRUD + retrieval contract for ``CuratedMemoryService``.

These tests exercise the real ``rag_memory_curated`` table (schema lives in
``MemoryService._create_curated_table_if_needed``) so they require a reachable
PostgreSQL instance with ``pgvector`` — they're skipped automatically when
``settings.rag_dsn`` cannot be opened, mirroring
``tests/test_structured_history_storage.py``.

We deliberately exercise behaviors the rest of the system depends on rather
than the field-by-field shape of every row:
- write/list/fetch_by_ids are the hot path for the ``MemoryContext`` populator
- supersede must atomically chain ``superseded_by`` and hide the old row from
  ``list_for_user``/``retrieve_similar`` (both default to active set)
- ``touch_referenced`` is what PR4 dream-consolidation will read to decide
  what to forget; getting "no-op on empty" wrong would corrupt that signal
- ``retrieve_similar`` must return ``[]`` (not raise) when no embedder is
  configured, otherwise the read path breaks in dev environments without
  Voyage credentials
"""

from __future__ import annotations

import hashlib
import uuid
from types import SimpleNamespace
from typing import AsyncIterator
from uuid import UUID

import asyncpg
import pytest

from vestry.config import get_settings
from vestry.infrastructure.rag.curated import CuratedMemoryService
from vestry.infrastructure.rag.memory import MemoryService


def _deterministic_embedding(text: str, dim: int) -> list[float]:
    """Stable fake embedding so similarity ordering is reproducible across runs."""
    vec: list[float] = []
    n = 0
    while len(vec) < dim:
        digest = hashlib.sha256(f"{text}\0{n}".encode()).digest()
        for b in digest:
            vec.append((b / 127.5) - 1.0)
            if len(vec) >= dim:
                return vec[:dim]
        n += 1
    return vec[:dim]


class _FakeVoyageEmbedder:
    def __init__(self, dim: int) -> None:
        self._dim = dim

    async def embed(
        self,
        texts: list[str],
        *,
        input_type: str,
        user_id: str | None,
    ) -> SimpleNamespace:
        return SimpleNamespace(
            embeddings=[
                _deterministic_embedding(text, self._dim) for text in texts
            ]
        )


async def _rag_connect_or_skip() -> str:
    dsn = get_settings().rag_dsn
    try:
        conn = await asyncpg.connect(dsn, timeout=3.0)
        await conn.close()
    except Exception:
        pytest.skip("RAG PostgreSQL not available")
    return dsn


@pytest.fixture
async def curated_pair() -> AsyncIterator[tuple[MemoryService, CuratedMemoryService, str]]:
    """A tiered MemoryService with the curated layer wired in.

    We attach the curated service directly so we don't depend on the FastAPI
    provider for tests. Yields a unique ``user_id`` per test so concurrent
    suites do not collide on a shared ``rag_memory_curated`` table.
    """
    dsn = await _rag_connect_or_skip()
    memory = MemoryService(
        dsn=dsn,
        use_voyage_embeddings=False,
        use_tiered_memory=True,
        use_curated_memory=True,
    )
    await memory.initialize()

    # Stub the embedder so retrieve_similar has something to vectorize against
    # without requiring Voyage credentials in CI.
    dim = get_settings().rag_embedding_dim
    memory._embedder = _FakeVoyageEmbedder(dim)

    curated = CuratedMemoryService(memory_service=memory)

    user_id = f"curated-test-{uuid.uuid4().hex[:12]}"
    try:
        yield memory, curated, user_id
    finally:
        async with memory._connection() as conn:
            await conn.execute(
                "DELETE FROM rag_memory_curated WHERE user_id = $1",
                user_id,
            )
        await memory.close()


# ------------------------------------------------------------------------
# write + list + fetch_by_ids
# ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_write_persists_row_with_active_state(curated_pair) -> None:
    _memory, curated, user_id = curated_pair

    written = await curated.write(
        user_id=user_id,
        memory_type="user_profile",
        title="Founder, runway sensitive",
        body="Bootstrapped founder; tracks runway weekly and prefers conservative cash buffers.",
        source="agent_inline",
        source_session_id="sess-1",
        confidence=0.9,
    )

    assert isinstance(written.id, UUID)
    assert written.user_id == user_id
    assert written.memory_type == "user_profile"
    assert written.title.startswith("Founder")
    assert written.is_active is True
    assert written.superseded_by is None
    assert written.confidence == pytest.approx(0.9)


@pytest.mark.asyncio
async def test_write_rejects_unknown_memory_type(curated_pair) -> None:
    _memory, curated, user_id = curated_pair
    with pytest.raises(ValueError, match="memory_type"):
        await curated.write(
            user_id=user_id,
            memory_type="not_in_taxonomy",
            title="x",
            body="y",
            source="agent_inline",
        )


@pytest.mark.asyncio
async def test_write_rejects_unknown_source(curated_pair) -> None:
    _memory, curated, user_id = curated_pair
    with pytest.raises(ValueError, match="source"):
        await curated.write(
            user_id=user_id,
            memory_type="user_profile",
            title="x",
            body="y",
            source="random_cron_job",
        )


@pytest.mark.asyncio
async def test_list_for_user_returns_only_owned_active_rows(curated_pair) -> None:
    _memory, curated, user_id = curated_pair
    other_user = f"other-user-{uuid.uuid4().hex[:8]}"

    a = await curated.write(
        user_id=user_id,
        memory_type="user_profile",
        title="Mine A",
        body="...",
        source="agent_inline",
    )
    await curated.write(
        user_id=user_id,
        memory_type="financial_state",
        title="Mine B",
        body="...",
        source="agent_inline",
    )
    foreign = await curated.write(
        user_id=other_user,
        memory_type="user_profile",
        title="Not mine",
        body="...",
        source="agent_inline",
    )

    try:
        rows = await curated.list_for_user(user_id=user_id)
        ids = {r.id for r in rows}
        assert a.id in ids
        assert foreign.id not in ids, "list_for_user must scope by user_id"
        assert all(r.user_id == user_id for r in rows)
        assert all(r.is_active for r in rows)

        only_profile = await curated.list_for_user(
            user_id=user_id, memory_type="user_profile"
        )
        assert {r.memory_type for r in only_profile} == {"user_profile"}
    finally:
        await curated.delete(user_id=other_user, memory_id=foreign.id)


@pytest.mark.asyncio
async def test_fetch_by_ids_is_user_scoped(curated_pair) -> None:
    _memory, curated, user_id = curated_pair
    other_user = f"other-user-{uuid.uuid4().hex[:8]}"

    mine = await curated.write(
        user_id=user_id,
        memory_type="feedback",
        title="prefers terse",
        body="Wants minimal narrative around tool output.",
        source="agent_extract",
    )
    foreign = await curated.write(
        user_id=other_user,
        memory_type="feedback",
        title="prefers verbose",
        body="...",
        source="agent_extract",
    )

    try:
        rows = await curated.fetch_by_ids(
            user_id=user_id, ids=[mine.id, foreign.id]
        )
        # Must NOT leak the foreign row even when the caller already has its id.
        assert {r.id for r in rows} == {mine.id}
    finally:
        await curated.delete(user_id=other_user, memory_id=foreign.id)


@pytest.mark.asyncio
async def test_fetch_by_ids_empty_input_short_circuits(curated_pair) -> None:
    _memory, curated, user_id = curated_pair
    assert await curated.fetch_by_ids(user_id=user_id, ids=[]) == []


# ------------------------------------------------------------------------
# supersede + delete
# ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_supersede_chains_old_to_new_and_hides_old(curated_pair) -> None:
    _memory, curated, user_id = curated_pair

    original = await curated.write(
        user_id=user_id,
        memory_type="financial_state",
        title="Runway 6 months",
        body="As of last digest, runway around 6 months.",
        source="agent_inline",
        source_session_id="sess-runway-1",
        confidence=0.7,
    )
    new = await curated.supersede(
        user_id=user_id,
        old_id=original.id,
        new_title="Runway extended to 9 months",
        new_body="After invoice payment, runway revised upward.",
        source="user_edit",
        confidence=0.95,
    )

    assert new.id != original.id
    # Type carries over from the old row — supersedence is within-type only.
    assert new.memory_type == original.memory_type
    # source_session_id should be inherited from the old row when chaining.
    assert new.source_session_id == "sess-runway-1"

    active = await curated.list_for_user(user_id=user_id)
    active_ids = {r.id for r in active}
    assert original.id not in active_ids, "old row must drop out of active set"
    assert new.id in active_ids

    # The old row still exists for audit; fetch_by_ids surfaces it with
    # ``superseded_by`` populated.
    rows = await curated.fetch_by_ids(user_id=user_id, ids=[original.id])
    assert len(rows) == 1
    assert rows[0].superseded_by == new.id
    assert rows[0].is_active is False


@pytest.mark.asyncio
async def test_supersede_unknown_id_raises(curated_pair) -> None:
    _memory, curated, user_id = curated_pair
    with pytest.raises(LookupError):
        await curated.supersede(
            user_id=user_id,
            old_id=uuid.uuid4(),
            new_title="x",
            new_body="y",
            source="user_edit",
        )


@pytest.mark.asyncio
async def test_supersede_rejects_already_superseded_row(curated_pair) -> None:
    """A stale or concurrent edit must not fork the active memory chain."""
    _memory, curated, user_id = curated_pair

    original = await curated.write(
        user_id=user_id,
        memory_type="feedback",
        title="Original preference",
        body="Prefers monthly summaries.",
        source="agent_inline",
    )
    first_revision = await curated.supersede(
        user_id=user_id,
        old_id=original.id,
        new_title="Updated preference",
        new_body="Prefers weekly summaries.",
        source="user_edit",
    )

    with pytest.raises(LookupError, match="active curated memory"):
        await curated.supersede(
            user_id=user_id,
            old_id=original.id,
            new_title="Stale second edit",
            new_body="This must not become another active leaf.",
            source="user_edit",
        )

    active = await curated.list_for_user(user_id=user_id)
    assert {row.id for row in active} == {first_revision.id}


@pytest.mark.asyncio
async def test_delete_removes_row_and_reports_hit(curated_pair) -> None:
    _memory, curated, user_id = curated_pair

    written = await curated.write(
        user_id=user_id,
        memory_type="playbook",
        title="Bi-weekly runway check",
        body="Run quant_get_balance + cashflow every other Monday.",
        source="consolidation",
    )

    deleted = await curated.delete(user_id=user_id, memory_id=written.id)
    assert deleted is True

    # Idempotent in the sense that a second delete reports False, not raises.
    deleted_again = await curated.delete(user_id=user_id, memory_id=written.id)
    assert deleted_again is False

    rows = await curated.fetch_by_ids(user_id=user_id, ids=[written.id])
    assert rows == []


# ------------------------------------------------------------------------
# retrieve_similar
# ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_retrieve_similar_returns_empty_when_no_embedder(curated_pair) -> None:
    """Dev safety net: missing embedder must downgrade gracefully."""
    memory, _curated, user_id = curated_pair

    no_embed = CuratedMemoryService(memory_service=memory, embedder=None)
    # Force the override even though the parent service has a fake embedder
    # — the contract is that *this* service's embedder being None is fine.
    no_embed._embedder = None

    await _curated_warmup_row(memory, user_id)

    rows = await no_embed.retrieve_similar(
        user_id=user_id, query_text="anything"
    )
    assert rows == []


async def _curated_warmup_row(memory: MemoryService, user_id: str) -> None:
    curated = CuratedMemoryService(memory_service=memory)
    await curated.write(
        user_id=user_id,
        memory_type="user_profile",
        title="warmup",
        body="warmup body",
        source="agent_inline",
    )


@pytest.mark.asyncio
async def test_retrieve_similar_orders_by_exact_text_match(curated_pair) -> None:
    """The fake embedder is deterministic-per-text but not semantic, so we
    use the row's own title+body as the query: cosine distance to itself is
    0 and must beat any other row. This is a tight contract on the index +
    embedding-write path rather than on retrieval *ranking quality*."""
    _memory, curated, user_id = curated_pair

    await curated.write(
        user_id=user_id,
        memory_type="feedback",
        title="Prefers monthly review cadence",
        body="User dislikes weekly check-ins; reviews finances once per month.",
        source="agent_extract",
    )
    target_title = "HKD primary account at HSBC"
    target_body = (
        "Main spending account is HSBC HKD One; treats it as the cash baseline."
    )
    target = await curated.write(
        user_id=user_id,
        memory_type="financial_state",
        title=target_title,
        body=target_body,
        source="agent_inline",
    )
    await curated.write(
        user_id=user_id,
        memory_type="playbook",
        title="Always confirm before propose_transaction",
        body="Ask before logging any transaction over HKD 1000.",
        source="consolidation",
    )

    # Mirror the embed text format used by ``CuratedMemoryService.write``
    # (``f"{title}\n\n{body}".strip()``) so the query embeds to the exact
    # same vector as the stored row.
    hits = await curated.retrieve_similar(
        user_id=user_id,
        query_text=f"{target_title}\n\n{target_body}",
        k=3,
    )
    assert hits, "expected at least one hit when an embedder is configured"
    assert hits[0].id == target.id, "exact-text match must come back first"


@pytest.mark.asyncio
async def test_retrieve_similar_respects_memory_type_filter(curated_pair) -> None:
    _memory, curated, user_id = curated_pair

    await curated.write(
        user_id=user_id,
        memory_type="feedback",
        title="Likes structured tables",
        body="Prefers tables for any breakdown of >3 lines.",
        source="agent_extract",
    )
    profile_row = await curated.write(
        user_id=user_id,
        memory_type="user_profile",
        title="Hong Kong based startup founder",
        body="Bootstrapped HK founder; liquidity in HKD and CNY.",
        source="agent_inline",
    )

    rows = await curated.retrieve_similar(
        user_id=user_id,
        query_text="founder profile",
        k=5,
        memory_type="user_profile",
    )
    assert {r.id for r in rows} == {profile_row.id}


@pytest.mark.asyncio
async def test_retrieve_similar_excludes_superseded_rows(curated_pair) -> None:
    _memory, curated, user_id = curated_pair

    old = await curated.write(
        user_id=user_id,
        memory_type="financial_state",
        title="Runway is 4 months",
        body="Tight runway.",
        source="agent_inline",
    )
    new = await curated.supersede(
        user_id=user_id,
        old_id=old.id,
        new_title="Runway is 8 months",
        new_body="Improved after collection.",
        source="user_edit",
    )

    hits = await curated.retrieve_similar(
        user_id=user_id, query_text="how is my runway", k=5
    )
    hit_ids = {r.id for r in hits}
    assert new.id in hit_ids
    assert old.id not in hit_ids


# ------------------------------------------------------------------------
# touch_referenced
# ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_touch_referenced_updates_last_referenced_at(curated_pair) -> None:
    _memory, curated, user_id = curated_pair

    written = await curated.write(
        user_id=user_id,
        memory_type="user_profile",
        title="touch target",
        body="...",
        source="agent_inline",
    )
    assert written.last_referenced_at is None
    assert written.updated_at is not None

    await curated.touch_referenced([written.id])

    rows = await curated.fetch_by_ids(user_id=user_id, ids=[written.id])
    assert len(rows) == 1
    assert rows[0].last_referenced_at is not None
    assert rows[0].updated_at == written.updated_at


@pytest.mark.asyncio
async def test_touch_referenced_is_noop_for_empty_input(curated_pair) -> None:
    _memory, curated, _user_id = curated_pair
    # Must not raise, must not need a connection round-trip semantically.
    await curated.touch_referenced([])


# ------------------------------------------------------------------------
# PR4 — ``conn=`` injection (transactional composition)
#
# The dream apply path needs ``write`` / ``supersede`` / ``delete`` /
# ``list_for_user`` / ``fetch_by_ids`` to share a single asyncpg
# connection so its outer ``BEGIN/COMMIT`` envelope is honored. These
# tests pin two contracts:
#
# 1. **Regression**: the original "no conn= argument" call shape still
#    borrows from the pool and commits independently.
# 2. **Composition**: when ``conn=`` is passed inside an outer
#    ``conn.transaction()`` and the outer transaction rolls back, none
#    of the curated ops are visible — proving they really did land on
#    the caller's connection rather than silently opening a fresh pool
#    connection of their own.
# ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_methods_without_conn_kwarg_still_commit_independently(
    curated_pair,
) -> None:
    """Regression: callers that don't pass ``conn=`` must keep the
    original "borrow from pool, auto-commit" semantics. PR4 added the
    kwarg with a ``None`` default specifically so existing call sites
    are unaffected — verify that contract."""
    _memory, curated, user_id = curated_pair

    written = await curated.write(
        user_id=user_id,
        memory_type="playbook",
        title="no-conn write",
        body="Verifies pool-borrow path still commits.",
        source="agent_inline",
    )

    listed = await curated.list_for_user(user_id=user_id)
    assert written.id in {r.id for r in listed}

    fetched = await curated.fetch_by_ids(user_id=user_id, ids=[written.id])
    assert len(fetched) == 1

    deleted = await curated.delete(user_id=user_id, memory_id=written.id)
    assert deleted is True


@pytest.mark.asyncio
async def test_methods_compose_inside_outer_transaction(curated_pair) -> None:
    """The dream-apply contract: when an outer transaction owns the
    connection and rolls back, every curated op routed through ``conn=``
    must roll back with it. If any op silently borrowed a new pool
    connection it would commit independently and corrupt the user's
    memory tier."""
    memory, curated, user_id = curated_pair

    # Seed one row outside the transaction so we have a stable supersede
    # target whose visibility we can re-verify after the rollback.
    seed = await curated.write(
        user_id=user_id,
        memory_type="financial_state",
        title="seed runway estimate",
        body="Original runway notes for transaction test.",
        source="agent_inline",
    )

    rolled_back_ids: list[UUID] = []
    async with memory._connection() as outer_conn:
        tx = outer_conn.transaction()
        await tx.start()
        try:
            created = await curated.write(
                user_id=user_id,
                memory_type="playbook",
                title="inside-tx write",
                body="Should vanish on rollback.",
                source="consolidation",
                conn=outer_conn,
            )
            rolled_back_ids.append(created.id)

            superseded = await curated.supersede(
                user_id=user_id,
                old_id=seed.id,
                new_title="inside-tx supersede",
                new_body="Should also vanish on rollback.",
                source="consolidation",
                conn=outer_conn,
            )
            rolled_back_ids.append(superseded.id)

            # Within the same outer transaction the ops *must* be visible,
            # otherwise composition is broken even before rollback.
            in_tx_visible = await curated.fetch_by_ids(
                user_id=user_id,
                ids=[created.id, superseded.id],
                conn=outer_conn,
            )
            assert {r.id for r in in_tx_visible} == set(rolled_back_ids)
        finally:
            await tx.rollback()

    # After rollback, neither the new write nor the supersede chain may
    # be visible from a fresh connection.
    survivors = await curated.fetch_by_ids(
        user_id=user_id, ids=rolled_back_ids
    )
    assert survivors == [], (
        "ops routed through conn= must roll back with the outer "
        "transaction; otherwise dream apply could half-commit."
    )

    # The seed row must remain active and un-superseded — supersede's
    # update on it was inside the rolled-back transaction.
    seed_after = await curated.fetch_by_ids(user_id=user_id, ids=[seed.id])
    assert len(seed_after) == 1
    assert seed_after[0].superseded_by is None
    assert seed_after[0].is_active is True


@pytest.mark.asyncio
async def test_delete_with_conn_kwarg_rolls_back_with_outer_transaction(
    curated_pair,
) -> None:
    """Same composition contract for the delete path. The dream runner
    decides whether to delete after sequencing supersedes; if delete
    silently jumped to a new pool connection a half-applied dream
    couldn't be undone."""
    memory, curated, user_id = curated_pair

    target = await curated.write(
        user_id=user_id,
        memory_type="playbook",
        title="delete-rollback target",
        body="Should survive a rolled-back outer transaction.",
        source="consolidation",
    )

    async with memory._connection() as outer_conn:
        tx = outer_conn.transaction()
        await tx.start()
        try:
            deleted = await curated.delete(
                user_id=user_id, memory_id=target.id, conn=outer_conn
            )
            assert deleted is True
        finally:
            await tx.rollback()

    survivors = await curated.fetch_by_ids(user_id=user_id, ids=[target.id])
    assert len(survivors) == 1
    assert survivors[0].id == target.id
