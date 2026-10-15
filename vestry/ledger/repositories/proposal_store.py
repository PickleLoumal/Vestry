"""
PostgreSQL-backed ProposalStore on the ledger database.

Normalized tables: proposal_groups, proposal_items, and proposal_revisions.
"""

from __future__ import annotations

from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import cast
from uuid import uuid4

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vestry.application.services.proposal_models import (
    ApprovalMode,
    ProposalApprovalPreferences,
    ProposalGroupDocument,
    assert_proposal_document_successor,
    validate_proposal_group_document,
)
from vestry.application.services.proposals_store import (
    ProposalStoreVersionConflictError,
)
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    ProposalApprovalPreferencesORM,
    ProposalGroupORM,
    ProposalItemORM,
    ProposalRevisionORM,
)


def _parse_dt(value: object) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str):
        s = value.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s)
    msg = f"expected datetime for proposal field, got {type(value)}"
    raise TypeError(msg)


def _revisions_map(document: dict[str, object]) -> dict[str, dict[str, object]]:
    raw = document.get("revisions")
    if not isinstance(raw, dict):
        return {}
    out: dict[str, dict[str, object]] = {}
    for rid, rev_any in raw.items():
        if isinstance(rev_any, dict):
            out[str(rid)] = rev_any
    return out


def _items_list(document: dict[str, object]) -> list[dict[str, object]]:
    raw = document.get("items")
    if not isinstance(raw, list):
        return []
    return [cast(dict[str, object], x) for x in raw if isinstance(x, dict)]


def _canonical_document(
    document: object,
) -> tuple[ProposalGroupDocument, dict[str, object]]:
    validated = validate_proposal_group_document(document)
    return validated, cast(dict[str, object], validated.model_dump(mode="python"))


async def _group_document_in_session(
    session: AsyncSession,
    *,
    group_id: str,
    actor: str,
    for_update: bool,
) -> dict[str, object] | None:
    group_stmt = select(ProposalGroupORM).where(
        ProposalGroupORM.group_id == group_id,
        ProposalGroupORM.actor == actor,
    )
    if for_update:
        group_stmt = group_stmt.with_for_update()
    group = (await session.execute(group_stmt)).scalar_one_or_none()
    if group is None:
        return None

    item_stmt = (
        select(ProposalItemORM)
        .where(ProposalItemORM.group_id == group_id)
        .order_by(ProposalItemORM.display_order.asc())
    )
    if for_update:
        item_stmt = item_stmt.with_for_update()
    item_rows = list((await session.execute(item_stmt)).scalars().all())

    revision_rows: list[ProposalRevisionORM] = []
    if item_rows:
        revision_stmt = select(ProposalRevisionORM).where(
            ProposalRevisionORM.item_id.in_([row.item_id for row in item_rows])
        )
        if for_update:
            revision_stmt = revision_stmt.with_for_update()
        revision_rows = list((await session.execute(revision_stmt)).scalars().all())

    return _group_document_from_rows(group, item_rows, revision_rows)


def _group_document_from_rows(
    group: ProposalGroupORM,
    item_rows: list[ProposalItemORM],
    revision_rows: list[ProposalRevisionORM],
) -> dict[str, object]:
    """Use the same canonical document for individual and batched reads."""
    revisions: dict[str, dict[str, object]] = {}
    for revision in revision_rows:
        revisions[revision.revision_id] = {
            "revision_id": revision.revision_id,
            "item_id": revision.item_id,
            "summary": revision.summary,
            "details": dict(revision.details or {}),
            "impact_snapshot": dict(revision.impact_snapshot or {}),
            "payload": dict(revision.payload or {}),
            "status": revision.status,
            "supersedes_revision_id": revision.supersedes_revision_id,
            "created_at": revision.created_at,
        }

    items: list[dict[str, object]] = []
    for item in item_rows:
        items.append(
            {
                "item_id": item.item_id,
                "group_id": item.group_id,
                "display_order": item.display_order,
                "action_type": item.action_type,
                "status": item.status,
                "current_revision_id": item.current_revision_id,
                "execution_result": (
                    dict(item.execution_result) if item.execution_result else None
                ),
            }
        )

    raw_document: dict[str, object] = {
        "group_id": group.group_id,
        "session_id": group.session_id,
        "actor": group.actor,
        "kind": group.kind,
        "status": group.status,
        "title": group.title,
        "summary": group.summary,
        "version": group.version,
        "created_at": group.created_at,
        "approved_at": group.approved_at,
        "executed_at": group.executed_at,
        "expires_at": group.expires_at,
        "approval_grant": group.approval_grant,
        "automatic_approval_error": group.automatic_approval_error,
        "items": items,
        "revisions": revisions,
    }
    _, canonical = _canonical_document(raw_document)
    return canonical


async def _save_group_in_session(
    session: AsyncSession,
    *,
    document: dict[str, object],
    expected_version: int | None,
    locked_document: dict[str, object] | None = None,
) -> None:
    candidate, document = _canonical_document(document)
    group_id_raw = document.get("group_id")
    if not isinstance(group_id_raw, str) or not group_id_raw:
        raise ValueError("group_id is required")
    group_id = group_id_raw
    actor = str(document["actor"])
    items = _items_list(document)
    revisions = _revisions_map(document)

    existing_stmt = (
        select(ProposalGroupORM)
        .where(ProposalGroupORM.group_id == group_id)
        .with_for_update()
    )
    group = (await session.execute(existing_stmt)).scalar_one_or_none()
    if group is None:
        if expected_version is not None:
            raise KeyError(f"Proposal group {group_id} not found")
        group = ProposalGroupORM(
            approval_grant=candidate.approval_grant.model_dump(mode="json")
            if candidate.approval_grant
            else None,
            automatic_approval_error=candidate.automatic_approval_error,
            group_id=group_id,
            session_id=str(document["session_id"]),
            actor=actor,
            kind=str(document["kind"]),
            status=str(document["status"]),
            title=str(document.get("title") or ""),
            summary=str(document.get("summary") or ""),
            version=int(document.get("version") or 1),
            created_at=_parse_dt(document["created_at"]),
            approved_at=(
                _parse_dt(document["approved_at"])
                if document.get("approved_at")
                else None
            ),
            executed_at=(
                _parse_dt(document["executed_at"])
                if document.get("executed_at")
                else None
            ),
            expires_at=(
                _parse_dt(document["expires_at"])
                if document.get("expires_at")
                else None
            ),
        )
        session.add(group)
        existing_items: dict[str, ProposalItemORM] = {}
        existing_revisions: dict[str, ProposalRevisionORM] = {}
    else:
        if group.actor != actor:
            raise KeyError(f"Proposal group {group_id} not found")
        # The approval UoW already holds the graph locks. Reuse its snapshot
        # instead of querying the same group, items and revisions again.
        current_document = locked_document
        if current_document is None:
            current_document = await _group_document_in_session(
                session,
                group_id=group_id,
                actor=actor,
                for_update=True,
            )
        if current_document is None:
            raise KeyError(f"Proposal group {group_id} not found")
        if expected_version is None:
            raise ValueError(f"Proposal group {group_id} already exists")
        if int(current_document["version"]) != expected_version:
            raise ProposalStoreVersionConflictError(current=current_document)
        current, _ = _canonical_document(current_document)
        assert_proposal_document_successor(current, candidate)

        group.approval_grant = (
            candidate.approval_grant.model_dump(mode="json")
            if candidate.approval_grant
            else None
        )
        group.automatic_approval_error = candidate.automatic_approval_error
        group.status = str(document["status"])
        group.version = int(document.get("version") or expected_version)
        group.approved_at = (
            _parse_dt(document["approved_at"]) if document.get("approved_at") else None
        )
        group.executed_at = (
            _parse_dt(document["executed_at"]) if document.get("executed_at") else None
        )
        existing_item_rows = list(
            (
                await session.execute(
                    select(ProposalItemORM)
                    .where(ProposalItemORM.group_id == group_id)
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        existing_items = {row.item_id: row for row in existing_item_rows}
        incoming_item_ids = {str(item["item_id"]) for item in items}
        if incoming_item_ids != set(existing_items):
            raise ValueError("proposal group item identity set is immutable")

        existing_revision_rows: list[ProposalRevisionORM] = []
        if existing_items:
            existing_revision_rows = list(
                (
                    await session.execute(
                        select(ProposalRevisionORM)
                        .where(ProposalRevisionORM.item_id.in_(list(existing_items)))
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
        existing_revisions = {row.revision_id: row for row in existing_revision_rows}
        if not set(existing_revisions).issubset(revisions):
            raise ValueError("proposal revision history is append-only")

    for item in sorted(items, key=lambda value: int(value.get("display_order") or 0)):
        item_id = str(item["item_id"])
        execution_result = item.get("execution_result")
        item_row = existing_items.get(item_id)
        if item_row is None:
            item_row = ProposalItemORM(item_id=item_id, group_id=group_id)
            session.add(item_row)
            item_row.display_order = int(item.get("display_order") or 0)
            item_row.action_type = str(item.get("action_type") or "")
        item_row.status = str(item.get("status") or "pending")
        item_row.current_revision_id = str(item["current_revision_id"])
        item_row.execution_result = (
            dict(execution_result) if isinstance(execution_result, dict) else None
        )

    for revision in revisions.values():
        item_id = str(revision.get("item_id") or "")
        if item_id not in {str(item["item_id"]) for item in items}:
            raise ValueError("proposal revision references an unknown item")
        revision_id = str(revision["revision_id"])
        supersedes = revision.get("supersedes_revision_id")
        revision_row = existing_revisions.get(revision_id)
        if revision_row is None:
            revision_row = ProposalRevisionORM(
                revision_id=revision_id,
                item_id=item_id,
                summary=str(revision.get("summary") or ""),
                details=dict(revision.get("details") or {}),
                impact_snapshot=dict(revision.get("impact_snapshot") or {}),
                payload=dict(revision.get("payload") or {}),
                status=str(revision.get("status") or "pending"),
                supersedes_revision_id=(str(supersedes) if supersedes else None),
                created_at=_parse_dt(revision["created_at"]),
            )
            session.add(revision_row)
        else:
            revision_row.status = str(revision.get("status") or "pending")


async def _approval_preferences(
    session: AsyncSession, actor: str, *, lock: bool = False
) -> ProposalApprovalPreferences:
    stmt = select(ProposalApprovalPreferencesORM).where(
        ProposalApprovalPreferencesORM.actor == actor
    )
    if lock:
        # FOR SHARE permits concurrent approvals, while a mode change waits for
        # admitted executions to finish. No cached grant can survive revocation.
        stmt = stmt.with_for_update(read=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    return _preference_document(row)


def _preference_document(
    row: ProposalApprovalPreferencesORM | None,
) -> ProposalApprovalPreferences:
    if row is None:
        return ProposalApprovalPreferences()
    return ProposalApprovalPreferences(
        mode=row.mode, grant_id=row.grant_id, updated_at=row.updated_at
    )


class _PostgresProposalApprovalUnitOfWork:
    def __init__(
        self,
        *,
        session: AsyncSession,
        document: dict[str, object] | None,
    ) -> None:
        self.session = session
        self.document = document

    async def get_approval_preferences(self, actor: str) -> ProposalApprovalPreferences:
        return await _approval_preferences(self.session, actor, lock=True)

    async def save_group(
        self,
        document: dict[str, object],
        *,
        expected_version: int,
    ) -> None:
        await _save_group_in_session(
            self.session,
            document=document,
            expected_version=expected_version,
            locked_document=self.document,
        )


class PostgresProposalStore:
    """Async proposal persistence using ledger PostgreSQL."""

    async def get_approval_preferences(self, actor: str) -> ProposalApprovalPreferences:
        async with session_scope() as session:
            return await _approval_preferences(session, actor)

    async def set_approval_mode(
        self, actor: str, mode: ApprovalMode
    ) -> ProposalApprovalPreferences:
        model = ProposalApprovalPreferencesORM
        stmt = insert(model).values(
            actor=actor,
            mode=mode,
            grant_id=str(uuid4()),
            updated_at=func.clock_timestamp(),
        )
        changed = model.mode != stmt.excluded.mode
        stmt = stmt.on_conflict_do_update(
            index_elements=[model.actor],
            set_={
                "mode": stmt.excluded.mode,
                "grant_id": case(
                    (changed, stmt.excluded.grant_id), else_=model.grant_id
                ),
                "updated_at": case(
                    (changed, func.clock_timestamp()), else_=model.updated_at
                ),
            },
        ).returning(model)
        async with session_scope() as session:
            return _preference_document((await session.execute(stmt)).scalar_one())

    async def get_session_summary(
        self, session_id: str, *, actor: str
    ) -> list[dict[str, object]]:
        # No revision payloads or execution receipts in conversational context.
        recent = (
            select(ProposalGroupORM)
            .where(
                ProposalGroupORM.session_id == session_id,
                ProposalGroupORM.actor == actor,
            )
            .order_by(
                ProposalGroupORM.created_at.desc(), ProposalGroupORM.group_id.desc()
            )
            .limit(20)
            .subquery()
        )
        columns = [
            recent.c[key]
            for key in (
                "group_id",
                "kind",
                "title",
                "status",
                "version",
                "created_at",
            )
        ]
        stmt = (
            select(
                *columns,
                func.count(ProposalItemORM.item_id).label("items"),
                func.count(ProposalItemORM.item_id)
                .filter(ProposalItemORM.status == "approved")
                .label("approved"),
                func.count(ProposalItemORM.item_id)
                .filter(ProposalItemORM.status == "failed")
                .label("failed"),
            )
            .outerjoin(ProposalItemORM, ProposalItemORM.group_id == recent.c.group_id)
            .group_by(*columns)
            .order_by(recent.c.created_at.desc(), recent.c.group_id.desc())
        )
        async with session_scope() as session:
            return [dict(row) for row in (await session.execute(stmt)).mappings()]

    async def save_group(
        self,
        document: dict[str, object],
        *,
        expected_version: int | None = None,
    ) -> None:
        async with session_scope() as session:
            await _save_group_in_session(
                session,
                document=document,
                expected_version=expected_version,
            )

    @asynccontextmanager
    async def approval_unit_of_work(
        self,
        group_id: str,
        *,
        actor: str,
    ):
        async with session_scope() as session:
            document = await _group_document_in_session(
                session,
                group_id=group_id,
                actor=actor,
                for_update=True,
            )
            yield _PostgresProposalApprovalUnitOfWork(
                session=session,
                document=document,
            )

    async def get_group(self, group_id: str, *, actor: str) -> dict[str, object] | None:
        async with session_scope() as session:
            return await _group_document_in_session(
                session,
                group_id=group_id,
                actor=actor,
                for_update=False,
            )

    async def get_groups(
        self, group_ids: list[str], *, actor: str
    ) -> dict[str, dict[str, object]]:
        if not group_ids:
            return {}
        async with session_scope() as session:
            groups = list(
                (
                    await session.execute(
                        select(ProposalGroupORM).where(
                            ProposalGroupORM.group_id.in_(set(group_ids)),
                            ProposalGroupORM.actor == actor,
                        )
                    )
                )
                .scalars()
                .all()
            )
            if not groups:
                return {}
            items = list(
                (
                    await session.execute(
                        select(ProposalItemORM)
                        .where(
                            ProposalItemORM.group_id.in_(
                                [group.group_id for group in groups]
                            )
                        )
                        .order_by(ProposalItemORM.display_order.asc())
                    )
                )
                .scalars()
                .all()
            )
            revisions = (
                list(
                    (
                        await session.execute(
                            select(ProposalRevisionORM).where(
                                ProposalRevisionORM.item_id.in_(
                                    [item.item_id for item in items]
                                )
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                if items
                else []
            )
            items_by_group: dict[str, list[ProposalItemORM]] = defaultdict(list)
            revisions_by_group: dict[str, list[ProposalRevisionORM]] = defaultdict(list)
            item_groups = {item.item_id: item.group_id for item in items}
            for item in items:
                items_by_group[item.group_id].append(item)
            for revision in revisions:
                revisions_by_group[item_groups[revision.item_id]].append(revision)
            return {
                group.group_id: _group_document_from_rows(
                    group,
                    items_by_group[group.group_id],
                    revisions_by_group[group.group_id],
                )
                for group in groups
            }

    async def get_pending_session_ids(
        self,
        session_ids: list[str],
        *,
        actor: str,
    ) -> set[str]:
        if not session_ids:
            return set()
        async with session_scope() as session:
            stmt = (
                select(ProposalGroupORM.session_id)
                .where(
                    ProposalGroupORM.session_id.in_(session_ids),
                    ProposalGroupORM.actor == actor,
                    ProposalGroupORM.status == "pending",
                )
                .distinct()
            )
            rows = (await session.execute(stmt)).scalars().all()
        return {str(session_id) for session_id in rows}
