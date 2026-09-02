"""Budget-driven context compaction for the framework-free Vestry loop."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from vestry.logging import get_logger
from vestry.runtime.loop.context_assembly import (
    ContextBudget,
    approximate_token_count,
)
from vestry.runtime.providers.contracts import ProviderModelInfo
from vestry.runtime.transcript_items import (
    ContextCheckpointItem,
    ModelResponseItem,
    is_contextual_user_message,
    response_item_from_message,
)

logger = get_logger(__name__)

_APPROX_BYTES_PER_TOKEN = 4
COMPACT_USER_MESSAGE_MAX_TOKENS = 20_000
SUMMARIZATION_PROMPT = (
    "You are performing a CONTEXT CHECKPOINT COMPACTION. Create a handoff "
    "summary for another LLM that will resume the task.\n\n"
    "Include:\n"
    "- Current progress and key decisions made\n"
    "- Important context, constraints, or user preferences\n"
    "- What remains to be done (clear next steps)\n"
    "- Any critical data, examples, or references needed to continue\n\n"
    "Be concise, structured, and focused on helping the next LLM seamlessly "
    "continue the work.\n"
)
SUMMARY_PREFIX = (
    "Another language model started to solve this problem and produced a summary "
    "of its thinking process. You also have access to the state of the tools that "
    "were used by that language model. Use this to build on the work that has "
    "already been done and avoid duplicating work. Here is the summary produced "
    "by the other language model, use the information in this summary to assist "
    "with your own analysis:"
)


class ContextCompactionLimitError(RuntimeError):
    """History could not be compacted safely after its trigger threshold."""


class AutoCompactTokenLimitScope(StrEnum):
    """Select which active-context region is charged to the soft limit."""

    TOTAL = "total"
    BODY_AFTER_PREFIX = "body_after_prefix"


@dataclass(frozen=True, slots=True)
class ContextCompactionPolicy:
    enabled: bool
    max_prompt_tokens: int
    compact_at_tokens: int
    retained_user_message_tokens: int
    reserved_output_tokens: int = 0


@dataclass(frozen=True, slots=True)
class ContextCompactionResult:
    messages: list[dict[str, Any]]
    input_budget: ContextBudget
    checkpoint: ContextCheckpointItem | None = None
    projection: CompactionInputProjection | None = None


@dataclass(frozen=True, slots=True)
class CompactionInputProjection:
    """Bounded provider input derived without mutating durable tool state."""

    messages: list[dict[str, Any]]
    input_budget: ContextBudget
    rewritten_tool_outputs: int = 0
    omitted_tool_output_bytes: int = 0
    removed_history_groups: int = 0


Summarizer = Callable[[list[dict[str, Any]]], Awaitable[str]]
CompactionStarted = Callable[[CompactionInputProjection], None]


def estimate_provider_input_budget(
    provider_input: Sequence[Mapping[str, Any]],
) -> ContextBudget:
    """Measure the full provider payload, including tool arguments and outputs."""

    return ContextBudget.capture(provider_input)


def normalize_codex_provider_history(
    messages: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Apply Codex's function-call pairing rules before a local compact request."""

    history = [dict(message) for message in messages]
    output_call_ids = {
        str(message["call_id"])
        for message in history
        if message.get("type") == "function_call_output"
        and isinstance(message.get("call_id"), str)
    }
    with_missing_outputs: list[dict[str, Any]] = []
    for message in history:
        with_missing_outputs.append(message)
        call_id = message.get("call_id")
        if (
            message.get("type") == "function_call"
            and isinstance(call_id, str)
            and call_id not in output_call_ids
        ):
            with_missing_outputs.append(
                {
                    "type": "function_call_output",
                    "call_id": call_id,
                    "output": "aborted",
                }
            )

    function_call_ids = {
        str(message["call_id"])
        for message in with_missing_outputs
        if message.get("type") == "function_call"
        and isinstance(message.get("call_id"), str)
    }
    return [
        message
        for message in with_missing_outputs
        if message.get("type") != "function_call_output"
        or message.get("call_id") in function_call_ids
    ]


def _serialized_tool_output(value: object) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def _compacted_tool_output(value: object) -> tuple[str, int]:
    serialized = _serialized_tool_output(value)
    encoded = serialized.encode("utf-8")
    return (
        "Full tool output omitted from this context-window compaction request. "
        "Canonical runtime state is unchanged.",
        len(encoded),
    )


def _history_item_groups(
    history: Sequence[Mapping[str, Any]],
) -> list[list[dict[str, Any]]]:
    """Keep one contiguous provider tool frontier atomic while trimming."""

    groups: list[list[dict[str, Any]]] = []
    index = 0
    while index < len(history):
        item = dict(history[index])
        if item.get("type") not in {"function_call", "function_call_output"}:
            groups.append([item])
            index += 1
            continue

        group: list[dict[str, Any]] = []
        while index < len(history) and history[index].get("type") in {
            "function_call",
            "function_call_output",
        }:
            group.append(dict(history[index]))
            index += 1
        groups.append(group)
    return groups


def prepare_compaction_input(
    messages: Sequence[Mapping[str, Any]],
    *,
    max_prompt_tokens: int,
    request_prefix: Sequence[Mapping[str, Any]] = (),
) -> CompactionInputProjection:
    """Fit one local compact request while keeping canonical state untouched.

    This ports Codex V2's request-only tool-output rewrite. Vestry's local
    summary path then removes oldest complete history groups only when the
    bounded compaction request still cannot fit.
    """

    hard_limit = max(0, int(max_prompt_tokens))
    prompt_item = {"role": "user", "content": SUMMARIZATION_PROMPT}
    prompt_budget = estimate_provider_input_budget([prompt_item])
    if hard_limit <= prompt_budget.estimated_tokens:
        raise ContextCompactionLimitError(
            "Compaction prompt cannot fit inside the current model context window"
        )

    projected = normalize_codex_provider_history(messages)
    prefix = [dict(item) for item in request_prefix]
    rewritten_outputs = 0
    omitted_bytes = 0

    def capture() -> ContextBudget:
        return estimate_provider_input_budget([*prefix, *projected, prompt_item])

    budget = capture()
    if budget.estimated_tokens >= hard_limit:
        for index in range(len(projected) - 1, -1, -1):
            item = projected[index]
            if item.get("type") != "function_call_output":
                continue
            replacement, original_bytes = _compacted_tool_output(item.get("output"))
            if len(replacement.encode("utf-8")) >= original_bytes:
                continue
            projected[index] = {**item, "output": replacement}
            rewritten_outputs += 1
            omitted_bytes += original_bytes - len(replacement.encode("utf-8"))
            budget = capture()
            if budget.estimated_tokens < hard_limit:
                break

    removed_groups = 0
    groups = _history_item_groups(projected)
    while budget.estimated_tokens >= hard_limit and len(groups) > 1:
        groups.pop(0)
        removed_groups += 1
        projected = [item for group in groups for item in group]
        budget = capture()

    if budget.estimated_tokens >= hard_limit:
        raise ContextCompactionLimitError(
            "Compaction history cannot fit inside the current model context window"
        )
    return CompactionInputProjection(
        messages=projected,
        input_budget=budget,
        rewritten_tool_outputs=rewritten_outputs,
        omitted_tool_output_bytes=omitted_bytes,
        removed_history_groups=removed_groups,
    )


def _summary_message(summary_text: str) -> str:
    return f"{SUMMARY_PREFIX}\n{summary_text}"


def _truncate_middle_with_token_budget(text: str, max_tokens: int) -> str:
    """Port Codex's UTF-8-safe middle truncation for retained messages.

    Source: local openai-codex@70b465323282e51b8843c6801b72359e6fa32e94
    ``codex-rs/utils/string/src/truncate.rs``.
    """

    if not text:
        return ""
    token_budget = max(0, int(max_tokens))
    max_bytes = token_budget * _APPROX_BYTES_PER_TOKEN
    total_bytes = len(text.encode("utf-8"))
    if token_budget > 0 and total_bytes <= max_bytes:
        return text
    if max_bytes == 0:
        removed_tokens = (
            total_bytes + _APPROX_BYTES_PER_TOKEN - 1
        ) // _APPROX_BYTES_PER_TOKEN
        return f"…{removed_tokens} tokens truncated…"

    left_budget = max_bytes // 2
    right_budget = max_bytes - left_budget
    prefix_chars: list[str] = []
    prefix_bytes = 0
    for char in text:
        char_bytes = len(char.encode("utf-8"))
        if prefix_bytes + char_bytes > left_budget:
            break
        prefix_chars.append(char)
        prefix_bytes += char_bytes

    suffix_chars: list[str] = []
    suffix_bytes = 0
    for char in reversed(text):
        char_bytes = len(char.encode("utf-8"))
        if suffix_bytes + char_bytes > right_budget:
            break
        suffix_chars.append(char)
        suffix_bytes += char_bytes
    suffix_chars.reverse()

    removed_tokens = (
        max(0, total_bytes - max_bytes) + _APPROX_BYTES_PER_TOKEN - 1
    ) // _APPROX_BYTES_PER_TOKEN
    return (
        "".join(prefix_chars)
        + f"…{removed_tokens} tokens truncated…"
        + "".join(suffix_chars)
    )


def build_compacted_history(
    messages: Sequence[Mapping[str, Any]],
    *,
    summary_text: str,
    max_user_message_tokens: int,
    created_for_run_id: str,
) -> list[ModelResponseItem]:
    """Build Codex-style replacement history from real user input and a summary.

    Codex first classifies real user items, then retains the newest messages
    that fit the shared token budget and appends the summary last.
    """

    candidate_user_messages: list[str] = []
    for message in messages:
        if message.get("role") != "user" or is_contextual_user_message(message):
            continue
        raw_content = message.get("content")
        content = raw_content if isinstance(raw_content, str) else ""
        if not content or content.startswith(f"{SUMMARY_PREFIX}\n"):
            continue
        candidate_user_messages.append(content)

    selected_user_messages: list[str] = []
    token_budget = max(0, int(max_user_message_tokens))
    for content in reversed(candidate_user_messages):
        if token_budget <= 0:
            break
        tokens = approximate_token_count(content)
        if tokens <= token_budget:
            selected_user_messages.append(content)
            token_budget = max(0, token_budget - tokens)
        else:
            selected_user_messages.append(
                _truncate_middle_with_token_budget(content, token_budget)
            )
            break

    selected_user_messages.reverse()
    history = [
        response_item_from_message(role="user", content=content)
        for content in selected_user_messages
    ]
    history.append(
        response_item_from_message(
            role="user",
            content=_summary_message(summary_text),
            run_id=created_for_run_id,
        )
    )
    return history


def insert_initial_context_before_last_real_user_or_summary(
    compacted_history: Sequence[ModelResponseItem],
    initial_context: Sequence[ModelResponseItem],
) -> list[ModelResponseItem]:
    """Insert current canonical context at Codex's mid-turn boundary.

    The summary remains the last item. A real assistant message is the Vestry
    equivalent of Codex's ``AgentMessage`` and is preferred over the fallback
    summary boundary.
    """

    history = list(compacted_history)
    fallback_index: int | None = None
    insertion_index: int | None = None
    for index in range(len(history) - 1, -1, -1):
        item = history[index]
        if (
            item.role == "assistant"
            and isinstance(item.content, str)
            and not item.content.startswith(
            "Message Type: FINAL_ANSWER\n"
            )
        ):
            insertion_index = index
            break
        if item.role != "user":
            continue
        item_mapping = item.model_dump(mode="json", exclude_none=True)
        if is_contextual_user_message(item_mapping):
            continue
        fallback_index = index if fallback_index is None else fallback_index
        if isinstance(item.content, str) and not item.content.startswith(
            f"{SUMMARY_PREFIX}\n"
        ):
            insertion_index = index
            break
    if insertion_index is None:
        insertion_index = fallback_index if fallback_index is not None else len(history)
    history[insertion_index:insertion_index] = list(initial_context)
    return history


class ContextCompactor:
    def __init__(
        self,
        *,
        policy: ContextCompactionPolicy,
        summarizer: Summarizer,
    ) -> None:
        self._policy = policy
        self._summarizer = summarizer

    async def compact_if_needed(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        provider_input: Sequence[Mapping[str, Any]],
        replacement_source_messages: Sequence[Mapping[str, Any]] | None = None,
        reported_active_context_tokens: int | None = None,
        prefill_input_tokens: int | None = None,
        token_limit_scope: AutoCompactTokenLimitScope = (
            AutoCompactTokenLimitScope.TOTAL
        ),
        run_id: str,
        on_compaction_started: CompactionStarted | None = None,
        summarization_prefix: Sequence[Mapping[str, Any]] = (),
    ) -> ContextCompactionResult:
        """Compact using Codex's body-after-prefix soft and full-window hard caps."""

        history = [dict(message) for message in messages]
        budget = estimate_provider_input_budget(provider_input)
        active_context_tokens = (
            max(0, int(reported_active_context_tokens))
            if reported_active_context_tokens is not None
            else budget.estimated_tokens
        )
        baseline_tokens = (
            max(0, int(prefill_input_tokens))
            if prefill_input_tokens is not None
            else None
        )
        if token_limit_scope is AutoCompactTokenLimitScope.TOTAL:
            auto_compact_scope_tokens = active_context_tokens
        else:
            baseline = (
                baseline_tokens
                if baseline_tokens is not None
                else active_context_tokens
            )
            auto_compact_scope_tokens = max(0, active_context_tokens - baseline)
        if not self._policy.enabled:
            return ContextCompactionResult(messages=history, input_budget=budget)

        full_context_window_limit = max(0, int(self._policy.max_prompt_tokens))
        auto_compact_scope_limit = max(0, int(self._policy.compact_at_tokens))
        if (
            active_context_tokens < full_context_window_limit
            and auto_compact_scope_tokens < auto_compact_scope_limit
        ):
            return ContextCompactionResult(messages=history, input_budget=budget)

        projection = prepare_compaction_input(
            history,
            max_prompt_tokens=full_context_window_limit,
            request_prefix=summarization_prefix,
        )
        if on_compaction_started is not None:
            on_compaction_started(projection)
        try:
            summary = await self._summarizer(projection.messages)
            if not summary.strip():
                raise ValueError("Compaction summarizer returned empty text")
        except Exception as exc:
            logger.warning(
                "context_compaction_summary_failed",
                run_id=run_id,
                active_context_tokens=active_context_tokens,
                auto_compact_scope_tokens=auto_compact_scope_tokens,
                prefill_input_tokens=baseline_tokens,
                estimated_tokens=budget.estimated_tokens,
                input_sha256=budget.input_sha256,
                compaction_request_tokens=projection.input_budget.estimated_tokens,
                rewritten_tool_outputs=projection.rewritten_tool_outputs,
                omitted_tool_output_bytes=projection.omitted_tool_output_bytes,
                removed_history_groups=projection.removed_history_groups,
                error=str(exc),
            )
            raise ContextCompactionLimitError(
                "Context compaction failed after the token threshold was reached"
            ) from exc

        replacement_history = build_compacted_history(
            (
                history
                if replacement_source_messages is None
                else replacement_source_messages
            ),
            summary_text=summary,
            max_user_message_tokens=self._policy.retained_user_message_tokens,
            created_for_run_id=run_id,
        )
        checkpoint = ContextCheckpointItem(
            message=replacement_history[-1].content,
            replacement_history=replacement_history,
            original_item_count=len(history),
            reason="token_budget",
            trigger="auto",
            created_for_run_id=run_id,
        )
        return ContextCompactionResult(
            messages=[
                item.model_dump(mode="json", exclude_none=True)
                for item in replacement_history
            ],
            input_budget=budget,
            checkpoint=checkpoint,
            projection=projection,
        )


def policy_from_model_info(
    model_info: ProviderModelInfo,
    *,
    enabled: bool,
    reserved_output_tokens: int = 0,
) -> ContextCompactionPolicy:
    context_window = model_info.effective_context_window()
    compact_at = model_info.auto_compact_token_limit()
    if context_window is None or compact_at is None:
        raise ValueError("model metadata does not define a compaction window")
    output_reserve = max(0, int(reserved_output_tokens))
    input_window = context_window - output_reserve
    if input_window <= 0:
        raise ValueError("reserved output tokens exhaust the model context window")
    safe_compact_at = (
        compact_at
        if output_reserve == 0
        else min(compact_at, input_window * 9 // 10)
    )
    return ContextCompactionPolicy(
        enabled=enabled,
        max_prompt_tokens=input_window,
        compact_at_tokens=safe_compact_at,
        retained_user_message_tokens=COMPACT_USER_MESSAGE_MAX_TOKENS,
        reserved_output_tokens=output_reserve,
    )


__all__ = [
    "SUMMARIZATION_PROMPT",
    "SUMMARY_PREFIX",
    "AutoCompactTokenLimitScope",
    "CompactionInputProjection",
    "ContextCompactionLimitError",
    "ContextCompactionPolicy",
    "ContextCompactionResult",
    "ContextCompactor",
    "build_compacted_history",
    "estimate_provider_input_budget",
    "insert_initial_context_before_last_real_user_or_summary",
    "normalize_codex_provider_history",
    "policy_from_model_info",
    "prepare_compaction_input",
]
