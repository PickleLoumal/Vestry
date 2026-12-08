"""Canonical Vestry Loop events and terminal output contracts."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    InstanceOf,
    JsonValue,
    PlainSerializer,
    StringConstraints,
    TypeAdapter,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from vestry.attribution.contracts import (
    AnswerBlock,
    AnswerDocument,
    ArtifactRefBlock,
    AttributedAnswer,
    AttributionGraphSnapshot,
    AttributionIssue,
    AttributionRunSnapshot,
    BlockquoteBlock,
    ListBlock,
)
from vestry.attribution.publication import PublishedAttribution
from vestry.attribution.tool_evidence import MaterializedToolEvidence
from vestry.automation.publication import AutomationPublication
from vestry.canonical_json import canonical_json_bytes
from vestry.memories.citations import MemoryCitation
from vestry.runtime.json_types import (
    freeze_json_value,
    normalize_json_input,
    thaw_json_value,
)

RUNTIME_MODEL_CONFIG = ConfigDict(
    strict=True,
    frozen=True,
    validate_assignment=True,
    extra="forbid",
    str_strip_whitespace=True,
)

AssistantMessagePhase = Literal["commentary", "final_answer"]
ArtifactKind = Literal[
    "table",
    "chart",
    "json",
    "markdown",
    "text",
    "formula",
    "timeseries",
    "document",
    "image",
    "file",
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
type ToolLogicalIdentity = str | Mapping[str, Any]
PreservedText = Annotated[str, StringConstraints(strip_whitespace=False)]
FiniteJsonFloat = Annotated[float, Field(allow_inf_nan=False)]
type PreservedJsonValue = (
    PreservedText
    | bool
    | int
    | FiniteJsonFloat
    | None
    | list[PreservedJsonValue]
    | dict[PreservedText, PreservedJsonValue]
)
type PreservedJsonObject = dict[PreservedText, PreservedJsonValue]


class ExecutionMode(StrEnum):
    """Physical execution semantics owned by the durable runtime.

    ``READ`` executions may be coalesced and restarted after an interrupted
    lease. ``WORKSPACE_WRITE`` mutates only a run-owned analysis workspace,
    while ``EXTERNAL_WRITE`` may mutate authoritative or external state. Both
    write modes require exact durable identity and are never silently retried.
    """

    READ = "read"
    WORKSPACE_WRITE = "workspace_write"
    EXTERNAL_WRITE = "external_write"


class RuntimeModel(BaseModel):
    """Base model for the new runtime contract surface."""

    model_config = RUNTIME_MODEL_CONFIG


def _empty_frozen_object() -> MappingProxyType:
    return MappingProxyType({})


def _coerce_tuple(value: object) -> object:
    if isinstance(value, list):
        return tuple(value)
    return value


FrozenJsonValue = Annotated[
    PreservedJsonValue,
    BeforeValidator(normalize_json_input),
    AfterValidator(freeze_json_value),
    PlainSerializer(thaw_json_value, return_type=JsonValue),
]
FrozenJsonObject = Annotated[
    PreservedJsonObject,
    BeforeValidator(normalize_json_input),
    AfterValidator(freeze_json_value),
    PlainSerializer(thaw_json_value, return_type=dict[str, JsonValue]),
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
AttributionIssueTuple = Annotated[
    tuple[AttributionIssue, ...],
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


class InlineArtifactContent(RuntimeModel):
    """Small JSON artifact carried directly by the runtime event."""

    kind: Literal["inline"] = "inline"
    data: FrozenJsonValue


class StoredArtifactContent(RuntimeModel):
    """Authenticated application URL for an analysis-workspace artifact."""

    kind: Literal["stored"] = "stored"
    href: str = Field(min_length=1)

    @field_validator("href")
    @classmethod
    def validate_authenticated_relative_href(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme
            or parsed.netloc
            or parsed.query
            or parsed.fragment
            or re.fullmatch(
                r"/agents/sessions/[^/?#]+/analysis-artifacts/"
                r"[^/?#]+/[^/?#]+/[^/?#]+",
                parsed.path,
            )
            is None
        ):
            raise ValueError(
                "stored artifact href must be an authenticated relative "
                "analysis-artifact URL"
            )
        return value


ArtifactContent = Annotated[
    InlineArtifactContent | StoredArtifactContent,
    Field(discriminator="kind"),
]


class ArtifactPayload(RuntimeModel):
    """Versioned, content-addressed artifact emitted during or after a run."""

    schema_version: Literal[2]
    artifact_id: str = Field(min_length=1)
    kind: ArtifactKind
    name: str = Field(min_length=1)
    mime: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    byte_length: int = Field(ge=0)
    content: ArtifactContent
    source_ids: StringTuple = Field(
        description="AttributionGraphSnapshot source ids used to produce the artifact.",
    )
    evidence_ids: StringTuple = Field(
        description="Canonical evidence ids used to produce the artifact.",
    )
    derivation_ids: StringTuple = Field(
        description="Canonical formula/derivation ids used to produce the artifact.",
    )

    @model_validator(mode="after")
    def validate_content_manifest(self) -> ArtifactPayload:
        for label, values in (
            ("source_ids", self.source_ids),
            ("evidence_ids", self.evidence_ids),
            ("derivation_ids", self.derivation_ids),
        ):
            if any(not value for value in values):
                raise ValueError(f"{label} must contain only non-empty ids")
            if len(values) != len(set(values)):
                raise ValueError(f"{label} must not contain duplicate ids")
        if isinstance(self.content, InlineArtifactContent):
            encoded = canonical_json_bytes(thaw_json_value(self.content.data))
            if self.byte_length != len(encoded):
                raise ValueError("inline artifact byte_length does not match content")
            if self.sha256 != hashlib.sha256(encoded).hexdigest():
                raise ValueError("inline artifact sha256 does not match content")
        if self.mime == "application/vnd.vestry.genui+json":
            from vestry.genui.contracts import GenUiDocument

            if self.kind != "chart" or self.content.kind != "inline":
                raise ValueError("GenUI must be an inline chart artifact")
            ui = GenUiDocument.model_validate(thaw_json_value(self.content.data))
            if not ui.evidence_ids.issubset(self.evidence_ids):
                raise ValueError("GenUI datasets must be bound to artifact evidence")
        return self


def merge_artifact_payloads(
    artifacts: Iterable[ArtifactPayload],
) -> tuple[ArtifactPayload, ...]:
    """Merge repeated terminal reports for the same immutable artifact."""

    by_id: dict[str, ArtifactPayload] = {}
    ordered_ids: list[str] = []
    for artifact in artifacts:
        existing = by_id.get(artifact.artifact_id)
        if existing is None:
            by_id[artifact.artifact_id] = artifact.model_copy(
                update={
                    "source_ids": tuple(sorted(artifact.source_ids)),
                    "evidence_ids": tuple(sorted(artifact.evidence_ids)),
                    "derivation_ids": tuple(sorted(artifact.derivation_ids)),
                }
            )
            ordered_ids.append(artifact.artifact_id)
            continue
        existing_manifest = (
            existing.kind,
            existing.name,
            existing.mime,
            existing.sha256,
            existing.byte_length,
            existing.content,
        )
        incoming_manifest = (
            artifact.kind,
            artifact.name,
            artifact.mime,
            artifact.sha256,
            artifact.byte_length,
            artifact.content,
        )
        if existing_manifest != incoming_manifest:
            raise ValueError(
                "conflicting artifact payloads share artifact_id "
                f"{artifact.artifact_id!r}"
            )
        by_id[artifact.artifact_id] = existing.model_copy(
            update={
                "source_ids": tuple(
                    sorted({*existing.source_ids, *artifact.source_ids})
                ),
                "evidence_ids": tuple(
                    sorted({*existing.evidence_ids, *artifact.evidence_ids})
                ),
                "derivation_ids": tuple(
                    sorted({*existing.derivation_ids, *artifact.derivation_ids})
                ),
            }
        )
    return tuple(by_id[artifact_id] for artifact_id in ordered_ids)


def _document_artifact_ids(blocks: tuple[AnswerBlock, ...]) -> set[str]:
    artifact_ids: set[str] = set()
    for block in blocks:
        if isinstance(block, ArtifactRefBlock):
            artifact_ids.add(block.artifact_id)
        elif isinstance(block, ListBlock):
            for item in block.items:
                artifact_ids.update(_document_artifact_ids(item.blocks))
        elif isinstance(block, BlockquoteBlock):
            artifact_ids.update(_document_artifact_ids(block.blocks))
    return artifact_ids


class TokenUsage(RuntimeModel):
    """Compact token accounting for the completed run."""

    input_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)


class ProviderAttemptSummary(RuntimeModel):
    """Reconcile physical provider requests and provider-reported token usage."""

    started: int = Field(default=0, ge=0)
    completed: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    cancelled: int = Field(default=0, ge=0)
    retried: int = Field(default=0, ge=0)
    in_flight: int = Field(default=0, ge=0)
    usage_reported_attempts: int = Field(default=0, ge=0)
    usage_missing_attempts: int = Field(default=0, ge=0)
    unknown_usage_attempts: int = Field(default=0, ge=0)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    provider_usage_evaluable: bool = Field(default=False)

    @model_validator(mode="after")
    def validate_attempt_reconciliation(self) -> ProviderAttemptSummary:
        terminal = self.completed + self.failed + self.cancelled
        if terminal + self.in_flight != self.started:
            raise ValueError(
                "provider attempt terminals plus in_flight must equal started"
            )
        if self.retried > self.failed + self.cancelled:
            raise ValueError("retried attempts must have a failed/cancelled terminal")
        if (
            self.usage_reported_attempts
            + self.usage_missing_attempts
            + self.unknown_usage_attempts
            != terminal
        ):
            raise ValueError("every terminal attempt must have a usage classification")
        if self.usage_missing_attempts > self.completed:
            raise ValueError("only completed attempts can have missing usage")
        if self.unknown_usage_attempts > self.failed + self.cancelled:
            raise ValueError("only failed or cancelled attempts can have unknown usage")
        expected_evaluable = bool(
            self.started
            and self.in_flight == 0
            and self.completed == self.started
            and self.usage_reported_attempts == self.started
            and self.usage_missing_attempts == 0
            and self.unknown_usage_attempts == 0
            and self.failed == 0
            and self.cancelled == 0
            and self.retried == 0
        )
        if self.provider_usage_evaluable is not expected_evaluable:
            raise ValueError(
                "provider_usage_evaluable does not match provider attempt evidence"
            )
        return self


class RunOutput(RuntimeModel):
    """Terminal run payload exposed to consumers on completion."""

    document: AnswerDocument
    attribution: AttributionGraphSnapshot
    publication: AutomationPublication | None = None
    artifacts: ArtifactTuple = Field(default_factory=tuple)
    usage: TokenUsage | None = Field(default=None)
    duration_ms: int | None = Field(default=None, ge=0)
    provider_model: str | None = Field(
        default=None,
        description="Primary synthesis model id for run-level cost attribution.",
    )
    provider_attempts: ProviderAttemptSummary = Field(
        default_factory=ProviderAttemptSummary,
        description=(
            "Physical request reconciliation and provider-returned token usage. "
            "Strict token comparisons must require provider_usage_evaluable."
        ),
    )

    @model_validator(mode="after")
    def validate_attribution_contract(self) -> RunOutput:
        AttributedAnswer.from_validated_parts(
            document=self.document, attribution=self.attribution
        )
        if self.publication is not None:
            publication_graphs = (
                self.publication.title_attribution,
                self.publication.summary_attribution,
            )
            if any(
                graph.run_id != self.attribution.run_id for graph in publication_graphs
            ):
                raise ValueError(
                    "Automation publication metadata must belong to the answer run"
                )
            if any(
                graph.session_id != self.attribution.session_id
                for graph in publication_graphs
            ):
                raise ValueError(
                    "Automation publication metadata must belong to the answer session"
                )
        available_source_ids = {source.source_id for source in self.attribution.sources}
        available_evidence_ids = {
            evidence.evidence_id for evidence in self.attribution.evidence
        }
        available_derivation_ids = {
            formula.formula_id for formula in self.attribution.formulas
        }
        artifact_ids = tuple(artifact.artifact_id for artifact in self.artifacts)
        if len(artifact_ids) != len(set(artifact_ids)):
            raise ValueError("RunOutput artifact ids must be unique")
        for artifact in self.artifacts:
            if artifact.mime == "application/vnd.vestry.genui+json":
                from decimal import Decimal

                from vestry.genui.contracts import GenUiDocument

                ui = GenUiDocument.model_validate(
                    thaw_json_value(artifact.content.data)
                )
                by_id = {item.evidence_id: item for item in self.attribution.evidence}
                for dataset in ui.datasets.values():
                    for point in dataset.points:
                        evidence = by_id.get(point.evidence_id)
                        quantity = evidence.quantity if evidence else None
                        if (
                            quantity is None
                            or quantity.decimal_value != Decimal(point.value)
                            or quantity.canonical_unit != dataset.unit
                        ):
                            raise ValueError(
                                "GenUI chart values must match canonical evidence"
                            )
            unknown_source_ids = set(artifact.source_ids) - available_source_ids
            if unknown_source_ids:
                unknown = ", ".join(sorted(unknown_source_ids))
                raise ValueError(
                    f"ArtifactPayload {artifact.artifact_id} references unknown "
                    f"attribution source ids: {unknown}"
                )
            unknown_evidence_ids = set(artifact.evidence_ids) - available_evidence_ids
            if unknown_evidence_ids:
                unknown = ", ".join(sorted(unknown_evidence_ids))
                raise ValueError(
                    f"ArtifactPayload {artifact.artifact_id} references unknown "
                    f"attribution evidence ids: {unknown}"
                )
            unknown_derivation_ids = (
                set(artifact.derivation_ids) - available_derivation_ids
            )
            if unknown_derivation_ids:
                unknown = ", ".join(sorted(unknown_derivation_ids))
                raise ValueError(
                    f"ArtifactPayload {artifact.artifact_id} references unknown "
                    f"attribution derivation ids: {unknown}"
                )
        missing_artifact_ids = _document_artifact_ids(self.document.blocks) - set(
            artifact_ids
        )
        if missing_artifact_ids:
            missing = ", ".join(sorted(missing_artifact_ids))
            raise ValueError(
                f"AnswerDocument references missing artifact ids: {missing}"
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
        description="Semantic runtime producer for the event, when applicable.",
    )


class RunStartedEvent(RuntimeEventBase):
    """Start-of-run envelope."""

    event: Literal["run_started"] = "run_started"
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


class WebSearchActivitySource(RuntimeModel):
    """One provider-reported source displayed with a native search activity."""

    url: str = Field(min_length=1)
    title: str | None = Field(default=None, min_length=1)
    published_at: str | None = Field(default=None, min_length=1)
    source: str | None = Field(default=None, min_length=1)


WebSearchActivitySourceTuple = Annotated[
    tuple[WebSearchActivitySource, ...],
    BeforeValidator(_coerce_tuple),
]


class WebSearchActivityDetails(RuntimeModel):
    """Typed public details for a provider-native web-search lifecycle item."""

    schema_version: Literal[2] = 2
    action: Literal["search", "open_page", "find_in_page", "other"] | None = None
    query: str | None = Field(default=None, min_length=1)
    queries: StringTuple = ()
    url: str | None = Field(default=None, min_length=1)
    pattern: str | None = Field(default=None, min_length=1)
    sources: WebSearchActivitySourceTuple = ()
    error: str | None = Field(default=None, min_length=1)


class WorkActivityEvent(RuntimeEventBase):
    """Replayable, user-facing lifecycle activity for one run.

    This contract describes stable product semantics rather than implementation
    phases. A producer emits the same ``item_id`` from ``started`` to a terminal
    ``completed`` or ``failed`` status so clients can update one ordered row
    without exposing prompts, memory contents, or provider internals.
    """

    event: Literal["work_activity"] = "work_activity"
    item_id: str = Field(min_length=1)
    activity_key: Literal[
        "preparing",
        "reviewing_context",
        "matching_capabilities",
        "assembling_context",
        "preparing_verification",
        "checking_evidence",
        "starting_analysis",
        # Read compatibility for events persisted before context compaction
        # became a first-class runtime item. New producers emit
        # ``ContextCompactionEvent`` instead.
        "context_compaction",
        "web_search",
    ]
    status: Literal["started", "completed", "failed"]
    duration_ms: int | None = Field(default=None, ge=0)
    metadata: FrozenJsonObject = Field(default_factory=_empty_frozen_object)
    details: WebSearchActivityDetails | None = None
    source: Literal["orchestrator"] = "orchestrator"

    @model_validator(mode="after")
    def _validate_activity_details(self) -> WorkActivityEvent:
        if self.activity_key == "web_search" and self.details is None:
            raise ValueError("web_search work activity requires typed details")
        if self.activity_key != "web_search" and self.details is not None:
            raise ValueError("typed search details belong only to web_search activity")
        return self


class ContextCompactionEvent(RuntimeEventBase):
    """First-class lifecycle item for one context compaction.

    The same ``item_id`` is emitted from ``started`` to exactly one terminal
    status. Compaction is part of the canonical turn history, not a generic
    preparation activity, so clients can render and replay it independently.
    """

    event: Literal["context_compaction"] = "context_compaction"
    item_id: str = Field(min_length=1)
    status: Literal["started", "completed", "failed"]
    source: Literal["automatic", "manual"] = "automatic"
    duration_ms: int | None = Field(default=None, ge=0)


ContextUsageSource = Literal["provider", "compaction", "request_estimate"]


class ContextWindowUsageEvent(RuntimeEventBase):
    """Latest active provider context for the session's current model window.

    This is deliberately separate from cumulative billing usage and from the
    context-compaction lifecycle. Clients retain the latest event as session
    state with its measurement source for request admission, receipts and compaction.
    """

    event: Literal["context_window_usage"] = "context_window_usage"
    active_context_tokens: int = Field(ge=0)
    model_context_window: int = Field(gt=0)
    provider_model: str = Field(min_length=1)
    source: ContextUsageSource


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


ActivityDescription = Annotated[
    str,
    StringConstraints(
        strict=True, strip_whitespace=True, min_length=1, max_length=80,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
    Field(description=(
        "In the conversation language, name this action and its specific target "
        "with a short verb phrase suitable before and after execution."
    )),
]
activity_description = TypeAdapter(ActivityDescription)


class ToolActivityTitle(BaseModel):
    """An explicit Working phase."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    running: ActivityDescription

    @classmethod
    def from_wire(cls, arguments: str | None) -> str | None:
        if arguments is None:
            return None
        try:
            envelope = json.loads(arguments)
            if (
                isinstance(envelope, dict)
                and envelope.get("activity_title") is not None
            ):
                title = envelope["activity_title"]
                if isinstance(title, dict):
                    title = title.get("running")
                return activity_description.validate_python(title)
        except ValueError:
            pass
        return None


class ToolGroupTitle(RuntimeModel):
    """Display text supplied by the registry for a group of matching calls."""

    running: str = Field(min_length=1)
    completed: str = Field(min_length=1)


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
    action_label: str | None = None
    label_source: Literal["model"] | None = None
    group_title: ToolGroupTitle | None = None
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
    answers: FrozenJsonObject | None = Field(
        default=None,
        description=(
            "Canonical ask-user answers committed with this decision. Skip "
            "answers retain the ask_user_question sentinel value."
        ),
    )
    reason: str | None = Field(default=None)
    matched_rule: str | None = Field(default=None)
    display: ToolDisplayPayload | None = Field(default=None)

    @model_validator(mode="after")
    def validate_answers(self) -> ToolPermissionResolvedEvent:
        if self.answers is not None and any(
            not isinstance(value, str) for value in self.answers.values()
        ):
            raise ValueError("Tool permission answers must be a string map")
        return self


class ToolOutcomeKind(StrEnum):
    SUCCEEDED = "succeeded"
    BLOCKED = "blocked"
    DEFERRED = "deferred"
    INPUT_REJECTED = "input_rejected"
    PREPARATION_FAILED = "preparation_failed"
    HANDLER_FAILED = "handler_failed"
    OUTPUT_REJECTED = "output_rejected"
    DEPENDENCY_UNAVAILABLE = "dependency_unavailable"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    EXECUTION_UNCERTAIN = "execution_uncertain"


class ToolHandlerExecutionState(StrEnum):
    NOT_STARTED = "not_started"
    STARTED = "started"
    COMPLETED = "completed"
    UNCERTAIN = "uncertain"


class ToolSideEffectState(StrEnum):
    NONE = "none"
    POSSIBLE = "possible"
    UNCERTAIN = "uncertain"


class ToolResponseAction(StrEnum):
    CONTINUE = "continue"
    REPAIR_CALL = "repair_call"
    DISCOVER = "discover"
    CONTINUE_WITHOUT_RESULT = "continue_without_result"
    RETRY_RUNTIME = "retry_runtime"
    RECONCILE = "reconcile"


class ToolInvocationOutcomePayload(BaseModel):
    """Public audit projection of the canonical in-process ToolOutcome."""

    model_config = RUNTIME_MODEL_CONFIG

    schema_version: Literal[2] = 2
    kind: ToolOutcomeKind = Field(strict=False)
    execution_state: ToolHandlerExecutionState = Field(strict=False)
    side_effect_state: ToolSideEffectState = Field(strict=False)
    response_action: ToolResponseAction = Field(strict=False)
    error_code: str | None = Field(default=None)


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
    outcome: ToolInvocationOutcomePayload
    summary: str | None = Field(default=None)
    output: FrozenJsonValue | None = Field(default=None)
    artifacts: ArtifactTuple = Field(default_factory=tuple)
    duration_ms: int | None = Field(default=None, ge=0)
    display: ToolDisplayPayload | None = Field(default=None)
    execution_group: ToolExecutionGroup | None = Field(default=None)

    @model_validator(mode="after")
    def _validate_outcome_status(self) -> ToolResultEvent:
        if self.outcome is None:
            return self
        expected = "success" if self.outcome.kind == "succeeded" else "error"
        if self.status != expected:
            raise ValueError("tool result status must match its typed outcome")
        return self


class EvidenceFrontierUpdatedEvent(RuntimeEventBase):
    """A claim check over the canonical record store, never a copied catalog.

    The event store commits the evidence records and this notification atomically. The
    private record prefix is excluded from JSON and schemas; readers resolve only
    the references they display, within the advertised immutable frontier.
    """

    event: Literal["evidence_frontier_updated"] = "evidence_frontier_updated"
    frontier_version: int = Field(ge=0)
    frontier_size: int = Field(ge=0)
    cause_call_id: str = Field(min_length=1)
    frontier: FrozenJsonObject = Field(default_factory=dict)
    # Read persisted 0.5.26 envelopes. Never write the retired inline payload.
    added: SkipJsonSchema[tuple[MaterializedToolEvidence, ...]] = Field(
        default=(),
        exclude=True,
        repr=False,
    )
    evidence_records: SkipJsonSchema[InstanceOf[PublishedAttribution] | None] = Field(
        default=None,
        exclude=True,
        repr=False,
    )
    proof_status: Literal["pending", "available", "missing"]
    proof_attempts: int = Field(default=0, ge=0)
    proof_error_type: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_frontier_version(self) -> EvidenceFrontierUpdatedEvent:
        if self.evidence_records is not None:
            from vestry.infrastructure.runtime_store.attribution_records import (
                snapshot_frontier,
            )

            if (
                self.evidence_records.run_id != self.run_id
                or self.frontier_size != len(self.evidence_records.evidence)
                or self.frontier != snapshot_frontier(self.evidence_records)
            ):
                raise ValueError(
                    "evidence notification must identify its canonical record prefix"
                )
        if self.frontier_version != self.sequence:
            raise ValueError("evidence frontier version must equal its run sequence")
        if self.proof_status == "pending" and self.proof_attempts != 0:
            raise ValueError("pending evidence proof cannot report completed attempts")
        if self.proof_status != "missing" and self.proof_error_type is not None:
            raise ValueError("proof_error_type belongs only to missing evidence proofs")
        return self


class FinancialMissionUpdatedEvent(RuntimeEventBase):
    """Durable same-turn projection of the Mission Board control plane."""

    event: Literal["financial_mission_updated"] = "financial_mission_updated"
    mission: FrozenJsonObject
    cause_call_id: str | None = Field(default=None, min_length=1)

    @field_validator("mission", mode="before")
    @classmethod
    def normalize_mission_projection(cls, value: object) -> object:
        if isinstance(value, BaseModel):
            return value.model_dump(mode="json")
        return value

    @model_validator(mode="after")
    def validate_mission_projection(self) -> FinancialMissionUpdatedEvent:
        # Import lazily to keep the runtime event envelope independent of the
        # Mission persistence package during module initialization.
        from vestry.mission.contracts import FinancialMissionProjection

        FinancialMissionProjection.model_validate(thaw_json_value(self.mission))
        return self


class VerificationEvent(RuntimeEventBase):
    """Deterministic validation summary for one attributed answer snapshot."""

    event: Literal["verification"] = "verification"
    verifier: str = Field(default="guardian", min_length=1)
    status: Literal["passed", "flagged", "failed"]
    summary: str = Field(min_length=1)
    graph_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    issues: AttributionIssueTuple = ()
    checked_claim_count: int = Field(ge=0)
    checked_mention_count: int = Field(ge=0)
    checked_formula_count: int = Field(ge=0)
    checked_citation_group_count: int = Field(default=0, ge=0)


class ReasoningWindowStartedEvent(RuntimeEventBase):
    """Explicit start of one provider reasoning window."""

    event: Literal["reasoning_window_started"] = "reasoning_window_started"
    window_id: str = Field(min_length=1)
    provider_turn: int = Field(ge=0)
    provider_response_id: str | None = Field(default=None, min_length=1)
    requested_effort: str | None = Field(default=None, min_length=1)
    effective_effort: str | None = Field(default=None, min_length=1)


class ReasoningDeltaEvent(RuntimeEventBase):
    """Ordered, whitespace-preserving text from one reasoning window."""

    event: Literal["reasoning_delta"] = "reasoning_delta"
    window_id: str = Field(min_length=1)
    provider_turn: int = Field(ge=0)
    provider_response_id: str | None = Field(default=None, min_length=1)
    chunk_seq: int = Field(ge=0)
    delta: PreservedText
    summary_index: int | None = Field(default=None, ge=0)
    text_offset: int | None = Field(default=None, ge=0)
    elapsed_ms: int | None = Field(
        default=None,
        ge=0,
        description="Milliseconds since the provider request was sent.",
    )


class ReasoningWindowCompletedEvent(RuntimeEventBase):
    """Explicit terminal state for one provider reasoning window."""

    event: Literal["reasoning_window_completed"] = "reasoning_window_completed"
    window_id: str = Field(min_length=1)
    provider_turn: int = Field(ge=0)
    provider_response_id: str | None = Field(default=None, min_length=1)
    duration_ms: int = Field(ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)
    finish_reason: str | None = Field(default=None, min_length=1)
    status: Literal["completed", "truncated", "error", "cancelled"]
    text: PreservedText | None = None
    # Original indices survive interruptions and independently resumable parts.
    summary_parts: tuple[tuple[Annotated[int, Field(ge=0)], PreservedText], ...] = ()


class AssistantMessageStartedEvent(RuntimeEventBase):
    """Lifecycle start for one Codex-compatible assistant-message item."""

    event: Literal["assistant_message_started"] = "assistant_message_started"
    item_id: str = Field(min_length=1)
    # A provider without native phases can stream a provisional item. Its
    # completion resolves the phase; null must never assert final authority.
    phase: AssistantMessagePhase | None
    output_index: int = Field(ge=0)


class AssistantMessageDeltaEvent(RuntimeEventBase):
    """Incremental visible text for one identified assistant-message item."""

    event: Literal["assistant_message_delta"] = "assistant_message_delta"
    item_id: str = Field(min_length=1)
    phase: AssistantMessagePhase | None
    output_index: int = Field(ge=0)
    delta: PreservedText
    text_offset: int | None = Field(default=None, ge=0)


class AssistantMessageEvent(RuntimeEventBase):
    """Completed Codex-compatible assistant-message item within an active run."""

    event: Literal["assistant_message"] = "assistant_message"
    item_id: str = Field(min_length=1)
    phase: AssistantMessagePhase | None
    status: Literal["completed", "retracted"] = "completed"
    text: PreservedText
    output_index: int = Field(default=0, ge=0)
    memory_citation: MemoryCitation | None = None

    @model_validator(mode="after")
    def validate_meaningful_text(self) -> AssistantMessageEvent:
        if self.phase is None and self.status != "retracted":
            raise ValueError("Completed assistant messages require a resolved phase")
        if self.status != "retracted" and self.text.strip() == "":
            raise ValueError(
                "AssistantMessageEvent.text must contain at least one "
                "non-whitespace character"
            )
        return self


class FinalResponseIdentity(RuntimeModel):
    """Stable identity of the one assistant item published as the final answer."""

    memory_citation: MemoryCitation | None = None
    response_id: str | None = Field(min_length=1)
    item_id: str = Field(min_length=1)
    output_index: int = Field(ge=0)
    provider_turn: int = Field(ge=0)
    phase: Literal["final_answer"]
    native_provider: str | None = None
    provider_item: FrozenJsonObject | None = Field(default=None, repr=False)

    @model_serializer(mode="plain")
    def serialize_complete_identity(self) -> dict[str, JsonValue]:
        """Keep required nullable coordinates under compact parent dumps."""

        return {
            "response_id": self.response_id,
            "item_id": self.item_id,
            "output_index": self.output_index,
            "provider_turn": self.provider_turn,
            "phase": self.phase,
            **(
                {"memory_citation": self.memory_citation.model_dump(mode="json")}
                if self.memory_citation
                else {}
            ),
            **(
                {
                    "native_provider": self.native_provider,
                    "provider_item": thaw_json_value(self.provider_item),
                }
                if self.provider_item is not None
                else {}
            ),
        }


class AnswerDocumentEvent(RuntimeEventBase):
    """Atomic publication of a validated answer document and attribution graph."""

    event: Literal["answer_document"] = "answer_document"
    document: AnswerDocument
    attribution: AttributionGraphSnapshot
    final_response_identity: FinalResponseIdentity = Field(
        repr=False,
        description=(
            "Stable provider assistant item identity completed by this "
            "authoritative document."
        ),
    )

    @model_validator(mode="after")
    def validate_attribution_contract(self) -> AnswerDocumentEvent:
        AttributedAnswer.from_validated_parts(
            document=self.document, attribution=self.attribution
        )
        if self.run_id != self.attribution.run_id:
            raise ValueError(
                "AnswerDocumentEvent.run_id differs from attribution.run_id"
            )
        return self


class ArtifactEvent(RuntimeEventBase):
    """Artifact emission envelope linked to final attribution source ids."""

    event: Literal["artifact"] = "artifact"
    artifact: ArtifactPayload


class _FinancialMissionTerminalEvent(RuntimeEventBase):
    """Terminal event that may atomically carry its final Mission Board."""

    attribution_frontier: SkipJsonSchema[
        AttributionRunSnapshot | dict[str, JsonValue] | None
    ] = Field(
        default=None,
        exclude=True,
        repr=False,
    )
    rollout_response_items: SkipJsonSchema[tuple[dict[str, JsonValue], ...]] = Field(
        default_factory=tuple, exclude=True, repr=False
    )

    analysis_outcomes: dict[str, dict[str, JsonValue]] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    financial_mission: FrozenJsonObject | None = None

    @field_validator("financial_mission", mode="before")
    @classmethod
    def normalize_financial_mission_projection(cls, value: object) -> object:
        if isinstance(value, BaseModel):
            return value.model_dump(mode="json")
        return value

    @model_validator(mode="after")
    def validate_financial_mission_projection(self) -> _FinancialMissionTerminalEvent:
        if self.financial_mission is None:
            return self
        # Imported lazily to avoid a runtime/mission package initialization cycle.
        from vestry.mission.contracts import FinancialMissionProjection

        FinancialMissionProjection.model_validate(
            thaw_json_value(self.financial_mission),
        )
        return self


class RunCompletedEvent(_FinancialMissionTerminalEvent):
    """Successful terminal envelope."""

    event: Literal["run_completed"] = "run_completed"
    output: RunOutput
    final_response_identity: FinalResponseIdentity = Field(
        repr=False,
        description=(
            "The same strict final assistant identity published by the "
            "AnswerDocument event."
        ),
    )


class RunFailedEvent(_FinancialMissionTerminalEvent):
    """Failed terminal envelope."""

    event: Literal["run_failed"] = "run_failed"
    error: RunError
    usage: TokenUsage | None = Field(
        default=None,
        description="Token usage accumulated before the run failed or was cancelled.",
    )
    provider_model: str | None = Field(
        default=None,
        description="Primary synthesis model id for run-level cost attribution.",
    )
    provider_attempts: ProviderAttemptSummary = Field(
        default_factory=ProviderAttemptSummary,
        description="Provider attempts observed before the terminal failure.",
    )


class StreamErrorEvent(RuntimeEventBase):
    """Retryable provider stream failure; the current turn remains active."""

    event: Literal["stream_error"] = "stream_error"
    error: RunError
    attempt: int = Field(ge=1)
    retry_after_ms: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_retryable(self) -> StreamErrorEvent:
        if not self.error.retryable:
            raise ValueError("StreamErrorEvent.error must be retryable")
        return self


class RunInterruptedEvent(_FinancialMissionTerminalEvent):
    """Interrupted terminal envelope.

    Mirrors Codex ``TurnAborted`` projection: interruption is terminal with no
    error. Usage already acknowledged by the provider remains attributable.
    """

    event: Literal["run_interrupted"] = "run_interrupted"
    reason: Literal["interrupted", "server_restart"] = "interrupted"
    usage: TokenUsage | None = Field(
        default=None,
        description="Token usage accumulated before the run was interrupted.",
    )
    provider_model: str | None = Field(
        default=None,
        description="Primary synthesis model id for run-level cost attribution.",
    )
    provider_attempts: ProviderAttemptSummary = Field(
        default_factory=ProviderAttemptSummary,
        description="Provider attempts observed before interruption.",
    )


RuntimeStreamEvent = Annotated[
    RunStartedEvent
    | WorkUpdateEvent
    | WorkActivityEvent
    | ContextCompactionEvent
    | ContextWindowUsageEvent
    | RetrievalEvent
    | ToolCallEvent
    | ToolPermissionRequestEvent
    | ToolPermissionResolvedEvent
    | ToolResultEvent
    | EvidenceFrontierUpdatedEvent
    | FinancialMissionUpdatedEvent
    | VerificationEvent
    | ReasoningWindowStartedEvent
    | ReasoningDeltaEvent
    | ReasoningWindowCompletedEvent
    | AssistantMessageStartedEvent
    | AssistantMessageDeltaEvent
    | AssistantMessageEvent
    | AnswerDocumentEvent
    | ArtifactEvent
    | StreamErrorEvent
    | RunCompletedEvent
    | RunInterruptedEvent
    | RunFailedEvent,
    Field(discriminator="event"),
]


__all__ = [
    "AnswerDocumentEvent",
    "ArtifactContent",
    "ArtifactEvent",
    "ArtifactPayload",
    "AssistantMessageDeltaEvent",
    "AssistantMessageEvent",
    "AssistantMessagePhase",
    "AssistantMessageStartedEvent",
    "ContextCompactionEvent",
    "ContextWindowUsageEvent",
    "EvidenceFrontierUpdatedEvent",
    "ExecutionMode",
    "FinalResponseIdentity",
    "FinancialMissionUpdatedEvent",
    "InlineArtifactContent",
    "JsonValue",
    "ProvenanceLocator",
    "ProvenanceRecord",
    "ProviderAttemptSummary",
    "ReasoningDeltaEvent",
    "ReasoningWindowCompletedEvent",
    "ReasoningWindowStartedEvent",
    "RetrievalEvent",
    "RetrievalItem",
    "RunCompletedEvent",
    "RunError",
    "RunFailedEvent",
    "RunInterruptedEvent",
    "RunOutput",
    "RunStartedEvent",
    "RuntimeStreamEvent",
    "StoredArtifactContent",
    "StreamErrorEvent",
    "TokenUsage",
    "ToolCallEvent",
    "ToolExecutionGroup",
    "ToolInvocationOutcomePayload",
    "ToolLogicalIdentity",
    "ToolPermissionDecision",
    "ToolPermissionRequestEvent",
    "ToolPermissionResolvedEvent",
    "ToolResultEvent",
    "VerificationEvent",
    "WebSearchActivityDetails",
    "WebSearchActivitySource",
    "WorkActivityEvent",
    "WorkUpdateEvent",
]
