from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

AssistantMessagePhase = Literal["commentary", "final_answer"] | None


class UnexpectedAnswerToolCall(RuntimeError):
    """A provider requested an executable tool during text-only submission."""


def native_message_phase(value: object, *, status: object = None) -> AssistantMessagePhase:
    """Decode only an explicit phase carried by the provider."""
    if value == "commentary":
        return "commentary"
    # A provider may finish an in-progress answer candidate as commentary.
    # The runtime can stream its text while the semantic phase is pending.
    if value == "final_answer" and status != "in_progress":
        return "final_answer"
    return None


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


WebSearchActionKind = Literal["search", "open_page", "find_in_page", "other"]
WebSearchActivityStatus = Literal["started", "completed", "failed"]


@dataclass(frozen=True, slots=True)
class ResponseWebSearchSource:
    url: str
    title: str | None = None
    published_at: str | None = None
    source: str | None = None
    snippet: str | None = None


@dataclass(frozen=True, slots=True)
class ResponseWebSearchAction:
    """Provider-neutral description of one native web-search action."""

    kind: WebSearchActionKind
    query: str | None = None
    queries: tuple[str, ...] = ()
    url: str | None = None
    pattern: str | None = None


@dataclass(frozen=True, slots=True)
class ResponseWebSearchActivity:
    """One identified provider-native search lifecycle item.

    Adapters emit the same ``item_id`` for the initial and terminal snapshots.
    Providers that expose citations only at response completion may emit a
    terminal-only ``completed`` item through this same contract.
    """

    item_id: str
    status: WebSearchActivityStatus
    output_index: int | None = None
    action: ResponseWebSearchAction | None = None
    sources: tuple[ResponseWebSearchSource, ...] = ()
    error: str | None = None


def normalize_web_search_query(value: object) -> str | None:
    """Return one trimmed provider query, or ``None`` for unusable values."""

    if not isinstance(value, str):
        return None
    public_lines = [
        line.strip()
        for line in value.splitlines()
        if line.strip()
        and line.partition("=")[0].strip().lower()
        not in {"ws_call_id", "web_search_call_id"}
    ]
    normalized = "\n".join(public_lines).strip()
    return normalized or None


def merge_web_search_query(
    query_map: dict[str, None],
    value: object,
) -> bool:
    """Insert one normalized query into an ordered deduplication map."""

    query = normalize_web_search_query(value)
    if query is None or query in query_map:
        return False
    query_map[query] = None
    return True


def merge_web_search_source(
    source_map: dict[str, ResponseWebSearchSource],
    *,
    url: object,
    title: object = None,
    published_at: object = None,
    source: object = None,
    snippet: object = None,
) -> bool:
    """Insert one normalized web source into an ordered deduplication map."""

    if not isinstance(url, str) or not url.strip():
        return False
    normalized_url = url.strip()
    if not normalized_url.lower().startswith(("https://", "http://")):
        return False
    existing = source_map.get(normalized_url)
    normalized_title = (
        title.strip() if isinstance(title, str) and title.strip() else None
    )
    normalized_published_at = (
        published_at.strip()
        if isinstance(published_at, str) and published_at.strip()
        else None
    )
    normalized_source = (
        source.strip() if isinstance(source, str) and source.strip() else None
    )
    merged = ResponseWebSearchSource(
        url=normalized_url,
        title=normalized_title or (existing.title if existing is not None else None),
        published_at=normalized_published_at
        or (existing.published_at if existing is not None else None),
        snippet=snippet
        if isinstance(snippet, str) and snippet.strip()
        else existing.snippet
        if existing
        else None,
        source=normalized_source or (existing.source if existing is not None else None),
    )
    if existing == merged:
        return False
    source_map[normalized_url] = merged
    return True


def normalize_web_search_action(value: object) -> ResponseWebSearchAction | None:
    """Normalize a standard Responses ``web_search_call.action`` object."""

    if not isinstance(value, Mapping):
        return None
    raw_kind = value.get("type")
    kind: WebSearchActionKind = (
        raw_kind if raw_kind in {"search", "open_page", "find_in_page"} else "other"
    )
    query = value.get("query")
    raw_queries = value.get("queries")
    url = value.get("url")
    pattern = value.get("pattern")
    return ResponseWebSearchAction(
        kind=kind,
        query=normalize_web_search_query(query),
        queries=tuple(
            normalized
            for item in raw_queries
            if (normalized := normalize_web_search_query(item)) is not None
        )
        if isinstance(raw_queries, Sequence)
        and not isinstance(raw_queries, str | bytes)
        else (),
        url=url.strip() if isinstance(url, str) and url.strip() else None,
        pattern=(
            pattern.strip() if isinstance(pattern, str) and pattern.strip() else None
        ),
    )


def normalize_web_search_sources(
    value: object,
) -> tuple[ResponseWebSearchSource, ...]:
    """Normalize and item-locally deduplicate standard Responses sources."""

    if not isinstance(value, Mapping):
        return ()
    raw_sources = value.get("sources")
    if not isinstance(raw_sources, Sequence) or isinstance(raw_sources, str | bytes):
        return ()
    sources: dict[str, ResponseWebSearchSource] = {}
    for raw_source in raw_sources:
        if not isinstance(raw_source, Mapping):
            continue
        url = raw_source.get("url")
        if not isinstance(url, str) or not url.strip():
            continue
        title = raw_source.get("title")
        merge_web_search_source(
            sources,
            url=url,
            title=title,
            published_at=(
                raw_source.get("published_at")
                or raw_source.get("published_date")
                or raw_source.get("date")
            ),
            source=raw_source.get("source") or raw_source.get("site_name"),
            snippet=raw_source.get("snippet"),
        )
    return tuple(sources.values())


def response_web_search_activity_from_item(
    item: object,
    *,
    status: WebSearchActivityStatus,
    output_index: int | None,
) -> ResponseWebSearchActivity | None:
    """Build one normalized lifecycle snapshot from a Responses output item."""

    if not isinstance(item, Mapping) or item.get("type") != "web_search_call":
        return None
    item_id = item.get("id")
    if not isinstance(item_id, str) or not item_id:
        return None
    item_status = item.get("status")
    nonterminal_item_status = (
        status == "completed"
        and isinstance(item_status, str)
        and item_status != "completed"
    )
    normalized_status: WebSearchActivityStatus = (
        "failed"
        if status == "failed"
        or item_status in {"failed", "incomplete"}
        or nonterminal_item_status
        else status
    )
    action = item.get("action")
    error = item.get("error")
    if isinstance(error, Mapping):
        error = error.get("message") or error.get("reason")
    if not (isinstance(error, str) and error.strip()):
        incomplete_details = item.get("incomplete_details")
        if isinstance(incomplete_details, Mapping):
            error = incomplete_details.get("message") or incomplete_details.get(
                "reason"
            )
        elif isinstance(incomplete_details, str):
            error = incomplete_details
    if not (isinstance(error, str) and error.strip()):
        reason = item.get("reason")
        error = reason if isinstance(reason, str) else None
    if not (isinstance(error, str) and error.strip()) and normalized_status == "failed":
        error = "Web search did not complete."
    return ResponseWebSearchActivity(
        item_id=item_id,
        status=normalized_status,
        output_index=output_index,
        action=normalize_web_search_action(action),
        sources=normalize_web_search_sources(action)
        or normalize_web_search_sources({"sources": [item.get("page")]}),
        error=error.strip() if isinstance(error, str) and error.strip() else None,
    )


@dataclass(frozen=True, slots=True)
class ResponseReasoningDelta:
    text: str
    # Set only for a provider-designated displayable summary or thinking part.
    summary_index: int | None = None


@dataclass(frozen=True, slots=True)
class ResponseReasoningUpdate:
    reasoning_tokens: int


@dataclass(frozen=True, slots=True)
class ResponseCompleted:
    response_id: str
    usage: dict[str, int]
    # True only when ``usage`` came from an explicit provider response payload.
    # The safe default keeps synthetic test producers out of strict token
    # accounting instead of treating locally inferred zeroes as evidence.
    usage_reported: bool = False
    # Provider-reported total active context for this response. This is the
    # Codex-equivalent ``last_token_usage.total_tokens`` and is authoritative
    # when present; local items appended after the response are added later.
    active_context_tokens: int | None = None
    continuation_state: dict[str, object] | None = None
    cost_usd_ticks: int | None = None
    finish_reason: str | None = None
    # A terminal receipt can still represent an incomplete provider response.
    # Consumers must not promote output from an incomplete receipt to a
    # canonical answer or execute tool calls observed in that provider turn.
    # Keep this last so older positional producers retain their field mapping.
    terminal_status: Literal["completed", "incomplete"] = "completed"
    # Native output is distinct from the verified/public answer projection.
    # Keep opaque reasoning and provider item metadata for exact next-turn replay.
    provider_output: tuple[Mapping[str, object], ...] = ()
    # When the wire contract has a dedicated submission operation, only those
    # items may end the user turn. An empty set still commits ordinary work.
    submitted_answer_item_ids: frozenset[str] | None = None


_ERROR_FINISH_REASONS = frozenset(
    {
        "content_filter",
        "insufficient_system_resource",
        "sensitive",
        "network_error",
        "model_context_window_exceeded",
    }
)


def response_finish_status(
    finish_reason: str | None,
) -> Literal["completed", "truncated", "error", "cancelled"]:
    if finish_reason == "length":
        return "truncated"
    if finish_reason in _ERROR_FINISH_REASONS:
        return "error"
    return "completed"


def response_terminal_disposition(
    completed: ResponseCompleted,
) -> Literal["completed", "incomplete", "error"]:
    """Decide whether one provider receipt may commit turn effects."""

    finish_status = response_finish_status(completed.finish_reason)
    if finish_status == "error":
        return "error"
    if finish_status == "truncated":
        return "incomplete"
    return completed.terminal_status


ResponseStreamEvent = (
    ResponseAssistantMessageStart
    | ResponseAssistantMessageDelta
    | ResponseAssistantMessageDone
    | ResponseToolCall
    | ResponseToolOutput
    | ResponseReasoningDelta
    | ResponseReasoningUpdate
    | ResponseWebSearchActivity
    | ResponseCompleted
)
