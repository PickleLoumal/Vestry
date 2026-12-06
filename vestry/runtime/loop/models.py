from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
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
    from vestry.memories.citations import MemoryCitation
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
    proposal_group_id: str | None = None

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
    ordinal: int | None = None
    item_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "input",
            tuple(freeze_json_object(item) for item in self.input),
        )


class PendingTurnInputSource(Protocol):
    async def __call__(self) -> tuple[PendingTurnInput, ...]: ...


@dataclass(slots=True)
class SignalledPendingTurnInputSource:
    """Notify sampling from the existing durable queue, independently of Stop."""

    drain: Callable[[], Awaitable[tuple[PendingTurnInput, ...]]]
    activity: asyncio.Event

    async def __call__(self) -> tuple[PendingTurnInput, ...]:
        # Clear before reading: arrivals during the read retain their wake-up.
        self.activity.clear()
        return await self.drain()

    async def wait_for_input(self) -> None:
        await self.activity.wait()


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
    tool_runtime_state: Mapping[str, JsonValue] | None = None
    rollout_response_items: tuple[Mapping[str, JsonValue], ...] = ()
    final_response_identity: FinalResponseIdentity | None = None
    pending_input_source: PendingTurnInputSource | None = None
    start_evidence_checking: Callable[[], None] | None = None

    def __post_init__(self) -> None:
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
    """A suggested next message; the wire kind does not require question syntax."""

    kind: Literal["question"]
    label: str = Field(
        min_length=1,
        max_length=240,
        description="The concise next message shown to the user, in their own voice.",
    )
    prompt: str = Field(
        min_length=1,
        max_length=4000,
        description=(
            "Copy label exactly. The displayed suggestion is the user's next "
            "message; do not expand or rewrite it."
        ),
    )


class ModelAnswer(BaseModel):
    """The native structured response, before deterministic answer compilation."""

    model_config = ConfigDict(extra="forbid")
    markdown: str = Field(
        description=(
            "Complete user-facing Markdown answer, with evidence links, card "
            "references and memory citations. Place a retrieved page link or its citation "
            "at the supported clause for web claims. Compose this field first."
        )
    )
    suggested_actions: list[FollowUpQuestion] = Field(
        max_length=3,
        description=(
            "Compose related follow-ups after the complete markdown answer. "
            "Their purpose is continued discovery: a satisfactory answer can "
            "open further questions, not just end the conversation. Suggest up "
            "to three distinct next messages using the user's request, the "
            "answer, earlier exchanges and the evidence already available. "
            "Help the user deepen their understanding, clarify an earlier "
            "point, develop an idea further or discover a relevant new angle "
            "they may not have thought to ask about. Follow-ups need not be "
            "limited to unresolved findings or pending decisions. They can "
            "build on a completed explanation or result. "
            "Write each as a concise, natural message from the user to the "
            "assistant in the user's language and tone, respecting their "
            "latest corrections and constraints. A question or a direct request "
            "is appropriate. The next turn continues this conversation, so "
            "there is no need to repeat the background. "
            "For example, an explanation of a mathematical problem can lead "
            "to asking for another solution method, a graph or an exam "
            "application. An explanation of how an answer engine differs from "
            "a search engine can lead to comparing their suitability for "
            "everyday searches. These illustrate related exploration, not "
            "required categories or templates to insert into other topics. "
            "Choose distinct, useful continuations rather than re-asking "
            "answered questions or repeating completed work. Do not invent "
            "user facts, preferences or answers to clarification questions. "
            "Order by usefulness, strongest first. Suggestions are displayed "
            "separately from the answer and only become a new user message "
            "when selected."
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

    @property
    def proposal_group_ids(self) -> tuple[str, ...]:
        return tuple(
            result.proposal_group_id
            for result in self.tool_results
            if result.proposal_group_id is not None
        )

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
    record_memory_usage: Callable[[str, MemoryCitation], Awaitable[None]] | None = None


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
