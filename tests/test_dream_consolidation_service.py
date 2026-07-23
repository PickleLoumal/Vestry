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
