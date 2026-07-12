"""
PostgreSQL-backed ProposalStore on the ledger database.

Normalized tables: proposal_groups, proposal_items, proposal_revisions, plus
proposal_legacy_records for single-proposal rows.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import cast

from sqlalchemy import or_, select

from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    ProposalGroupORM,
    ProposalItemORM,
    ProposalLegacyRecordModel,
    ProposalRevisionORM,
)


def _parse_dt(value: object) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        s = value.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s)
    msg = f"expected datetime for proposal field, got {type(value)}"
    raise TypeError(msg)


def _legacy_orm_from_dict(proposal: dict[str, object]) -> ProposalLegacyRecordModel:
    ex = proposal.get("execution_result")
    return ProposalLegacyRecordModel(
        proposal_id=cast(str, proposal["proposal_id"]),
        session_id=cast(str, proposal["session_id"]),
        actor=cast(str, proposal["actor"]),
        action_type=cast(str, proposal["action_type"]),
        summary=cast(str, proposal.get("summary") or ""),
        details=dict(proposal.get("details") or {}),
        impact_snapshot=dict(proposal.get("impact_snapshot") or {}),
        payload=dict(proposal.get("payload") or {}),
        status=cast(str, proposal["status"]),
        created_at=_parse_dt(proposal["created_at"]),
        approved_at=(
            _parse_dt(proposal["approved_at"]) if proposal.get("approved_at") else None
        ),
        executed_at=(
            _parse_dt(proposal["executed_at"]) if proposal.get("executed_at") else None
        ),
        execution_result=dict(ex) if isinstance(ex, dict) else None,
    )


def _legacy_dict_from_orm(row: ProposalLegacyRecordModel) -> dict[str, object]:
    return {
        "proposal_id": row.proposal_id,
        "session_id": row.session_id,
        "actor": row.actor,
        "action_type": row.action_type,
        "summary": row.summary,
        "details": dict(row.details or {}),
        "impact_snapshot": dict(row.impact_snapshot or {}),
        "payload": dict(row.payload or {}),
        "status": row.status,
        "created_at": row.created_at,
        "approved_at": row.approved_at,
        "executed_at": row.executed_at,
        "execution_result": (
            dict(row.execution_result) if row.execution_result else None
        ),
    }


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


class PostgresProposalStore:
    """Async proposal persistence using ledger PostgreSQL."""

    async def save(self, proposal: dict[str, object]) -> None:
        proposal_id = proposal.get("proposal_id")
        if not isinstance(proposal_id, str) or not proposal_id:
            raise ValueError("proposal_id is required")

        row = _legacy_orm_from_dict(proposal)
        async with session_scope() as session:
            await session.merge(row)

    async def get(self, proposal_id: str, *, actor: str) -> dict[str, object] | None:
        async with session_scope() as session:
            stmt = select(ProposalLegacyRecordModel).where(
                ProposalLegacyRecordModel.proposal_id == proposal_id,
                ProposalLegacyRecordModel.actor == actor,
            )
            row = (await session.execute(stmt)).scalar_one_or_none()
            if row is None:
                return None
            return _legacy_dict_from_orm(row)

    async def save_group(self, document: dict[str, object]) -> None:
        group_id_any = document.get("group_id")
        if not isinstance(group_id_any, str) or not group_id_any:
            raise ValueError("group_id is required")
        group_id = group_id_any

        items = _items_list(document)
        revisions = _revisions_map(document)

        async with session_scope() as session:
            existing = await session.get(ProposalGroupORM, group_id)
            if existing is not None:
                await session.delete(existing)
                await session.flush()

            g = ProposalGroupORM(
                group_id=group_id,
                session_id=str(document["session_id"]),
                actor=str(document["actor"]),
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
            session.add(g)

            for it in sorted(items, key=lambda x: int(x.get("display_order") or 0)):
                iid = str(it["item_id"])
                legacy_raw = it.get("legacy_proposal_id")
                legacy = (
                    str(legacy_raw).strip()
                    if isinstance(legacy_raw, str) and legacy_raw.strip()
                    else None
                )
                ex = it.get("execution_result")
                item_row = ProposalItemORM(
                    item_id=iid,
                    group_id=group_id,
                    display_order=int(it.get("display_order") or 0),
                    action_type=str(it.get("action_type") or ""),
                    status=str(it.get("status") or "pending"),
                    current_revision_id=str(it["current_revision_id"]),
                    execution_result=dict(ex) if isinstance(ex, dict) else None,
                    legacy_proposal_id=legacy,
                )
                session.add(item_row)

            item_ids = {str(it["item_id"]) for it in items}
            for rev in revisions.values():
                if not isinstance(rev, dict):
                    continue
                iid = str(rev.get("item_id") or "")
                if iid not in item_ids:
                    continue
                sup = rev.get("supersedes_revision_id")
                rev_row = ProposalRevisionORM(
                    revision_id=str(rev["revision_id"]),
                    item_id=iid,
                    summary=str(rev.get("summary") or ""),
                    details=dict(rev.get("details") or {}),
                    impact_snapshot=dict(rev.get("impact_snapshot") or {}),
                    payload=dict(rev.get("payload") or {}),
                    status=str(rev.get("status") or "pending"),
                    supersedes_revision_id=str(sup) if sup else None,
                    created_at=_parse_dt(rev["created_at"]),
                )
                session.add(rev_row)

    async def get_group(self, group_id: str, *, actor: str) -> dict[str, object] | None:
        async with session_scope() as session:
            stmt = select(ProposalGroupORM).where(
                ProposalGroupORM.group_id == group_id,
                ProposalGroupORM.actor == actor,
            )
            group = (await session.execute(stmt)).scalar_one_or_none()
            if group is None:
                return None

            stmt = (
                select(ProposalItemORM)
                .where(ProposalItemORM.group_id == group_id)
                .order_by(ProposalItemORM.display_order.asc())
            )
            item_rows = (await session.execute(stmt)).scalars().all()
            if not item_rows:
                revs: list[ProposalRevisionORM] = []
            else:
                iids = [r.item_id for r in item_rows]
                rstmt = select(ProposalRevisionORM).where(
                    ProposalRevisionORM.item_id.in_(iids)
                )
                revs = list((await session.execute(rstmt)).scalars().all())

            revisions_out: dict[str, dict[str, object]] = {}
            for r in revs:
                revisions_out[r.revision_id] = {
                    "revision_id": r.revision_id,
                    "item_id": r.item_id,
                    "summary": r.summary,
                    "details": dict(r.details or {}),
                    "impact_snapshot": dict(r.impact_snapshot or {}),
                    "payload": dict(r.payload or {}),
                    "status": r.status,
                    "supersedes_revision_id": r.supersedes_revision_id,
                    "created_at": r.created_at,
                }

            items_out: list[dict[str, object]] = []
            for it in item_rows:
                legacy = it.legacy_proposal_id
                items_out.append(
                    {
                        "item_id": it.item_id,
                        "group_id": it.group_id,
                        "display_order": it.display_order,
                        "action_type": it.action_type,
                        "status": it.status,
                        "current_revision_id": it.current_revision_id,
                        "execution_result": (
                            dict(it.execution_result) if it.execution_result else None
                        ),
                        "legacy_proposal_id": legacy,
                    }
                )

            return {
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
                "items": items_out,
                "revisions": revisions_out,
            }

    async def get_alias_target(
        self,
        proposal_id: str,
        *,
        actor: str,
    ) -> tuple[str, str] | None:
        async with session_scope() as session:
            stmt = (
                select(ProposalItemORM)
                .join(
                    ProposalGroupORM,
                    ProposalGroupORM.group_id == ProposalItemORM.group_id,
                )
                .where(
                    ProposalItemORM.legacy_proposal_id == proposal_id,
                    ProposalGroupORM.actor == actor,
                )
            )
            row = (await session.execute(stmt)).scalar_one_or_none()
            if row is None:
                return None
            return (row.group_id, row.item_id)

    async def get_pending_session_ids(
        self,
        session_ids: list[str],
        *,
        actor: str,
    ) -> set[str]:
        if not session_ids:
            return set()
        now = datetime.now(timezone.utc)
        async with session_scope() as session:
            stmt = (
                select(ProposalGroupORM.session_id)
                .where(
                    ProposalGroupORM.session_id.in_(session_ids),
                    ProposalGroupORM.actor == actor,
                    ProposalGroupORM.status == "pending",
                    or_(
                        ProposalGroupORM.expires_at.is_(None),
                        ProposalGroupORM.expires_at > now,
                    ),
                )
                .distinct()
            )
            rows = (await session.execute(stmt)).scalars().all()
        return {str(session_id) for session_id in rows}
