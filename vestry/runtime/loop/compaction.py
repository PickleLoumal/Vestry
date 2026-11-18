"""Local compaction ported from openai/codex@70b465323282e51b8843c6801b72359e6fa32e94.

Owners: core/src/compact.rs and context_manager/{history,normalize}.rs.
Only a server context-window rejection trims history; the remote compaction
request's tool-output rewrite does not belong to this local summary path.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from vestry.logging import get_logger
from vestry.runtime.loop.context_assembly import (
    ContextBudget,
    approximate_token_count,
)
from vestry.runtime.provider_tool_projection import resolve_provider_tool_policy
from vestry.runtime.providers.contracts import ProviderModelInfo
from vestry.runtime.transcript_items import (
    ContextCheckpointItem,
    ModelResponseItem,
    is_contextual_user_message,
    model_message_text,
    response_item_from_message,
)

if TYPE_CHECKING:
    from vestry.runtime.durable_intent import IntentFrontierState
    from vestry.runtime.provider_tool_projection import PreparedProviderTools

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
    "continue the work. Preserve exact value and citation references for facts "
    "needed to continue; the next context restores only those referenced facts. "
    "Preserve specific verification limitations and uncertainty alongside every "
    "retained claim. Unsupported, contradicted or pending claims must never become "
    "verified facts in the handoff. Omit obsolete claims and their limitations "
    "together; this summary is not independent evidence.\n"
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
    """A compact request derived without mutating durable tool state."""

    messages: list[dict[str, Any]]
    input_budget: ContextBudget
    removed_history_groups: int = 0


Summarizer = Callable[[list[dict[str, Any]]], Awaitable[str]]
CompactionStarted = Callable[[CompactionInputProjection], None]


def estimate_provider_input_budget(
    provider_input: Sequence[Mapping[str, Any]],
    *,
    request_overhead: ContextBudget | None = None,
) -> ContextBudget:
    """Measure input plus the same advertised schema used by the request owner."""

    budget = ContextBudget.capture(provider_input)
    if request_overhead is None:
        return budget
    return replace(
        budget,
        characters=budget.characters + request_overhead.characters,
        utf8_bytes=budget.utf8_bytes + request_overhead.utf8_bytes,
        estimated_tokens=budget.estimated_tokens + request_overhead.estimated_tokens,
        item_count=budget.item_count + request_overhead.item_count,
        components=budget.components + request_overhead.components,
    )


def estimate_provider_request_overhead(
    tools: PreparedProviderTools | None,
    text: Mapping[str, Any] | None,
    *,
    tool_choice: Any | None = None,
) -> ContextBudget:
    """Count actual wire declarations, including newly discovered capabilities."""
    fields: dict[str, Any] = {}
    if tools:
        # GLM's adapter applies this policy before constructing its body. Other
        # adapters retain declarations with choice=none (including OpenAI).
        projection = (
            resolve_provider_tool_policy("glm", tools, tool_choice).projection
            if tools.provider == "glm"
            else tools.projection
        )
        if projection.declarations:
            fields["tools"] = projection.mutable_declarations()
    if text is not None:
        fields["text"] = dict(text)
    return ContextBudget.capture(
        [fields] if fields else [],
        component_labels=["request_schema"] if fields else [],
    )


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


def project_frontier_history(
    initial_input: Sequence[Mapping[str, Any]],
    recorded_history: Sequence[Mapping[str, Any]],
    next_input: Sequence[Mapping[str, Any]],
    *,
    replayed_count: int = 0,
    recorded_suffix_count: int = 0,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return the complete request history and the inputs still owned by its suffix."""
    committed_outputs = {
        item["call_id"]
        for item in recorded_history
        if item.get("type") == "function_call_output"
        and isinstance(item.get("call_id"), str)
    }
    pending = [
        dict(item)
        for item in next_input[replayed_count : len(next_input) - recorded_suffix_count]
        if not (
            item.get("type") == "function_call_output"
            and item.get("call_id") in committed_outputs
        )
    ]
    history = (
        next_input if replayed_count else [*initial_input, *recorded_history, *pending]
    )
    return normalize_codex_provider_history(history), pending


def is_context_window_exceeded(exc: Exception) -> bool:
    """Recognize the transport's context-limit error without model heuristics."""

    codes = {
        "context_length_exceeded",
        "context_window_exceeded",
        "model_context_window_exceeded",
    }
    if (
        getattr(exc, "code", None) in codes
        or getattr(exc, "error_code", None) in codes
        or getattr(exc, "finish_reason", None) in codes
    ):
        return True
    payload = getattr(exc, "body", None)
    response = getattr(exc, "response", None)
    if payload is None and response is not None:
        with suppress(ValueError, AttributeError):
            payload = response.json()
    if isinstance(payload, Mapping):
        error = payload.get("error", payload)
        if isinstance(error, Mapping) and error.get("code") in codes:
            return True
    return False


def remove_first_history_item(
    messages: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Codex History::remove_first_item, including its corresponding call/output."""

    if not messages:
        return []
    removed, *remaining = messages
    paired_type = {
        "function_call": "function_call_output",
        "function_call_output": "function_call",
    }.get(removed.get("type"))
    if paired_type:
        for index, item in enumerate(remaining):
            if item.get("type") == paired_type and item.get("call_id") == removed.get(
                "call_id"
            ):
                remaining.pop(index)
                break
    return [dict(item) for item in remaining]


def prepare_compaction_input(
    messages: Sequence[Mapping[str, Any]],
    *,
    request_prefix: Sequence[Mapping[str, Any]] = (),
    removed_history_groups: int = 0,
) -> CompactionInputProjection:
    """Normalize the complete history and account for the appended compact prompt."""
    prompt_item = {"role": "user", "content": SUMMARIZATION_PROMPT}
    projected = normalize_codex_provider_history(messages)
    prefix = [dict(item) for item in request_prefix]
    return CompactionInputProjection(
        messages=projected,
        input_budget=estimate_provider_input_budget([*prefix, *projected, prompt_item]),
        removed_history_groups=removed_history_groups,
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

    candidate_user_messages: list[tuple[str, Mapping[str, Any]]] = []
    for message in messages:
        if message.get("role") != "user" or is_contextual_user_message(message):
            continue
        content = model_message_text(message.get("content"))
        if (
            not content
            or content.startswith(f"{SUMMARY_PREFIX}\n")
            or is_contextual_user_message({"role": "user", "content": content})
        ):
            continue
        candidate_user_messages.append((content, message))

    selected_user_messages: list[tuple[str, Mapping[str, Any]]] = []
    token_budget = max(0, int(max_user_message_tokens))
    for content, message in reversed(candidate_user_messages):
        if token_budget <= 0:
            break
        tokens = approximate_token_count(content)
        if tokens <= token_budget:
            selected_user_messages.append((content, message))
            token_budget = max(0, token_budget - tokens)
        else:
            selected_user_messages.append(
                (_truncate_middle_with_token_budget(content, token_budget), message)
            )
            break

    selected_user_messages.reverse()
    history = [
        response_item_from_message(
            role="user",
            content=content,
            run_id=message.get("run_id"),
            client_user_message_id=message.get("client_user_message_id"),
            item_id=message.get("item_id"),
        )
        for content, message in selected_user_messages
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
            and not item.content.startswith("Message Type: FINAL_ANSWER\n")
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

    @staticmethod
    def needs_compaction(
        policy: ContextCompactionPolicy,
        active_context_tokens: int,
        *,
        prefill_input_tokens: int | None = None,
        token_limit_scope: AutoCompactTokenLimitScope = (
            AutoCompactTokenLimitScope.TOTAL
        ),
    ) -> bool:
        active = max(0, active_context_tokens)
        scoped = active
        if token_limit_scope is AutoCompactTokenLimitScope.BODY_AFTER_PREFIX:
            scoped = max(
                0,
                active
                - (
                    prefill_input_tokens if prefill_input_tokens is not None else active
                ),
            )
        return policy.enabled and (
            active >= policy.max_prompt_tokens or scoped >= policy.compact_at_tokens
        )

    async def compact_if_needed(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        provider_input: Sequence[Mapping[str, Any]],
        replacement_source_messages: Sequence[Mapping[str, Any]] | None = None,
        compaction_required: bool = False,
        reported_active_context_tokens: int | None = None,
        prefill_input_tokens: int | None = None,
        token_limit_scope: AutoCompactTokenLimitScope = (
            AutoCompactTokenLimitScope.TOTAL
        ),
        run_id: str,
        on_compaction_started: CompactionStarted | None = None,
        summarization_prefix: Sequence[Mapping[str, Any]] = (),
        input_budget: ContextBudget | None = None,
    ) -> ContextCompactionResult:
        """Compact using Codex's body-after-prefix soft and full-window hard caps."""

        history = [dict(message) for message in messages]
        budget = input_budget or estimate_provider_input_budget(provider_input)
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
        if not compaction_required and not self.needs_compaction(
            self._policy,
            active_context_tokens,
            prefill_input_tokens=baseline_tokens,
            token_limit_scope=token_limit_scope,
        ):
            return ContextCompactionResult(messages=history, input_budget=budget)

        projection = prepare_compaction_input(
            history,
            request_prefix=summarization_prefix,
        )
        if on_compaction_started is not None:
            on_compaction_started(projection)
        try:
            while True:
                try:
                    summary = await self._summarizer(projection.messages)
                    if not summary.strip():
                        raise ValueError("Compaction summarizer returned empty text")
                    break
                except Exception as exc:
                    # Transport retry remains owned by ModelToolLoop. This loop
                    # handles only Codex's strictly shrinking overflow recovery.
                    if not is_context_window_exceeded(exc) or not projection.messages:
                        raise
                    projection = prepare_compaction_input(
                        remove_first_history_item(projection.messages),
                        request_prefix=summarization_prefix,
                        removed_history_groups=projection.removed_history_groups + 1,
                    )
        except Exception as exc:
            logger.warning(
                "context_compaction_summary_failed",
                run_id=run_id,
                active_context_tokens=active_context_tokens,
                token_limit_scope=token_limit_scope,
                prefill_input_tokens=baseline_tokens,
                estimated_tokens=budget.estimated_tokens,
                compaction_request_tokens=projection.input_budget.estimated_tokens,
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


def observed_frontier_requires_compaction(
    state: IntentFrontierState, policy: ContextCompactionPolicy
) -> bool | None:
    """Decide from a rejection or a receipt. Only unmeasured requests need projection."""
    if state.provider_rejected:
        return True
    if state.active_context_tokens is None:
        return None
    prefill = state.loop_state.compaction_prefill
    return ContextCompactor.needs_compaction(
        policy,
        state.active_context_tokens,
        prefill_input_tokens=prefill.input_tokens if prefill else None,
        token_limit_scope=AutoCompactTokenLimitScope.BODY_AFTER_PREFIX,
    )


def policy_from_model_info(
    model_info: ProviderModelInfo,
    *,
    enabled: bool,
    reserved_output_tokens: int = 0,
) -> ContextCompactionPolicy:
    context_window = model_info.effective_context_window(
        reserved_output_tokens=reserved_output_tokens
    )
    compact_at = model_info.auto_compact_token_limit()
    if context_window is None or compact_at is None:
        raise ValueError("model metadata does not define a compaction window")
    if context_window <= 0:
        raise ContextCompactionLimitError(
            "The requested output allowance exhausts the model context window"
        )
    return ContextCompactionPolicy(
        enabled=enabled,
        max_prompt_tokens=context_window,
        compact_at_tokens=min(compact_at, context_window),
        retained_user_message_tokens=COMPACT_USER_MESSAGE_MAX_TOKENS,
        reserved_output_tokens=reserved_output_tokens,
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
    "estimate_provider_request_overhead",
    "insert_initial_context_before_last_real_user_or_summary",
    "normalize_codex_provider_history",
    "policy_from_model_info",
    "prepare_compaction_input",
]
