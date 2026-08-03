"""Budget-driven context compaction for the framework-free Vestry loop."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from vestry.logging import get_logger
from vestry.orchestrator.tool_runtime_context import get_active_tool_runtime_state
from vestry.runtime.loop.context_assembly import (
    ContextBudget,
    approximate_token_count,
)
from vestry.runtime.transcript_items import (
    ContextCheckpointItem,
    ModelResponseItem,
    response_item_from_message,
)

logger = get_logger(__name__)

_APPROX_BYTES_PER_TOKEN = 4
CONTEXT_WINDOW_TRUNCATED_OUTPUT_MESSAGE = (
    "Output exceeded the available model context and was truncated"
)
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
ACTIVE_OBJECTIVE_RULE = (
    "Checkpoint rule (runtime-authoritative): the last retained non-summary "
    "user message is the current active objective. Treat older requests "
    "mentioned in the narrative summary only as background unless that "
    "message explicitly reactivates them."
)


class ContextCompactionLimitError(RuntimeError):
    """History could not be compacted safely after its trigger threshold."""


@dataclass(frozen=True, slots=True)
class ContextCompactionPolicy:
    enabled: bool
    max_prompt_tokens: int
    compact_at_tokens: int
    retained_user_message_tokens: int


@dataclass(frozen=True, slots=True)
class ContextCompactionResult:
    messages: list[dict[str, Any]]
    input_budget: ContextBudget
    checkpoint: ContextCheckpointItem | None = None


Summarizer = Callable[[list[dict[str, Any]]], Awaitable[str]]


def estimate_provider_input_budget(
    provider_input: Sequence[Mapping[str, Any]],
) -> ContextBudget:
    """Measure the full provider payload, including tool arguments and outputs."""

    return ContextBudget.capture(provider_input)


def trim_function_call_outputs_to_fit_context_window(
    provider_input: Sequence[Mapping[str, Any]],
    *,
    context_window_tokens: int,
) -> list[dict[str, Any]]:
    """Port Codex's remote-compaction overflow rewrite.

    Starting from the newest item, contiguous function-call outputs are
    replaced with Codex's fixed marker until the estimated history fits. The
    scan stops at the first non-output item, matching
    ``trim_function_call_history_to_fit_context_window`` exactly.

    Source: openai/codex@95637f7056835fea66bdd0044414af480fc0fd74
    ``codex-rs/core/src/compact_remote.rs``.
    """

    items = [dict(item) for item in provider_input]
    limit = max(0, int(context_window_tokens))
    item_tokens = [
        estimate_provider_input_budget([item]).estimated_tokens for item in items
    ]
    estimated_tokens = sum(item_tokens)
    rewritten_reversed: list[dict[str, Any]] = []

    for item, tokens in reversed(list(zip(items, item_tokens, strict=True))):
        if estimated_tokens <= limit:
            break
        if item.get("type") != "function_call_output":
            break
        rewritten = dict(item)
        rewritten["output"] = CONTEXT_WINDOW_TRUNCATED_OUTPUT_MESSAGE
        rewritten_tokens = estimate_provider_input_budget([rewritten]).estimated_tokens
        estimated_tokens = max(0, estimated_tokens - tokens + rewritten_tokens)
        rewritten_reversed.append(rewritten)

    if not rewritten_reversed:
        return items
    retained_count = len(items) - len(rewritten_reversed)
    return [*items[:retained_count], *reversed(rewritten_reversed)]


def _turn_state_digest() -> str:
    """Deterministic digest of already-completed setup work.

    The LLM summary alone loses procedural state (loaded skills, discovered
    capability grants), which makes the model redo skill loads and tool_search
    after every compaction and re-inflate the context. This digest is built
    from execution records, never from model output, so it cannot hallucinate.
    """

    state = get_active_tool_runtime_state()
    if state is None:
        return ""
    lines: list[str] = []
    if state.active_skills:
        skills = ", ".join(state.active_skills)
        lines.append(
            f"- Skills already loaded this turn: {skills}. Their protocols "
            "remain binding. Do NOT call Skill again for these ids; pass "
            'args="reload" only if you must re-read a full protocol text.'
        )
    if state.discovered_capabilities:
        refs = ", ".join(sorted(state.discovered_capabilities))
        lines.append(
            f"- Capabilities already discovered via tool_search: {refs}. "
            "Invoke them directly with use_tool and these exact tool_refs; "
            "do NOT run tool_search for them again."
        )
    if not lines:
        return ""
    return (
        "Turn state (runtime-authoritative, derived from execution records "
        "— trust this over the narrative summary above):\n" + "\n".join(lines)
    )


def _summary_message(
    summary_text: str,
    *,
    has_active_user_objective: bool,
) -> str:
    summary = summary_text.strip() or "(no summary available)"
    summary = f"{SUMMARY_PREFIX}\n{summary}"
    if has_active_user_objective:
        summary = f"{summary}\n\n{ACTIVE_OBJECTIVE_RULE}"
    digest = _turn_state_digest()
    if digest:
        summary = f"{summary}\n\n{digest}"
    return summary


def _truncate_middle_with_token_budget(text: str, max_tokens: int) -> str:
    """Port Codex's UTF-8-safe middle truncation for retained messages.

    Source: openai/codex@95637f7056835fea66bdd0044414af480fc0fd74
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
    """Build a checkpoint from the active user objective plus prior-work summary.

    The narrative summary owns historical context. Retaining multiple raw user
    messages here can reactivate an earlier parent prompt after compaction, so
    only the latest non-summary user message remains authoritative.
    """

    selected_user_messages: list[str] = []
    token_budget = max(0, int(max_user_message_tokens))
    for message in reversed(messages):
        if token_budget <= 0:
            break
        if message.get("role") != "user":
            continue
        raw_content = message.get("content")
        content = raw_content.strip() if isinstance(raw_content, str) else ""
        if not content:
            continue
        if content.startswith(f"{SUMMARY_PREFIX}\n"):
            continue
        tokens = approximate_token_count(content)
        if tokens <= token_budget:
            selected_user_messages.append(content)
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
            content=_summary_message(
                summary_text,
                has_active_user_objective=bool(selected_user_messages),
            ),
            run_id=created_for_run_id,
        )
    )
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
        provider_prompt_tokens: int | None = None,
        run_id: str,
    ) -> ContextCompactionResult:
        """Compact when the exact serialized provider input reaches policy limits."""

        history = [dict(message) for message in messages]
        budget = estimate_provider_input_budget(provider_input)
        active_context_tokens = max(
            budget.estimated_tokens,
            max(0, int(provider_prompt_tokens or 0)),
        )
        if not self._policy.enabled:
            return ContextCompactionResult(messages=history, input_budget=budget)

        threshold = min(
            int(self._policy.max_prompt_tokens),
            int(self._policy.compact_at_tokens),
        )
        if active_context_tokens < threshold:
            return ContextCompactionResult(messages=history, input_budget=budget)

        try:
            summary = await self._summarizer(history)
        except Exception as exc:
            logger.warning(
                "context_compaction_summary_failed",
                run_id=run_id,
                active_context_tokens=active_context_tokens,
                estimated_tokens=budget.estimated_tokens,
                input_sha256=budget.input_sha256,
                error=str(exc),
            )
            raise ContextCompactionLimitError(
                "Context compaction failed after the token threshold was reached"
            ) from exc

        replacement_history = build_compacted_history(
            history,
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
        )


def policy_from_settings(settings: Any) -> ContextCompactionPolicy:
    return ContextCompactionPolicy(
        enabled=bool(getattr(settings, "context_compaction_enabled", True)),
        max_prompt_tokens=int(
            getattr(settings, "context_compaction_max_prompt_tokens", 120_000)
        ),
        compact_at_tokens=int(
            getattr(settings, "context_compaction_compact_at_tokens", 80_000)
        ),
        retained_user_message_tokens=int(
            getattr(settings, "context_compaction_retained_user_message_tokens", 20_000)
        ),
    )


__all__ = [
    "ACTIVE_OBJECTIVE_RULE",
    "CONTEXT_WINDOW_TRUNCATED_OUTPUT_MESSAGE",
    "SUMMARIZATION_PROMPT",
    "SUMMARY_PREFIX",
    "ContextCompactionLimitError",
    "ContextCompactionPolicy",
    "ContextCompactionResult",
    "ContextCompactor",
    "build_compacted_history",
    "estimate_provider_input_budget",
    "policy_from_settings",
    "trim_function_call_outputs_to_fit_context_window",
]
