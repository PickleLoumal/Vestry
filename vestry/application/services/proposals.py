"""
Proposal lifecycle service for approval-gated ledger mutations.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from vestry.application.services.proposal_models import (
    ProposalGroupDocument,
    ProposalItem,
    ProposalRevision,
    build_proposal_group_document,
    new_revision_id,
)
from vestry.application.services.proposals_store import ProposalStore

ProposalStatus = Literal["pending", "approved", "rejected", "expired", "failed"]
ProposalExecutor = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
ProposalRevisionBuilder = Callable[
    [dict[str, Any], ProposalRevision],
    Awaitable["ProposalRevisionContent"],
]
ProposalPayloadNormalizer = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
ProposalPayloadPatchNormalizer = Callable[
    [dict[str, Any], dict[str, Any], dict[str, Any]],
    Awaitable[dict[str, Any]],
]
DEFAULT_EDITABLE_FIELDS: dict[str, tuple[str, ...]] = {
    "create_transaction": (
        "description",
        "amount",
        "currency",
        "settled_amount",
        "settled_currency",
        "category_id",
        "source_account_id",
        "destination_account_id",
        "date",
        "transaction_date",
        "type",
        "tags",
    )
}


class ProposalVersionConflictError(ValueError):
    """Raised when expected_version does not match the stored group version."""

    def __init__(self, message: str, *, document: ProposalGroupDocument) -> None:
        super().__init__(message)
        self.document = document


class ProposalRecord(BaseModel):
    model_config = ConfigDict(strict=True)

    proposal_id: str
    session_id: str
    actor: str
    action_type: str
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)
    impact_snapshot: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)
    status: ProposalStatus = "pending"
    created_at: datetime
    approved_at: datetime | None = None
    executed_at: datetime | None = None
    execution_result: dict[str, Any] | None = None


class ProposalRevisionContent(BaseModel):
    model_config = ConfigDict(strict=True)

    summary: str
    details: dict[str, Any] = Field(default_factory=dict)
    impact_snapshot: dict[str, Any] = Field(default_factory=dict)


class ProposalService:
    def __init__(
        self,
        *,
        store: ProposalStore,
        executors: dict[str, ProposalExecutor],
        revision_builders: dict[str, ProposalRevisionBuilder] | None = None,
        payload_normalizers: dict[str, ProposalPayloadNormalizer] | None = None,
        payload_patch_normalizers: dict[str, ProposalPayloadPatchNormalizer]
        | None = None,
        editable_fields: dict[str, tuple[str, ...]] | None = None,
        ttl: timedelta = timedelta(minutes=15),
    ) -> None:
        self._store = store
        self._executors = executors
        self._revision_builders = revision_builders or {}
        self._payload_normalizers = payload_normalizers or {}
        self._payload_patch_normalizers = payload_patch_normalizers or {}
        merged_editable_fields = dict(DEFAULT_EDITABLE_FIELDS)
        if editable_fields:
            merged_editable_fields.update(editable_fields)
        self._editable_fields = merged_editable_fields
        self._ttl = ttl

    async def get_pending_session_ids(
        self,
        session_ids: list[str],
        *,
        actor: str,
    ) -> set[str]:
        """Return sessions with a currently actionable proposal group."""
        return await self._store.get_pending_session_ids(session_ids, actor=actor)

    def _expiry_boundary(self, *, now: datetime | None) -> datetime:
        return now or datetime.now(timezone.utc)

    def _prepare_group_entries(
        self,
        entries: list[dict[str, Any]],
        *,
        assign_legacy_ids_for_single_item: bool,
    ) -> list[dict[str, Any]]:
        prepared = list(entries)
        if assign_legacy_ids_for_single_item and len(prepared) == 1:
            row = dict(prepared[0])
            if not row.get("legacy_proposal_id"):
                row["legacy_proposal_id"] = f"prop_{uuid.uuid4().hex[:12]}"
            prepared[0] = row
        return prepared

    async def create_group(
        self,
        *,
        session_id: str,
        actor: str,
        kind: str = "proposal_group",
        title: str,
        summary: str,
        entries: list[dict[str, Any]],
        assign_legacy_ids_for_single_item: bool = False,
        now: datetime | None = None,
    ) -> ProposalGroupDocument:
        ts = self._expiry_boundary(now=now)
        expires = ts + self._ttl
        prepared = self._prepare_group_entries(
            entries,
            assign_legacy_ids_for_single_item=assign_legacy_ids_for_single_item,
        )
        doc = build_proposal_group_document(
            session_id=session_id,
            actor=actor,
            kind=kind,
            title=title,
            summary=summary,
            created_at=ts,
            expires_at=expires,
            entries=prepared,
        )
        await self._persist_group(doc)
        return doc

    async def create_group_transaction_batch(
        self,
        *,
        session_id: str,
        actor: str,
        title: str,
        summary: str,
        entries: list[dict[str, Any]],
        assign_legacy_ids_for_single_item: bool = False,
        now: datetime | None = None,
    ) -> ProposalGroupDocument:
        """Create a transaction_batch proposal group (persisted)."""
        return await self.create_group(
            session_id=session_id,
            actor=actor,
            kind="transaction_batch",
            title=title,
            summary=summary,
            entries=entries,
            assign_legacy_ids_for_single_item=assign_legacy_ids_for_single_item,
            now=now,
        )

    async def create_single_item_group(
        self,
        *,
        session_id: str,
        actor: str,
        action_type: str,
        title: str,
        summary: str,
        item_summary: str | None = None,
        payload: dict[str, Any],
        details: dict[str, Any] | None = None,
        impact_snapshot: dict[str, Any] | None = None,
        kind: str = "proposal_group",
        assign_legacy_id: bool = False,
        now: datetime | None = None,
    ) -> ProposalGroupDocument:
        return await self.create_group(
            session_id=session_id,
            actor=actor,
            kind=kind,
            title=title,
            summary=summary,
            entries=[
                {
                    "action_type": action_type,
                    "payload": dict(payload),
                    "impact_snapshot": dict(impact_snapshot or {}),
                    "summary": item_summary if item_summary is not None else summary,
                    "details": dict(details or {}),
                }
            ],
            assign_legacy_ids_for_single_item=assign_legacy_id,
            now=now,
        )

    async def get_group_document(
        self,
        group_id: str,
        *,
        actor: str,
        now: datetime | None = None,
    ) -> ProposalGroupDocument | None:
        row = await self._store.get_group(group_id, actor=actor)
        if row is None:
            return None
        doc = ProposalGroupDocument.model_validate(row)
        expired = self._expire_group_if_needed(doc, now=now)
        if expired is not doc:
            await self._persist_group(expired)
        return expired

    async def approve_all(
        self,
        group_id: str,
        *,
        actor: str,
        expected_version: int | None = None,
        now: datetime | None = None,
    ) -> ProposalGroupDocument:
        doc = await self._require_group_pending(group_id, actor=actor, now=now)
        if expected_version is not None and doc.version != expected_version:
            raise ProposalVersionConflictError(
                (
                    "Proposal group version mismatch "
                    f"(expected {expected_version}, got {doc.version})"
                ),
                document=doc,
            )

        pending_items = [i for i in doc.items if i.status == "pending"]
        if not pending_items:
            raise ValueError(f"No pending items in proposal group {group_id}")
        for item in pending_items:
            if self._executors.get(item.action_type) is None:
                raise KeyError(
                    f"No executor registered for action {item.action_type!r}"
                )

        approved_at = self._expiry_boundary(now=now)
        try:
            for item in pending_items:
                rev = doc.require_revision(item.current_revision_id)
                executor = self._executors[item.action_type]
                result = await executor(dict(rev.payload))
                new_rev = rev.model_copy(
                    update={"status": "approved"},
                )
                doc.revisions[new_rev.revision_id] = new_rev
                idx = doc.items.index(item)
                doc.items[idx] = item.model_copy(
                    update={
                        "status": "approved",
                        "execution_result": result,
                    }
                )
        except Exception:
            fresh_row = await self._store.get_group(group_id, actor=actor)
            if fresh_row:
                fresh_doc = ProposalGroupDocument.model_validate(fresh_row)
                failed_doc = fresh_doc.model_copy(update={"status": "failed"})
                await self._persist_group(failed_doc)
            raise

        doc = doc.model_copy(
            update={
                "status": "approved",
                "approved_at": approved_at,
                "executed_at": approved_at,
                "version": doc.version + 1,
            }
        )
        await self._persist_group(doc)
        return doc

    async def approve_item(
        self,
        group_id: str,
        item_id: str,
        *,
        actor: str,
        expected_version: int | None = None,
        patch: dict[str, Any] | None = None,
        supersede_pending_siblings: bool = False,
        now: datetime | None = None,
    ) -> ProposalGroupDocument:
        doc = await self._require_group_pending(group_id, actor=actor, now=now)
        if expected_version is not None and doc.version != expected_version:
            raise ProposalVersionConflictError(
                (
                    "Proposal group version mismatch "
                    f"(expected {expected_version}, got {doc.version})"
                ),
                document=doc,
            )

        item_idx: int | None = None
        item: ProposalItem | None = None
        for idx, candidate in enumerate(doc.items):
            if candidate.item_id == item_id:
                item_idx = idx
                item = candidate
                break
        if item is None or item_idx is None:
            raise KeyError(f"Item {item_id} not found in group {group_id}")
        if item.status != "pending":
            raise ValueError(f"Item {item_id} is not pending")

        executor = self._executors.get(item.action_type)
        if executor is None:
            raise KeyError(f"No executor registered for action {item.action_type!r}")

        rev = doc.require_revision(item.current_revision_id)
        payload = dict(rev.payload)
        if patch:
            editable_fields = self._editable_fields_for(item.action_type)
            if not editable_fields:
                raise ValueError(f"Action {item.action_type!r} is not editable")
            unknown = sorted(key for key in patch if key not in editable_fields)
            if unknown:
                unsupported = ", ".join(unknown)
                raise ValueError(
                    f"Unsupported edit fields for {item.action_type}: {unsupported}"
                )
            for key in editable_fields:
                if key in patch:
                    payload[key] = patch[key]
            payload = await self._normalize_patched_payload_for(
                action_type=item.action_type,
                payload=payload,
                previous_payload=dict(rev.payload),
                patch=patch,
            )
            content = await self._revision_content_for(
                action_type=item.action_type,
                payload=payload,
                previous_revision=rev,
            )
            ts = self._expiry_boundary(now=now)
            patched_rev = ProposalRevision(
                revision_id=new_revision_id(),
                item_id=item.item_id,
                summary=content.summary,
                details=dict(content.details),
                impact_snapshot=dict(content.impact_snapshot),
                payload=payload,
                status="pending",
                created_at=ts,
                supersedes_revision_id=rev.revision_id,
            )
            doc.revisions[patched_rev.revision_id] = patched_rev
            doc.revisions[rev.revision_id] = rev.model_copy(
                update={"status": "superseded"}
            )
            item = item.model_copy(
                update={"current_revision_id": patched_rev.revision_id}
            )
            doc.items[item_idx] = item
            rev = patched_rev
        else:
            payload = await self._normalize_payload_for(
                action_type=item.action_type,
                payload=payload,
            )

        approved_at = self._expiry_boundary(now=now)
        try:
            result = await executor(dict(payload))
        except Exception as exc:
            doc.items[item_idx] = item.model_copy(
                update={
                    "status": "failed",
                    "execution_result": {"success": False, "error": str(exc)},
                }
            )
            doc.revisions[rev.revision_id] = rev.model_copy(update={"status": "failed"})
            doc = self._recompute_group_status(doc)
            doc = doc.model_copy(update={"version": doc.version + 1})
            await self._persist_group(doc)
            raise

        doc.revisions[rev.revision_id] = rev.model_copy(update={"status": "approved"})
        doc.items[item_idx] = item.model_copy(
            update={
                "status": "approved",
                "execution_result": result,
            }
        )

        if supersede_pending_siblings:
            for sibling_idx, sibling in enumerate(doc.items):
                if sibling.item_id == item.item_id or sibling.status != "pending":
                    continue
                sibling_rev = doc.require_revision(sibling.current_revision_id)
                doc.revisions[sibling_rev.revision_id] = sibling_rev.model_copy(
                    update={"status": "superseded"}
                )
                doc.items[sibling_idx] = sibling.model_copy(
                    update={"status": "superseded"}
                )

        doc = self._recompute_group_status(doc)
        doc = doc.model_copy(
            update={
                "approved_at": approved_at,
                "executed_at": approved_at,
                "version": doc.version + 1,
            }
        )
        await self._persist_group(doc)
        return doc

    async def reject_item(
        self,
        group_id: str,
        item_id: str,
        *,
        actor: str,
        expected_version: int | None = None,
        now: datetime | None = None,
    ) -> ProposalGroupDocument:
        doc = await self._require_group_pending(group_id, actor=actor, now=now)
        if expected_version is not None and doc.version != expected_version:
            raise ProposalVersionConflictError(
                (
                    "Proposal group version mismatch "
                    f"(expected {expected_version}, got {doc.version})"
                ),
                document=doc,
            )

        item_idx: int | None = None
        item: ProposalItem | None = None
        for idx, candidate in enumerate(doc.items):
            if candidate.item_id == item_id:
                item_idx = idx
                item = candidate
                break
        if item is None or item_idx is None:
            raise KeyError(f"Item {item_id} not found in group {group_id}")
        if item.status != "pending":
            raise ValueError(f"Item {item_id} is not pending")

        rev = doc.require_revision(item.current_revision_id)
        doc.revisions[rev.revision_id] = rev.model_copy(update={"status": "rejected"})
        doc.items[item_idx] = item.model_copy(update={"status": "rejected"})
        doc = self._recompute_group_status(doc)
        doc = doc.model_copy(update={"version": doc.version + 1})
        await self._persist_group(doc)
        return doc

    def _editable_fields_for(self, action_type: str) -> tuple[str, ...]:
        return self._editable_fields.get(action_type, ())

    async def _revision_content_for(
        self,
        *,
        action_type: str,
        payload: dict[str, Any],
        previous_revision: ProposalRevision,
    ) -> ProposalRevisionContent:
        builder = self._revision_builders.get(action_type)
        if builder is None:
            summary = (
                str(
                    payload.get("description")
                    or payload.get("name")
                    or previous_revision.summary
                    or action_type
                ).strip()
                or action_type
            )
            return ProposalRevisionContent(
                summary=summary,
                details=dict(previous_revision.details),
                impact_snapshot=dict(previous_revision.impact_snapshot),
            )
        return await builder(dict(payload), previous_revision)

    async def _normalize_payload_for(
        self,
        *,
        action_type: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        normalizer = self._payload_normalizers.get(action_type)
        if normalizer is None:
            return payload
        return await normalizer(dict(payload))

    async def _normalize_patched_payload_for(
        self,
        *,
        action_type: str,
        payload: dict[str, Any],
        previous_payload: dict[str, Any],
        patch: dict[str, Any],
    ) -> dict[str, Any]:
        normalizer = self._payload_patch_normalizers.get(action_type)
        if normalizer is None:
            return await self._normalize_payload_for(
                action_type=action_type,
                payload=payload,
            )
        return await normalizer(
            dict(payload),
            dict(previous_payload),
            dict(patch),
        )

    async def edit_item(
        self,
        group_id: str,
        item_id: str,
        *,
        actor: str,
        patch: dict[str, Any],
        expected_version: int | None = None,
        now: datetime | None = None,
    ) -> ProposalGroupDocument:
        doc = await self._require_group_pending(group_id, actor=actor, now=now)
        if expected_version is not None and doc.version != expected_version:
            raise ProposalVersionConflictError(
                (
                    "Proposal group version mismatch "
                    f"(expected {expected_version}, got {doc.version})"
                ),
                document=doc,
            )
        item_idx: int | None = None
        item: ProposalItem | None = None
        for i, it in enumerate(doc.items):
            if it.item_id == item_id:
                item_idx = i
                item = it
                break
        if item is None or item_idx is None:
            raise KeyError(f"Item {item_id} not found in group {group_id}")
        if item.status != "pending":
            raise ValueError(f"Item {item_id} is not pending")

        old_rev = doc.require_revision(item.current_revision_id)
        new_payload = dict(old_rev.payload)
        editable_fields = self._editable_fields_for(item.action_type)
        if not editable_fields:
            raise ValueError(f"Action {item.action_type!r} is not editable")

        unknown = sorted(key for key in patch if key not in editable_fields)
        if unknown:
            raise ValueError(
                f"Unsupported edit fields for {item.action_type}: {', '.join(unknown)}"
            )

        for key in editable_fields:
            if key in patch:
                if (
                    key == "patch"
                    and isinstance(new_payload.get(key), dict)
                    and isinstance(patch[key], dict)
                ):
                    new_payload[key] = {**new_payload[key], **patch[key]}
                else:
                    new_payload[key] = patch[key]
        new_payload = await self._normalize_patched_payload_for(
            action_type=item.action_type,
            payload=new_payload,
            previous_payload=dict(old_rev.payload),
            patch=patch,
        )

        content = await self._revision_content_for(
            action_type=item.action_type,
            payload=new_payload,
            previous_revision=old_rev,
        )

        ts = self._expiry_boundary(now=now)
        new_rev = ProposalRevision(
            revision_id=new_revision_id(),
            item_id=item.item_id,
            summary=content.summary,
            details=dict(content.details),
            impact_snapshot=dict(content.impact_snapshot),
            payload=new_payload,
            status="pending",
            created_at=ts,
            supersedes_revision_id=old_rev.revision_id,
        )
        doc.revisions[new_rev.revision_id] = new_rev
        old_rev_sup = old_rev.model_copy(update={"status": "superseded"})
        doc.revisions[old_rev_sup.revision_id] = old_rev_sup

        doc.items[item_idx] = item.model_copy(
            update={"current_revision_id": new_rev.revision_id}
        )
        doc = doc.model_copy(update={"version": doc.version + 1})
        await self._persist_group(doc)
        return doc

    async def reject_all(
        self,
        group_id: str,
        *,
        actor: str,
        expected_version: int | None = None,
        now: datetime | None = None,
    ) -> ProposalGroupDocument:
        doc = await self._require_group_pending(group_id, actor=actor, now=now)
        if expected_version is not None and doc.version != expected_version:
            raise ProposalVersionConflictError(
                (
                    "Proposal group version mismatch "
                    f"(expected {expected_version}, got {doc.version})"
                ),
                document=doc,
            )

        pending_items = [i for i in doc.items if i.status == "pending"]
        if not pending_items:
            raise ValueError(f"No pending items in proposal group {group_id}")

        for item in pending_items:
            rev = doc.require_revision(item.current_revision_id)
            rejected_rev = rev.model_copy(update={"status": "rejected"})
            doc.revisions[rejected_rev.revision_id] = rejected_rev
            idx = doc.items.index(item)
            doc.items[idx] = item.model_copy(update={"status": "rejected"})

        doc = self._recompute_group_status(doc)
        doc = doc.model_copy(update={"version": doc.version + 1})
        await self._persist_group(doc)
        return doc

    async def create_proposal(
        self,
        *,
        session_id: str,
        actor: str,
        action_type: str,
        payload: dict[str, Any],
        impact_snapshot: dict[str, Any] | None = None,
        summary: str,
        details: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> ProposalRecord:
        created_at = self._expiry_boundary(now=now)
        record = ProposalRecord(
            proposal_id=f"prop_{uuid.uuid4().hex[:12]}",
            session_id=session_id,
            actor=actor,
            action_type=action_type,
            summary=summary,
            details=dict(details or {}),
            impact_snapshot=dict(impact_snapshot or {}),
            payload=dict(payload),
            created_at=created_at,
        )
        await self._store.save(record.model_dump(mode="python"))
        return record

    async def get_proposal(
        self,
        proposal_id: str,
        *,
        actor: str,
        now: datetime | None = None,
    ) -> ProposalRecord | None:
        row = await self._store.get(proposal_id, actor=actor)
        if row is not None:
            record = ProposalRecord.model_validate(row)
            if self._is_expired(record, now=now):
                expired = record.model_copy(update={"status": "expired"})
                await self._persist(expired)
                return expired
            return record

        alias = await self._store.get_alias_target(proposal_id, actor=actor)
        if alias is None:
            return None
        group_id, item_id = alias
        doc = await self.get_group_document(group_id, actor=actor, now=now)
        if doc is None:
            return None
        return self._proposal_record_from_group_item(doc, item_id, proposal_id)

    async def reject_proposal(
        self,
        proposal_id: str,
        *,
        actor: str,
        now: datetime | None = None,
    ) -> ProposalRecord:
        row = await self._store.get(proposal_id, actor=actor)
        if row is not None:
            record = await self._require_pending(proposal_id, actor=actor, now=now)
            rejected = record.model_copy(update={"status": "rejected"})
            await self._persist(rejected)
            return rejected

        alias = await self._store.get_alias_target(proposal_id, actor=actor)
        if alias is None:
            raise KeyError(f"Proposal {proposal_id} not found")
        group_id, item_id = alias
        doc = await self._require_group_pending(group_id, actor=actor, now=now)
        item = self._find_item(doc, item_id)
        if item is None:
            raise KeyError(f"Proposal {proposal_id} not found")
        if item.legacy_proposal_id != proposal_id:
            raise KeyError(f"Proposal {proposal_id} not found")
        rev = doc.require_revision(item.current_revision_id)
        new_rev = rev.model_copy(update={"status": "rejected"})
        doc.revisions[new_rev.revision_id] = new_rev
        idx = doc.items.index(item)
        doc.items[idx] = item.model_copy(update={"status": "rejected"})
        doc = self._recompute_group_status(doc)
        doc = doc.model_copy(update={"version": doc.version + 1})
        await self._persist_group(doc)
        return self._proposal_record_from_group_item(doc, item_id, proposal_id)

    async def approve_proposal(
        self,
        proposal_id: str,
        *,
        actor: str,
        now: datetime | None = None,
    ) -> ProposalRecord:
        existing = await self.get_proposal(proposal_id, actor=actor, now=now)
        if existing is None:
            raise KeyError(f"Proposal {proposal_id} not found")
        if existing.status == "approved":
            return existing
        if existing.status != "pending":
            raise ValueError(f"Proposal {proposal_id} is not pending")

        row = await self._store.get(proposal_id, actor=actor)
        if row is not None:
            return await self._approve_legacy_record(proposal_id, actor=actor, now=now)

        alias = await self._store.get_alias_target(proposal_id, actor=actor)
        if alias is None:
            raise KeyError(f"Proposal {proposal_id} not found")
        group_id, item_id = alias
        doc = await self._require_group_pending(group_id, actor=actor, now=now)
        item = self._find_item(doc, item_id)
        if item is None or item.legacy_proposal_id != proposal_id:
            raise KeyError(f"Proposal {proposal_id} not found")

        executor = self._executors.get(item.action_type)
        if executor is None:
            raise KeyError(f"No executor registered for action {item.action_type!r}")

        approved_at = self._expiry_boundary(now=now)
        rev = doc.require_revision(item.current_revision_id)
        try:
            result = await executor(dict(rev.payload))
        except Exception as exc:
            idx = doc.items.index(item)
            doc.items[idx] = item.model_copy(
                update={
                    "status": "failed",
                    "execution_result": {"success": False, "error": str(exc)},
                }
            )
            failed_rev = rev.model_copy(update={"status": "failed"})
            doc.revisions[failed_rev.revision_id] = failed_rev
            doc = self._recompute_group_status(doc)
            doc = doc.model_copy(update={"version": doc.version + 1})
            await self._persist_group(doc)
            raise

        ok_rev = rev.model_copy(update={"status": "approved"})
        doc.revisions[ok_rev.revision_id] = ok_rev
        idx = doc.items.index(item)
        doc.items[idx] = item.model_copy(
            update={
                "status": "approved",
                "execution_result": result,
            }
        )
        doc = self._recompute_group_status(doc)
        doc = doc.model_copy(
            update={
                "approved_at": approved_at,
                "executed_at": approved_at,
                "version": doc.version + 1,
            }
        )
        await self._persist_group(doc)
        return self._proposal_record_from_group_item(doc, item_id, proposal_id)

    async def _approve_legacy_record(
        self,
        proposal_id: str,
        *,
        actor: str,
        now: datetime | None,
    ) -> ProposalRecord:
        existing = await self._require_pending(proposal_id, actor=actor, now=now)
        executor = self._executors.get(existing.action_type)
        if executor is None:
            raise KeyError(
                f"No executor registered for action {existing.action_type!r}"
            )

        approved_at = self._expiry_boundary(now=now)
        try:
            result = await executor(dict(existing.payload))
        except Exception as exc:
            failed = existing.model_copy(
                update={
                    "status": "failed",
                    "approved_at": approved_at,
                    "execution_result": {"success": False, "error": str(exc)},
                }
            )
            await self._persist(failed)
            raise

        approved = existing.model_copy(
            update={
                "status": "approved",
                "approved_at": approved_at,
                "executed_at": approved_at,
                "execution_result": result,
            }
        )
        await self._persist(approved)
        return approved

    def _proposal_record_from_group_item(
        self,
        doc: ProposalGroupDocument,
        item_id: str,
        proposal_id: str,
    ) -> ProposalRecord:
        item = self._find_item(doc, item_id)
        if item is None:
            raise KeyError(item_id)
        rev = doc.get_current_revision(item)
        if rev is None:
            raise KeyError(item_id)
        st: ProposalStatus = "pending"
        if item.status == "approved":
            st = "approved"
        elif item.status in ("rejected", "failed"):
            st = item.status  # type: ignore[assignment]
        elif item.status == "superseded" or doc.status == "expired":
            st = "expired"

        executed_at = doc.executed_at if item.status == "approved" else None
        approved_row = doc.approved_at if item.status == "approved" else None

        return ProposalRecord(
            proposal_id=proposal_id,
            session_id=doc.session_id,
            actor=doc.actor,
            action_type=item.action_type,
            summary=rev.summary,
            details=dict(rev.details),
            impact_snapshot=dict(rev.impact_snapshot),
            payload=dict(rev.payload),
            status=st,
            created_at=doc.created_at,
            approved_at=approved_row,
            executed_at=executed_at,
            execution_result=item.execution_result,
        )

    def _find_item(
        self,
        doc: ProposalGroupDocument,
        item_id: str,
    ) -> ProposalItem | None:
        for it in doc.items:
            if it.item_id == item_id:
                return it
        return None

    def _recompute_group_status(
        self,
        doc: ProposalGroupDocument,
    ) -> ProposalGroupDocument:
        stats = {i.status for i in doc.items}
        if "failed" in stats:
            return doc.model_copy(update={"status": "failed"})
        if stats == {"approved"}:
            return doc.model_copy(update={"status": "approved"})
        if "approved" in stats and stats.issubset({"approved", "superseded"}):
            return doc.model_copy(update={"status": "approved"})
        if "pending" in stats:
            return doc.model_copy(update={"status": "pending"})
        if "rejected" in stats and "approved" in stats:
            return doc.model_copy(update={"status": "partially_approved"})
        if "rejected" in stats:
            return doc.model_copy(update={"status": "rejected"})
        if stats == {"superseded"}:
            return doc.model_copy(update={"status": "rejected"})
        return doc.model_copy(update={"status": "pending"})

    async def _require_group_pending(
        self,
        group_id: str,
        *,
        actor: str,
        now: datetime | None = None,
    ) -> ProposalGroupDocument:
        doc = await self.get_group_document(group_id, actor=actor, now=now)
        if doc is None:
            raise KeyError(f"Proposal group {group_id} not found")
        if doc.status in ("expired", "approved", "rejected", "failed"):
            raise ValueError(
                f"Proposal group {group_id} is not actionable ({doc.status})"
            )
        return doc

    def _expire_group_if_needed(
        self,
        doc: ProposalGroupDocument,
        *,
        now: datetime | None = None,
    ) -> ProposalGroupDocument:
        if doc.status != "pending":
            return doc
        if doc.expires_at is None:
            return doc
        current = self._expiry_boundary(now=now)
        if current < doc.expires_at:
            return doc
        items = [
            item.model_copy(update={"status": "superseded"})
            if item.status == "pending"
            else item
            for item in doc.items
        ]
        return doc.model_copy(update={"status": "expired", "items": items})

    async def _persist_group(self, doc: ProposalGroupDocument) -> None:
        await self._store.save_group(doc.model_dump(mode="python"))

    async def _require_pending(
        self,
        proposal_id: str,
        *,
        actor: str,
        now: datetime | None = None,
    ) -> ProposalRecord:
        record = await self.get_proposal(proposal_id, actor=actor, now=now)
        if record is None:
            raise KeyError(f"Proposal {proposal_id} not found")
        if record.status != "pending":
            raise ValueError(f"Proposal {proposal_id} is not pending")
        return record

    async def _persist(self, record: ProposalRecord) -> None:
        await self._store.save(record.model_dump(mode="python"))

    def _is_expired(
        self,
        record: ProposalRecord,
        *,
        now: datetime | None = None,
    ) -> bool:
        if record.status != "pending":
            return False
        current = self._expiry_boundary(now=now)
        return current >= record.created_at + self._ttl
