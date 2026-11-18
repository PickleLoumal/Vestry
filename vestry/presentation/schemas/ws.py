"""Codex app-server shaped messages for the resident Chat WebSocket.

The transport intentionally follows Codex's JSON-RPC-like framing: requests
are ``{id, method, params}``, responses are ``{id, result}`` or
``{id, error}``, and notifications are ``{method, params}``.  Codex omits the
``jsonrpc`` member and so does Vestry.

Vestry-only transport services use a ``vestry/`` method namespace.  Turn and
item lifecycle methods retain the canonical Codex v2 names and payloads.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    TypeAdapter,
    model_validator,
)

from vestry.analysis_runtime.tabular import TableProfile

_WIRE_CONFIG = ConfigDict(strict=True, extra="forbid")
RequestId = StrictStr | StrictInt


class ByteRangeModel(BaseModel):
    model_config = _WIRE_CONFIG
    start: int = Field(ge=0)
    end: int = Field(ge=0)


class TextElementModel(BaseModel):
    model_config = _WIRE_CONFIG
    byte_range: ByteRangeModel = Field(alias="byteRange")
    placeholder: str | None = None


class TextUserInputModel(BaseModel):
    model_config = _WIRE_CONFIG
    type: Literal["text"] = "text"
    text: str
    text_elements: list[TextElementModel] = Field(
        default_factory=list,
        alias="textElements",
    )


class MentionUserInputModel(BaseModel):
    model_config = _WIRE_CONFIG
    type: Literal["mention"] = "mention"
    name: str
    path: str


class ChatAttachmentReferenceModel(BaseModel):
    """An immutable upload or published artifact in the authenticated Chat workspace."""

    model_config = _WIRE_CONFIG
    id: str = Field(
        min_length=1,
        max_length=96,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
    )
    name: str = Field(min_length=1, max_length=255)
    media_type: str = Field(alias="mediaType", min_length=1, max_length=255)
    source_id: str = Field(alias="sourceId", min_length=1, max_length=128)
    relative_path: str = Field(alias="relativePath", min_length=1)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    byte_length: int = Field(alias="byteLength", ge=0)
    content_href: str = Field(alias="contentHref", min_length=1, max_length=1024)
    table: TableProfile | None = None


class ImageUserInputModel(ChatAttachmentReferenceModel):
    """A host-workspace image reference for provider vision input."""

    type: Literal["image"] = "image"
    detail: Literal["auto", "low", "high", "original"] | None = None


class FileUserInputModel(ChatAttachmentReferenceModel):
    """A host-workspace file reference for analysis code."""

    type: Literal["file"] = "file"


UserInputModel = Annotated[
    TextUserInputModel
    | MentionUserInputModel
    | ImageUserInputModel
    | FileUserInputModel,
    Field(discriminator="type"),
]


class TurnStartParamsModel(BaseModel):
    """The Codex v2 turn/start subset Vestry executes completely."""

    model_config = _WIRE_CONFIG
    thread_id: str = Field(alias="threadId")
    client_user_message_id: str | None = Field(
        default=None,
        alias="clientUserMessageId",
    )
    input: list[UserInputModel]
    responsesapi_client_metadata: dict[str, str] | None = Field(
        default=None,
        alias="responsesapiClientMetadata",
    )
    model: str | None = None
    effort: str | None = None

    @model_validator(mode="after")
    def validate_model_override(self) -> TurnStartParamsModel:
        from vestry.orchestrator.chat_model_modes import resolve_chat_turn_model

        resolve_chat_turn_model(self.model, self.effort)
        return self


class TurnSteerParamsModel(BaseModel):
    model_config = _WIRE_CONFIG
    thread_id: str = Field(alias="threadId")
    client_user_message_id: str | None = Field(
        default=None,
        alias="clientUserMessageId",
    )
    input: list[UserInputModel]
    expected_turn_id: str = Field(alias="expectedTurnId")


class TurnInterruptParamsModel(BaseModel):
    model_config = _WIRE_CONFIG
    thread_id: str = Field(alias="threadId")
    turn_id: str = Field(alias="turnId")


class ThreadRevertParamsModel(BaseModel):
    model_config = _WIRE_CONFIG

    thread_id: str = Field(alias="threadId")
    before_turn_id: str = Field(alias="beforeTurnId", min_length=1)


class ThreadForkParamsModel(BaseModel):
    """The Codex v2 thread/fork subset Vestry executes completely."""

    model_config = _WIRE_CONFIG
    thread_id: str = Field(alias="threadId")
    last_turn_id: str | None = Field(default=None, alias="lastTurnId")
    before_turn_id: str | None = Field(default=None, alias="beforeTurnId")
    exclude_turns: bool = Field(default=False, alias="excludeTurns")
    attachment_source_ids: list[
        Annotated[str, Field(max_length=128, pattern=r"^attachment:.+$")]
    ] = Field(default_factory=list, alias="attachmentSourceIds")


class ThreadTurnsListParamsModel(BaseModel):
    model_config = _WIRE_CONFIG
    thread_id: str = Field(alias="threadId")
    before_sequence: int | None = Field(default=None, alias="beforeSequence", gt=0)
    limit: int = Field(default=25, ge=1, le=100)


class SubscribeParamsModel(BaseModel):
    """Vestry transport bootstrap; turn/item messages remain Codex-native."""

    model_config = _WIRE_CONFIG
    session_id: str = Field(alias="sessionId", min_length=1)
    after_seq: int = Field(default=0, alias="afterSeq", ge=0)
    access_token: str | None = Field(
        default=None,
        alias="accessToken",
        min_length=1,
        max_length=8192,
    )


class LatencyObservationParamsModel(BaseModel):
    model_config = _WIRE_CONFIG
    run_id: str = Field(alias="runId", min_length=1, max_length=128)
    client_turn_id: str = Field(alias="clientTurnId", min_length=1, max_length=128)
    milestone: Literal["browser_first_agent_message_paint"]
    elapsed_ms: float = Field(alias="elapsedMs", ge=0, le=30 * 60 * 1000)


class ToolPermissionParamsModel(BaseModel):
    model_config = _WIRE_CONFIG
    call_id: str = Field(alias="callId", min_length=1)
    approved: bool
    answers: dict[str, str] | None = None


class SubscribeRequestModel(BaseModel):
    model_config = _WIRE_CONFIG
    id: RequestId
    method: Literal["vestry/subscribe"] = "vestry/subscribe"
    params: SubscribeParamsModel


class TurnStartRequestModel(BaseModel):
    model_config = _WIRE_CONFIG
    id: RequestId
    method: Literal["turn/start"] = "turn/start"
    params: TurnStartParamsModel


class TurnSteerRequestModel(BaseModel):
    model_config = _WIRE_CONFIG
    id: RequestId
    method: Literal["turn/steer"] = "turn/steer"
    params: TurnSteerParamsModel


class TurnInterruptRequestModel(BaseModel):
    model_config = _WIRE_CONFIG
    id: RequestId
    method: Literal["turn/interrupt"] = "turn/interrupt"
    params: TurnInterruptParamsModel


class ThreadRevertRequestModel(BaseModel):
    model_config = _WIRE_CONFIG
    id: RequestId
    method: Literal["thread/revert"] = "thread/revert"
    params: ThreadRevertParamsModel


class ThreadForkRequestModel(BaseModel):
    model_config = _WIRE_CONFIG
    id: RequestId
    method: Literal["thread/fork"] = "thread/fork"
    params: ThreadForkParamsModel


class ThreadTurnsListRequestModel(BaseModel):
    model_config = _WIRE_CONFIG
    id: RequestId
    method: Literal["thread/turns/list"] = "thread/turns/list"
    params: ThreadTurnsListParamsModel


class LatencyObservationRequestModel(BaseModel):
    model_config = _WIRE_CONFIG
    id: RequestId
    method: Literal["vestry/latencyObservation"] = "vestry/latencyObservation"
    params: LatencyObservationParamsModel


class ToolPermissionRequestModel(BaseModel):
    model_config = _WIRE_CONFIG
    id: RequestId
    method: Literal["vestry/toolPermission/resolve"] = "vestry/toolPermission/resolve"
    params: ToolPermissionParamsModel


ClientRequest = Annotated[
    SubscribeRequestModel
    | TurnStartRequestModel
    | TurnSteerRequestModel
    | TurnInterruptRequestModel
    | ThreadRevertRequestModel
    | ThreadForkRequestModel
    | ThreadTurnsListRequestModel
    | LatencyObservationRequestModel
    | ToolPermissionRequestModel,
    Field(discriminator="method"),
]

CLIENT_MESSAGE_ADAPTER: TypeAdapter[ClientRequest] = TypeAdapter(ClientRequest)


__all__ = [
    "CLIENT_MESSAGE_ADAPTER",
    "ChatAttachmentReferenceModel",
    "ClientRequest",
    "FileUserInputModel",
    "ImageUserInputModel",
    "LatencyObservationRequestModel",
    "MentionUserInputModel",
    "SubscribeRequestModel",
    "TextUserInputModel",
    "ThreadForkRequestModel",
    "ThreadRevertRequestModel",
    "ThreadTurnsListRequestModel",
    "ToolPermissionRequestModel",
    "TurnInterruptRequestModel",
    "TurnStartRequestModel",
    "TurnSteerRequestModel",
    "UserInputModel",
]
