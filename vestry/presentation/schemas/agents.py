"""
Agent request/response schemas.

SDUI v3.0:
- ChatStreamRequest: Main request schema for SDUI endpoints
- IntentInfo: Routing details
- ExecutionMetadata: Pipeline execution metadata
- ChatStreamResponseV3: Structured multi-format output
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.attribution.tool_evidence import MaterializedToolEvidence


class ChatMention(BaseModel):
    """Structured entity mention carried alongside the user-visible query."""

    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)

    type: Literal["account"] = Field(..., description="Mentioned entity type.")
    id: str = Field(..., description="Stable entity identifier.", min_length=1, max_length=128)
    label_snapshot: str = Field(
        ...,
        description="Human label shown when the mention was inserted.",
        min_length=1,
        max_length=255,
    )
    account_type: str | None = Field(
        default=None,
        description="Snapshot of the ledger account type, when the mention is an account.",
        max_length=32,
    )
    currency_code: str | None = Field(
        default=None,
        description="Snapshot of the account currency, when available.",
        min_length=3,
        max_length=3,
    )
    card_network: str | None = Field(
        default=None,
        description="Snapshot of the account card network, when available.",
        max_length=32,
    )
    card_last4: str | None = Field(
        default=None,
        description="Snapshot of the account card last four digits, when available.",
        max_length=32,
    )


class ChatStreamRequest(BaseModel):
    """Request schema for SDUI chat streaming."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        str_strip_whitespace=True,
        json_schema_extra={
            "example": {
                "query": "How is my portfolio doing compared to inflation?",
                "session_id": "550e8400-e29b-41d4-a716-446655440000",
                "provider": "xai",
                "provider_model": "grok-4",
                "mentions": [
                    {
                        "type": "account",
                        "id": "11111111-1111-4111-8111-111111111111",
                        "label_snapshot": "HSBC One",
                        "account_type": "asset",
                        "currency_code": "HKD",
                    }
                ],
            }
        },
    )

    query: str = Field(
        ...,
        description="User's question or command",
        min_length=1,
        max_length=20000,
    )

    session_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Session identifier for conversation memory. Auto-generated if not provided.",
    )

    provider: Literal["xai", "gemini", "glm", "deepseek", "qwen"] | None = Field(
        default=None,
        description="LLM provider for Vestry Loop.",
    )

    provider_model: str | None = Field(
        default=None,
        description="Optional provider-native model override. When omitted, the backend resolves the default model for the selected provider.",
    )

    enable_web_search: bool = Field(
        default=False,
        description=(
            "Whether this request explicitly enables the provider-native web "
            "search tool. Defaults to false so browsing is user-controlled."
        ),
    )

    current_route: str | None = Field(
        default=None,
        description=(
            "Frontend route the user is on when this request was issued "
            "(e.g. `/budgets/2026-04`). Used by the runtime skill catalog to "
            "filter skills whose `paths` frontmatter does not match. "
            "Optional for backward compatibility."
        ),
        max_length=512,
    )

    active_ledger_id: str | None = Field(
        default=None,
        description=(
            "Identifier of the ledger the user is currently viewing. Used by "
            "the runtime skill catalog to gate skills whose `paths` "
            "frontmatter declares `ledger:<id>`. Optional."
        ),
        max_length=128,
    )

    expected_active_tip_interaction_id: str | None = Field(
        default=None,
        description="Client-visible active tip when the request started.",
        max_length=128,
    )

    mentions: list[ChatMention] = Field(
        default_factory=list,
        description="Structured entity mentions selected in the chat composer.",
        max_length=20,
    )

    @field_validator("provider_model", mode="before")
    @classmethod
    def _normalize_provider_model(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    @field_validator("current_route", "active_ledger_id", "expected_active_tip_interaction_id", mode="before")
    @classmethod
    def _normalize_optional_route_field(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value


class ChatBranchEditRequest(ChatStreamRequest):
    """Request schema for editing a previous user turn and branching from it."""

    session_id: str | None = Field(
        default=None,
        description="Ignored; the session id is carried in the route path.",
        exclude=True,
    )


class ChatBranchRegenerateRequest(BaseModel):
    """Request schema for regenerating a previous assistant turn."""

    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)

    provider: Literal["xai", "gemini", "glm", "deepseek", "qwen"] | None = Field(
        default=None,
        description="LLM provider for Vestry Loop.",
    )
    provider_model: str | None = Field(
        default=None,
        description="Optional provider-native model override.",
    )
    enable_web_search: bool = Field(
        default=False,
        description="Whether this request explicitly enables provider-native web search.",
    )
    current_route: str | None = Field(default=None, max_length=512)
    active_ledger_id: str | None = Field(default=None, max_length=128)
    expected_active_tip_interaction_id: str | None = Field(
        default=None,
        description="Client-visible active tip when the branch action started.",
        max_length=128,
    )

    @field_validator("provider_model", "expected_active_tip_interaction_id", mode="before")
    @classmethod
    def _normalize_provider_model(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    @field_validator("current_route", "active_ledger_id", mode="before")
    @classmethod
    def _normalize_optional_route_field(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value


class IntentInfo(BaseModel):
    """Information about the detected intent."""

    model_config = ConfigDict(strict=True)

    code: str = Field(..., description="Intent code (e.g., 'rsu_vesting_strategy')")
    domain: str = Field(..., description="Intent domain (e.g., 'equity_comp')")
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Confidence score from semantic router",
    )


class ExecutionMetadata(BaseModel):
    """Metadata about the execution pipeline."""

    model_config = ConfigDict(strict=True)

    session_id: str | None = Field(default=None, description="Session identifier")
    execution_stages: list[str] = Field(
        default_factory=list,
        description="Ordered Vestry Loop stages that were executed",
    )
    status: str = Field(default="completed", description="Final execution status")
    total_duration_ms: int = Field(default=0, description="Total execution time in ms")
    errors: list[str] = Field(
        default_factory=list,
        description="Any errors encountered during execution",
    )


class ToolPermissionDecisionRequest(BaseModel):
    """Request schema for resolving a pending tool permission."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
    )

    session_id: str = Field(min_length=1)
    call_id: str = Field(min_length=1)
    approved: bool
    answers: dict[str, str] | None = Field(
        default=None,
        description=(
            "For ask_user_question only: map of stable question_id -> selected "
            "answer (legacy question-text keys remain accepted; multi-select uses "
            "comma-separated labels). Ignored for other tools."
        ),
    )


class ToolPermissionDecisionResponse(BaseModel):
    """Acknowledgement for non-streaming tool permission resolution."""

    model_config = ConfigDict(strict=True)

    status: Literal[
        "live_waiter_notified",
        "continuation_required",
        "continuation_already_claimed",
    ]
    session_id: str
    call_id: str


class ToolResultMetadata(BaseModel):
    """Result handling metadata for one runtime tool."""

    model_config = ConfigDict(strict=True)

    output_schema: dict[str, Any] | None = None
    max_result_chars: int
    persist_above_chars: int | None = None
    never_persist: bool
    reference_kind: Literal["json_ref", "text_ref"]
    fetch_tool_name: str | None = None
    emits_evidence: bool
    evidence_source_override: Literal[
        "quant",
        "calc",
        "scout",
        "ledger",
        "web",
        "user",
    ] | None = None
    default_summary: str


class ToolCatalogItem(BaseModel):
    """API-safe catalog projection of a registered runtime tool."""

    model_config = ConfigDict(strict=True)

    name: str
    aliases: list[str] = Field(default_factory=list)
    description: str
    input_schema: dict[str, Any] = Field(default_factory=dict)
    group: str
    user_facing_name: str
    capability_kind: Literal["skill", "read", "search", "command", "analysis", "action"]
    interaction_kind: Literal["none", "question", "permission", "proposal"]
    activity_surface: Literal["work", "interaction", "answer_body"]
    result_surface: Literal["work", "interaction", "answer_body"]
    collapse_kind: str
    result_kind: str
    is_native: bool
    is_read_only: bool
    is_destructive: bool
    requires_user_interaction: bool
    tool_ref: str
    namespace: str
    contract_version: str
    schema_digest: str
    exposure: Literal["direct", "searchable", "internal"]
    readiness: Literal["ready", "partial", "unavailable"]
    is_executable: bool
    disabled_reason: str | None = None
    result_metadata: ToolResultMetadata


class ToolCatalogResponse(BaseModel):
    """Tool playground catalog response."""

    model_config = ConfigDict(strict=True)

    items: list[ToolCatalogItem]


class ToolExecuteRequest(BaseModel):
    """Request schema for POST /agents/tools/execute."""

    model_config = ConfigDict(strict=True, extra="forbid")

    tool_name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    projection: Literal["analysis", "evidence_only", "full"] = "analysis"
    attribution_token: str | None = Field(
        default=None,
        description=(
            "Signed token returned by the previous playground call when several "
            "tools must share one verifiable formula chain."
        ),
    )


class ToolExecuteResponse(BaseModel):
    """Read-only tool playground execution response."""

    model_config = ConfigDict(strict=True)

    tool_name: str
    run_id: str = Field(min_length=1)
    call_id: str = Field(min_length=1)
    status: Literal["success", "error"]
    duration_ms: int = Field(ge=0)
    summary: str
    output: Any = None
    display: dict[str, Any] | None = None
    evidence: list[MaterializedToolEvidence] = Field(default_factory=list)
    attribution_token: str = Field(min_length=1)


class InteractionFeedbackRequest(BaseModel):
    """Request body for per-assistant-turn thumbs feedback."""

    model_config = ConfigDict(strict=True, extra="forbid")

    vote: Literal[1, -1] | None = Field(
        default=None,
        description=(
            "Current feedback vote for the assistant turn: "
            "1=up, -1=down, null=clear."
        ),
    )


class InteractionFeedbackResponse(BaseModel):
    """Persisted feedback state for one interaction."""

    model_config = ConfigDict(strict=True)

    interaction_id: str
    session_id: str
    feedback_vote: Literal[1, -1] | None


class ProposalApproveAllRequest(BaseModel):
    """Request body for batch-approving all pending rows in a proposal group."""

    model_config = ConfigDict(strict=True, extra="forbid")

    expected_version: int


class ProposalApproveItemRequest(BaseModel):
    """Request body for approving one proposal group row."""

    model_config = ConfigDict(strict=True, extra="forbid")

    expected_version: int
    patch: dict[str, Any] = Field(default_factory=dict)
    supersede_pending_siblings: bool = False


class ProposalRejectItemRequest(BaseModel):
    """Request body for rejecting one proposal group row."""

    model_config = ConfigDict(strict=True, extra="forbid")

    expected_version: int


class ProposalEditItemRequest(BaseModel):
    """Row edit request: patches bookkeeping fields into a new revision."""

    model_config = ConfigDict(strict=True, extra="forbid")

    expected_version: int
    patch: dict[str, Any] = Field(default_factory=dict)


class ProposalGroupResponse(BaseModel):
    """API projection of grouped proposal state."""

    model_config = ConfigDict(strict=True)

    proposal_group: dict[str, Any]


class ProviderSelectionRequest(BaseModel):
    """Request body for POST /agents/provider."""

    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)

    provider: Literal["xai", "gemini", "glm", "deepseek", "qwen"] | None = None
    provider_model: str | None = None

    @field_validator("provider_model", mode="before")
    @classmethod
    def _normalize_provider_model(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value


class ProviderSelectionResponse(BaseModel):
    """Resolved provider selection for Vestry Loop."""

    model_config = ConfigDict(strict=True)

    provider: Literal["xai", "gemini", "glm", "deepseek", "qwen"]
    provider_model: str
    status: Literal["ok"] = "ok"


class ChatStreamResponseV3(BaseModel):
    """
    Response schema for chat streaming v3.0.

    Supports multiple output formats:
    - tactical_action: RSU, TLH, rebalancing decisions
    - simulation_matrix: Buy vs Rent, FIRE planning
    - deep_context: Financial concept explanations
    - general_advice: Fallback for unmatched queries
    """

    model_config = ConfigDict(
        strict=True,
        json_schema_extra={
            "example": {
                "query": "Should I sell my RSUs?",
                "is_quick_reply": False,
                "response_type": "tactical_action",
                "intent": {
                    "code": "rsu_vesting_strategy",
                    "domain": "equity_comp",
                    "confidence": 0.92,
                },
                "result": {},
                "metadata": {
                    "execution_stages": [
                        "admission",
                        "retrieval",
                        "agent",
                        "verification",
                        "finalize",
                    ],
                    "status": "completed",
                    "total_duration_ms": 1500,
                },
            }
        },
    )

    query: str = Field(..., description="Original user query")
    is_quick_reply: bool = Field(
        default=False,
        description="Whether this was a quick reply (no full analysis)",
    )
    query_type: str | None = Field(
        default=None,
        description="Quick reply type if is_quick_reply=True",
    )
    response_type: str = Field(
        default="general_advice",
        description="Type of response format",
    )
    intent: IntentInfo | None = Field(
        default=None,
        description="Detected intent information",
    )
    result: dict[str, Any] = Field(
        default_factory=dict,
        description="Structured response matching response_type schema",
    )
    metadata: ExecutionMetadata | None = Field(
        default=None,
        description="Execution metadata",
    )
    execution_logs: list[dict[str, str]] = Field(
        default_factory=list,
        description="Execution logs for debugging",
    )


class SessionTitleLookupRequest(BaseModel):
    """Request body for POST /agents/session-titles."""

    model_config = ConfigDict(strict=True, extra="forbid")

    session_ids: list[str] = Field(..., max_length=2000)


class SessionTitleStatus(BaseModel):
    """Title generation metadata for a chat session."""

    model_config = ConfigDict(strict=True)

    title_status: Literal["pending", "ready", "failed"]
    title_source: Literal["auto", "fallback", "manual"]
    title_error: str | None = None
    title_updated_at: str | None = None


class SessionTitleLookupResponse(BaseModel):
    """Custom titles keyed by session_id."""

    model_config = ConfigDict(strict=True)

    titles: dict[str, str] = Field(default_factory=dict)
    statuses: dict[str, SessionTitleStatus] = Field(default_factory=dict)


class SessionSummary(BaseModel):
    """One row for the chat history session list."""

    model_config = ConfigDict(strict=True)

    session_id: str
    title: str | None = None
    title_status: Literal["pending", "ready", "failed"] = "ready"
    title_source: Literal["auto", "fallback", "manual"] = "fallback"
    title_error: str | None = None
    title_updated_at: str | None = None
    last_activity_at: str | None = None
    proposal_kinds: list[str] = Field(default_factory=list)
    needs_input: bool = False
    source_kind: Literal["automation"] | None = None
    automation_id: str | None = None
    automation_name: str | None = None
    automation_run_id: str | None = None
    automation_attempt_id: str | None = None
    is_processing: bool = False
    automation_deleted: bool = False
    is_unread: bool = False
    is_pinned: bool = False
    archived_at: str | None = None


class SessionReadStateUpdate(BaseModel):
    """Advance a session's read cursor through an already-rendered event."""

    model_config = ConfigDict(strict=True, extra="forbid")

    through_global_seq: int | None = Field(default=None, ge=0)


class SessionReadStateResponse(BaseModel):
    """Durable read state for one event-sourced session."""

    model_config = ConfigDict(strict=True)

    session_id: str
    last_read_global_seq: int = Field(..., ge=0)
    latest_attention_global_seq: int = Field(..., ge=0)
    is_unread: bool


class AccountingJobKindSummaryResponse(BaseModel):
    """Payload-free completion counts for one run-accounting job kind."""

    model_config = ConfigDict(strict=True, extra="forbid")

    expected_jobs: int = Field(..., ge=0)
    registered_jobs: int = Field(..., ge=0)
    terminal_jobs: int = Field(..., ge=0)
    failed_jobs: int = Field(..., ge=0)
    cancelled_jobs: int = Field(..., ge=0)


class RunAccountingBarrierResponse(BaseModel):
    """Owner-scoped post-terminal accounting and quiescence projection."""

    model_config = ConfigDict(strict=True, extra="forbid")

    contract_version: Literal["vestry.run-accounting-barrier.v1"]
    contract_fingerprint: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    run_id: str
    session_id: str
    terminal_event: Literal["run_completed", "run_failed"]
    sealed: bool
    quiescent: bool
    expected_jobs: int = Field(..., ge=0)
    registered_jobs: int = Field(..., ge=0)
    terminal_jobs: int = Field(..., ge=0)
    failed_jobs: int = Field(..., ge=0)
    cancelled_jobs: int = Field(..., ge=0)
    manifest_fingerprint: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    job_kind_summaries: dict[str, AccountingJobKindSummaryResponse] = Field(
        default_factory=dict
    )
    updated_at: datetime


class SessionOrganizationUpdate(BaseModel):
    """Change the authenticated user's list organization for one session."""

    model_config = ConfigDict(strict=True, extra="forbid")

    is_pinned: bool | None = None
    is_archived: bool | None = None

    @model_validator(mode="after")
    def require_change(self) -> SessionOrganizationUpdate:
        if self.is_pinned is None and self.is_archived is None:
            raise ValueError("At least one organization field is required")
        return self


class SessionOrganizationResponse(BaseModel):
    """Persisted list organization for one owner-scoped session."""

    model_config = ConfigDict(strict=True)

    session_id: str
    is_pinned: bool
    is_archived: bool
    archived_at: datetime | None = None


class SessionTitleUpdate(BaseModel):
    """Request body for PATCH /agents/sessions/{session_id}."""

    model_config = ConfigDict(strict=True, extra="forbid")

    title: str = Field(..., min_length=1, max_length=200)


class SessionDeleteResponse(BaseModel):
    """Response for DELETE /agents/sessions/{session_id}."""

    model_config = ConfigDict(strict=True)

    deleted: int = Field(..., ge=0, description="Rows removed from rag_conversations")


# Rebuild models to ensure all forward references are resolved
ChatStreamRequest.model_rebuild()
InteractionFeedbackRequest.model_rebuild()
InteractionFeedbackResponse.model_rebuild()
