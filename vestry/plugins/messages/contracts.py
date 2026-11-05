"""Messages' typed tool contracts, shared by the native registry and MCP adapter.

Names and response-local references follow the installed Messages MCP surface.
The implementation is independent; OpenAI binaries and assets are not bundled.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    @model_validator(mode="after")
    def omit_nulls(self):
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Omit optional arguments instead of passing null")
        return self


class DateRange(Input):
    from_: AwareDatetime | None = Field(default=None, alias="from")
    to: AwareDatetime | None = None

    @model_validator(mode="after")
    def ordered_dates(self):
        if self.from_ is not None and self.to is not None and self.from_ > self.to:
            raise ValueError("from must not be later than to")
        return self


NonemptyString = Annotated[str, Field(min_length=1)]


class FindChats(DateRange):
    exact_participants: bool = False
    limit: int = Field(default=20, ge=1, le=100)
    name: str | None = None
    participants: list[NonemptyString] | None = Field(default=None, max_length=20)
    unread_only: bool = False

    @model_validator(mode="after")
    def exact_scope(self):
        if self.exact_participants and not self.participants:
            raise ValueError("exact_participants requires at least one participant")
        return self


class ReadMessages(DateRange):
    chat_guid: str
    cursor: NonemptyString | None = None
    limit: int = Field(default=50, ge=1, le=100)
    unread_only: bool = False


class SearchMessages(DateRange):
    text: str = Field(min_length=1)
    chat_guids: list[NonemptyString] | None = Field(default=None, max_length=20)
    cursor: NonemptyString | None = None
    exact_participants: bool = False
    limit: int = Field(default=50, ge=1, le=100)
    participants: list[NonemptyString] | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def exact_scope(self):
        if self.exact_participants and not self.participants:
            raise ValueError("exact_participants requires at least one participant")
        return self


class CountMessageActivity(DateRange):
    breakdown: Literal["overall", "chat"] = "overall"
    chat_guids: list[NonemptyString] | None = Field(
        default=None, min_length=1, max_length=20
    )
    chat_limit: int = Field(default=20, ge=1, le=100)
    chat_type: Literal["direct", "group"] | None = None
    cursor: NonemptyString | None = None
    interval: Literal["total", "day", "week", "month", "year"] = "total"
    rank_by: Literal["total", "sent", "received"] = "total"

    @model_validator(mode="after")
    def cursor_scope(self):
        if self.cursor and self.breakdown != "chat":
            raise ValueError("cursor is only supported for chat breakdowns")
        return self


class ReadImage(Input):
    id: str


class SendMessage(Input):
    chat_guid: str | None = None
    recipients: list[NonemptyString] | None = Field(
        default=None, min_length=1, max_length=20
    )
    text: str | None = Field(default=None, min_length=1, max_length=10000)
    attachments: list[NonemptyString] | None = Field(
        default=None, min_length=1, max_length=10
    )

    @model_validator(mode="after")
    def payload(self):
        if ("chat_guid" in self.model_fields_set) == (
            "recipients" in self.model_fields_set
        ):
            raise ValueError("provide exactly one of chat_guid or recipients")
        if self.text is None and self.attachments is None:
            raise ValueError("provide text, attachments, or both")
        if self.attachments and any(
            not Path(value).is_absolute() for value in self.attachments
        ):
            raise ValueError("attachments must contain only absolute local file paths")
        return self


class Output(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Participant(Output):
    handle: str
    local_ref: str
    name: str | None = None
    service: str | None = None


class ChatSummary(Output):
    chat_guid: str
    display_name: str
    last_message_date: str
    participants: list[str]
    service: str
    unread_count: int | None = None


class ChatsResult(Output):
    chats: list[ChatSummary]
    has_more: bool
    participants: list[Participant]


class ChatReference(Output):
    chat_guid: str
    local_ref: str
    display_name: str | None = None


class Attachment(Output):
    id: str
    filename: str | None = None
    mime_type: str | None = None
    size_bytes: int | None = None


class Message(Output):
    chat: str
    date: str
    sender: str
    body: str | None = None
    attachments: list[Attachment] | None = None
    is_unread: bool | None = None


class MessagesResult(Output):
    chats: list[ChatReference]
    messages: list[Message]
    senders: list[Participant]
    next_cursor: NonemptyString | None = None
    permission_filtered: bool | None = None
    permission_filter_message: str | None = None


class Range(Output):
    from_: str = Field(alias="from")
    to: str


class BucketCounts(Output):
    total: list[int]
    sent: list[int]
    received: list[int]


class Activity(Output):
    total: int
    sent: int
    received: int
    counts_by_bucket: BucketCounts


class ChatActivity(Activity):
    chat_guid: str
    display_name: str
    participants: list[str]
    service: str
    type: Literal["direct", "group"]


class ActivityResultBase(Output):
    buckets: list[Range]
    interval: Literal["total", "day", "week", "month", "year"]
    matching_chat_count: int
    range: Range
    time_zone: str


class OverallActivityResult(ActivityResultBase):
    breakdown: Literal["overall"]
    overall_activity: Activity


class ChatActivityResult(ActivityResultBase):
    breakdown: Literal["chat"]
    chats: list[ChatActivity]
    participants: list[Participant]
    next_cursor: NonemptyString | None = None


class ImageReference(Output):
    source_id: str
    sha256: str
    byte_length: int
    media_type: str
    width: int | None = None
    height: int | None = None
    content_href: str | None = None


class ImageResult(Output):
    id: str
    image: ImageReference


class SendResult(Output):
    status: Literal["submitted"]
    sent: bool = True
    chat_guid: str | None = None
    recipients: list[str] | None = None
    text: str | None = None
    attachments: list[str] | None = None
    user_edited: bool = False


@dataclass(frozen=True)
class Capability:
    name: str
    input: type[Input]
    output: type[Output]
    write: bool = False

    @property
    def description(self) -> str:
        return REFERENCE_TOOLS[self.name]["description"]


CATALOG = (
    Capability("find_chats", FindChats, ChatsResult),
    Capability("read_messages", ReadMessages, MessagesResult),
    Capability("search_messages", SearchMessages, MessagesResult),
    Capability("count_message_activity", CountMessageActivity, OverallActivityResult),
    Capability("read_image", ReadImage, ImageResult),
    Capability("send_message", SendMessage, SendResult, True),
)
INPUTS = {tool.name: tool.input for tool in CATALOG}
OUTPUTS = {tool.name: tool.output for tool in CATALOG}


def validate_result(name: str, value: dict) -> dict:
    model = OUTPUTS[name]
    if name == "count_message_activity" and value.get("breakdown") == "chat":
        model = ChatActivityResult
    return model.model_validate(value).model_dump(
        mode="json", by_alias=True, exclude_none=True
    )


# Based on initialize/tools/list of the installed Messages 1.0.1001641,
# with date descriptions clarified to state its explicit-timezone requirement.
# Interface metadata only; no vendor executable, source or artwork is bundled.
REFERENCE_TOOLS = {
    tool["name"]: tool
    for tool in json.loads(Path(__file__).with_name("tool-schemas.json").read_text())
}


def normalize_arguments(name: str, arguments: dict) -> dict:
    # JSON-mode strict validation retains date parsing while rejecting coercion
    # of booleans, strings and numbers at the model/tool trust boundary.
    return (
        INPUTS[name]
        .model_validate_json(json.dumps(arguments))
        .model_dump(mode="json", by_alias=True, exclude_none=True, exclude_unset=True)
    )
