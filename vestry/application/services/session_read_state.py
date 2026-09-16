"""Session attention and read-cursor application contract."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

ATTENTION_TURN_STATUSES = ("completed", "failed", "interrupted")
ATTENTION_SIDECAR_METHODS = ("vestry/toolPermission/requested",)


@dataclass(frozen=True, slots=True)
class SessionReadState:
    session_id: str
    last_read_global_seq: int
    latest_attention_global_seq: int

    @property
    def is_unread(self) -> bool:
        return self.latest_attention_global_seq > self.last_read_global_seq


class SessionReadStateStore(Protocol):
    async def get_states(
        self,
        session_ids: list[str],
        *,
        user_id: str,
    ) -> dict[str, SessionReadState]: ...

    async def mark_read(
        self,
        *,
        session_id: str,
        user_id: str,
        through_global_seq: int,
    ) -> SessionReadState | None: ...
