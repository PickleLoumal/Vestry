"""LangGraph-first runtime contracts.

This module is intentionally isolated from the legacy presentation-layer
streaming schemas. It defines the new source of truth for runtime events,
terminal outputs, and provenance/evidence records.
"""

from __future__ import annotations

from collections.abc import Sequence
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

RUNTIME_MODEL_CONFIG = ConfigDict(
    strict=True,
    frozen=True,
    validate_assignment=True,
    extra="forbid",
    str_strip_whitespace=True,
)

AnswerFormat = Literal["markdown", "text"]
AnswerVisibility = Literal["user", "transient"]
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
EvidenceKind = Literal[
    "fact",
    "metric",
    "finding",
    "verification",
    "calculation",
    "quote",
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
        return MappingProxyType({key: _freeze_json(item) for key, item in value.items()})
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
ProvenanceTuple = Annotated[
    tuple["ProvenanceRecord", ...],
    BeforeValidator(_coerce_tuple),
]
EvidenceTuple = Annotated[
    tuple["EvidenceRecord", ...],
    BeforeValidator(_coerce_tuple),
]
ArtifactTuple = Annotated[
    tuple["ArtifactPayload", ...],
    BeforeValidator(_coerce_tuple),
]
RetrievalItemTuple = Annotated[
    tuple["RetrievalItem", ...],
    BeforeValidator(_coerce_tuple),
]
VerifiedClaimTuple = Annotated[
    tuple["VerifiedClaim", ...],
    BeforeValidator(_coerce_tuple),
]
VerificationIssueTuple = Annotated[
    tuple["VerificationIssue", ...],
    BeforeValidator(_coerce_tuple),
]


def _collect_provenance_ids(
    provenance_records: Sequence["ProvenanceRecord"],
    *,
    owner: str,
) -> set[str]:
    provenance_ids: set[str] = set()
    duplicates: set[str] = set()

    for record in provenance_records:
        if record.provenance_id in provenance_ids:
            duplicates.add(record.provenance_id)
        provenance_ids.add(record.provenance_id)

    if duplicates:
        duplicate_list = ", ".join(sorted(duplicates))
        raise ValueError(f"{owner} contains duplicate provenance ids: {duplicate_list}")

    return provenance_ids


def _validate_provenance_references(
    provenance_ids: Sequence[str],
    *,
    available_ids: set[str],
    owner: str,
) -> None:
    missing = sorted(
        {provenance_id for provenance_id in provenance_ids if provenance_id not in available_ids}
    )
    if missing:
        missing_list = ", ".join(missing)
        raise ValueError(f"{owner} references unknown provenance ids: {missing_list}")


def _collect_evidence_ids(
    evidence_records: Sequence["EvidenceRecord"],
    *,
    owner: str,
) -> set[str]:
    evidence_ids: set[str] = set()
    duplicates: set[str] = set()

    for record in evidence_records:
        if record.record_id in evidence_ids:
            duplicates.add(record.record_id)
        evidence_ids.add(record.record_id)

    if duplicates:
        duplicate_list = ", ".join(sorted(duplicates))
        raise ValueError(f"{owner} contains duplicate evidence ids: {duplicate_list}")

    return evidence_ids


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
    def validate_span(self) -> "ProvenanceLocator":
        if (
            self.start_char is not None
            and self.end_char is not None
            and self.end_char < self.start_char
        ):
            raise ValueError("end_char must be greater than or equal to start_char")
        return self


class ProvenanceRecord(RuntimeModel):
    """Internal provenance unit carried through retrieval, tools, and final output."""

    provenance_id: str = Field(min_length=1)
    source_kind: ProvenanceSourceKind
    title: str = Field(min_length=1)
    snippet: str | None = Field(
        default=None,
        description="Short human-readable excerpt or summary from the source.",
    )
    locator: ProvenanceLocator | None = Field(default=None)
    metadata: FrozenJsonObject = Field(default_factory=_empty_frozen_object)


class EvidenceRecord(RuntimeModel):
    """Structured evidence record decoupled from any citation rendering format."""

    record_id: str = Field(min_length=1)
    kind: EvidenceKind
    label: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    value: FrozenJsonValue | None = Field(
        default=None,
        description="Structured machine-readable payload for downstream rendering.",
    )
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    provenance_ids: StringTuple = Field(default_factory=tuple)
    metadata: FrozenJsonObject = Field(default_factory=_empty_frozen_object)


class EvidencePayload(RuntimeModel):
    """Terminal evidence bundle paired with the final answer."""

    records: EvidenceTuple = Field(default_factory=tuple)
    provenance: ProvenanceTuple = Field(default_factory=tuple)

    @model_validator(mode="after")
    def validate_provenance_references(self) -> "EvidencePayload":
        available_ids = _collect_provenance_ids(
            self.provenance,
            owner="EvidencePayload.provenance",
        )
        _collect_evidence_ids(
            self.records,
            owner="EvidencePayload.records",
        )
        for record in self.records:
            _validate_provenance_references(
                record.provenance_ids,
                available_ids=available_ids,
                owner=f"EvidenceRecord {record.record_id}",
            )
        return self


class ArtifactPayload(RuntimeModel):
    """Renderable artifact emitted during or after a run."""

    artifact_id: str = Field(min_length=1)
    kind: ArtifactKind
    title: str | None = Field(default=None)
    mime_type: str = Field(min_length=1)
    data: FrozenJsonValue = Field(
        description="Artifact payload suitable for JSON serialization and replay.",
    )
    provenance_ids: StringTuple = Field(default_factory=tuple)
    metadata: FrozenJsonObject = Field(default_factory=_empty_frozen_object)


class AnalysisTextPart(RuntimeModel):
    """Literal answer text retained verbatim between structured references."""

    model_config = ConfigDict(
        **{**RUNTIME_MODEL_CONFIG, "str_strip_whitespace": False},
    )

    type: Literal["text"] = "text"
    text: PreservedText


class AnalysisRefPart(RuntimeModel):
    """Inline reference to a fact emitted by the same run."""

    type: Literal["ref"] = "ref"
    fact_id: str = Field(min_length=1)


class AnalysisArtifactRefPart(RuntimeModel):
    """Inline anchor for an artifact emitted by the same run."""

    type: Literal["artifact_ref"] = "artifact_ref"
    artifact_id: str = Field(min_length=1)


class AnalysisProposalRefPart(RuntimeModel):
    """Inline anchor for the latest hydrated proposal-group snapshot."""

    type: Literal["proposal_ref"] = "proposal_ref"
    group_id: str = Field(min_length=1)


AnalysisPart = Annotated[
    AnalysisTextPart
    | AnalysisRefPart
    | AnalysisArtifactRefPart
    | AnalysisProposalRefPart,
    Field(discriminator="type"),
]
AnalysisPartTuple = Annotated[
    tuple[AnalysisPart, ...],
    BeforeValidator(_coerce_tuple),
]


class AnswerPayload(RuntimeModel):
    """Terminal assistant answer payload."""

    format: AnswerFormat = Field(default="markdown")
    text: PreservedText = Field(min_length=1)
    visibility: AnswerVisibility = Field(default="user")

    @model_validator(mode="after")
    def validate_meaningful_text(self) -> "AnswerPayload":
        if self.text.strip() == "":
            raise ValueError("AnswerPayload.text must contain at least one non-whitespace character")
        return self


class TokenUsage(RuntimeModel):
    """Compact token accounting for the completed run."""

    input_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)


class RunOutput(RuntimeModel):
    """Terminal run payload exposed to consumers on completion."""

    answer: AnswerPayload
    parts: AnalysisPartTuple = Field(
        default_factory=tuple,
        description=(
            "Canonical ordered answer parts; references render at their exact position."
        ),
    )
    evidence: EvidencePayload = Field(default_factory=EvidencePayload)
    artifacts: ArtifactTuple = Field(default_factory=tuple)
    usage: TokenUsage | None = Field(default=None)
    duration_ms: int | None = Field(default=None, ge=0)
    provider_model: str | None = Field(
        default=None,
        description="Primary synthesis model id for run-level cost attribution.",
    )

    @model_validator(mode="after")
    def validate_provenance_references(self) -> "RunOutput":
        available_ids = _collect_provenance_ids(
            self.evidence.provenance,
            owner="RunOutput.evidence.provenance",
        )
        for artifact in self.artifacts:
            _validate_provenance_references(
                artifact.provenance_ids,
                available_ids=available_ids,
                owner=f"ArtifactPayload {artifact.artifact_id}",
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


class VerificationIssue(RuntimeModel):
    """Structured verification issue surfaced by a verifier."""

    severity: Literal["info", "warning", "error"]
    message: str = Field(min_length=1)
    evidence_id: str | None = Field(default=None)


class VerifiedClaim(RuntimeModel):
    """Deterministic verification metadata for one fact-backed claim."""

    fact_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    source: Literal["quant", "calc", "scout"]
    display_value: str = Field(min_length=1)
    numeric_value: float | None = Field(default=None)
    unit: str | None = Field(default=None)
    match_type: Literal["exact", "fuzzy"]
    confidence: float = Field(ge=0.0, le=1.0)
    tooltip: str = Field(min_length=1)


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
    def validate_meaningful_input(self) -> "RunStartedEvent":
        if self.input.strip() == "":
            raise ValueError(
                "RunStartedEvent.input must contain at least one non-whitespace character"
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

    schema_version: Literal[1, 2] = Field(default=1)
    user_facing_name: str = Field(min_length=1)
    group: str = Field(min_length=1)
    capability_kind: ToolCapabilityKind | None = Field(default=None)
    interaction_kind: ToolInteractionKind | None = Field(default=None)
    activity_surface: ToolSurface | None = Field(default=None)
    result_surface: ToolSurface | None = Field(default=None)
    collapse_kind: ToolDisplayCollapseKind = Field(default="default")
    result_kind: ToolDisplayResultKind = Field(default="text")
    transparent_wrapper: bool = Field(default=False)
    render_grouped: bool = Field(default=False)
    hidden: bool = Field(default=False)
    state: ToolDisplayState
    label: str | None = Field(default=None)
    tag: str | None = Field(default=None)
    artifact_ref: ToolArtifactRef | None = Field(default=None)

    @model_validator(mode="after")
    def validate_versioned_semantics(self) -> ToolDisplayPayload:
        if self.schema_version == 2 and (
            self.capability_kind is None
            or self.interaction_kind is None
            or self.activity_surface is None
            or self.result_surface is None
        ):
            raise ValueError(
                "ToolDisplayPayload v2 requires typed capability and surface metadata"
            )
        return self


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
    """Tool result envelope."""

    event: Literal["tool_result"] = "tool_result"
    call_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    item_id: str | None = Field(default=None, min_length=1)
    output_index: int | None = Field(default=None, ge=0)
    provider_turn: int | None = Field(default=None, ge=0)
    status: Literal["success", "error"]
    summary: str | None = Field(default=None)
    output: FrozenJsonValue | None = Field(default=None)
    provenance: ProvenanceTuple = Field(default_factory=tuple)
    evidence: EvidenceTuple = Field(default_factory=tuple)
    artifacts: ArtifactTuple = Field(default_factory=tuple)
    duration_ms: int | None = Field(default=None, ge=0)
    display: ToolDisplayPayload | None = Field(default=None)
    execution_group: ToolExecutionGroup | None = Field(default=None)

    @model_validator(mode="after")
    def validate_provenance_references(self) -> "ToolResultEvent":
        available_ids = _collect_provenance_ids(
            self.provenance,
            owner="ToolResultEvent.provenance",
        )
        _collect_evidence_ids(
            self.evidence,
            owner="ToolResultEvent.evidence",
        )
        for record in self.evidence:
            _validate_provenance_references(
                record.provenance_ids,
                available_ids=available_ids,
                owner=f"EvidenceRecord {record.record_id}",
            )
        for artifact in self.artifacts:
            _validate_provenance_references(
                artifact.provenance_ids,
                available_ids=available_ids,
                owner=f"ArtifactPayload {artifact.artifact_id}",
            )
        return self


class VerificationEvent(RuntimeEventBase):
    """Verification envelope for deterministic or semantic checks."""

    event: Literal["verification"] = "verification"
    verifier: str = Field(default="guardian", min_length=1)
    status: Literal["passed", "flagged", "failed"]
    summary: str = Field(min_length=1)
    provenance: ProvenanceTuple = Field(default_factory=tuple)
    claims: VerifiedClaimTuple = Field(default_factory=tuple)
    issues: VerificationIssueTuple = Field(default_factory=tuple)
    evidence: EvidenceTuple = Field(default_factory=tuple)

    @model_validator(mode="after")
    def validate_links(self) -> "VerificationEvent":
        available_provenance_ids = _collect_provenance_ids(
            self.provenance,
            owner="VerificationEvent.provenance",
        )
        for record in self.evidence:
            _validate_provenance_references(
                record.provenance_ids,
                available_ids=available_provenance_ids,
                owner=f"EvidenceRecord {record.record_id}",
            )

        available_evidence_ids = _collect_evidence_ids(
            self.evidence,
            owner="VerificationEvent.evidence",
        )
        missing_issue_links = sorted(
            {
                issue.evidence_id
                for issue in self.issues
                if issue.evidence_id is not None and issue.evidence_id not in available_evidence_ids
            }
        )
        if missing_issue_links:
            missing_list = ", ".join(missing_issue_links)
            raise ValueError(
                "VerificationEvent.issues references unknown evidence ids: "
                f"{missing_list}"
            )

        return self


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
        description="Monotonic wall-ish ms since the current reasoning burst began (for history UI).",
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
    an ordinary runtime event for replay. Final answer text is deliberately not
    accepted here: it must continue through verification and ``AnswerDeltaEvent``.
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


class AnswerDeltaEvent(RuntimeEventBase):
    """Streaming answer delta envelope."""

    event: Literal["answer_delta"] = "answer_delta"
    format: AnswerFormat = Field(default="markdown")
    delta: PreservedText
    visibility: AnswerVisibility = Field(default="user")


class ArtifactEvent(RuntimeEventBase):
    """Artifact emission envelope."""

    event: Literal["artifact"] = "artifact"
    provenance: ProvenanceTuple = Field(default_factory=tuple)
    artifact: ArtifactPayload

    @model_validator(mode="after")
    def validate_provenance_references(self) -> "ArtifactEvent":
        available_ids = _collect_provenance_ids(
            self.provenance,
            owner="ArtifactEvent.provenance",
        )
        _validate_provenance_references(
            self.artifact.provenance_ids,
            available_ids=available_ids,
            owner=f"ArtifactPayload {self.artifact.artifact_id}",
        )
        return self


class RunCompletedEvent(RuntimeEventBase):
    """Successful terminal envelope."""

    event: Literal["run_completed"] = "run_completed"
    output: RunOutput
    rollout_response_items: SkipJsonSchema[
        tuple[dict[str, JsonValue], ...]
    ] = Field(default_factory=tuple, exclude=True, repr=False)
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
    | AnswerDeltaEvent
    | ArtifactEvent
    | RunCompletedEvent
    | RunFailedEvent,
    Field(discriminator="event"),
]


__all__ = [
    "AnswerDeltaEvent",
    "AnswerPayload",
    "ArtifactEvent",
    "ArtifactPayload",
    "AssistantMessageDeltaEvent",
    "AssistantMessageEvent",
    "AssistantMessagePhase",
    "AssistantMessageStartedEvent",
    "EvidencePayload",
    "EvidenceRecord",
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
    "VerificationIssue",
    "VerifiedClaim",
    "WorkUpdateEvent",
]
