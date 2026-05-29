from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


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
