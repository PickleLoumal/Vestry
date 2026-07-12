"""
Proposal store primitives for approval-gated ledger write intents.
"""

from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime, timezone
from typing import Protocol


class ProposalStore(Protocol):
    async def save(self, proposal: dict[str, object]) -> None: ...

    async def get(
        self, proposal_id: str, *, actor: str
    ) -> dict[str, object] | None: ...

    async def save_group(self, document: dict[str, object]) -> None: ...

    async def get_group(
        self, group_id: str, *, actor: str
    ) -> dict[str, object] | None: ...

    async def get_alias_target(
        self,
        proposal_id: str,
        *,
        actor: str,
    ) -> tuple[str, str] | None: ...

    async def get_pending_session_ids(
        self,
        session_ids: list[str],
        *,
        actor: str,
    ) -> set[str]: ...


class InMemoryProposalStore:
    """
    Lightweight process-local proposal store.

    Holds legacy single-proposal rows (`proposal_id`) and grouped documents
    (`group_id`).
    """

    def __init__(self) -> None:
        self._rows: dict[str, dict[str, object]] = {}
        self._groups: dict[str, dict[str, object]] = {}
        self._proposal_alias: dict[str, tuple[str, str]] = {}
        self._lock = asyncio.Lock()

    async def save(self, proposal: dict[str, object]) -> None:
        proposal_id = proposal.get("proposal_id")
        if not isinstance(proposal_id, str) or not proposal_id:
            raise ValueError("proposal_id is required")

        async with self._lock:
            self._rows[proposal_id] = deepcopy(proposal)

    async def get(self, proposal_id: str, *, actor: str) -> dict[str, object] | None:
        async with self._lock:
            row = self._rows.get(proposal_id)
            if row is not None and row.get("actor") != actor:
                return None
            return deepcopy(row) if row is not None else None

    async def save_group(self, document: dict[str, object]) -> None:
        group_id_any = document.get("group_id")
        if not isinstance(group_id_any, str) or not group_id_any:
            raise ValueError("group_id is required")
        group_id = group_id_any

        async with self._lock:
            self._proposal_alias = {
                k: v for k, v in self._proposal_alias.items() if v[0] != group_id
            }
            self._groups[group_id] = deepcopy(document)
            items_any = document.get("items")
            if isinstance(items_any, list):
                for item_any in items_any:
                    if not isinstance(item_any, dict):
                        continue
                    lid = item_any.get("legacy_proposal_id")
                    iid = item_any.get("item_id")
                    if (
                        isinstance(lid, str)
                        and lid.strip()
                        and isinstance(iid, str)
                        and iid.strip()
                    ):
                        self._proposal_alias[lid.strip()] = (group_id, iid.strip())

    async def get_group(self, group_id: str, *, actor: str) -> dict[str, object] | None:
        async with self._lock:
            row = self._groups.get(group_id)
            if row is not None and row.get("actor") != actor:
                return None
            return deepcopy(row) if row is not None else None

    async def get_alias_target(
        self,
        proposal_id: str,
        *,
        actor: str,
    ) -> tuple[str, str] | None:
        async with self._lock:
            found = self._proposal_alias.get(proposal_id)
            if not found:
                return None
            group = self._groups.get(found[0])
            if group is None or group.get("actor") != actor:
                return None
            return tuple(found) if found else None

    async def get_pending_session_ids(
        self,
        session_ids: list[str],
        *,
        actor: str,
    ) -> set[str]:
        wanted = set(session_ids)
        if not wanted:
            return set()
        now = datetime.now(timezone.utc)
        async with self._lock:
            pending: set[str] = set()
            for group in self._groups.values():
                session_id = group.get("session_id")
                if session_id not in wanted or group.get("actor") != actor:
                    continue
                if group.get("status") != "pending":
                    continue
                expires_at = group.get("expires_at")
                if isinstance(expires_at, datetime) and expires_at <= now:
                    continue
                pending.add(str(session_id))
            return pending
