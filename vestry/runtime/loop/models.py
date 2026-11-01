from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from vestry.attribution.contracts import (
    AttributedAnswer,
    AttributionIssue,
    AttributionRunSnapshot,
    SuggestedAction,
)
from vestry.automation.publication import (
    AutomationFinalizationDraft,
    AutomationPublication,
)
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.runtime.contracts import (
    ArtifactPayload,
    FinalResponseIdentity,
    JsonValue,
    RunError,
    RunOutput,
    RuntimeStreamEvent,
    TokenUsage,
)
from vestry.runtime.json_types import (
    freeze_json_object,
    freeze_json_value,
    thaw_json_object,
    thaw_json_value,
)
from vestry.runtime.providers.contracts import ProviderName, ResolvedProvider

if TYPE_CHECKING:
    from vestry.runtime.loop.event_stream import RunEventEmitter


def _as_tuple(value: object) -> tuple[Any, ...]:
    return tuple(value)  # type: ignore[arg-type]


def _required_identifier(value: str, *, field_name: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"TurnRequest.{field_name} must not be blank")
    return normalized


def _optional_identifier(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip() or None


def _optional_model(value: str | None) -> str | None:
    return _optional_identifier(value)


class TurnStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    INTERRUPTED = "interrupted"
    FAILED = "failed"


class TurnRoute(StrEnum):
    AGENTIC = "agentic"
    DIRECT = "direct"


class TurnExecutionKind(StrEnum):
    """Runtime-owned execution branch selected during turn admission."""

    CHAT = "chat"
    FINANCIAL_MISSION = "financial_mission"


@dataclass(frozen=True, slots=True)
class TurnRequest:
    """Immutable admission contract for one Vestry turn.

    The request deliberately contains no framework identity or mutable execution
    state.  Provider resolution, the event journal, retrieval state and approval
    waiters belong to the active turn, not to an opaque metadata reducer.
    """

    run_id: str
    query: str
    provider: ProviderName | str
    provider_model: str | None = None
    session_id: str | None = None
    assistant_id: str | None = None
    metadata: Mapping[str, JsonValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "run_id",
            _required_identifier(self.run_id, field_name="run_id"),
        )
        if self.query.strip() == "":
            raise ValueError("TurnRequest.query must not be blank")
        provider = self.provider
        if not isinstance(provider, ProviderName):
            try:
                provider = ProviderName(str(provider).strip().lower())
            except ValueError as exc:
                supported = ", ".join(candidate.value for candidate in ProviderName)
                raise ValueError(
                    f"Unsupported provider {self.provider!r}. "
                    f"Supported providers: {supported}"
                ) from exc
        object.__setattr__(self, "provider", provider)
        object.__setattr__(
            self,
            "provider_model",
            _optional_model(self.provider_model),
        )
        object.__setattr__(self, "session_id", _optional_identifier(self.session_id))
        object.__setattr__(
            self,
            "assistant_id",
            _optional_identifier(self.assistant_id),
        )
        object.__setattr__(self, "metadata", freeze_json_object(self.metadata))


@dataclass(frozen=True, slots=True)
class TurnOutcome:
    request: TurnRequest
    provider: ResolvedProvider | None
    status: TurnStatus
    events: tuple[RuntimeStreamEvent, ...]
    output: RunOutput | None = None
    error: RunError | None = None
    tool_runtime_state: Mapping[str, JsonValue] | None = None
    final_response_identity: FinalResponseIdentity | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "events", _as_tuple(self.events))
        if self.tool_runtime_state is not None:
            object.__setattr__(
                self,
                "tool_runtime_state",
                freeze_json_object(self.tool_runtime_state),
            )
        if self.status is TurnStatus.COMPLETED and self.output is None:
            raise ValueError("A completed turn requires RunOutput")
        if self.status is TurnStatus.COMPLETED and self.final_response_identity is None:
            raise ValueError("A completed turn requires FinalResponseIdentity")
        if self.status is TurnStatus.FAILED and self.error is None:
            raise ValueError("A failed turn requires RunError")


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
        object.__setattr__(self, "artifacts", _as_tuple(self.artifacts))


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
        object.__setattr__(self, "issues", _as_tuple(self.issues))


@dataclass(frozen=True, slots=True)
class PendingTurnInput:
    """One accepted steer message awaiting the next provider frontier."""

    client_user_message_id: str | None
    input: tuple[Mapping[str, JsonValue], ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "input",
            tuple(freeze_json_object(item) for item in self.input),
        )


class PendingTurnInputSource(Protocol):
    async def __call__(self) -> tuple[PendingTurnInput, ...]: ...


@dataclass(frozen=True, slots=True)
class TurnExecutionContext:
    """One immutable model/retrieval step view of the active turn.

    This mirrors Codex's step-context boundary: provider, retrieval, tools and
    prompt assembly observe the same request snapshot.  Streaming is an
    explicit Interface rather than ambient framework context.
    """

    request: TurnRequest
    provider: ResolvedProvider
    emitter: RunEventEmitter
    tool_pool_request: ToolPoolRequest
    route: TurnRoute = TurnRoute.AGENTIC
    execution_kind: TurnExecutionKind = TurnExecutionKind.CHAT
    recommended_skill_ids: tuple[str, ...] = ()
    tool_runtime_state: Mapping[str, JsonValue] | None = None
    rollout_response_items: tuple[Mapping[str, JsonValue], ...] = ()
    final_response_identity: FinalResponseIdentity | None = None
    pending_input_source: PendingTurnInputSource | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "recommended_skill_ids",
            tuple(dict.fromkeys(self.recommended_skill_ids)),
        )
        if self.tool_runtime_state is not None:
            object.__setattr__(
                self,
                "tool_runtime_state",
                freeze_json_object(self.tool_runtime_state),
            )
        object.__setattr__(
            self,
            "rollout_response_items",
            tuple(freeze_json_object(item) for item in self.rollout_response_items),
        )
        if self.final_response_identity is not None:
            object.__setattr__(
                self,
                "final_response_identity",
                FinalResponseIdentity.model_validate(
                    self.final_response_identity,
                    strict=True,
                ),
            )


class FollowUpQuestion(SuggestedAction):
    """New answers offer questions; persisted legacy tasks remain readable."""

    kind: Literal["question"]


class ModelAnswer(BaseModel):
    """The native structured response, before deterministic answer compilation."""

    model_config = ConfigDict(extra="forbid")
    markdown: str = Field(
        description=(
            "Write this field first, before suggested_actions. The complete "
            "user-facing answer in Markdown, including ordinary "
            "evidence references and any memory citation metadata. Keep clickable "
            "follow-up suggestions in suggested_actions, outside this field."
        )
    )
    suggested_actions: list[FollowUpQuestion] = Field(
        max_length=3,
        description=(
            "Compose this field last, after completing markdown. Select only "
            "follow-up QUESTIONS grounded in something genuinely worth exploring "
            "in that specific answer: an unresolved finding, a consequential "
            "uncertainty, a meaningful implication or a decision whose alternatives "
            "remain unexplored. A candidate is useful only if answering it adds "
            "understanding or changes a decision beyond the current answer. Do not "
            "turn every mentioned topic into a question or manufacture an issue "
            "just to suggest one. The maximum is a ceiling, never a target; return "
            "one question if only one is worthwhile, or an empty array if none is. "
            "Rank by value and remove overlapping or already answered questions. "
            "Use the user's language and perspective. The visible label must convey "
            "the actual question and enough context to understand why it matters. "
            "There is no length target: do not merely expand a short generic "
            "question with extra words. Prompt must express the same question, "
            "adding only necessary context for submission as the next message. "
            "Do not presume an unproven cause, user preference or unavailable data; "
            "do not offer task launchers, reports or dashboards. These are optional "
            "continuations, not authorization to execute. Do not call a tool to "
            "generate or execute them."
        ),
    )

    @classmethod
    def response_format(cls) -> dict[str, Any]:
        return {
            "format": {
                "type": "json_schema",
                "name": "vestry_answer",
                "strict": True,
                "schema": cls.model_json_schema(),
            }
        }


@dataclass(frozen=True, slots=True)
class AgentOutcome:
    draft_markdown: str
    draft_visibility: Literal["user", "transient"]
    attribution_snapshot: AttributionRunSnapshot
    final_response_identity: FinalResponseIdentity
    usage: TokenUsage | None = None
    tool_calls: tuple[ToolCallRecord, ...] = ()
    tool_results: tuple[ToolResultRecord, ...] = ()
    artifacts: tuple[ArtifactPayload, ...] = ()
    tool_runtime_state: Mapping[str, JsonValue] | None = None
    rollout_response_items: tuple[Mapping[str, JsonValue], ...] = ()
    automation_finalization: AutomationFinalizationDraft | None = None
    suggested_actions: tuple[SuggestedAction, ...] = ()

    def __post_init__(self) -> None:
        if not self.draft_markdown.strip():
            raise ValueError("AgentOutcome.draft_markdown must not be blank")
        object.__setattr__(self, "tool_calls", _as_tuple(self.tool_calls))
        object.__setattr__(self, "tool_results", _as_tuple(self.tool_results))
        object.__setattr__(self, "artifacts", _as_tuple(self.artifacts))
        if self.tool_runtime_state is not None:
            object.__setattr__(
                self,
                "tool_runtime_state",
                freeze_json_object(self.tool_runtime_state),
            )
        object.__setattr__(
            self,
            "rollout_response_items",
            tuple(freeze_json_object(item) for item in self.rollout_response_items),
        )
        object.__setattr__(
            self,
            "final_response_identity",
            FinalResponseIdentity.model_validate(
                self.final_response_identity,
                strict=True,
            ),
        )


@dataclass(frozen=True, slots=True)
class VerificationOutcome:
    answer: AttributedAnswer
    record: VerificationRecord
    publication: AutomationPublication | None = None


class TurnToolPoolService(Protocol):
    async def __call__(
        self, request: TurnRequest, provider: ResolvedProvider
    ) -> ToolPoolRequest: ...


class AgentTurnService(Protocol):
    async def __call__(self, context: TurnExecutionContext) -> AgentOutcome: ...


class AnswerVerificationService(Protocol):
    async def __call__(
        self,
        context: TurnExecutionContext,
        agent: AgentOutcome,
    ) -> VerificationOutcome: ...


@dataclass(frozen=True, slots=True)
class VestryLoopServices:
    tool_pool: TurnToolPoolService
    agent: AgentTurnService
    verification: AnswerVerificationService


__all__ = [
    "AgentOutcome",
    "AgentTurnService",
    "AnswerVerificationService",
    "PendingTurnInput",
    "PendingTurnInputSource",
    "ToolCallRecord",
    "ToolResultRecord",
    "TurnExecutionContext",
    "TurnOutcome",
    "TurnRequest",
    "TurnRoute",
    "TurnStatus",
    "VerificationOutcome",
    "VerificationRecord",
    "VestryLoopServices",
    "freeze_json_object",
    "freeze_json_value",
    "thaw_json_object",
    "thaw_json_value",
]
