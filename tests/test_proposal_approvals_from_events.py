"""Regression: ToolResultEvent.output is frozen MappingProxyType, not plain dict."""

from __future__ import annotations

from vestry.runtime import ToolDisplayPayload, ToolResultEvent
from vestry.runtime.turn_coordinator import _proposal_approvals_from_events


def test_proposal_approvals_from_events_thaws_frozen_tool_output() -> None:
    event = ToolResultEvent(
        run_id="run-1",
        sequence=0,
        call_id="call-0",
        tool_name="propose_transaction",
        status="success",
        summary="Create transaction proposal",
        output={
            "summary": "Create transaction proposal",
            "proposal": {
                "proposal_id": "prop_test123",
                "action_type": "create_transaction",
                "summary": "Create transaction proposal",
                "details": {"description": "Breakfast"},
                "impact_snapshot": {},
                "status": "pending",
            },
        },
        display=ToolDisplayPayload(
            user_facing_name="Transaction proposal",
            group="ledger",
            capability_kind="action",
            interaction_kind="proposal",
            activity_surface="work",
            result_surface="interaction",
            state="success",
        ),
    )
    assert event.output is not None
    assert not isinstance(event.output, dict)

    rows = _proposal_approvals_from_events([event])
    assert rows is not None
    assert len(rows) == 1
    assert rows[0]["proposal_id"] == "prop_test123"
    assert rows[0]["action_type"] == "create_transaction"
    assert rows[0]["status"] == "pending"
    assert rows[0]["details"] == {"description": "Breakfast"}
