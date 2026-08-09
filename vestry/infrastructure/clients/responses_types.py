from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

AssistantMessagePhase = Literal["commentary", "final_answer"] | None


@dataclass(frozen=True, slots=True)
class ResponseAssistantMessageStart:
    """A provider assistant-message output item entered the response stream."""

    item_id: str
    phase: AssistantMessagePhase
    output_index: int


@dataclass(frozen=True, slots=True)
class ResponseAssistantMessageDelta:
    """A text delta for one identified assistant-message output item."""

    item_id: str
    phase: AssistantMessagePhase
    text: str
    output_index: int


@dataclass(frozen=True, slots=True)
class ResponseAssistantMessageDone:
    """Authoritative terminal snapshot for an assistant-message output item."""

    item_id: str
    phase: AssistantMessagePhase
    text: str
    output_index: int


@dataclass(frozen=True, slots=True)
class ResponseTextDelta:
    text: str


@dataclass(frozen=True, slots=True)
class ResponseToolCall:
    call_id: str
    tool_name: str
    arguments: str
    item_id: str | None = None
    output_index: int | None = None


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
    # True only when ``usage`` came from an explicit provider response payload.
    # The safe default keeps legacy/test producers out of strict token
    # accounting instead of treating locally inferred zeroes as evidence.
    usage_reported: bool = False
    # Provider-reported total active context for this response. This is the
    # Codex-equivalent ``last_token_usage.total_tokens`` and is authoritative
    # when present; local items appended after the response are added later.
    active_context_tokens: int | None = None
    continuation_state: dict[str, object] | None = None
    cost_usd_ticks: int | None = None
    finish_reason: str | None = None


ResponseStreamEvent = (
    ResponseAssistantMessageStart
    | ResponseAssistantMessageDelta
    | ResponseAssistantMessageDone
    | ResponseTextDelta
    | ResponseToolCall
    | ResponseToolOutput
    | ResponseReasoningDelta
    | ResponseReasoningUpdate
    | ResponseCompleted
)
