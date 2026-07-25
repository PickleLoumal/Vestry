"""WebSocket SQ/EQ op + event schemas (VES-168).

The chat runtime moves from HTTP/SSE to a single WebSocket per client. The
client sends typed *ops* (the submission queue / SQ) and receives *server
messages* (the event queue / EQ). Runtime events are wrapped in a thin
envelope carrying the session-monotonic ``seq`` cursor so a reconnecting
client can resume with ``after_seq``.

Only client ops are validated as pydantic models here (untrusted input).
Server messages are emitted as plain dicts by the session actor / endpoint
and documented by :class:`ServerMessageType` for the frontend contract.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from vestry.presentation.schemas.agents import ChatMention

_OP_CONFIG = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)


class SubscribeOp(BaseModel):
    """First op on a connection: replay from ``after_seq`` then live-tail."""

    model_config = _OP_CONFIG
    op: Literal["subscribe"] = "subscribe"
    session_id: str = Field(min_length=1)
    after_seq: int = Field(default=0, ge=0)
    access_token: str | None = Field(default=None, min_length=1, max_length=8192)
    # Unknown names are intentionally accepted and ignored by older servers;
    # capability negotiation must be forward-compatible within ``vestry.v1``.
    capabilities: tuple[
        Annotated[str, Field(min_length=1, max_length=64)], ...
    ] = Field(
        default_factory=tuple,
        max_length=16,
    )


class UserTurnOpModel(BaseModel):
    """Start a new turn (or an edit/regenerate branch) in the session."""

    model_config = _OP_CONFIG
    op: Literal["user_turn"] = "user_turn"
    query: str = Field(min_length=1, max_length=20000)
    model_profile_id: str = Field(min_length=1, max_length=128)
    current_route: str | None = Field(default=None, max_length=512)
    active_ledger_id: str | None = Field(default=None, max_length=128)
    enable_web_search: bool = False
    mentions: list[ChatMention] = Field(default_factory=list, max_length=20)
    expected_active_tip_interaction_id: str | None = Field(default=None, max_length=128)
    mode: Literal["new", "edit", "regenerate"] = "new"
    interaction_id: str | None = Field(default=None, max_length=128)
    client_turn_id: str | None = Field(default=None, min_length=1, max_length=128)
    client_sent_at_ms: int | None = Field(default=None, ge=0)

    @field_validator("model_profile_id")
    @classmethod
    def validate_model_profile_id(cls, value: str) -> str:
        from vestry.orchestrator.chat_model_modes import chat_model_mode_ids

        if value not in chat_model_mode_ids():
            raise ValueError("Unknown chat model profile")
        return value


class InterruptOpModel(BaseModel):
    """Cancel the active turn (replaces the SSE unmount-abort / stop key)."""

    model_config = _OP_CONFIG
    op: Literal["interrupt"] = "interrupt"


class LatencyObservationOpModel(BaseModel):
    """A browser-clock duration observed after React committed visible text."""

    model_config = _OP_CONFIG
    op: Literal["latency_observation"] = "latency_observation"
    run_id: str = Field(min_length=1, max_length=128)
    client_turn_id: str = Field(min_length=1, max_length=128)
    milestone: Literal["browser_first_preview_paint"]
    elapsed_ms: float = Field(ge=0, le=30 * 60 * 1000)


class ToolPermissionOpModel(BaseModel):
    """Resolve a pending tool-permission request for the live turn (B4)."""

    model_config = _OP_CONFIG
    op: Literal["tool_permission"] = "tool_permission"
    call_id: str = Field(min_length=1)
    approved: bool
    answers: dict[str, str] | None = None


class ProposalDecisionOpModel(BaseModel):
    """Approve/reject a ledger proposal via the actor's legacy proposal-id alias."""

    model_config = _OP_CONFIG
    op: Literal["approve", "reject"]
    proposal_id: str = Field(min_length=1)


ClientOp = Annotated[
    SubscribeOp
    | UserTurnOpModel
    | LatencyObservationOpModel
    | InterruptOpModel
    | ToolPermissionOpModel
    | ProposalDecisionOpModel,
    Field(discriminator="op"),
]

CLIENT_OP_ADAPTER: TypeAdapter[ClientOp] = TypeAdapter(ClientOp)


# Server → client message ``type`` values (emitted as plain JSON dicts):
#   - "event":             {type, seq, data}  runtime event envelope
#   - "replay_complete":   {type, seq, transcript_source}  end of backfill;
#                          transcript_source ∈ {"events","legacy"} selects the
#                          event-sourced vs REST `/history` rendering path.
#   - "session_state":     {type, session_id, active_tip_interaction_id,
#                          feedback_votes, interactions}  mutable sidecar
#                          (votes + hydrated proposal status) sent right after
#                          replay_complete.
#   - "proposal_decision": {type, proposal_id, status, proposal?, detail?}
#   - "error":             {type, detail}     op validation / auth failure
ServerMessageType = Literal[
    "event",
    "replay_complete",
    "session_state",
    "proposal_decision",
    "error",
]


__all__ = [
    "CLIENT_OP_ADAPTER",
    "ClientOp",
    "InterruptOpModel",
    "LatencyObservationOpModel",
    "ProposalDecisionOpModel",
    "ServerMessageType",
    "SubscribeOp",
    "ToolPermissionOpModel",
    "UserTurnOpModel",
]
