from datetime import datetime, timezone

import pytest

from vestry.application.services.dream_consolidation import (
    DreamConsolidationService,
    DreamContextSection,
    DreamContextSnapshot,
)
from vestry.infrastructure.rag.dream_profile import DreamProfileService


class _FixedContextReader:
    def __init__(self, snapshot: DreamContextSnapshot) -> None:
        self._snapshot = snapshot

    async def read(self, *, user_id: str) -> DreamContextSnapshot:
        assert user_id == self._snapshot.user_id
        return self._snapshot


class _SequenceContextReader:
    def __init__(self, *snapshots: DreamContextSnapshot) -> None:
        self._snapshots = iter(snapshots)

    async def read(self, *, user_id: str) -> DreamContextSnapshot:
        snapshot = next(self._snapshots)
        assert user_id == snapshot.user_id
        return snapshot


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
async def test_snapshot_id_ignores_refreshed_goal_funding_capture_time(
    automation_db,
) -> None:
    memory, _store, user_id = automation_db
    profiles = DreamProfileService(memory_service=memory)
    observed_at = datetime(2026, 8, 13, tzinfo=timezone.utc)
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
    )

    first = await service.snapshot(user_id=user_id)
    second = await service.snapshot(user_id=user_id)

    assert second.snapshot_id == first.snapshot_id


@pytest.mark.asyncio
async def test_snapshot_id_changes_when_goal_funding_amount_changes(
    automation_db,
) -> None:
    memory, _store, user_id = automation_db
    profiles = DreamProfileService(memory_service=memory)
    observed_at = datetime(2026, 8, 13, tzinfo=timezone.utc)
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
                current_amount="24900.00",
            ),
        ),
    )

    first = await service.snapshot(user_id=user_id)
    second = await service.snapshot(user_id=user_id)

    assert second.snapshot_id != first.snapshot_id


@pytest.mark.asyncio
async def test_structured_commit_is_atomic_and_idempotent(automation_db) -> None:
    memory, _store, user_id = automation_db
    profiles = DreamProfileService(memory_service=memory)
    initial = await profiles.write_document(
        user_id=user_id,
        title="My Dream",
        base_revision_id=None,
        content_markdown="## Position\nOld.",
    )
    observed_at = datetime(2026, 7, 22, tzinfo=timezone.utc)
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
        base_revision_id=initial.current_revision_id,
        operations=[],
        evidence_refs=["financial_position.liquid_assets"],
    )
    block = snapshot.document.blocks[0]
    arguments = {
        "user_id": user_id,
        "snapshot_id": snapshot.snapshot_id,
        "base_revision_id": initial.current_revision_id,
        "operations": [
            {
                "op": "replace_block",
                "block_id": block.block_id,
                "expected_content_hash": block.content_hash,
                "markdown": "## Position\nCurrent.",
            }
        ],
        "evidence_refs": ["0:financial_position.liquid_assets"],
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
