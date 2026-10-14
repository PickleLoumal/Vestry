"""
Proposal lifecycle service for approval-gated ledger mutations.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from vestry.application.services.proposal_models import (
    ApprovalMode,
    ProposalApprovalPreferences,
    ProposalGroupDocument,
    ProposalItem,
    ProposalRevision,
    build_proposal_group_document,
    canonicalize_proposal_json_object,
    new_revision_id,
    proposal_group_status_for_items,
)
from vestry.application.services.proposals_store import (
    ProposalStore,
    ProposalStoreVersionConflictError,
)
from vestry.ledger.db import ledger_unit_of_work_scope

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


@dataclass(frozen=True, slots=True)
class ProposalExecutionContext:
    """Run-local identity and database transaction for one approved item."""

    group_id: str
    item_id: str
    actor: str
    session: Any | None


_proposal_execution_context: ContextVar[ProposalExecutionContext | None] = ContextVar(
    "vestry_proposal_execution_context",
    default=None,
)

_validation_cache: ContextVar[dict[str, Any] | None] = ContextVar(
    "proposal_validation_cache", default=None
)


def proposal_validation_cache() -> dict[str, Any] | None:
    return _validation_cache.get()


@asynccontextmanager
async def _batch_validation_scope():
    """Reuse reference reads within one approval, never across actors/requests."""
    token = _validation_cache.set({})
    try:
        yield
    finally:
        _validation_cache.reset(token)


def require_proposal_execution_context() -> ProposalExecutionContext:
    """Return the approval UoW visible to a transaction-aware executor."""

    context = _proposal_execution_context.get()
    if context is None:
        raise RuntimeError("proposal executor is outside an approval unit of work")
    return context


@contextmanager
def _proposal_execution_scope(context: ProposalExecutionContext):
    token = _proposal_execution_context.set(context)
    try:
        yield
    finally:
        _proposal_execution_context.reset(token)


class ProposalVersionConflictError(ValueError):
    """Raised when expected_version does not match the stored group version."""

    def __init__(self, message: str, *, document: ProposalGroupDocument) -> None:
        super().__init__(message)
        self.document = document


class ProposalRevisionContent(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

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

    async def get_approval_preferences(
        self, *, actor: str
    ) -> ProposalApprovalPreferences:
        return await self._store.get_approval_preferences(actor)

    async def set_approval_mode(
        self, *, actor: str, mode: ApprovalMode
    ) -> ProposalApprovalPreferences:
        return await self._store.set_approval_mode(actor, mode)

    async def get_pending_session_ids(
        self,
        session_ids: list[str],
        *,
        actor: str,
    ) -> set[str]:
        """Return sessions with a currently actionable proposal group."""
        return await self._store.get_pending_session_ids(session_ids, actor=actor)

    async def get_session_summary(
        self, session_id: str, *, actor: str
    ) -> list[dict[str, object]]:
        """Bounded live approval state for a follow-up, without row payloads."""
        rows = await self._store.get_session_summary(session_id, actor=actor)
        for row in rows:
            row.pop("created_at", None)
        return rows

    def _timestamp(self, *, now: datetime | None) -> datetime:
        return now or datetime.now(UTC)

    async def create_group(
        self,
        *,
        session_id: str,
        actor: str,
        kind: str = "proposal_group",
        title: str,
        summary: str,
        entries: list[dict[str, Any]],
        now: datetime | None = None,
    ) -> ProposalGroupDocument:
        preferences = await self._store.get_approval_preferences(actor)
        ts = self._timestamp(now=now)
        doc = build_proposal_group_document(
            session_id=session_id,
            actor=actor,
            kind=kind,
            title=title,
            summary=summary,
            created_at=ts,
            entries=entries,
        )
        doc = self._bind_transaction_idempotency(doc)
        await self._persist_group(doc)
        if preferences.mode != "approve_for_me":
            return doc
        try:
            return await self._approve(
                doc.group_id,
                actor=actor,
                expected_version=doc.version,
                now=now,
                approval_grant_id=preferences.grant_id,
            )
        except Exception as exc:
            # The approval UoW rolls back before this recovery transaction. Keep
            # the card addressable; never claim that a rejected write succeeded.
            from vestry.logging import get_logger

            get_logger(__name__).warning(
                "automatic_proposal_approval_incomplete",
                group_id=doc.group_id,
                error_type=type(exc).__name__,
            )
            async with self._store.approval_unit_of_work(
                doc.group_id, actor=actor
            ) as uow:
                if uow.document is None:
                    raise
                current = ProposalGroupDocument.model_validate(uow.document)
                if current.version != doc.version or current.status != "pending":
                    return current
                current = current.model_copy(
                    update={
                        "automatic_approval_error": (
                            f"Automatic approval could not complete: {str(exc)[:500]}"
                            if isinstance(exc, ValueError)
                            else (
                                "Automatic approval could not complete. "
                                "Review or retry this proposal."
                            )
                        ),
                        "version": current.version + 1,
                    }
                )
                await uow.save_group(
                    current.model_dump(mode="python"), expected_version=doc.version
                )
                return current

    def _bind_transaction_idempotency(
        self,
        doc: ProposalGroupDocument,
    ) -> ProposalGroupDocument:
        """Freeze a durable write identity at the server-owned proposal boundary."""

        revisions = dict(doc.revisions)
        for item in doc.items:
            if item.action_type != "create_transaction":
                continue
            revision = doc.require_current_revision(item)
            payload = dict(revision.payload)
            if not str(payload.get("idempotency_key") or "").strip():
                payload["idempotency_key"] = (
                    f"proposal:transaction:{doc.group_id}:{item.item_id}"
                )
                revisions[revision.revision_id] = revision.model_copy(
                    update={"payload": payload}
                )
        return doc.model_copy(update={"revisions": revisions})

    async def _append_patched_revision(
        self,
        *,
        doc: ProposalGroupDocument,
        item_index: int,
        item: ProposalItem,
        patch: dict[str, Any],
        now: datetime | None,
    ) -> tuple[ProposalItem, ProposalRevision]:
        """Append the only canonical revision shape used by edit and approval."""

        revision = doc.require_current_revision(item)
        payload = dict(revision.payload)
        editable_fields = self._editable_fields_for(item.action_type)
        if not editable_fields:
            raise ValueError(f"Action {item.action_type!r} is not editable")
        unknown = sorted(key for key in patch if key not in editable_fields)
        if unknown:
            raise ValueError(
                f"Unsupported edit fields for {item.action_type}: " + ", ".join(unknown)
            )
        for key in editable_fields:
            if key not in patch:
                continue
            if (
                key == "patch"
                and isinstance(payload.get(key), dict)
                and isinstance(patch[key], dict)
            ):
                payload[key] = {**payload[key], **patch[key]}
            else:
                payload[key] = patch[key]
        payload = await self._normalize_patched_payload_for(
            action_type=item.action_type,
            payload=payload,
            previous_payload=dict(revision.payload),
            patch=patch,
        )
        content = await self._revision_content_for(
            action_type=item.action_type,
            payload=payload,
            previous_revision=revision,
        )
        patched_revision = ProposalRevision(
            revision_id=new_revision_id(),
            item_id=item.item_id,
            summary=content.summary,
            details=dict(content.details),
            impact_snapshot=dict(content.impact_snapshot),
            payload=payload,
            status="pending",
            created_at=self._timestamp(now=now),
            supersedes_revision_id=revision.revision_id,
        )
        doc.revisions[revision.revision_id] = revision.model_copy(
            update={"status": "superseded"}
        )
        doc.revisions[patched_revision.revision_id] = patched_revision
        item = item.model_copy(
            update={"current_revision_id": patched_revision.revision_id}
        )
        doc.items[item_index] = item
        return item, patched_revision

    async def _prepare_executable_revision(
        self,
        *,
        doc: ProposalGroupDocument,
        item_index: int,
        item: ProposalItem,
        patch: dict[str, Any] | None,
        now: datetime | None,
    ) -> tuple[ProposalItem, ProposalRevision]:
        """Produce the sole server-authored revision that an executor may consume."""

        if item.action_type not in self._executors:
            raise ValueError(
                "This proposal uses an unsupported action. Prepare a new proposal."
            )
        if patch:
            return await self._append_patched_revision(
                doc=doc,
                item_index=item_index,
                item=item,
                patch=patch,
                now=now,
            )

        revision = doc.require_current_revision(item)
        payload = dict(revision.payload)
        normalized = await self._normalize_payload_for(
            action_type=item.action_type,
            payload=payload,
        )
        if normalized != revision.payload:
            raise ValueError(
                "Proposal revision payload is not canonical; regenerate or edit "
                "the proposal before approval"
            )
        return item, revision

    async def _execute_current_revision(
        self,
        *,
        doc: ProposalGroupDocument,
        item: ProposalItem,
        session: Any | None,
    ) -> tuple[ProposalRevision, dict[str, Any]]:
        """Execute exactly the immutable payload represented by the approved row."""

        revision = doc.require_current_revision(item)
        executor = self._executors[item.action_type]
        execution_context = ProposalExecutionContext(
            group_id=doc.group_id,
            item_id=item.item_id,
            actor=doc.actor,
            session=session,
        )
        with (
            _proposal_execution_scope(execution_context),
            ledger_unit_of_work_scope(session),
        ):
            execution_result = await executor(dict(revision.payload))
        return revision, canonicalize_proposal_json_object(
            execution_result,
            field_name=f"proposal executor result ({item.action_type})",
        )

    async def create_group_transaction_batch(
        self,
        *,
        session_id: str,
        actor: str,
        title: str,
        summary: str,
        entries: list[dict[str, Any]],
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
            now=now,
        )

    async def get_group_document(
        self,
        group_id: str,
        *,
        actor: str,
    ) -> ProposalGroupDocument | None:
        row = await self._store.get_group(group_id, actor=actor)
        if row is None:
            return None
        return ProposalGroupDocument.model_validate(row)

    async def get_group_documents(
        self, group_ids: list[str], *, actor: str
    ) -> dict[str, ProposalGroupDocument]:
        rows = await self._store.get_groups(group_ids, actor=actor)
        return {
            group_id: ProposalGroupDocument.model_validate(row)
            for group_id, row in rows.items()
        }

    async def approve_all(
        self,
        group_id: str,
        *,
        actor: str,
        expected_version: int | None = None,
        now: datetime | None = None,
    ) -> ProposalGroupDocument:
        return await self._approve(
            group_id,
            actor=actor,
            expected_version=expected_version,
            now=now,
        )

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
        return await self._approve(
            group_id,
            actor=actor,
            expected_version=expected_version,
            item_id=item_id,
            patch=patch,
            supersede_pending_siblings=supersede_pending_siblings,
            now=now,
        )

    @_batch_validation_scope()
    async def _approve(
        self,
        group_id: str,
        *,
        actor: str,
        expected_version: int | None,
        now: datetime | None,
        approval_grant_id: str | None = None,
        item_id: str | None = None,
        patch: dict[str, Any] | None = None,
        supersede_pending_siblings: bool = False,
    ) -> ProposalGroupDocument:
        """One locked execution path for manual, automatic and item decisions."""
        try:
            async with self._store.approval_unit_of_work(group_id, actor=actor) as uow:
                if uow.document is None:
                    raise KeyError(f"Proposal group {group_id} not found")
                doc = ProposalGroupDocument.model_validate(uow.document)
                selected = None
                if item_id is not None:
                    _, selected = self._require_group_item(
                        doc, group_id=group_id, item_id=item_id
                    )
                already_approved = (
                    selected.status if selected else doc.status
                ) == "approved"
                if already_approved:
                    if expected_version is not None and expected_version not in {
                        doc.version,
                        doc.version - 1,
                    }:
                        raise self._version_conflict(
                            doc=doc, expected_version=expected_version
                        )
                    return doc

                grant = None
                if approval_grant_id is not None:
                    grant = await uow.get_approval_preferences(actor)
                    if (
                        grant.mode != "approve_for_me"
                        or grant.grant_id != approval_grant_id
                    ):
                        return doc
                if doc.status in ("rejected", "expired", "failed"):
                    raise ValueError(
                        f"Proposal group {group_id} is not actionable ({doc.status})"
                    )
                if expected_version is not None and doc.version != expected_version:
                    raise self._version_conflict(
                        doc=doc, expected_version=expected_version
                    )
                if selected is not None and selected.status != "pending":
                    raise ValueError(f"Item {item_id} is not pending")
                pending = (
                    [selected]
                    if selected
                    else [item for item in doc.items if item.status == "pending"]
                )
                if not pending:
                    raise ValueError(f"No pending items in proposal group {group_id}")
                if doc.kind == "budget_plan" and len(pending) > 1:
                    raise ValueError("Select one budget option before execution")

                # Normalize and validate the entire batch before its first write.
                prepared = []
                for item in pending:
                    item, _ = await self._prepare_executable_revision(
                        doc=doc,
                        item_index=doc.items.index(item),
                        item=item,
                        patch=patch,
                        now=now,
                    )
                    prepared.append(item)
                for item in prepared:
                    revision, result = await self._execute_current_revision(
                        doc=doc, item=item, session=uow.session
                    )
                    doc.revisions[revision.revision_id] = revision.model_copy(
                        update={"status": "approved"}
                    )
                    doc.items[doc.items.index(item)] = item.model_copy(
                        update={"status": "approved", "execution_result": result}
                    )

                if supersede_pending_siblings:
                    for index, sibling in enumerate(doc.items):
                        if sibling.status != "pending":
                            continue
                        revision = doc.require_current_revision(sibling)
                        doc.revisions[revision.revision_id] = revision.model_copy(
                            update={"status": "superseded"}
                        )
                        doc.items[index] = sibling.model_copy(
                            update={"status": "superseded"}
                        )
                approved_at = self._timestamp(now=now)
                result_document = self._recompute_group_status(doc).model_copy(
                    update={
                        "approved_at": approved_at,
                        "executed_at": approved_at,
                        "version": doc.version + 1,
                        "automatic_approval_error": None,
                        "approval_grant": grant or doc.approval_grant,
                    }
                )
                await uow.save_group(
                    result_document.model_dump(mode="python"),
                    expected_version=doc.version,
                )
                return result_document
        except ProposalStoreVersionConflictError as exc:
            raise self._version_conflict(
                doc=ProposalGroupDocument.model_validate(exc.current),
                expected_version=expected_version,
            ) from exc

    def _version_conflict(
        self, *, doc: ProposalGroupDocument, expected_version: int | None
    ) -> ProposalVersionConflictError:
        return ProposalVersionConflictError(
            f"Proposal group version mismatch "
            f"(expected {expected_version}, got {doc.version})",
            document=doc,
        )

    def _require_group_item(
        self,
        doc: ProposalGroupDocument,
        *,
        group_id: str,
        item_id: str,
    ) -> tuple[int, ProposalItem]:
        for index, item in enumerate(doc.items):
            if item.item_id == item_id:
                return index, item
        raise KeyError(f"Item {item_id} not found in group {group_id}")

    async def reject_item(
        self,
        group_id: str,
        item_id: str,
        *,
        actor: str,
        expected_version: int | None = None,
    ) -> ProposalGroupDocument:
        doc = await self._require_group_pending(group_id, actor=actor)
        if expected_version is not None and doc.version != expected_version:
            raise ProposalVersionConflictError(
                (
                    "Proposal group version mismatch "
                    f"(expected {expected_version}, got {doc.version})"
                ),
                document=doc,
            )
        stored_version = doc.version

        item_idx, item = self._require_group_item(
            doc, group_id=group_id, item_id=item_id
        )
        if item.status != "pending":
            raise ValueError(f"Item {item_id} is not pending")

        rev = doc.require_current_revision(item)
        doc.revisions[rev.revision_id] = rev.model_copy(update={"status": "rejected"})
        doc.items[item_idx] = item.model_copy(update={"status": "rejected"})
        doc = self._recompute_group_status(doc)
        doc = doc.model_copy(update={"version": doc.version + 1})
        await self._persist_group(doc, expected_version=stored_version)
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
        doc = await self._require_group_pending(group_id, actor=actor)
        if expected_version is not None and doc.version != expected_version:
            raise ProposalVersionConflictError(
                (
                    "Proposal group version mismatch "
                    f"(expected {expected_version}, got {doc.version})"
                ),
                document=doc,
            )
        stored_version = doc.version
        item_idx, item = self._require_group_item(
            doc, group_id=group_id, item_id=item_id
        )
        if item.status != "pending":
            raise ValueError(f"Item {item_id} is not pending")

        await self._append_patched_revision(
            doc=doc,
            item_index=item_idx,
            item=item,
            patch=patch,
            now=now,
        )
        doc = doc.model_copy(update={"version": doc.version + 1})
        await self._persist_group(doc, expected_version=stored_version)
        return doc

    async def reject_all(
        self,
        group_id: str,
        *,
        actor: str,
        expected_version: int | None = None,
    ) -> ProposalGroupDocument:
        doc = await self._require_group_pending(group_id, actor=actor)
        if expected_version is not None and doc.version != expected_version:
            raise ProposalVersionConflictError(
                (
                    "Proposal group version mismatch "
                    f"(expected {expected_version}, got {doc.version})"
                ),
                document=doc,
            )
        stored_version = doc.version

        pending_items = [i for i in doc.items if i.status == "pending"]
        if not pending_items:
            raise ValueError(f"No pending items in proposal group {group_id}")

        for item in pending_items:
            rev = doc.require_current_revision(item)
            rejected_rev = rev.model_copy(update={"status": "rejected"})
            doc.revisions[rejected_rev.revision_id] = rejected_rev
            idx = doc.items.index(item)
            doc.items[idx] = item.model_copy(update={"status": "rejected"})

        doc = self._recompute_group_status(doc)
        doc = doc.model_copy(update={"version": doc.version + 1})
        await self._persist_group(doc, expected_version=stored_version)
        return doc

    def _recompute_group_status(
        self,
        doc: ProposalGroupDocument,
    ) -> ProposalGroupDocument:
        return doc.model_copy(
            update={"status": proposal_group_status_for_items(doc.items)}
        )

    async def _require_group_pending(
        self,
        group_id: str,
        *,
        actor: str,
    ) -> ProposalGroupDocument:
        doc = await self.get_group_document(group_id, actor=actor)
        if doc is None:
            raise KeyError(f"Proposal group {group_id} not found")
        if doc.status in ("expired", "approved", "rejected", "failed"):
            raise ValueError(
                f"Proposal group {group_id} is not actionable ({doc.status})"
            )
        return doc

    async def _persist_group(
        self,
        doc: ProposalGroupDocument,
        *,
        expected_version: int | None = None,
    ) -> None:
        try:
            await self._store.save_group(
                doc.model_dump(mode="python"),
                expected_version=expected_version,
            )
        except ProposalStoreVersionConflictError as exc:
            current = ProposalGroupDocument.model_validate(exc.current)
            raise self._version_conflict(
                doc=current,
                expected_version=expected_version,
            ) from exc
