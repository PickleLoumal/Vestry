from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from vestry.runtime.chat_run_events import (
    ITEM_KIND_CONTEXT_CHECKPOINT,
    ITEM_KIND_EMITTED_EVENT,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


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
    ) -> list[dict[str, str]]:
        loop_input: list[dict[str, str]] = [
            {"role": "system", "content": self._system_prompt}
        ]
        if not is_revise:
            for turn in self._store.history_pairs():
                if not turn.user or not turn.assistant:
                    continue
                loop_input.append({"role": "user", "content": turn.user})
                loop_input.append({"role": "assistant", "content": turn.assistant})
        loop_input.append({"role": "user", "content": self._query})
        if is_revise and revise_block:
            loop_input.append({"role": "system", "content": revise_block})
        return loop_input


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


def _rollout_turns(records: Sequence[Any]) -> list[ConversationTurn]:
    """Rollout reconstruction over chat_run_events rows (VES-160 Phase 1.5).

    Mirrors Codex rollout replay: **reverse-scan** for the newest
    ``context_checkpoint`` (Codex ``Compacted``) record, then **forward-replay
    the suffix** after it. Phase 1.5 reserves but never writes checkpoints, so
    the scan finds none and this degrades to a full forward replay; the seam is
    kept ready for ③ compaction without changing this code path.

    Within the replayed suffix, each chat run contributes one
    ``ConversationTurn``: the ``run_started`` event carries the user input and
    the matching ``run_completed`` event carries the user-visible assistant
    answer. Runs are emitted in ``run_started`` (chronological ``global_seq``)
    order. ``response_item`` rows (Codex ``ResponseItem``) are reserved for ③
    and intentionally not projected here.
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
            session_id, after_seq=after_seq
        )
        if exclude_run_id:
            records = [
                record
                for record in records
                if getattr(record, "run_id", None) != exclude_run_id
            ]
        return cls(records=tuple(records))

    def history_pairs(self) -> list[ConversationTurn]:
        return _rollout_turns(self.records)
