from uuid import UUID

import pytest
from pydantic import TypeAdapter

from vestry.mission.contracts import FinancialMissionConflictError
from vestry.orchestrator.mission_tool_outcomes import (
    financial_mission_conflict_outcome,
)
from vestry.orchestrator.tool_outcome import ToolOutcome, ToolSideEffectState
from vestry.orchestrator.tools_mission import FinancialMissionQueryArgs


@pytest.mark.parametrize(
    "arguments,expected_action",
    [
        ({"action": "create", "command_id": "reused-command"}, "by_session"),
        (None, "by_session"),
        (
            {
                "action": "update_progress",
                "mission_id": UUID("50f17a62-6f73-5fdb-84b3-7f274cb2c3c7"),
            },
            "get",
        ),
    ],
)
def test_conflict_recovery_is_a_valid_query(arguments, expected_action) -> None:
    outcome = financial_mission_conflict_outcome(
        tool_name="financial_mission_manage",
        exc=FinancialMissionConflictError(
            "command id was reused with different content"
        ),
        arguments=arguments,
    )
    assert outcome is not None
    restored = ToolOutcome.from_durable_payload(outcome.to_durable_payload())
    recovery = restored.public_payload()["recovery"]
    query = TypeAdapter(FinancialMissionQueryArgs).validate_python(
        {
            key: value
            for key, value in recovery.items()
            if key not in {"tool_name", "instruction"}
        }
    )
    assert query.action == expected_action
    assert f"action='{expected_action}'" in restored.summary
    assert "new command_id" in recovery["instruction"]
    assert restored.side_effect_state is ToolSideEffectState.NONE
    if expected_action == "get":
        assert query.mission_id == arguments["mission_id"]
    else:
        assert query.session_id is None
        assert "no Mission" in recovery["instruction"]


def test_unrelated_exception_is_not_a_repairable_mission_conflict() -> None:
    assert (
        financial_mission_conflict_outcome(
            tool_name="financial_mission_manage",
            exc=RuntimeError("unknown write outcome"),
            arguments={"action": "create"},
        )
        is None
    )
