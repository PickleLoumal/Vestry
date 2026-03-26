from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ResponseTextDelta:
    text: str


@dataclass(frozen=True, slots=True)
class ResponseToolCall:
    call_id: str
    tool_name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class ResponseToolOutput:
    call_id: str
    output: str


@dataclass(frozen=True, slots=True)
class ResponseSource:
    url: str
    title: str | None = None
    source_type: str = "web"


@dataclass(frozen=True, slots=True)
class ResponseReasoningDelta:
    text: str


@dataclass(frozen=True, slots=True)
class ResponseReasoningUpdate:
    reasoning_tokens: int


@dataclass(frozen=True, slots=True)
class ResponseCompleted:
    response_id: str
    usage: dict[str, int]
    sources: list[ResponseSource]


ResponseStreamEvent = (
    ResponseTextDelta
    | ResponseToolCall
    | ResponseToolOutput
    | ResponseReasoningDelta
    | ResponseReasoningUpdate
    | ResponseCompleted
)
