"""A turn reuses the authenticated proof object, not a database/hash round trip."""

from unittest.mock import AsyncMock

import pytest

from vestry.attribution.source_snapshot import ToolResultProofRef, ToolResultSnapshot
from vestry.runtime.loop.execution import _SourceSnapshotRepository


def proof():
    return ToolResultSnapshot.capture(
        interaction_id="run",
        user_id="owner",
        session_id="session",
        run_id="run",
        call_id="call",
        tool_name="vql",
        arguments={},
        payload={"amount": "42"},
    )


@pytest.mark.asyncio
async def test_current_turn_proof_is_not_read_and_revalidated_after_persistence():
    snapshot = proof()
    memory = AsyncMock()
    memory.save_tool_result_snapshot.return_value = snapshot
    repository = _SourceSnapshotRepository(
        memory=memory, user_id="owner", session_id="session"
    )
    assert (await repository.persist(snapshot)).status == "available"
    ref = ToolResultProofRef(run_id="run", call_id="call")
    for _ in range(3):
        assert await repository.resolve((ref, ref)) == (snapshot,)
    memory.get_tool_result_snapshots_for_proofs.assert_not_called()


@pytest.mark.asyncio
async def test_historical_proof_load_occurs_once_in_each_authenticated_repository():
    snapshot = proof()
    ref = ToolResultProofRef(run_id="run", call_id="call")
    memory = AsyncMock()
    memory.get_tool_result_snapshots_for_proofs.return_value = (snapshot,)
    repository = _SourceSnapshotRepository(
        memory=memory, user_id="owner", session_id="session"
    )
    assert await repository.resolve((ref,)) == (snapshot,)
    assert await repository.resolve((ref,)) == (snapshot,)
    memory.get_tool_result_snapshots_for_proofs.assert_awaited_once_with(
        session_id="session",
        user_id="owner",
        proof_refs=(ref,),
    )
    # Another owner gets its own store authorization, never this turn's objects.
    memory.get_tool_result_snapshots_for_proofs.return_value = ()
    other = _SourceSnapshotRepository(
        memory=memory, user_id="other", session_id="session"
    )
    assert await other.resolve((ref,)) == ()
    memory.get_tool_result_snapshots_for_proofs.assert_awaited_with(
        session_id="session",
        user_id="other",
        proof_refs=(ref,),
    )
