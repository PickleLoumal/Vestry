import json
from datetime import UTC, datetime

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.dream_consolidation import (
    DreamConsolidationService,
    DreamContextSection,
    DreamContextSnapshot,
    _normalize_consolidation_operations,
    _validate_operation_bases,
)
from vestry.infrastructure.runtime_store.dream_profile import (
    DreamProfileConflictError,
    DreamProfileService,
)


class _FixedContextReader:
    def __init__(self, snapshot: DreamContextSnapshot) -> None:
        self._snapshot = snapshot

    async def read(self, *, user_id: str) -> DreamContextSnapshot:
        assert user_id == self._snapshot.user_id
        return self._snapshot


class _SequenceContextReader:
    def __init__(self, *snapshots: DreamContextSnapshot) -> None:
        self._snapshots = iter(snapshots)
        self.call_count = 0

    async def read(self, *, user_id: str) -> DreamContextSnapshot:
        self.call_count += 1
        snapshot = next(self._snapshots)
        assert user_id == snapshot.user_id
        return snapshot


def test_profile_maintenance_basis_needs_no_financial_evidence() -> None:
    operations = _normalize_consolidation_operations(
        [
            {
                "op": "remove_block",
                "block_id": "block:duplicate:0",
                "basis": {
                    "kind": "profile_maintenance",
                    "reason": "deduplicate",
                },
            }
        ]
    )
    context = DreamContextSnapshot(
        user_id="user-1",
        ledger_id="ledger-1",
        as_of="2026-08-22",
        timezone="Asia/Hong_Kong",
        observed_at=datetime(2026, 8, 22, tzinfo=UTC),
        sections=(),
    )

    _validate_operation_bases(operations, context=context)

    assert operations[0].basis.to_dict() == {
        "kind": "profile_maintenance",
        "reason": "deduplicate",
    }


def test_snapshot_evidence_basis_rejects_positional_and_container_refs() -> None:
    context = _goal_context(
        user_id="user-1",
        observed_at=datetime(2026, 8, 22, tzinfo=UTC),
        captured_at="2026-08-22T00:00:00+00:00",
    )
    operations = _normalize_consolidation_operations(
        [
            {
                "op": "set_title",
                "title": "Dream",
                "basis": {
                    "kind": "snapshot_evidence",
                    "refs": ["0:goals.items"],
                },
            }
        ]
    )

    with pytest.raises(ValueError, match="scalar paths"):
        _validate_operation_bases(operations, context=context)


def _goal_context(
    *,
    user_id: str,
    observed_at: datetime,
    captured_at: str,
    current_amount: str = "25000.00",
) -> DreamContextSnapshot:
    return DreamContextSnapshot(
        user_id=user_id,
        ledger_id="ledger-dream-test",
        as_of="2026-08-13",
        timezone="Asia/Hong_Kong",
        observed_at=observed_at,
        sections=(
            DreamContextSection(
                key="goals",
                availability="available",
                source="ledger.goals",
                as_of="2026-08-13",
                observed_at=observed_at,
                value={
                    "active_count": 1,
                    "items": [
                        {
                            "id": "goal-1",
                            "funding": {
                                "current_amount": current_amount,
                                "captured_at": captured_at,
                            },
                        }
                    ],
                },
            ),
        ),
    )


@pytest.mark.asyncio
async def test_commit_uses_issued_snapshot_when_authoritative_context_changes(
    automation_db,
) -> None:
    memory, _store, user_id = automation_db
    profiles = DreamProfileService(memory_service=memory)
    await profiles.write_document(
        user_id=user_id,
        title="My Dream",
        base_revision_id=None,
        content_markdown="## Position\nOld.",
    )
    observed_at = datetime(2026, 8, 13, tzinfo=UTC)
    context_reader = _SequenceContextReader(
        _goal_context(
            user_id=user_id,
            observed_at=observed_at,
            captured_at="2026-08-13T02:11:30+00:00",
        ),
        _goal_context(
            user_id=user_id,
            observed_at=observed_at,
            captured_at="2026-08-13T02:11:45+00:00",
            current_amount="24900.00",
        ),
    )
    service = DreamConsolidationService(
        memory_service=memory,
        profile_service=profiles,
        context_reader=context_reader,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    snapshot = await service.snapshot(user_id=user_id)
    block = snapshot.document.blocks[0]
    result = await service.commit(
        user_id=user_id,
        snapshot_id=snapshot.snapshot_id,
        operations=[
            {
                "op": "replace_block",
                "block_id": block.block_id,
                "markdown": "## Position\nCurrent.",
                "basis": {
                    "kind": "snapshot_evidence",
                    "refs": ["goals.items.0.funding.current_amount"],
                },
            }
        ],
    )

    assert result.decision == "update"
    assert result.created_revision is True
    assert result.evaluation is not None
    assert (
        result.evaluation.context_snapshot["sections"]["goals"]["value"]["items"][0][
            "funding"
        ]["current_amount"]
        == "25000.00"
    )
    assert context_reader.call_count == 1


@pytest.mark.asyncio
async def test_commit_blocks_only_when_profile_revision_changed(
    automation_db,
) -> None:
    memory, _store, user_id = automation_db
    profiles = DreamProfileService(memory_service=memory)
    initial = await profiles.write_document(
        user_id=user_id,
        title="My Dream",
        base_revision_id=None,
        content_markdown="## Position\nOld.",
    )
    observed_at = datetime(2026, 8, 13, tzinfo=UTC)
    service = DreamConsolidationService(
        memory_service=memory,
        profile_service=profiles,
        context_reader=_FixedContextReader(
            _goal_context(
                user_id=user_id,
                observed_at=observed_at,
                captured_at="2026-08-13T02:11:30+00:00",
            )
        ),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    snapshot = await service.snapshot(user_id=user_id)
    await profiles.write_document(
        user_id=user_id,
        title="My Dream",
        base_revision_id=initial.current_revision_id,
        content_markdown="## Position\nEdited elsewhere.",
    )
    block = snapshot.document.blocks[0]
    result = await service.commit(
        user_id=user_id,
        snapshot_id=snapshot.snapshot_id,
        operations=[
            {
                "op": "replace_block",
                "block_id": block.block_id,
                "markdown": "## Position\nAutomation edit.",
                "basis": {
                    "kind": "snapshot_evidence",
                    "refs": ["goals.items.0.funding.current_amount"],
                },
            }
        ],
    )

    assert result.decision == "blocked"
    assert result.created_revision is False
    assert [issue.code for issue in result.conflicts] == ["stale_profile_revision"]


@pytest.mark.asyncio
async def test_commit_returns_typed_conflict_for_transaction_race(
    automation_db,
    monkeypatch,
) -> None:
    memory, _store, user_id = automation_db
    profiles = DreamProfileService(memory_service=memory)
    initial = await profiles.write_document(
        user_id=user_id,
        title="My Dream",
        base_revision_id=None,
        content_markdown="## Position\nOld.",
    )
    context = _goal_context(
        user_id=user_id,
        observed_at=datetime(2026, 8, 13, tzinfo=UTC),
        captured_at="2026-08-13T02:11:30+00:00",
    )
    service = DreamConsolidationService(
        memory_service=memory,
        profile_service=profiles,
        context_reader=_FixedContextReader(context),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    snapshot = await service.snapshot(user_id=user_id)
    block = snapshot.document.blocks[0]

    async def reject_raced_write(**_kwargs):
        raise DreamProfileConflictError("simulated transaction race")

    monkeypatch.setattr(profiles, "write_document", reject_raced_write)
    result = await service.commit(
        user_id=user_id,
        snapshot_id=snapshot.snapshot_id,
        operations=[
            {
                "op": "replace_block",
                "block_id": block.block_id,
                "markdown": "## Position\nAutomation edit.",
                "basis": {
                    "kind": "snapshot_evidence",
                    "refs": ["goals.items.0.funding.current_amount"],
                },
            }
        ],
    )

    assert result.decision == "blocked"
    assert result.profile.current_revision_id == initial.current_revision_id
    assert [issue.code for issue in result.conflicts] == ["concurrent_revision"]


@pytest.mark.asyncio
async def test_snapshot_issuance_is_immutable_and_idempotent(automation_db) -> None:
    memory, _store, user_id = automation_db
    profiles = DreamProfileService(memory_service=memory)
    context = _goal_context(
        user_id=user_id,
        observed_at=datetime(2026, 8, 13, tzinfo=UTC),
        captured_at="2026-08-13T02:11:30+00:00",
    )
    service = DreamConsolidationService(
        memory_service=memory,
        profile_service=profiles,
        context_reader=_FixedContextReader(context),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    first = await service.snapshot(user_id=user_id)
    second = await service.snapshot(user_id=user_id)

    assert second.snapshot_id == first.snapshot_id
    async with memory._connection() as conn:
        stored = await conn.fetch(
            """
            SELECT payload
            FROM rag_dream_consolidation_snapshots
            WHERE user_id = $1 AND snapshot_id = $2
            """,
            user_id,
            first.snapshot_id,
        )
    assert len(stored) == 1
    payload = stored[0]["payload"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    assert payload["context"]["user_id"] == user_id


@pytest.mark.asyncio
async def test_snapshot_issuance_reclaims_expired_unreferenced_inputs(
    automation_db,
) -> None:
    memory, _store, user_id = automation_db
    expired_snapshot_id = "f" * 64
    async with memory._connection() as conn:
        await conn.execute(
            """
            INSERT INTO rag_dream_consolidation_snapshots (
                user_id, snapshot_id, payload, expires_at
            )
            VALUES ($1, $2, '{}'::jsonb, NOW() - INTERVAL '1 day')
            """,
            user_id,
            expired_snapshot_id,
        )
    context = _goal_context(
        user_id=user_id,
        observed_at=datetime(2026, 8, 13, tzinfo=UTC),
        captured_at="2026-08-13T02:11:30+00:00",
    )
    service = DreamConsolidationService(
        memory_service=memory,
        profile_service=DreamProfileService(memory_service=memory),
        context_reader=_FixedContextReader(context),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    await service.snapshot(user_id=user_id)

    async with memory._connection() as conn:
        expired_exists = await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM rag_dream_consolidation_snapshots
                WHERE user_id = $1 AND snapshot_id = $2
            )
            """,
            user_id,
            expired_snapshot_id,
        )
    assert expired_exists is False


@pytest.mark.asyncio
async def test_snapshot_identity_covers_exact_generation_time_context(
    automation_db,
) -> None:
    memory, _store, user_id = automation_db
    profiles = DreamProfileService(memory_service=memory)
    observed_at = datetime(2026, 8, 13, tzinfo=UTC)
    service = DreamConsolidationService(
        memory_service=memory,
        profile_service=profiles,
        context_reader=_SequenceContextReader(
            _goal_context(
                user_id=user_id,
                observed_at=observed_at,
                captured_at="2026-08-13T02:11:30+00:00",
            ),
            _goal_context(
                user_id=user_id,
                observed_at=observed_at,
                captured_at="2026-08-13T02:11:45+00:00",
            ),
        ),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    first = await service.snapshot(user_id=user_id)
    second = await service.snapshot(user_id=user_id)

    assert second.snapshot_id != first.snapshot_id


@pytest.mark.asyncio
async def test_commit_rejects_snapshot_not_issued_for_owner(automation_db) -> None:
    memory, _store, user_id = automation_db
    profiles = DreamProfileService(memory_service=memory)
    context = _goal_context(
        user_id=user_id,
        observed_at=datetime(2026, 8, 13, tzinfo=UTC),
        captured_at="2026-08-13T02:11:30+00:00",
    )
    service = DreamConsolidationService(
        memory_service=memory,
        profile_service=profiles,
        context_reader=_FixedContextReader(context),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await service.commit(
        user_id=user_id,
        snapshot_id="a" * 64,
        operations=[],
    )

    assert result.decision == "blocked"
    assert [issue.code for issue in result.conflicts] == ["snapshot_not_found"]


@pytest.mark.asyncio
async def test_structured_commit_is_atomic_and_idempotent(automation_db) -> None:
    memory, _store, user_id = automation_db
    profiles = DreamProfileService(memory_service=memory)
    await profiles.write_document(
        user_id=user_id,
        title="My Dream",
        base_revision_id=None,
        content_markdown="## Position\nOld.",
    )
    observed_at = datetime(2026, 7, 22, tzinfo=UTC)
    context = DreamContextSnapshot(
        user_id=user_id,
        ledger_id="ledger-dream-test",
        as_of="2026-07-22",
        timezone="Asia/Hong_Kong",
        observed_at=observed_at,
        sections=(
            DreamContextSection(
                key="financial_position",
                availability="available",
                source="ledger.analytics",
                as_of="2026-07-22",
                observed_at=observed_at,
                value={"liquid_assets": "25000.00"},
            ),
        ),
    )
    service = DreamConsolidationService(
        memory_service=memory,
        profile_service=profiles,
        context_reader=_FixedContextReader(context),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    snapshot = await service.snapshot(user_id=user_id)
    snapshot_payload = snapshot.to_dict()
    assert snapshot_payload["query_scope"]["ledger_id"] == "ledger-dream-test"
    assert (
        snapshot_payload["scope_fingerprint"]
        == snapshot_payload["query_scope"]["scope_fingerprint"]
    )
    no_change = await service.commit(
        user_id=user_id,
        snapshot_id=snapshot.snapshot_id,
        operations=[],
    )
    block = snapshot.document.blocks[0]
    arguments = {
        "user_id": user_id,
        "snapshot_id": snapshot.snapshot_id,
        "operations": [
            {
                "op": "replace_block",
                "block_id": block.block_id,
                "markdown": "## Position\nCurrent.",
                "basis": {
                    "kind": "snapshot_evidence",
                    "refs": ["financial_position.liquid_assets"],
                },
            }
        ],
    }

    first = await service.commit(**arguments)
    replay = await service.commit(**arguments)

    assert no_change.decision == "no_change"
    assert no_change.created_revision is False
    assert first.created_revision is True
    assert replay.created_revision is True
    assert first.evaluation is not None
    assert replay.evaluation is not None
    assert replay.evaluation.id == first.evaluation.id
    assert replay.profile.current_revision_id == first.profile.current_revision_id
    async with memory._connection() as conn:
        stored_context = await conn.fetchval(
            """
            SELECT context_snapshot
            FROM rag_dream_profile_evaluations
            WHERE user_id = $1 AND id = $2
            """,
            user_id,
            first.evaluation.id,
        )
    if isinstance(stored_context, str):
        stored_context = json.loads(stored_context)
    assert stored_context == {}
    loaded = await service.get_evaluation(
        user_id=user_id,
        evaluation_id=first.evaluation.id,
    )
    assert loaded is not None
    assert loaded.context_snapshot == first.evaluation.context_snapshot
