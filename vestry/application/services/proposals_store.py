"""
Proposal store primitives for approval-gated ledger write intents.
"""

from __future__ import annotations

import asyncio
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import uuid4

from vestry.application.services.proposal_models import (
    ApprovalMode,
    ProposalApprovalPreferences,
    assert_proposal_document_successor,
    validate_proposal_group_document,
)


def _canonical_document(document: object) -> dict[str, object]:
    return validate_proposal_group_document(document).model_dump(mode="python")


class ProposalStoreVersionConflictError(RuntimeError):
    """Raised when a proposal document changed before a guarded write."""

    def __init__(self, *, current: dict[str, object]) -> None:
        super().__init__("proposal group version changed")
        self.current = current


class ProposalApprovalUnitOfWork(Protocol):
    """One locked proposal approval transaction.

    PostgreSQL implementations expose the exact session that owns both the
    proposal rows and any approval-triggered Ledger writes. In-memory stores
    expose ``None`` and still stage the proposal document atomically.
    """

    document: dict[str, object] | None
    session: Any | None

    async def get_approval_preferences(
        self, actor: str
    ) -> ProposalApprovalPreferences: ...

    async def save_group(
        self,
        document: dict[str, object],
        *,
        expected_version: int,
    ) -> None: ...


class ProposalStore(Protocol):
    async def get_approval_preferences(
        self, actor: str
    ) -> ProposalApprovalPreferences: ...

    async def set_approval_mode(
        self, actor: str, mode: ApprovalMode
    ) -> ProposalApprovalPreferences: ...

    async def get_session_summary(
        self, session_id: str, *, actor: str
    ) -> list[dict[str, object]]: ...

    async def save_group(
        self,
        document: dict[str, object],
        *,
        expected_version: int | None = None,
    ) -> None: ...

    async def get_group(
        self, group_id: str, *, actor: str
    ) -> dict[str, object] | None: ...

    async def get_groups(
        self, group_ids: list[str], *, actor: str
    ) -> dict[str, dict[str, object]]: ...

    async def get_pending_session_ids(
        self,
        session_ids: list[str],
        *,
        actor: str,
    ) -> set[str]: ...

    def approval_unit_of_work(
        self,
        group_id: str,
        *,
        actor: str,
    ) -> AbstractAsyncContextManager[ProposalApprovalUnitOfWork]: ...


class _InMemoryProposalApprovalUnitOfWork:
    def __init__(
        self,
        *,
        document: dict[str, object] | None,
        preferences: ProposalApprovalPreferences,
    ) -> None:
        self.preferences = preferences
        self.document = deepcopy(document) if document is not None else None
        self.session = None
        self.staged_document: dict[str, object] | None = None

    async def get_approval_preferences(self, actor: str) -> ProposalApprovalPreferences:
        if self.document is None or self.document.get("actor") != actor:
            return ProposalApprovalPreferences()
        return self.preferences

    async def save_group(
        self,
        document: dict[str, object],
        *,
        expected_version: int,
    ) -> None:
        if self.document is None:
            raise KeyError("proposal group not found")
        previous = validate_proposal_group_document(self.document)
        candidate = validate_proposal_group_document(document)
        current_version = int(self.document.get("version") or 0)
        if current_version != expected_version:
            raise ProposalStoreVersionConflictError(current=deepcopy(self.document))
        if document.get("group_id") != self.document.get("group_id"):
            raise ValueError("proposal group identity is immutable")
        if document.get("actor") != self.document.get("actor"):
            raise ValueError("proposal group actor is immutable")
        assert_proposal_document_successor(previous, candidate)
        self.staged_document = deepcopy(candidate.model_dump(mode="python"))


class InMemoryProposalStore:
    """Explicit process-local test store; production uses PostgreSQL."""

    def __init__(self) -> None:
        self._groups: dict[str, dict[str, object]] = {}
        self._lock = asyncio.Lock()
        self._preferences: dict[str, ProposalApprovalPreferences] = {}

    async def get_approval_preferences(self, actor: str) -> ProposalApprovalPreferences:
        async with self._lock:
            return self._preferences.get(actor, ProposalApprovalPreferences())

    async def set_approval_mode(
        self, actor: str, mode: ApprovalMode
    ) -> ProposalApprovalPreferences:
        async with self._lock:
            current = self._preferences.get(actor)
            if current is None or current.mode != mode:
                current = ProposalApprovalPreferences(
                    mode=mode, grant_id=str(uuid4()), updated_at=datetime.now(UTC)
                )
                self._preferences[actor] = current
            return current

    async def get_session_summary(
        self, session_id: str, *, actor: str
    ) -> list[dict[str, object]]:
        async with self._lock:
            groups = sorted(
                (
                    g
                    for g in self._groups.values()
                    if g.get("session_id") == session_id and g.get("actor") == actor
                ),
                key=lambda g: (str(g["created_at"]), str(g["group_id"])),
                reverse=True,
            )[:20]
            return [
                {
                    **{
                        key: g.get(key)
                        for key in (
                            "group_id",
                            "kind",
                            "title",
                            "status",
                            "version",
                        )
                    },
                    "items": len(g.get("items", [])),
                    "approved": sum(
                        i["status"] == "approved" for i in g.get("items", [])
                    ),
                    "failed": sum(i["status"] == "failed" for i in g.get("items", [])),
                }
                for g in groups
            ]

    def _replace_group_unlocked(self, document: dict[str, object]) -> None:
        canonical = _canonical_document(document)
        group_id_any = canonical.get("group_id")
        if not isinstance(group_id_any, str) or not group_id_any:
            raise ValueError("group_id is required")
        group_id = group_id_any
        self._groups[group_id] = deepcopy(canonical)

    async def save_group(
        self,
        document: dict[str, object],
        *,
        expected_version: int | None = None,
    ) -> None:
        group_id_any = document.get("group_id")
        if not isinstance(group_id_any, str) or not group_id_any:
            raise ValueError("group_id is required")

        async with self._lock:
            existing = self._groups.get(group_id_any)
            if expected_version is not None:
                if existing is None:
                    raise KeyError(f"Proposal group {group_id_any} not found")
                if int(existing.get("version") or 0) != expected_version:
                    raise ProposalStoreVersionConflictError(current=deepcopy(existing))
            elif existing is not None:
                raise ValueError(f"Proposal group {group_id_any} already exists")
            if existing is not None:
                assert_proposal_document_successor(
                    validate_proposal_group_document(existing),
                    validate_proposal_group_document(document),
                )
            self._replace_group_unlocked(document)

    @asynccontextmanager
    async def approval_unit_of_work(
        self,
        group_id: str,
        *,
        actor: str,
    ):
        async with self._lock:
            row = self._groups.get(group_id)
            if row is not None and row.get("actor") != actor:
                row = None
            unit_of_work = _InMemoryProposalApprovalUnitOfWork(
                document=row,
                preferences=self._preferences.get(actor, ProposalApprovalPreferences()),
            )
            yield unit_of_work
            if unit_of_work.staged_document is not None:
                self._replace_group_unlocked(unit_of_work.staged_document)

    async def get_group(self, group_id: str, *, actor: str) -> dict[str, object] | None:
        async with self._lock:
            row = self._groups.get(group_id)
            if row is not None and row.get("actor") != actor:
                return None
            return deepcopy(_canonical_document(row)) if row is not None else None

    async def get_groups(
        self, group_ids: list[str], *, actor: str
    ) -> dict[str, dict[str, object]]:
        async with self._lock:
            return {
                group_id: deepcopy(_canonical_document(row))
                for group_id in dict.fromkeys(group_ids)
                if (row := self._groups.get(group_id)) is not None
                and row.get("actor") == actor
            }

    async def get_pending_session_ids(
        self,
        session_ids: list[str],
        *,
        actor: str,
    ) -> set[str]:
        wanted = set(session_ids)
        if not wanted:
            return set()
        async with self._lock:
            pending: set[str] = set()
            for group in self._groups.values():
                session_id = group.get("session_id")
                if session_id not in wanted or group.get("actor") != actor:
                    continue
                if group.get("status") != "pending":
                    continue
                pending.add(str(session_id))
            return pending
