from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from vestry.logging import get_logger
from vestry.runtime.chat_run_events import (
    ITEM_KIND_CONTEXT_CHECKPOINT,
    ITEM_KIND_EMITTED_EVENT,
    ITEM_KIND_RESPONSE_ITEM,
)
from vestry.runtime.contracts import RunOutput
from vestry.runtime.transcript_items import (
    ContextCheckpointItem,
    ModelResponseItem,
    ModelRolloutItem,
    provider_input_from_response_items,
    validate_response_item,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ConversationTurn:
    user: str
    assistant: str


class TranscriptStore(Protocol):
    def history_pairs(self) -> list[ConversationTurn]: ...


class ContextManager:
    """会话级语义的 loop_input 单一所有者(Phase 1:无持久化/无压缩)。

    ③ 接缝预留:token_info / checkpoint 字段存在但本轮恒为 None。
    """

    def __init__(
        self,
        *,
        system_prompt: str,
        query: str,
        transcript_store: TranscriptStore,
    ) -> None:
        self._system_prompt = system_prompt
        self._query = query
        self._store = transcript_store
        self.token_info: Any | None = None      # ③ 预留,未实现
        self.checkpoint: Any | None = None       # ③ 预留,未实现

    def build_loop_input(self) -> list[dict[str, Any]]:
        loop_input: list[dict[str, Any]] = [
            {"role": "system", "content": self._system_prompt}
        ]
        history_messages = self._history_messages()
        for message in history_messages:
            item_type = message.get("type")
            if item_type == "function_call":
                if all(
                    isinstance(message.get(key), str) and message.get(key)
                    for key in ("call_id", "name", "arguments")
                ):
                    loop_input.append(dict(message))
                continue
            if item_type == "function_call_output":
                if all(
                    isinstance(message.get(key), str) and message.get(key)
                    for key in ("call_id", "output")
                ):
                    loop_input.append(dict(message))
                continue
            role = (message.get("role") or "").strip()
            content = message.get("content") or ""
            if role not in {"system", "user", "assistant"} or not content:
                continue
            normalized: dict[str, Any] = {"role": role, "content": content}
            if role == "assistant" and message.get("phase") in {
                "commentary",
                "final_answer",
            }:
                normalized["phase"] = message["phase"]
            loop_input.append(normalized)
        loop_input.append({"role": "user", "content": self._query})
        return loop_input

    def _history_messages(self) -> list[dict[str, Any]]:
        history_messages = getattr(self._store, "history_messages", None)
        if callable(history_messages):
            return list(history_messages())

        messages: list[dict[str, Any]] = []
        for turn in self._store.history_pairs():
            if not turn.user or not turn.assistant:
                continue
            messages.append({"role": "user", "content": turn.user})
            messages.append({"role": "assistant", "content": turn.assistant})
        return messages


@dataclass(frozen=True, slots=True)
class MessageTranscriptStore:
    """In-memory adapter for already-normalized model role messages."""

    messages: tuple[dict[str, str], ...] = ()

    def history_messages(self) -> list[dict[str, Any]]:
        return [dict(message) for message in self.messages]

    def history_pairs(self) -> list[ConversationTurn]:
        items = [
            ModelResponseItem.model_validate({"type": "message", **message})
            for message in self.messages
            if isinstance(message, dict)
        ]
        return _items_to_turns(items)


def _items_to_turns(items: list[ModelRolloutItem]) -> list[ConversationTurn]:
    pairs: list[ConversationTurn] = []
    pending_user: str | None = None
    for item in items:
        if not isinstance(item, ModelResponseItem):
            continue
        if item.role == "user":
            pending_user = item.content
            continue
        if (
            item.role == "assistant"
            and item.phase != "commentary"
            and pending_user
        ):
            pairs.append(ConversationTurn(user=pending_user, assistant=item.content))
            pending_user = None
    return pairs


def _validated_completed_output(
    run_id: str,
    records: Sequence[Any],
) -> RunOutput | None:
    completions = []
    for record in records:
        if getattr(record, "item_kind", None) != ITEM_KIND_EMITTED_EVENT:
            continue
        event = getattr(record, "event", None)
        if isinstance(event, dict) and event.get("event") == "run_completed":
            completions.append(event)

    if len(completions) != 1:
        if completions:
            logger.warning(
                "chat_run_events_completion_count_invalid",
                run_id=run_id,
                completion_count=len(completions),
            )
        return None

    output_payload = completions[0].get("output")
    if not isinstance(output_payload, dict):
        logger.warning(
            "chat_run_events_completed_output_missing",
            run_id=run_id,
        )
        return None
    try:
        output = RunOutput.model_validate_json(
            json.dumps(
                output_payload,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
    except Exception as exc:
        logger.warning(
            "chat_run_events_completed_output_invalid",
            run_id=run_id,
            error=str(exc),
        )
        return None
    if output.attribution.run_id != run_id:
        logger.warning(
            "chat_run_events_completed_output_run_mismatch",
            run_id=run_id,
            attribution_run_id=output.attribution.run_id,
        )
        return None
    return output


def _validated_response_items_for_run(
    run_id: str,
    records: Sequence[Any],
) -> list[ModelRolloutItem]:
    output = _validated_completed_output(run_id, records)
    if output is None:
        return []
    document = output.document
    canonical_answer = document.plain_text.strip()
    if document.visibility != "user" or not canonical_answer:
        return []

    response_items: list[ModelRolloutItem] = []
    for record in records:
        if getattr(record, "item_kind", None) != ITEM_KIND_RESPONSE_ITEM:
            continue
        event = getattr(record, "event", None)
        if not isinstance(event, dict):
            logger.warning(
                "chat_run_events_response_item_invalid",
                run_id=run_id,
                error="response_item payload must be an object",
            )
            return []
        try:
            item = validate_response_item(event)
        except Exception as exc:
            logger.warning(
                "chat_run_events_response_item_invalid",
                run_id=run_id,
                error=str(exc),
            )
            return []
        if item.run_id is not None and item.run_id != run_id:
            logger.warning(
                "chat_run_events_response_item_run_mismatch",
                run_id=run_id,
                item_run_id=item.run_id,
            )
            return []
        response_items.append(item)

    final_items = [
        item
        for item in response_items
        if isinstance(item, ModelResponseItem)
        and item.role == "assistant"
        and item.phase == "final_answer"
    ]
    user_items = [
        item
        for item in response_items
        if isinstance(item, ModelResponseItem) and item.role == "user"
    ]
    has_canonical_envelope = (
        len(user_items) == 1
        and bool(response_items)
        and response_items[0] is user_items[0]
        and len(final_items) == 1
        and response_items[-1] is final_items[0]
    )
    if not has_canonical_envelope:
        logger.warning(
            "chat_run_events_response_items_incomplete",
            run_id=run_id,
            final_answer_count=len(final_items),
            user_message_count=len(user_items),
        )
        return []
    if final_items[0].content != canonical_answer:
        logger.warning(
            "chat_run_events_answer_document_mismatch",
            run_id=run_id,
        )
        return []
    return response_items


def _run_grouped_response_items(records: Sequence[Any]) -> list[ModelRolloutItem]:
    grouped: dict[str, list[Any]] = {}
    order: list[str] = []
    for record in records:
        run_id = getattr(record, "run_id", "") or ""
        if run_id not in grouped:
            grouped[run_id] = []
            order.append(run_id)
        grouped[run_id].append(record)

    items: list[ModelRolloutItem] = []
    for run_id in order:
        if not run_id:
            continue
        items.extend(_validated_response_items_for_run(run_id, grouped[run_id]))
    return items


def _rollout_response_items(records: Sequence[Any]) -> list[ModelRolloutItem]:
    """Codex-style replay over response_item plus replacement-history checkpoints."""

    start = 0
    base: list[ModelRolloutItem] = []
    for index in range(len(records) - 1, -1, -1):
        if getattr(records[index], "item_kind", None) != ITEM_KIND_CONTEXT_CHECKPOINT:
            continue
        event = getattr(records[index], "event", None)
        if not isinstance(event, dict) or "replacement_history" not in event:
            logger.warning(
                "chat_run_events_checkpoint_without_replacement_history",
                run_id=getattr(records[index], "run_id", None),
            )
            continue
        try:
            checkpoint = ContextCheckpointItem.model_validate(event)
        except Exception as exc:
            logger.warning(
                "chat_run_events_checkpoint_invalid",
                run_id=getattr(records[index], "run_id", None),
                error=str(exc),
            )
            continue
        base = list(checkpoint.replacement_history)
        start = index + 1
        break

    suffix_items = _run_grouped_response_items(records[start:])
    return [*base, *suffix_items]


@dataclass(frozen=True, slots=True)
class ChatRunEventsTranscriptStore:
    """Strict typed transcript projected from committed chat run events.

    A run is replayable only when its terminal event contains a valid
    :class:`RunOutput` and its typed response items close with the exact
    user-visible ``AnswerDocument.plain_text``. Legacy or malformed successful
    rows are excluded rather than being reconstructed from presentation text.
    """

    records: tuple[Any, ...] = ()

    @classmethod
    async def from_event_store(
        cls,
        event_store: Any,
        session_id: str | None,
        *,
        user_id: str | None = None,
        exclude_run_id: str | None = None,
        after_seq: int = 0,
    ) -> ChatRunEventsTranscriptStore:
        """Fetch the session rollout and wrap it for synchronous projection.

        ``exclude_run_id`` drops the in-flight turn's own rows (its
        ``run_started`` is persisted before synthesis runs) so the current
        query is not echoed back into history. ``after_seq`` mirrors the
        VES-168 resume cursor for partial rehydration.
        """
        if not session_id:
            return cls()
        records = await event_store.read_session_rollout(
            session_id,
            after_seq=after_seq,
            user_id=user_id,
        )
        if exclude_run_id:
            records = [
                record
                for record in records
                if getattr(record, "run_id", None) != exclude_run_id
            ]
        return cls(records=tuple(records))

    def history_pairs(self) -> list[ConversationTurn]:
        return _items_to_turns(_rollout_response_items(self.records))

    def history_messages(self) -> list[dict[str, Any]]:
        return provider_input_from_response_items(
            _rollout_response_items(self.records)
        )
