"""Budget-driven context compaction for the framework-free Vestry loop."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from vestry.logging import get_logger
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

SUMMARY_PREFIX = "Conversation summary:"


class ContextCompactionLimitError(RuntimeError):
    """History could not be compacted safely before the provider hard limit."""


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


def _summary_message(summary_text: str) -> str:
    summary = summary_text.strip() or "(no summary available)"
    if summary.startswith(SUMMARY_PREFIX):
        return summary
    return f"{SUMMARY_PREFIX}\n{summary}"


def build_compacted_history(
    messages: Sequence[Mapping[str, Any]],
    *,
    summary_text: str,
    max_user_message_tokens: int,
    created_for_run_id: str,
) -> list[ModelResponseItem]:
    """Build a checkpoint from recent user intent plus a structured summary."""

    selected_user_messages: list[str] = []
    remaining = max(0, int(max_user_message_tokens))
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        raw_content = message.get("content")
        content = raw_content.strip() if isinstance(raw_content, str) else ""
        if not content:
            continue
        tokens = approximate_token_count(content)
        if tokens > remaining:
            continue
        selected_user_messages.append(content)
        remaining -= tokens
        if remaining <= 0:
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
        run_id: str,
    ) -> ContextCompactionResult:
        """Compact when the exact serialized provider input reaches policy limits."""

        history = [dict(message) for message in messages]
        budget = estimate_provider_input_budget(provider_input)
        if not self._policy.enabled:
            return ContextCompactionResult(messages=history, input_budget=budget)

        threshold = min(
            int(self._policy.max_prompt_tokens),
            int(self._policy.compact_at_tokens),
        )
        if budget.estimated_tokens < threshold:
            return ContextCompactionResult(messages=history, input_budget=budget)

        try:
            summary = await self._summarizer(history)
        except Exception as exc:
            logger.warning(
                "context_compaction_summary_failed",
                run_id=run_id,
                estimated_tokens=budget.estimated_tokens,
                input_sha256=budget.input_sha256,
                error=str(exc),
            )
            if budget.estimated_tokens >= int(self._policy.max_prompt_tokens):
                raise ContextCompactionLimitError(
                    "Context compaction failed after the hard prompt limit was reached"
                ) from exc
            return ContextCompactionResult(messages=history, input_budget=budget)

        replacement_history = build_compacted_history(
            history,
            summary_text=summary,
            max_user_message_tokens=self._policy.retained_user_message_tokens,
            created_for_run_id=run_id,
        )
        checkpoint = ContextCheckpointItem(
            message=_summary_message(summary),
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
    "ContextCompactionLimitError",
    "ContextCompactionPolicy",
    "ContextCompactionResult",
    "ContextCompactor",
    "build_compacted_history",
    "estimate_provider_input_budget",
    "policy_from_settings",
]
