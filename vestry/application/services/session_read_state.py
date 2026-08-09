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


class SessionReadStateRepository(Protocol):
    async def get_states(
        self,
        session_ids: list[str],
        *,
        user_id: str,
    ) -> dict[str, SessionReadState]: ...

    async def mark_read(
        self,
        session_id: str,
        *,
        user_id: str,
        through_global_seq: int | None = None,
    ) -> SessionReadState | None: ...

    async def count_unread_automation_sessions(self, *, user_id: str) -> int: ...


class SessionReadStateService:
    """Own the monotonic read cursor for user-visible session activity."""

    def __init__(self, *, repository: SessionReadStateRepository) -> None:
        self._repository = repository

    async def get_state(
        self,
        *,
        session_id: str,
        user_id: str,
    ) -> SessionReadState | None:
        states = await self._repository.get_states([session_id], user_id=user_id)
        return states.get(session_id)

    async def get_states(
        self,
        session_ids: list[str],
        *,
        user_id: str,
    ) -> dict[str, SessionReadState]:
        return await self._repository.get_states(session_ids, user_id=user_id)

    async def mark_read(
        self,
        *,
        session_id: str,
        user_id: str,
        through_global_seq: int | None = None,
    ) -> SessionReadState | None:
        return await self._repository.mark_read(
            session_id,
            user_id=user_id,
            through_global_seq=through_global_seq,
        )

    async def count_unread_automation_sessions(self, *, user_id: str) -> int:
        return await self._repository.count_unread_automation_sessions(
            user_id=user_id
        )
