"""Public request and response contracts for Financial Missions."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from vestry.mission.contracts import (
    FinancialMission,
    FinancialMissionEdge,
    FinancialMissionEvent,
    FinancialMissionEventType,
    FinancialMissionNodeProjection,
    FinancialMissionProjection,
    FinancialMissionResource,
)


class _ApiContract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class FinancialMissionEventResponse(_ApiContract):
    global_seq: int
    mission_id: UUID
    seq: int
    event_type: FinancialMissionEventType
    command_id: str
    command_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    payload: dict[str, JsonValue]
    created_at: datetime

    @classmethod
    def from_domain(
        cls,
        event: FinancialMissionEvent,
    ) -> FinancialMissionEventResponse:
        return cls.model_validate(event.model_dump(mode="python", exclude={"user_id"}))


class FinancialMissionResponse(FinancialMission):
    """Flattened Mission projection consumed by the Mission board."""

    nodes: tuple[FinancialMissionNodeProjection, ...] = ()
    edges: tuple[FinancialMissionEdge, ...] = ()
    resources: tuple[FinancialMissionResource, ...] = ()

    @classmethod
    def from_projection(
        cls,
        projection: FinancialMissionProjection,
    ) -> FinancialMissionResponse:
        return cls(
            **projection.mission.model_dump(mode="python"),
            nodes=projection.nodes,
            edges=projection.edges,
            resources=projection.resources,
        )


class FinancialMissionListResponse(_ApiContract):
    missions: tuple[FinancialMission, ...]
    next_cursor: str | None = None
    has_more: bool = False


class FinancialMissionEventsResponse(_ApiContract):
    events: tuple[FinancialMissionEventResponse, ...]
    next_after_seq: int = Field(ge=0)
    has_more: bool = False


__all__ = [
    "FinancialMissionEventResponse",
    "FinancialMissionEventsResponse",
    "FinancialMissionListResponse",
    "FinancialMissionResponse",
]
