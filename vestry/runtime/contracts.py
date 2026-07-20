"""Canonical LangGraph runtime events and terminal output contracts."""

from __future__ import annotations

from types import MappingProxyType
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    PlainSerializer,
    StringConstraints,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from vestry.attribution.contracts import (
    AnswerDocument,
    AttributedAnswer,
    AttributionGraphSnapshot,
    AttributionIssue,
)

RUNTIME_MODEL_CONFIG = ConfigDict(
    strict=True,
    frozen=True,
    validate_assignment=True,
    extra="forbid",
    str_strip_whitespace=True,
)

AssistantMessagePhase = Literal["commentary"]
ArtifactKind = Literal[
    "table",
    "chart",
    "json",
    "markdown",
    "text",
    "formula",
    "timeseries",
    "other",
]
ProvenanceSourceKind = Literal[
    "ledger",
    "tool",
    "memory",
    "document",
    "web",
    "market",
    "user",
    "system",
    "derived",
]
RetrievalSourceKind = Literal[
    "memory",
    "knowledge",
    "success_cases",
    "domain_knowledge",
    "web",
    "market",
    "ledger",
    "skill",
    "other",
]
ToolPermissionDecision = Literal["allow", "ask", "deny", "passthrough"]
ToolCapabilityKind = Literal[
    "skill",
    "read",
    "search",
    "command",
    "analysis",
    "action",
]
ToolInteractionKind = Literal["none", "question", "permission", "proposal"]
ToolSurface = Literal["work", "interaction", "answer_body"]
ToolDisplayCollapseKind = Literal["default", "search", "read", "list", "skill"]
ToolDisplayResultKind = Literal[
    "text",
    "metric",
    "table",
    "document",
    "artifact_ref",
    "approval",
]
ToolDisplayState = Literal[
    "running",
    "success",
    "error",
    "pending",
    "ask",
    "allow",
    "deny",
    "passthrough",
]
PreservedText = Annotated[str, StringConstraints(strip_whitespace=False)]


class RuntimeModel(BaseModel):
    """Base model for the new runtime contract surface."""

    model_config = RUNTIME_MODEL_CONFIG


def _freeze_json(value: object) -> object:
    if isinstance(value, dict):
        return MappingProxyType(
            {key: _freeze_json(item) for key, item in value.items()}
        )
    if isinstance(value, list):
        return tuple(_freeze_json(item) for item in value)
    return value


def _thaw_json(value: object) -> object:
    if isinstance(value, MappingProxyType):
        return {key: _thaw_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw_json(item) for item in value]
    return value


def _empty_frozen_object() -> MappingProxyType:
    return MappingProxyType({})


def _coerce_tuple(value: object) -> object:
    if isinstance(value, list):
        return tuple(value)
    return value


FrozenJsonValue = Annotated[
    JsonValue,
    AfterValidator(_freeze_json),
    PlainSerializer(_thaw_json, return_type=JsonValue),
]
FrozenJsonObject = Annotated[
    dict[str, JsonValue],
    AfterValidator(_freeze_json),
    PlainSerializer(_thaw_json, return_type=dict[str, JsonValue]),
]
StringTuple = Annotated[tuple[str, ...], BeforeValidator(_coerce_tuple)]
ArtifactTuple = Annotated[
    tuple["ArtifactPayload", ...],
    BeforeValidator(_coerce_tuple),
]
RetrievalItemTuple = Annotated[
    tuple["RetrievalItem", ...],
    BeforeValidator(_coerce_tuple),
]


class ProvenanceLocator(RuntimeModel):
    """Stable source locator for future citation and replay layers."""

    uri: str | None = Field(
        default=None,
        description="Canonical resource identifier such as a URL or internal URI.",
    )
    path: str | None = Field(
        default=None,
        description="Logical path inside the resource payload.",
    )
    record_key: str | None = Field(
        default=None,
        description="Stable record identifier inside the upstream source.",
    )
    start_char: int | None = Field(
        default=None,
        ge=0,
        description="Optional inclusive text span start within the source.",
    )
    end_char: int | None = Field(
        default=None,
        ge=0,
        description="Optional exclusive text span end within the source.",
    )

    @model_validator(mode="after")
    def validate_span(self) -> ProvenanceLocator:
        if (
            self.start_char is not None
            and self.end_char is not None
            and self.end_char < self.start_char
        ):
            raise ValueError("end_char must be greater than or equal to start_char")
        return self


class ProvenanceRecord(RuntimeModel):
    """Retrieved context provenance surfaced before answer attribution.

    This is deliberately a retrieval-only contract. Tool evidence and final
    answer sources belong to ``AttributionGraphSnapshot``.
    """

    provenance_id: str = Field(min_length=1)
    source_kind: ProvenanceSourceKind
    title: str = Field(min_length=1)
    snippet: str | None = Field(
        default=None,
        description="Short human-readable excerpt or summary from the source.",
    )
    locator: ProvenanceLocator | None = Field(default=None)
    metadata: FrozenJsonObject = Field(default_factory=_empty_frozen_object)


class ArtifactPayload(RuntimeModel):
    """Renderable artifact emitted during or after a run."""

    artifact_id: str = Field(min_length=1)
    kind: ArtifactKind
    title: str | None = Field(default=None)
    mime_type: str = Field(min_length=1)
    data: FrozenJsonValue = Field(
        description="Artifact payload suitable for JSON serialization and replay.",
    )
    source_ids: StringTuple = Field(
        default_factory=tuple,
        description="AttributionGraphSnapshot source ids used to produce the artifact.",
    )
    metadata: FrozenJsonObject = Field(default_factory=_empty_frozen_object)


class TokenUsage(RuntimeModel):
    """Compact token accounting for the completed run."""

    input_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)


class RunOutput(RuntimeModel):
    """Terminal run payload exposed to consumers on completion."""

    document: AnswerDocument
    attribution: AttributionGraphSnapshot
    artifacts: ArtifactTuple = Field(default_factory=tuple)
    usage: TokenUsage | None = Field(default=None)
    duration_ms: int | None = Field(default=None, ge=0)
    provider_model: str | None = Field(
        default=None,
        description="Primary synthesis model id for run-level cost attribution.",
    )

    @model_validator(mode="after")
    def validate_attribution_contract(self) -> RunOutput:
        AttributedAnswer(document=self.document, attribution=self.attribution)
        available_ids = {source.source_id for source in self.attribution.sources}
        for artifact in self.artifacts:
            unknown_source_ids = set(artifact.source_ids) - available_ids
            if unknown_source_ids:
                unknown = ", ".join(sorted(unknown_source_ids))
                raise ValueError(
                    f"ArtifactPayload {artifact.artifact_id} references unknown "
                    f"attribution source ids: {unknown}"
                )
        return self


class RunError(RuntimeModel):
    """Terminal failure payload."""

    code: str | None = Field(default=None)
    message: str = Field(min_length=1)
    retryable: bool = Field(default=False)
    details: FrozenJsonObject = Field(default_factory=_empty_frozen_object)


class RetrievalItem(RuntimeModel):
    """Single retrieved context item surfaced during a retrieval step."""

    provenance: ProvenanceRecord
    score: float | None = Field(default=None, ge=0.0, le=1.0)


class RuntimeEventBase(RuntimeModel):
    """Base envelope shared by all public runtime stream events."""

    event: str
    run_id: str = Field(min_length=1)
    sequence: int = Field(ge=0)
    node: str | None = Field(
        default=None,
        description="LangGraph node name when the event maps cleanly to one node.",
    )


class RunStartedEvent(RuntimeEventBase):
    """Start-of-run envelope."""

    event: Literal["run_started"] = "run_started"
    graph: str = Field(default="vestry", min_length=1)
    input: PreservedText = Field(min_length=1)
    thread_id: str | None = Field(default=None)
    assistant_id: str | None = Field(default=None)
    metadata: FrozenJsonObject = Field(default_factory=_empty_frozen_object)

    @model_validator(mode="after")
    def validate_meaningful_input(self) -> RunStartedEvent:
        if self.input.strip() == "":
            raise ValueError(
                "RunStartedEvent.input must contain at least one "
                "non-whitespace character"
            )
        return self


class PhaseEvent(RuntimeEventBase):
    """Phase transition or phase progress envelope."""

    event: Literal["phase"] = "phase"
    phase: str = Field(min_length=1)
    status: Literal["started", "completed", "failed"]
    message: str | None = Field(default=None)
    metadata: FrozenJsonObject = Field(default_factory=_empty_frozen_object)


class WorkUpdateEvent(RuntimeEventBase):
    """Deterministic runtime status emitted when model commentary is absent.

    Work updates are product state, not assistant-authored prose.  They are
    replayable UI events and are intentionally excluded from model-visible
    transcripts.
    """

    event: Literal["work_update"] = "work_update"
    item_id: str = Field(min_length=1)
    provider_turn: int = Field(ge=0)
    state: Literal["working"] = "working"
    label_key: Literal["working"] = "working"
    related_call_ids: StringTuple = Field(default_factory=tuple)
    source: Literal["runtime_policy"] = "runtime_policy"


class RetrievalEvent(RuntimeEventBase):
    """Context retrieval envelope."""

    event: Literal["retrieval"] = "retrieval"
    source: RetrievalSourceKind
    query: str = Field(min_length=1)
    items: RetrievalItemTuple = Field(default_factory=tuple)
    duration_ms: int | None = Field(default=None, ge=0)


class ToolArtifactRef(RuntimeModel):
    """Compact metadata for rendering persisted tool-result references."""

    reference_id: str = Field(min_length=1)
    summary: str | None = Field(default=None)
    reference_kind: Literal["json_ref", "text_ref"] | None = Field(default=None)
    fetch_tool_name: str | None = Field(default=None)


class ToolDisplayPayload(RuntimeModel):
    """Structured UI metadata for tool lifecycle events."""

    schema_version: Literal[2] = 2
    user_facing_name: str = Field(min_length=1)
    group: str = Field(min_length=1)
    capability_kind: ToolCapabilityKind
    interaction_kind: ToolInteractionKind
    activity_surface: ToolSurface
    result_surface: ToolSurface
    collapse_kind: ToolDisplayCollapseKind = Field(default="default")
    result_kind: ToolDisplayResultKind = Field(default="text")
    transparent_wrapper: bool = Field(default=False)
    render_grouped: bool = Field(default=False)
    hidden: bool = Field(default=False)
    state: ToolDisplayState
    label: str | None = Field(default=None)
    tag: str | None = Field(default=None)
    artifact_ref: ToolArtifactRef | None = Field(default=None)

class ToolExecutionGroup(RuntimeModel):
    """Scheduler-authored identity for one parallel or sequential tool batch."""

    id: str = Field(min_length=1)
    mode: Literal["parallel", "sequential"]
    index: int = Field(ge=0)
    size: int = Field(ge=1)

    @model_validator(mode="after")
    def validate_index_within_group(self) -> ToolExecutionGroup:
        if self.index >= self.size:
            raise ValueError("ToolExecutionGroup.index must be smaller than size")
        return self


class ToolCallEvent(RuntimeEventBase):
    """Tool invocation envelope."""

    event: Literal["tool_call"] = "tool_call"
    call_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    item_id: str | None = Field(default=None, min_length=1)
    output_index: int | None = Field(default=None, ge=0)
    provider_turn: int | None = Field(default=None, ge=0)
    arguments: FrozenJsonObject = Field(default_factory=_empty_frozen_object)
    display: ToolDisplayPayload | None = Field(default=None)
    execution_group: ToolExecutionGroup | None = Field(default=None)


class ToolPermissionRequestEvent(RuntimeEventBase):
    """Permission prompt envelope for a tool that cannot execute yet."""

    event: Literal["tool_permission_request"] = "tool_permission_request"
    call_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    item_id: str | None = Field(default=None, min_length=1)
    output_index: int | None = Field(default=None, ge=0)
    provider_turn: int | None = Field(default=None, ge=0)
    arguments: FrozenJsonObject = Field(default_factory=_empty_frozen_object)
    reason: str | None = Field(default=None)
    matched_rule: str | None = Field(default=None)
    display: ToolDisplayPayload | None = Field(default=None)


class ToolPermissionResolvedEvent(RuntimeEventBase):
    """Permission resolution envelope for a gated tool invocation."""

    event: Literal["tool_permission_resolved"] = "tool_permission_resolved"
    call_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    item_id: str | None = Field(default=None, min_length=1)
    output_index: int | None = Field(default=None, ge=0)
    provider_turn: int | None = Field(default=None, ge=0)
    decision: ToolPermissionDecision
    reason: str | None = Field(default=None)
    matched_rule: str | None = Field(default=None)
    display: ToolDisplayPayload | None = Field(default=None)


class ToolResultEvent(RuntimeEventBase):
    """Tool lifecycle result.

    Tool evidence is ingested directly into the run's attribution state and is
    never duplicated in the public lifecycle event. The output may contain
    compact evidence handles for the synthesis model; it is not a second
    evidence authority.
    """

    event: Literal["tool_result"] = "tool_result"
    call_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    item_id: str | None = Field(default=None, min_length=1)
    output_index: int | None = Field(default=None, ge=0)
    provider_turn: int | None = Field(default=None, ge=0)
    status: Literal["success", "error"]
    summary: str | None = Field(default=None)
    output: FrozenJsonValue | None = Field(default=None)
    artifacts: ArtifactTuple = Field(default_factory=tuple)
    duration_ms: int | None = Field(default=None, ge=0)
    display: ToolDisplayPayload | None = Field(default=None)
    execution_group: ToolExecutionGroup | None = Field(default=None)


class VerificationEvent(RuntimeEventBase):
    """Deterministic validation summary for one attributed answer snapshot."""

    event: Literal["verification"] = "verification"
    verifier: str = Field(default="guardian", min_length=1)
    status: Literal["passed", "flagged", "failed"]
    summary: str = Field(min_length=1)
    graph_hash: str = Field(min_length=64, max_length=64)
    issues: tuple[AttributionIssue, ...] = ()
    checked_claim_count: int = Field(ge=0)
    checked_mention_count: int = Field(ge=0)
    checked_formula_count: int = Field(ge=0)


class ReasoningDeltaEvent(RuntimeEventBase):
    """Streaming reasoning text delta envelope.

    Emitted for each incremental reasoning token chunk produced by the model
    before it begins generating the answer.  Consumers that do not render
    thinking blocks may safely discard these events; they must not be dropped
    at the transport layer so that future replay tasks can reconstruct the full
    reasoning trace.
    """

    event: Literal["reasoning_delta"] = "reasoning_delta"
    delta: PreservedText
    elapsed_ms: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Monotonic wall-ish ms since the current reasoning burst began "
            "(for history UI)."
        ),
    )


class ReasoningEvent(RuntimeEventBase):
    """Terminal reasoning summary envelope.

    Emitted once per model turn after all reasoning deltas for that turn have
    been flushed.  ``reasoning_tokens`` mirrors the provider usage field;
    events where ``reasoning_tokens == 0`` represent bootstrap / no-op turns
    and should be suppressed or coalesced before UI rendering.
    """

    event: Literal["reasoning"] = "reasoning"
    reasoning_tokens: int = Field(default=0, ge=0)


class AssistantMessageStartedEvent(RuntimeEventBase):
    """Lifecycle start for one user-visible commentary item."""

    event: Literal["assistant_message_started"] = "assistant_message_started"
    item_id: str = Field(min_length=1)
    phase: AssistantMessagePhase
    output_index: int = Field(ge=0)


class AssistantMessageDeltaEvent(RuntimeEventBase):
    """Incremental visible text for one identified commentary item."""

    event: Literal["assistant_message_delta"] = "assistant_message_delta"
    item_id: str = Field(min_length=1)
    phase: AssistantMessagePhase
    output_index: int = Field(ge=0)
    delta: PreservedText


class AssistantMessageEvent(RuntimeEventBase):
    """Completed user-visible assistant message item within an active run.

    Commentary is intentionally distinct from provider reasoning. It is safe to
    render in the conversation between tool lifecycle items and is persisted as
    an ordinary runtime event for replay. Final answers publish atomically as an
    ``AnswerDocumentEvent`` after attribution validation.
    """

    event: Literal["assistant_message"] = "assistant_message"
    item_id: str = Field(min_length=1)
    phase: AssistantMessagePhase
    text: PreservedText = Field(min_length=1)
    output_index: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_meaningful_text(self) -> AssistantMessageEvent:
        if self.text.strip() == "":
            raise ValueError(
                "AssistantMessageEvent.text must contain at least one "
                "non-whitespace character"
            )
        return self


class AnswerDocumentEvent(RuntimeEventBase):
    """Atomic publication of a validated answer document and attribution graph."""

    event: Literal["answer_document"] = "answer_document"
    document: AnswerDocument
    attribution: AttributionGraphSnapshot

    @model_validator(mode="after")
    def validate_attribution_contract(self) -> AnswerDocumentEvent:
        AttributedAnswer(document=self.document, attribution=self.attribution)
        if self.run_id != self.attribution.run_id:
            raise ValueError(
                "AnswerDocumentEvent.run_id differs from attribution.run_id"
            )
        return self


class ArtifactEvent(RuntimeEventBase):
    """Artifact emission envelope linked to final attribution source ids."""

    event: Literal["artifact"] = "artifact"
    artifact: ArtifactPayload


class RunCompletedEvent(RuntimeEventBase):
    """Successful terminal envelope."""

    event: Literal["run_completed"] = "run_completed"
    output: RunOutput
    rollout_response_items: SkipJsonSchema[tuple[dict[str, JsonValue], ...]] = Field(
        default_factory=tuple, exclude=True, repr=False
    )
    final_response_identity: SkipJsonSchema[dict[str, JsonValue] | None] = Field(
        default=None,
        exclude=True,
        repr=False,
    )


class RunFailedEvent(RuntimeEventBase):
    """Failed terminal envelope."""

    event: Literal["run_failed"] = "run_failed"
    error: RunError


RuntimeStreamEvent = Annotated[
    RunStartedEvent
    | PhaseEvent
    | WorkUpdateEvent
    | RetrievalEvent
    | ToolCallEvent
    | ToolPermissionRequestEvent
    | ToolPermissionResolvedEvent
    | ToolResultEvent
    | VerificationEvent
    | ReasoningDeltaEvent
    | ReasoningEvent
    | AssistantMessageStartedEvent
    | AssistantMessageDeltaEvent
    | AssistantMessageEvent
    | AnswerDocumentEvent
    | ArtifactEvent
    | RunCompletedEvent
    | RunFailedEvent,
    Field(discriminator="event"),
]


__all__ = [
    "AnswerDocumentEvent",
    "ArtifactEvent",
    "ArtifactPayload",
    "AssistantMessageDeltaEvent",
    "AssistantMessageEvent",
    "AssistantMessagePhase",
    "AssistantMessageStartedEvent",
    "JsonValue",
    "PhaseEvent",
    "ProvenanceLocator",
    "ProvenanceRecord",
    "ReasoningDeltaEvent",
    "ReasoningEvent",
    "RetrievalEvent",
    "RetrievalItem",
    "RunCompletedEvent",
    "RunError",
    "RunFailedEvent",
    "RunOutput",
    "RunStartedEvent",
    "RuntimeStreamEvent",
    "TokenUsage",
    "ToolCallEvent",
    "ToolExecutionGroup",
    "ToolPermissionDecision",
    "ToolPermissionRequestEvent",
    "ToolPermissionResolvedEvent",
    "ToolResultEvent",
    "VerificationEvent",
    "WorkUpdateEvent",
]
