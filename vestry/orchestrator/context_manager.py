from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from vestry.logging import get_logger
from vestry.runtime.chat_run_events import (
    ITEM_KIND_CONTEXT_CHECKPOINT,
    ITEM_KIND_EMITTED_EVENT,
    ITEM_KIND_RESPONSE_ITEM,
)
from vestry.runtime.transcript_items import (
    ContextCheckpointItem,
    ModelResponseItem,
    ModelRolloutItem,
    provider_input_from_response_items,
    response_item_from_message,
    validate_response_item,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

logger = get_logger(__name__)

_FACT_TOKEN_RE = re.compile(r"\{\{FACT:([A-Za-z0-9_:-]+)\}\}")


def _sanitize_assistant_history_content(content: str) -> str:
    """Rewrite persisted `{{FACT:id}}` render tokens to `[ref:id]` citations.

    Final answers are stored with frontend render tokens. Replaying them
    verbatim teaches the model that raw `{{FACT:...}}` markup is valid answer
    text, which it then copies into later turns (bypassing the citation
    normalizer). Rewriting to the `[ref:id]` syntax the system prompt teaches
    keeps the id linkage while staying inside the sanctioned citation channel.
    """
    return _FACT_TOKEN_RE.sub(r"[ref:\1]", content)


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

    def build_loop_input(
        self,
        *,
        is_revise: bool = False,
        revise_block: str | None = None,
    ) -> list[dict[str, Any]]:
        loop_input: list[dict[str, Any]] = [
            {"role": "system", "content": self._system_prompt}
        ]
        if not is_revise:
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
                if role == "assistant" and isinstance(content, str):
                    content = _sanitize_assistant_history_content(content)
                normalized: dict[str, Any] = {"role": role, "content": content}
                if role == "assistant" and message.get("phase") in {
                    "commentary",
                    "final_answer",
                }:
                    normalized["phase"] = message["phase"]
                loop_input.append(normalized)
        loop_input.append({"role": "user", "content": self._query})
        if is_revise and revise_block:
            loop_input.append({"role": "system", "content": revise_block})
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
class RagRetrievalTranscriptStore:
    """Interim 适配器:从已检索的 retrieval_state 投影历史 pairs(无新增 DB 调用)。

    Phase 1.5 将以 chat_run_events 适配器替换,ContextManager 零改写。
    """

    selected_items: tuple[Any, ...] = ()

    def history_pairs(self) -> list[ConversationTurn]:
        rows: list[tuple[str, str, str]] = []
        for item in self.selected_items:
            if getattr(item, "source", None) != "memory":
                continue
            if getattr(item, "item_kind", None) != "session_interaction":
                continue
            user_q = (getattr(item, "title", "") or "").strip()
            assistant_a = (getattr(item, "content", "") or "").strip()
            if not user_q or not assistant_a:
                continue
            created_iso = ""
            meta = getattr(item, "metadata", None) or {}
            canonical = meta.get("canonical") if isinstance(meta, dict) else None
            if isinstance(canonical, dict) and isinstance(
                canonical.get("created_at"), str
            ):
                created_iso = canonical["created_at"]
            rows.append((created_iso, user_q, assistant_a))
        rows.sort(key=lambda t: t[0])
        return [ConversationTurn(user=u, assistant=a) for _, u, a in rows]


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


def _rollout_turns(records: Sequence[Any]) -> list[ConversationTurn]:
    """Rollout reconstruction over chat_run_events rows (VES-160 Phase 1.5).

    Mirrors Codex rollout replay: **reverse-scan** for the newest
    ``context_checkpoint`` (Codex ``Compacted``) record, then **forward-replay
    the suffix** after it. Sessions below the compaction threshold simply have
    no checkpoint and therefore use full forward replay.

    Within the replayed suffix, each chat run contributes one
    ``ConversationTurn``: the ``run_started`` event carries the user input and
    the matching ``run_completed`` event carries the user-visible assistant
    answer. Runs are emitted in ``run_started`` (chronological ``global_seq``)
    order. ``response_item`` rows are handled by the response-item rollout
    reconstruction path below.
    """
    start = 0
    for index in range(len(records) - 1, -1, -1):
        if getattr(records[index], "item_kind", None) == ITEM_KIND_CONTEXT_CHECKPOINT:
            start = index + 1
            break

    user_by_run: dict[str, str] = {}
    assistant_by_run: dict[str, str] = {}
    order: list[str] = []
    for record in records[start:]:
        if getattr(record, "item_kind", None) != ITEM_KIND_EMITTED_EVENT:
            continue
        event = getattr(record, "event", None)
        if not isinstance(event, dict):
            continue
        run_id = str(getattr(record, "run_id", "") or "")
        if not run_id:
            continue
        name = event.get("event")
        if name == "run_started":
            text = (event.get("input") or "").strip()
            if not text:
                continue
            if run_id not in order:
                order.append(run_id)
            user_by_run[run_id] = text
        elif name == "run_completed":
            output = event.get("output")
            answer = output.get("answer") if isinstance(output, dict) else None
            if not isinstance(answer, dict):
                continue
            if answer.get("visibility", "user") != "user":
                continue
            text = (answer.get("text") or "").strip()
            if not text:
                continue
            if run_id not in order:
                order.append(run_id)
            assistant_by_run[run_id] = text

    pairs: list[ConversationTurn] = []
    for run_id in order:
        user = user_by_run.get(run_id, "")
        assistant = assistant_by_run.get(run_id, "")
        if user and assistant:
            pairs.append(ConversationTurn(user=user, assistant=assistant))
    return pairs


def _items_to_turns(items: list[ModelRolloutItem]) -> list[ConversationTurn]:
    pairs: list[ConversationTurn] = []
    pending_user: str | None = None
    for item in items:
        if not isinstance(item, ModelResponseItem):
            continue
        if item.role == "user":
            pending_user = item.content
            continue
        if item.role == "assistant" and pending_user:
            pairs.append(ConversationTurn(user=pending_user, assistant=item.content))
            pending_user = None
    return pairs


def _legacy_response_items(records: Sequence[Any]) -> list[ModelResponseItem]:
    run_id = getattr(records[0], "run_id", None) if records else None
    items: list[ModelResponseItem] = []
    for turn in _rollout_turns(records):
        items.append(
            response_item_from_message(role="user", content=turn.user, run_id=run_id)
        )
        items.append(
            response_item_from_message(
                role="assistant",
                content=turn.assistant,
                run_id=run_id,
            )
        )
    return items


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
        run_records = grouped[run_id]
        has_completed_commit = any(
            getattr(record, "item_kind", None) == ITEM_KIND_EMITTED_EVENT
            and isinstance(getattr(record, "event", None), dict)
            and record.event.get("event") == "run_completed"
            for record in run_records
        )
        response_items: list[ModelRolloutItem] = []
        for record in run_records:
            if getattr(record, "item_kind", None) != ITEM_KIND_RESPONSE_ITEM:
                continue
            event = getattr(record, "event", None)
            if not isinstance(event, dict):
                continue
            try:
                response_items.append(validate_response_item(event))
            except Exception as exc:
                logger.warning(
                    "chat_run_events_response_item_invalid",
                    run_id=getattr(record, "run_id", None),
                    error=str(exc),
                )
        if response_items and has_completed_commit:
            items.extend(response_items)
        else:
            items.extend(_legacy_response_items(run_records))
    return items


def _rollout_response_items(records: Sequence[Any]) -> list[ModelRolloutItem] | None:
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
    items = [*base, *suffix_items]
    saw_response_item = bool(base) or any(
        getattr(record, "item_kind", None) == ITEM_KIND_RESPONSE_ITEM
        for record in records[start:]
    )

    return items if saw_response_item else None


@dataclass(frozen=True, slots=True)
class ChatRunEventsTranscriptStore:
    """chat_run_events-backed ``TranscriptStore`` (VES-168 event source).

    The single transcript truth for ContextManager as of Phase 1.5, replacing
    the interim :class:`RagRetrievalTranscriptStore`. Holds **pre-fetched**
    rollout records (duck-typed: each exposes ``run_id`` / ``item_kind`` /
    ``event``) so :meth:`history_pairs` stays synchronous and ContextManager is
    zero-change. Construct it with :meth:`from_event_store`, which performs the
    async fetch and applies rollout reconstruction.

    Coexistence contract (Phase 1.5 decision (a)): ``rag_conversations`` stays
    the curated final-interaction store (retrieval / UI / memory);
    ``chat_run_events`` is the event + transcript truth read here. The session
    actor is the single writer of both, which locks the drift the Phase warns
    about.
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
        response_items = _rollout_response_items(self.records)
        if response_items is not None:
            return _items_to_turns(response_items)
        return _rollout_turns(self.records)

    def history_messages(self) -> list[dict[str, Any]]:
        response_items = _rollout_response_items(self.records)
        if response_items is not None:
            return provider_input_from_response_items(response_items)
        messages: list[dict[str, Any]] = []
        for turn in _rollout_turns(self.records):
            messages.append({"role": "user", "content": turn.user})
            messages.append({"role": "assistant", "content": turn.assistant})
        return messages
