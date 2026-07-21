from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Literal, Protocol

from vestry.attribution.contracts import (
    AttributedAnswer,
    AttributionIssue,
    AttributionRunSnapshot,
)
from vestry.runtime import (
    ArtifactPayload,
    JsonValue,
    ProvenanceRecord,
    RetrievalItem,
    RunError,
    RunOutput,
    RuntimeStreamEvent,
    TokenUsage,
)
from vestry.runtime.contracts import RetrievalSourceKind

_IMMUTABLE_SCALARS = (str, int, float, bool, type(None))


def _coerce_tuple(value: object) -> tuple[Any, ...]:
    return tuple(value)  # type: ignore[arg-type]


def freeze_json_value(
    value: object,
) -> JsonValue | Mapping[str, JsonValue] | tuple[object, ...]:
    if isinstance(value, _IMMUTABLE_SCALARS):
        return value
    if isinstance(value, Mapping):
        frozen_object: dict[str, JsonValue] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("JSON object keys must be strings")
            frozen_object[key] = freeze_json_value(item)  # type: ignore[assignment]
        return MappingProxyType(frozen_object)
    if isinstance(value, tuple):
        return tuple(freeze_json_value(item) for item in value)
    if isinstance(value, list):
        return tuple(freeze_json_value(item) for item in value)
    raise TypeError(f"{value!r} is not a valid JSON value")


def freeze_json_object(value: Mapping[str, object] | None) -> Mapping[str, JsonValue]:
    if value is None:
        return MappingProxyType({})
    frozen = freeze_json_value(value)
    if not isinstance(frozen, Mapping):
        raise TypeError("Expected a JSON object mapping")
    return frozen


def thaw_json_value(value: object) -> JsonValue | dict[str, JsonValue] | list[object]:
    if isinstance(value, Mapping):
        return {
            key: thaw_json_value(item)  # type: ignore[dict-item]
            for key, item in value.items()
        }
    if isinstance(value, tuple):
        return [thaw_json_value(item) for item in value]
    return value  # type: ignore[return-value]


def thaw_json_object(value: Mapping[str, object]) -> dict[str, JsonValue]:
    thawed = thaw_json_value(value)
    if not isinstance(thawed, dict):
        raise TypeError("Expected a thawed JSON object")
    return thawed


def normalize_optional_model(model: str | None) -> str | None:
    if model is None:
        return None
    normalized = model.strip()
    if normalized == "":
        return None
    return normalized


def normalize_required_identifier(value: str, *, field_name: str) -> str:
    normalized = value.strip()
    if normalized == "":
        raise ValueError(f"GraphRunRequest.{field_name} must not be blank")
    return normalized


def normalize_optional_identifier(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if normalized == "":
        return None
    return normalized


class ProviderName(StrEnum):
    XAI = "xai"
    GEMINI = "gemini"
    GLM = "glm"


class GraphPhase(StrEnum):
    BOOTSTRAP = "bootstrap"
    PLANNING = "planning"
    RETRIEVAL = "retrieval"
    TOOL_EXECUTION = "tool_execution"
    SYNTHESIS = "synthesis"
    VERIFICATION = "verification"


class GraphPhaseStatus(StrEnum):
    STARTED = "started"
    COMPLETED = "completed"
    FAILED = "failed"


class GraphRunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ProviderClientProtocol(Protocol):
    enabled: bool

    async def prewarm_transport(self) -> None: ...

    async def close(self) -> None: ...

    async def create(self, **kwargs: Any) -> Any: ...


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    supports_request_metadata: bool
    supports_reasoning_encryption: bool
    supports_non_streaming: bool
    supports_tool_resumption: bool


@dataclass(frozen=True, slots=True)
class ResolvedProvider:
    name: ProviderName
    model: str
    client: ProviderClientProtocol
    capabilities: ProviderCapabilities

    @property
    def enabled(self) -> bool:
        return bool(self.client.enabled)


@dataclass(frozen=True, slots=True)
class GraphRunRequest:
    run_id: str
    query: str
    provider: ProviderName
    provider_model: str | None = None
    thread_id: str | None = None
    assistant_id: str | None = None
    graph_name: str = "vestry_langgraph"
    metadata: Mapping[str, JsonValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "run_id",
            normalize_required_identifier(self.run_id, field_name="run_id"),
        )
        if not self.query.strip():
            raise ValueError("GraphRunRequest.query must not be blank")
        object.__setattr__(
            self,
            "graph_name",
            normalize_required_identifier(self.graph_name, field_name="graph_name"),
        )
        object.__setattr__(
            self, "thread_id", normalize_optional_identifier(self.thread_id)
        )
        object.__setattr__(
            self,
            "assistant_id",
            normalize_optional_identifier(self.assistant_id),
        )
        object.__setattr__(self, "provider", self._coerce_provider(self.provider))
        object.__setattr__(
            self,
            "provider_model",
            normalize_optional_model(self.provider_model),
        )
        object.__setattr__(self, "metadata", freeze_json_object(self.metadata))

    @staticmethod
    def _coerce_provider(provider: ProviderName | str) -> ProviderName:
        if isinstance(provider, ProviderName):
            return provider
        if isinstance(provider, str):
            normalized = provider.strip().lower()
            for candidate in ProviderName:
                if normalized == candidate.value:
                    return candidate
        supported = ", ".join(candidate.value for candidate in ProviderName)
        raise ValueError(
            f"Unsupported provider {provider!r}. Supported providers: {supported}"
        )


@dataclass(frozen=True, slots=True)
class GraphRunResult:
    request: GraphRunRequest
    provider: ResolvedProvider | None
    status: GraphRunStatus
    phase_history: tuple[GraphPhase, ...]
    events: tuple[RuntimeStreamEvent, ...]
    context: Mapping[str, JsonValue]
    current_phase: GraphPhase | None = None
    output: RunOutput | None = None
    error: RunError | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "phase_history", _coerce_tuple(self.phase_history))
        object.__setattr__(self, "events", _coerce_tuple(self.events))
        object.__setattr__(self, "context", freeze_json_object(self.context))


@dataclass(frozen=True, slots=True)
class RetrievalRecord:
    source: RetrievalSourceKind
    query: str
    items: tuple[RetrievalItem, ...] = ()
    duration_ms: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "items", _coerce_tuple(self.items))


@dataclass(frozen=True, slots=True)
class ToolCallRecord:
    call_id: str
    tool_name: str
    item_id: str | None = None
    output_index: int | None = None
    provider_turn: int | None = None
    arguments: Mapping[str, JsonValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "arguments", freeze_json_object(self.arguments))


@dataclass(frozen=True, slots=True)
class ToolResultRecord:
    call_id: str
    tool_name: str
    status: Literal["success", "error"]
    item_id: str | None = None
    output_index: int | None = None
    provider_turn: int | None = None
    summary: str | None = None
    output: JsonValue | None = None
    artifacts: tuple[ArtifactPayload, ...] = ()
    duration_ms: int | None = None

    def __post_init__(self) -> None:
        if self.output is not None:
            object.__setattr__(self, "output", freeze_json_value(self.output))
        object.__setattr__(self, "artifacts", _coerce_tuple(self.artifacts))


@dataclass(frozen=True, slots=True)
class VerificationRecord:
    status: Literal["passed", "flagged", "failed"]
    summary: str
    graph_hash: str
    verifier: str = "guardian"
    issues: tuple[AttributionIssue, ...] = ()
    checked_claim_count: int = 0
    checked_mention_count: int = 0
    checked_formula_count: int = 0
    checked_citation_group_count: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "issues", _coerce_tuple(self.issues))


@dataclass(frozen=True, slots=True)
class GraphNodeContext:
    request: GraphRunRequest
    provider: ResolvedProvider
    phase: GraphPhase
    status: GraphRunStatus
    current_phase: GraphPhase | None
    phase_history: tuple[GraphPhase, ...]
    events: tuple[RuntimeStreamEvent, ...]
    context: Mapping[str, JsonValue]
    provenance: tuple[ProvenanceRecord, ...]
    artifacts: tuple[ArtifactPayload, ...]
    draft_markdown: str | None
    draft_visibility: Literal["user", "transient"]
    attribution_snapshot: AttributionRunSnapshot | None
    attributed_answer: AttributedAnswer | None
    usage: TokenUsage | None
    output: RunOutput | None
    error: RunError | None
    rollout_response_items: tuple[Mapping[str, JsonValue], ...] = ()
    final_response_identity: Mapping[str, JsonValue] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "phase_history", _coerce_tuple(self.phase_history))
        object.__setattr__(self, "events", _coerce_tuple(self.events))
        object.__setattr__(self, "provenance", _coerce_tuple(self.provenance))
        object.__setattr__(self, "artifacts", _coerce_tuple(self.artifacts))
        object.__setattr__(self, "context", freeze_json_object(self.context))
        object.__setattr__(
            self,
            "rollout_response_items",
            tuple(freeze_json_object(item) for item in self.rollout_response_items),
        )
        if self.final_response_identity is not None:
            object.__setattr__(
                self,
                "final_response_identity",
                freeze_json_object(self.final_response_identity),
            )


@dataclass(frozen=True, slots=True)
class GraphNodeResult:
    message: str | None = None
    state_updates: Mapping[str, JsonValue] = field(default_factory=dict)
    retrievals: tuple[RetrievalRecord, ...] = ()
    tool_calls: tuple[ToolCallRecord, ...] = ()
    tool_results: tuple[ToolResultRecord, ...] = ()
    verification: VerificationRecord | None = None
    provenance: tuple[ProvenanceRecord, ...] = ()
    artifacts: tuple[ArtifactPayload, ...] = ()
    draft_markdown: str | None = None
    draft_visibility: Literal["user", "transient"] | None = None
    attribution_snapshot: AttributionRunSnapshot | None = None
    attributed_answer: AttributedAnswer | None = None
    usage: TokenUsage | None = None
    duration_ms: int | None = None
    rollout_response_items: tuple[Mapping[str, JsonValue], ...] | None = None
    final_response_identity: Mapping[str, JsonValue] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "state_updates", freeze_json_object(self.state_updates)
        )
        object.__setattr__(self, "retrievals", tuple(self.retrievals))
        object.__setattr__(self, "tool_calls", tuple(self.tool_calls))
        object.__setattr__(self, "tool_results", tuple(self.tool_results))
        object.__setattr__(self, "provenance", tuple(self.provenance))
        object.__setattr__(self, "artifacts", tuple(self.artifacts))
        if self.rollout_response_items is not None:
            object.__setattr__(
                self,
                "rollout_response_items",
                tuple(freeze_json_object(item) for item in self.rollout_response_items),
            )
        if self.final_response_identity is not None:
            object.__setattr__(
                self,
                "final_response_identity",
                freeze_json_object(self.final_response_identity),
            )


class GraphNodeService(Protocol):
    async def __call__(self, context: GraphNodeContext) -> GraphNodeResult: ...


__all__ = [
    "GraphNodeContext",
    "GraphNodeResult",
    "GraphNodeService",
    "GraphPhase",
    "GraphPhaseStatus",
    "GraphRunRequest",
    "GraphRunResult",
    "GraphRunStatus",
    "ProviderCapabilities",
    "ProviderClientProtocol",
    "ProviderName",
    "ResolvedProvider",
    "RetrievalRecord",
    "ToolCallRecord",
    "ToolResultRecord",
    "VerificationRecord",
    "freeze_json_object",
    "freeze_json_value",
    "normalize_optional_model",
    "thaw_json_object",
    "thaw_json_value",
]
