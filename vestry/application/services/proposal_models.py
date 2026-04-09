"""
Aggregate models for grouped ledger proposals (transaction batches).

`ProposalGroupDocument` is the persistence unit: group metadata, items, and a
revision map keyed by `revision_id`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

GroupKind = str
GroupStatus = Literal[
    "pending",
    "approved",
    "partially_approved",
    "rejected",
    "expired",
    "failed",
]
ItemStatus = Literal["pending", "approved", "rejected", "failed", "superseded"]
RevisionStatus = Literal["pending", "approved", "rejected", "failed", "superseded"]


class ProposalRevision(BaseModel):
    model_config = ConfigDict(strict=True)

    revision_id: str
    item_id: str
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)
    impact_snapshot: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)
    status: RevisionStatus = "pending"
    created_at: datetime
    supersedes_revision_id: str | None = None


class ProposalItem(BaseModel):
    model_config = ConfigDict(strict=True)

    item_id: str
    group_id: str
    display_order: int
    action_type: str
    status: ItemStatus = "pending"
    current_revision_id: str
    execution_result: dict[str, Any] | None = None
    """When set, POST /agents/approve can target this row via legacy proposal_id."""
    legacy_proposal_id: str | None = None


class ProposalGroupDocument(BaseModel):
    """Fully persisted group: metadata + items + all revisions (by id)."""

    model_config = ConfigDict(strict=True)

    group_id: str
    session_id: str
    actor: str
    kind: GroupKind
    status: GroupStatus = "pending"
    title: str
    summary: str
    version: int = 1
    created_at: datetime
    approved_at: datetime | None = None
    executed_at: datetime | None = None
    expires_at: datetime | None = None
    items: list[ProposalItem] = Field(default_factory=list)
    revisions: dict[str, ProposalRevision] = Field(default_factory=dict)

    def get_current_revision(self, item: ProposalItem) -> ProposalRevision | None:
        return self.revisions.get(item.current_revision_id)

    def require_revision(self, revision_id: str) -> ProposalRevision:
        rev = self.revisions.get(revision_id)
        if rev is None:
            raise KeyError(f"Revision {revision_id} not found")
        return rev


def new_group_id() -> str:
    return f"grp_{uuid.uuid4().hex[:12]}"


def new_item_id() -> str:
    return f"itm_{uuid.uuid4().hex[:12]}"


def new_revision_id() -> str:
    return f"rev_{uuid.uuid4().hex[:12]}"


def build_proposal_group_document(
    *,
    session_id: str,
    actor: str,
    kind: GroupKind = "proposal_group",
    title: str,
    summary: str,
    created_at: datetime | None = None,
    expires_at: datetime | None = None,
    entries: list[dict[str, Any]],
) -> ProposalGroupDocument:
    """
    Each entry dict expects:
    - action_type: str (e.g. create_transaction)
    - payload: dict
    - impact_snapshot: dict (optional)
    - summary: str
    - details: dict (optional)
    - legacy_proposal_id: str | None (optional; single-row compat)
    """
    ts = created_at or datetime.now(timezone.utc)
    group_id = new_group_id()
    items: list[ProposalItem] = []
    revisions: dict[str, ProposalRevision] = {}
    for idx, raw in enumerate(entries, start=1):
        action_type = str(raw["action_type"])
        payload = dict(raw["payload"])
        impact = dict(raw.get("impact_snapshot") or {})
        item_summary = str(raw.get("summary") or "")
        details = dict(raw.get("details") or {})
        legacy_pid = raw.get("legacy_proposal_id")
        legacy_str = str(legacy_pid) if legacy_pid else None

        item_id = new_item_id()
        revision_id = new_revision_id()
        rev = ProposalRevision(
            revision_id=revision_id,
            item_id=item_id,
            summary=item_summary,
            details=details,
            impact_snapshot=impact,
            payload=payload,
            status="pending",
            created_at=ts,
            supersedes_revision_id=None,
        )
        revisions[revision_id] = rev
        items.append(
            ProposalItem(
                item_id=item_id,
                group_id=group_id,
                display_order=idx,
                action_type=action_type,
                status="pending",
                current_revision_id=revision_id,
                execution_result=None,
                legacy_proposal_id=legacy_str,
            )
        )

    return ProposalGroupDocument(
        group_id=group_id,
        session_id=session_id,
        actor=actor,
        kind=kind,
        status="pending",
        title=title,
        summary=summary,
        version=1,
        created_at=ts,
        approved_at=None,
        executed_at=None,
        expires_at=expires_at,
        items=sorted(items, key=lambda i: i.display_order),
        revisions=revisions,
    )


def build_transaction_batch_document(
    *,
    session_id: str,
    actor: str,
    title: str,
    summary: str,
    created_at: datetime | None = None,
    expires_at: datetime | None = None,
    entries: list[dict[str, Any]],
) -> ProposalGroupDocument:
    return build_proposal_group_document(
        session_id=session_id,
        actor=actor,
        kind="transaction_batch",
        title=title,
        summary=summary,
        created_at=created_at,
        expires_at=expires_at,
        entries=entries,
    )


def document_to_proposal_group_api(document: ProposalGroupDocument) -> dict[str, Any]:
    """Tool/API payload shape: nested current_revision per item."""
    items_out: list[dict[str, Any]] = []
    for item in sorted(document.items, key=lambda i: i.display_order):
        rev = document.get_current_revision(item)
        if rev is None:
            continue
        items_out.append(
            {
                "item_id": item.item_id,
                "display_order": item.display_order,
                "action_type": item.action_type,
                "status": item.status,
                "execution_result": item.execution_result,
                "legacy_proposal_id": item.legacy_proposal_id,
                "current_revision": {
                    "revision_id": rev.revision_id,
                    "supersedes_revision_id": rev.supersedes_revision_id,
                    "summary": rev.summary,
                    "details": rev.details,
                    "impact_snapshot": rev.impact_snapshot,
                    "payload": rev.payload,
                    "status": rev.status,
                    "created_at": rev.created_at.isoformat(),
                },
            }
        )
    return {
        "group_id": document.group_id,
        "kind": document.kind,
        "status": document.status,
        "title": document.title,
        "summary": document.summary,
        "version": document.version,
        "created_at": document.created_at.isoformat(),
        "approved_at": (
            document.approved_at.isoformat() if document.approved_at else None
        ),
        "executed_at": (
            document.executed_at.isoformat() if document.executed_at else None
        ),
        "expires_at": document.expires_at.isoformat() if document.expires_at else None,
        "items": items_out,
    }


def grouped_tool_result(
    *,
    document: ProposalGroupDocument,
    summary: str,
    include_legacy_single_proposal: bool,
) -> dict[str, Any]:
    """
    LLM/tool output: proposal_group plus optional legacy proposal for one-row groups
    that carry legacy_proposal_id on the sole item.
    """
    out: dict[str, Any] = {
        "summary": summary,
        "proposal_group": document_to_proposal_group_api(document),
    }
    if include_legacy_single_proposal and len(document.items) == 1:
        item = document.items[0]
        rev = document.get_current_revision(item)
        if rev is not None and item.legacy_proposal_id:
            out["proposal"] = {
                "proposal_id": item.legacy_proposal_id,
                "session_id": document.session_id,
                "actor": document.actor,
                "action_type": item.action_type,
                "summary": rev.summary,
                "details": rev.details,
                "impact_snapshot": rev.impact_snapshot,
                "payload": rev.payload,
                "status": item.status if item.status != "superseded" else rev.status,
                "created_at": document.created_at.isoformat(),
                "approved_at": (
                    document.approved_at.isoformat() if document.approved_at else None
                ),
                "executed_at": (
                    document.executed_at.isoformat() if document.executed_at else None
                ),
                "execution_result": item.execution_result,
            }
    return out
