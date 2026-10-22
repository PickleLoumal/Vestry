"""HTTP contracts for durable, chat-backed Automations."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.automation.models import (
    AutomationAttemptStatus,
    AutomationMemoryStatus,
    AutomationRunStatus,
    AutomationRunTrigger,
    AutomationStatus,
)
from vestry.automation.publication import (
    AUTOMATION_PUBLICATION_SUMMARY_MAX_CHARS,
    AUTOMATION_PUBLICATION_TITLE_MAX_CHARS,
)
from vestry.automation.schedules import InvalidScheduleError, compute_next_run_at
from vestry.automation.triggers import (
    InvalidTriggerError,
    describe_trigger_expression,
    validate_trigger_expression,
)
from vestry.presentation.schemas.agents import SessionReadStateResponse


class OnceAutomationSchedule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["once"] = "once"
    run_at: datetime
    timezone: str

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        return _validated_timezone(value)


class CronAutomationSchedule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["cron"] = "cron"
    expression: str = Field(min_length=1, max_length=128)
    timezone: str

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        return _validated_timezone(value)

    @field_validator("expression")
    @classmethod
    def _validate_expression(cls, value: str) -> str:
        normalized = " ".join(value.split())
        try:
            compute_next_run_at(
                {
                    "kind": "cron",
                    "expression": normalized,
                    "timezone": "UTC",
                },
                after=datetime.now().astimezone(),
            )
        except InvalidScheduleError as exc:
            raise ValueError(str(exc)) from exc
        return normalized


class IntervalAutomationSchedule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["interval"] = "interval"
    every: int = Field(ge=1, le=12)
    unit: Literal["day", "week", "month"]
    days_of_week: list[Annotated[int, Field(ge=0, le=6)]] | None = Field(
        default=None,
        min_length=1,
        max_length=7,
        description=(
            "Cron weekday numbers (Sunday=0) selected within each interval week."
        ),
    )
    local_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    anchor_date: date
    timezone: str

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        return _validated_timezone(value)

    @field_validator("local_time")
    @classmethod
    def _validate_local_time(cls, value: str) -> str:
        hour, minute = (int(field) for field in value.split(":"))
        if not 0 <= hour <= 23 or not 0 <= minute <= 59:
            raise ValueError("local_time must use HH:MM")
        return value

    @model_validator(mode="after")
    def _validate_days_of_week(self) -> IntervalAutomationSchedule:
        if self.days_of_week is None:
            return self
        if self.unit != "week":
            raise ValueError("days_of_week is only valid for week intervals")
        if len(set(self.days_of_week)) != len(self.days_of_week):
            raise ValueError("days_of_week values must be unique")
        self.days_of_week.sort()
        return self


AutomationSchedule = Annotated[
    OnceAutomationSchedule | IntervalAutomationSchedule | CronAutomationSchedule,
    Field(discriminator="kind"),
]


class AutomationTriggerExpression(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    root: dict[str, Any]

    @field_validator("root")
    @classmethod
    def _validate_root(cls, value: dict[str, Any]) -> dict[str, Any]:
        try:
            return validate_trigger_expression({"version": 1, "root": value})["root"]
        except InvalidTriggerError as exc:
            raise ValueError(str(exc)) from exc


class AutomationExecutionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str | None = Field(default=None, max_length=64)
    model: str | None = Field(default=None, max_length=255)
    options: dict[str, Any] = Field(default_factory=dict)
    web_search: bool = False
    skill_ids: list[str] = Field(default_factory=list)
    enabled_tool_names: list[str] = Field(default_factory=list)


class AutomationAvatarDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant: Literal["marble"] = "marble"
    seed: str = Field(min_length=1, max_length=255)
    colors: list[str] = Field(min_length=3, max_length=6)

    @field_validator("colors")
    @classmethod
    def _validate_colors(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        for color in value:
            candidate = color.strip()
            if (
                len(candidate) != 7
                or not candidate.startswith("#")
                or any(char not in "0123456789abcdefABCDEF" for char in candidate[1:])
            ):
                raise ValueError("avatar colors must be six-digit hex colors")
            normalized.append(candidate.upper())
        return normalized


class AutomationMeta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    avatar: AutomationAvatarDefinition | None = None


class AutomationGrant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(min_length=1, max_length=255)
    actions: list[Literal["invoke"]] = Field(
        default_factory=lambda: ["invoke"],
        min_length=1,
        max_length=1,
    )
    scope: dict[str, Any] = Field(default_factory=dict)


class AutomationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    instruction: str = Field(min_length=1, max_length=50_000)
    meta: AutomationMeta | None = None
    triggers: AutomationTriggerExpression
    execution_config: AutomationExecutionConfig = Field(
        default_factory=AutomationExecutionConfig
    )


class AutomationInstructionImproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instruction: str = Field(min_length=1, max_length=50_000)
    model_mode: str = Field(min_length=1, max_length=128)
    enabled_tool_names: list[str] = Field(default_factory=list, max_length=64)
    skill_ids: list[str] = Field(default_factory=list, max_length=64)

    @field_validator("model_mode")
    @classmethod
    def _validate_model_mode(cls, value: str) -> str:
        from vestry.orchestrator.chat_model_modes import (
            chat_model_mode_ids,
            resolve_chat_model_mode,
        )

        normalized = resolve_chat_model_mode(value).id
        if value not in chat_model_mode_ids() and normalized != value:
            raise ValueError("unknown Automation model mode")
        return normalized


class AutomationInstructionImproveResponse(BaseModel):
    instruction: str = Field(min_length=1, max_length=50_000)


class AutomationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    instruction: str | None = Field(default=None, min_length=1, max_length=50_000)
    meta: AutomationMeta | None = None
    triggers: AutomationTriggerExpression | None = None
    execution_config: AutomationExecutionConfig | None = None


class AutomationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: str
    name: str
    instruction: str
    meta: AutomationMeta = Field(default_factory=AutomationMeta)
    status: AutomationStatus
    triggers: AutomationTriggerExpression
    execution_config: AutomationExecutionConfig
    grants: list[AutomationGrant]
    version: int
    next_run_at: datetime | None
    consecutive_failures: int
    pause_reason: str | None
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def trigger_summary(self) -> str:
        return describe_trigger_expression(self.triggers.model_dump(mode="json"))


class AutomationListResponse(BaseModel):
    automations: list[AutomationResponse]
    total: int


class AutomationAttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    attempt_no: int
    chat_run_id: str
    session_id: str
    status: AutomationAttemptStatus
    error: str | None
    memory_status: AutomationMemoryStatus
    memory_error: str | None
    memory_entry_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AutomationRunResultResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    schema_version: Literal[2]
    title: str | None = Field(
        min_length=1,
        max_length=AUTOMATION_PUBLICATION_TITLE_MAX_CHARS,
    )
    summary: str | None = Field(
        min_length=1,
        max_length=AUTOMATION_PUBLICATION_SUMMARY_MAX_CHARS,
    )
    publication_availability: Literal["available", "unavailable"]
    publication_verification_status: Literal["passed", "flagged", "unavailable"]
    full_text: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    document_digest: str = Field(min_length=64, max_length=64)
    source: Literal["verified_answer_output"]


class AutomationRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    automation_id: UUID
    user_id: str
    trigger: AutomationRunTrigger
    status: AutomationRunStatus
    scheduled_for: datetime | None
    attempt_count: int
    coalesced_count: int
    read_state: SessionReadStateResponse | None
    error: str | None
    trigger_evidence_snapshot: list[EvidenceObservation] = Field(default_factory=list)
    contributing_event_ids: list[str] = Field(default_factory=list)
    attempts: list[AutomationAttemptResponse] = Field(default_factory=list)
    result: AutomationRunResultResponse | None = None
    created_at: datetime
    updated_at: datetime


class AutomationRunListResponse(BaseModel):
    runs: list[AutomationRunResponse]
    total: int


class AutomationOverviewResponse(BaseModel):
    """Overview identities and their latest updated result, without full history."""

    automations: list[AutomationResponse]
    runs: list[AutomationRunResponse]


class AutomationUnreadCountResponse(BaseModel):
    count: int = Field(ge=0)
    by_automation: dict[UUID, int]


class AutomationMemoryResponse(BaseModel):
    automation_id: UUID
    content: str


class TriggerCompileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str | None = Field(default=None, min_length=1, max_length=2_000)
    triggers: AutomationTriggerExpression | None = None


class TriggerCompileResponse(BaseModel):
    triggers: AutomationTriggerExpression
    preview: str


class AutomationToolCatalogItem(BaseModel):
    name: str
    display_name: str
    description: str
    group: str
    capability_kind: Literal["skill", "read", "search", "command", "analysis", "action"]
    interaction_kind: Literal["none", "question", "permission", "proposal"]
    activity_surface: Literal["work", "interaction", "answer_body"]
    result_surface: Literal["work", "interaction", "answer_body"]
    is_read_only: bool
    requires_user_interaction: bool
    is_executable: bool


class AutomationToolCatalogResponse(BaseModel):
    items: list[AutomationToolCatalogItem]
    total: int


def _validated_timezone(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError("timezone is required")
    try:
        ZoneInfo(normalized)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"unknown IANA timezone: {normalized}") from exc
    return normalized
