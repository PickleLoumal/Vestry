from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from vestry.logging import get_logger
from vestry.runtime.transcript_items import (
    ContextCheckpointItem,
    ModelResponseItem,
    response_item_from_message,
)

logger = get_logger(__name__)

SUMMARY_PREFIX = "Conversation summary:"
_CJK_RANGE = (
    ("\u4e00", "\u9fff"),
    ("\u3040", "\u30ff"),
    ("\uac00", "\ud7af"),
)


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
    messages: list[dict[str, str]]
    checkpoint: ContextCheckpointItem | None = None


Summarizer = Callable[[list[dict[str, str]]], Awaitable[str]]


def approx_token_count(text: str) -> int:
    if not text:
        return 0
    has_cjk = any(start <= char <= end for char in text for start, end in _CJK_RANGE)
    divisor = 2 if has_cjk else 4
    return max(1, (len(text) + divisor - 1) // divisor)


def estimate_messages_tokens(messages: Iterable[Mapping[str, str]]) -> int:
    total = 0
    for message in messages:
        total += approx_token_count(str(message.get("role") or ""))
        total += approx_token_count(str(message.get("content") or ""))
    return total


def _summary_message(summary_text: str) -> str:
    summary = summary_text.strip() or "(no summary available)"
    if summary.startswith(SUMMARY_PREFIX):
        return summary
    return f"{SUMMARY_PREFIX}\n{summary}"


def build_compacted_history(
    messages: list[dict[str, str]],
    *,
    summary_text: str,
    max_user_message_tokens: int,
    created_for_run_id: str,
) -> list[ModelResponseItem]:
    selected_user_messages: list[str] = []
    remaining = max(0, int(max_user_message_tokens))
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        content = (message.get("content") or "").strip()
        if not content:
            continue
        tokens = approx_token_count(content)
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
        messages: list[dict[str, str]],
        *,
        current_query: str,
        run_id: str,
        estimated_prompt_tokens: int | None = None,
    ) -> ContextCompactionResult:
        if not self._policy.enabled:
            return ContextCompactionResult(messages=list(messages))

        estimated_tokens = (
            max(0, estimated_prompt_tokens)
            if estimated_prompt_tokens is not None
            else estimate_messages_tokens(
                [*messages, {"role": "user", "content": current_query}]
            )
        )
        threshold = min(
            int(self._policy.max_prompt_tokens),
            int(self._policy.compact_at_tokens),
        )
        if estimated_tokens < threshold:
            return ContextCompactionResult(messages=list(messages))

        try:
            summary = await self._summarizer(list(messages))
        except Exception as exc:
            logger.warning(
                "context_compaction_summary_failed",
                run_id=run_id,
                error=str(exc),
            )
            if estimated_tokens >= int(self._policy.max_prompt_tokens):
                raise ContextCompactionLimitError(
                    "Context compaction failed after the hard prompt limit was reached"
                ) from exc
            return ContextCompactionResult(messages=list(messages))

        replacement_history = build_compacted_history(
            messages,
            summary_text=summary,
            max_user_message_tokens=self._policy.retained_user_message_tokens,
            created_for_run_id=run_id,
        )
        checkpoint = ContextCheckpointItem(
            message=_summary_message(summary),
            replacement_history=replacement_history,
            original_item_count=len(messages),
            reason="token_budget",
            trigger="auto",
            created_for_run_id=run_id,
        )
        return ContextCompactionResult(
            messages=[
                item.model_dump(mode="json", exclude_none=True)
                for item in replacement_history
            ],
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
    "approx_token_count",
    "build_compacted_history",
    "estimate_messages_tokens",
    "policy_from_settings",
]
