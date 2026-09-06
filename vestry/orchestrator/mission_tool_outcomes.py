"""Canonical model-facing outcomes for Financial Mission tool conflicts."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from vestry.mission.contracts import FinancialMissionConflictError
from vestry.orchestrator.mission_tool_names import (
    FINANCIAL_MISSION_QUERY_TOOL_NAME,
)
from vestry.orchestrator.tool_outcome import ToolOutcome


def financial_mission_conflict_outcome(
    *,
    tool_name: str,
    exc: Exception,
    arguments: Mapping[str, Any] | None,
) -> ToolOutcome | None:
    """Project a known no-commit Mission conflict into one repair protocol."""

    if not isinstance(exc, FinancialMissionConflictError):
        return None

    mission_id = None
    if arguments is not None:
        raw_mission_id = arguments.get("mission_id")
        if raw_mission_id is not None:
            mission_id = str(raw_mission_id)

    conflict: dict[str, Any] = {
        "type": "financial_mission",
    }
    details: dict[str, Any] = {
        "conflict": conflict,
        "recovery": {
            "tool_name": FINANCIAL_MISSION_QUERY_TOOL_NAME,
            "action": "get",
            "instruction": (
                "Load the current Mission, rebuild the intended mutation against "
                "the returned version, and submit it with a new command_id. Do "
                "not reuse a command_id when any arguments change."
            ),
        },
    }
    if mission_id is not None:
        details["mission_id"] = mission_id
        conflict["resource_id"] = mission_id
        details["recovery"]["mission_id"] = mission_id
    if exc.expected_version is not None:
        details["expected_version"] = exc.expected_version
        conflict["expected_version"] = exc.expected_version
    if exc.current_version is not None:
        details["current_version"] = exc.current_version
        conflict["current_version"] = exc.current_version

    if exc.current_version is not None and exc.expected_version is not None:
        conflict = (
            f"Mission version changed from expected {exc.expected_version} to "
            f"{exc.current_version}."
        )
    else:
        conflict = f"Mission mutation conflicted: {exc}."

    return ToolOutcome.repairable_handler_failure(
        tool_name=tool_name,
        error_type=type(exc).__name__,
        error_code="financial_mission_conflict",
        summary=(
            f"{conflict} Call {FINANCIAL_MISSION_QUERY_TOOL_NAME} with "
            "action='get', then rebuild the mutation using the returned version "
            "and a new command_id."
        ),
        details=details,
    )


__all__ = ["financial_mission_conflict_outcome"]
