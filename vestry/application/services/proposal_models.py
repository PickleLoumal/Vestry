"""
Aggregate models for grouped ledger proposals (transaction batches).

`ProposalGroupDocument` is the persistence unit: group metadata, items, and a
revision map keyed by `revision_id`.
"""

from __future__ import annotations

import math
import uuid
from copy import deepcopy
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    field_validator,
    model_validator,
)
from pydantic_core import to_jsonable_python

from vestry.attribution.anchors import (
    BLOCK_ANCHOR_RENDER_CONTRACT,
    proposal_anchor,
)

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

ProposalJsonObject = dict[str, JsonValue]
_PROPOSAL_JSON_OBJECT_ADAPTER = TypeAdapter(ProposalJsonObject)


def _assert_finite_proposal_numbers(value: object, *, path: str) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{path} contains a non-finite number")
    if isinstance(value, Decimal) and not value.is_finite():
        raise ValueError(f"{path} contains a non-finite decimal")
    if isinstance(value, dict):
        for key, item in value.items():
            _assert_finite_proposal_numbers(item, path=f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_finite_proposal_numbers(item, path=f"{path}.{index}")


def canonicalize_proposal_json_object(
    value: object,
    *,
    field_name: str = "proposal JSON object",
) -> ProposalJsonObject:
    """Encode one proposal-owned object into its durable JSON representation."""

    _assert_finite_proposal_numbers(value, path=field_name)
    encoded = to_jsonable_python(
        value,
        temporal_mode="iso8601",
        timedelta_mode="iso8601",
    )
    if not isinstance(encoded, dict):
        raise TypeError(f"{field_name} must be an object")
    return _PROPOSAL_JSON_OBJECT_ADAPTER.validate_python(encoded, strict=True)


class ProposalRevision(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    revision_id: str = Field(min_length=1)
    item_id: str = Field(min_length=1)
    summary: str
    details: ProposalJsonObject = Field(default_factory=dict)
    impact_snapshot: ProposalJsonObject = Field(default_factory=dict)
    payload: ProposalJsonObject = Field(default_factory=dict)
    status: RevisionStatus = "pending"
    created_at: datetime
    supersedes_revision_id: str | None = None

    @field_validator("details", "impact_snapshot", "payload", mode="before")
    @classmethod
    def canonicalize_json_fields(cls, value: object) -> ProposalJsonObject:
        return canonicalize_proposal_json_object(value)


class ProposalItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    item_id: str = Field(min_length=1)
    group_id: str = Field(min_length=1)
    display_order: int = Field(ge=1)
    action_type: str = Field(min_length=1)
    status: ItemStatus = "pending"
    current_revision_id: str
    execution_result: ProposalJsonObject | None = None

    @field_validator("execution_result", mode="before")
    @classmethod
    def canonicalize_execution_result(
        cls,
        value: object,
    ) -> ProposalJsonObject | None:
        if value is None:
            return None
        return canonicalize_proposal_json_object(
            value,
            field_name="proposal execution result",
        )


ApprovalMode = Literal["manual", "approve_for_me", "unlimited"]


class ProposalApprovalPreferenceUpdate(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    mode: ApprovalMode


class ProposalApprovalPreferences(ProposalApprovalPreferenceUpdate):
    mode: ApprovalMode = "manual"
    grant_id: str | None = None
    updated_at: datetime | None = None

    @model_validator(mode="after")
    def require_automatic_grant(self) -> ProposalApprovalPreferences:
        if self.mode == "approve_for_me" and (
            not self.grant_id or self.updated_at is None
        ):
            raise ValueError("Automatic approval requires a saved user grant")
        return self

    @field_validator("updated_at", mode="before")
    @classmethod
    def parse_updated_at(cls, value: object) -> object:
        return datetime.fromisoformat(value) if isinstance(value, str) else value


class ProposalGroupDocument(BaseModel):
    """Fully persisted group: metadata + items + all revisions (by id)."""

    model_config = ConfigDict(strict=True, extra="forbid")

    group_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    actor: str = Field(min_length=1)
    kind: GroupKind = Field(min_length=1)
    status: GroupStatus = "pending"
    title: str
    summary: str
    version: int = Field(default=1, ge=1)
    created_at: datetime
    approved_at: datetime | None = None
    executed_at: datetime | None = None
    expires_at: datetime | None = None
    approval_grant: ProposalApprovalPreferences | None = None
    automatic_approval_error: str | None = None
    items: list[ProposalItem] = Field(min_length=1)
    revisions: dict[str, ProposalRevision] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_aggregate_graph(self) -> ProposalGroupDocument:
        item_ids = [item.item_id for item in self.items]
        if len(set(item_ids)) != len(item_ids):
            raise ValueError("proposal group contains duplicate item ids")
        if [item.display_order for item in self.items] != list(
            range(1, len(self.items) + 1)
        ):
            raise ValueError("proposal items are not in canonical display order")

        items_by_id = {item.item_id: item for item in self.items}
        revisions_by_item: dict[str, set[str]] = {
            item_id: set() for item_id in items_by_id
        }
        successor_by_revision: dict[str, str] = {}
        for revision_key, revision in self.revisions.items():
            if revision_key != revision.revision_id:
                raise ValueError(
                    "proposal revision map key does not match revision identity"
                )
            if revision.item_id not in items_by_id:
                raise ValueError("proposal revision references an unknown item")
            revisions_by_item[revision.item_id].add(revision.revision_id)
            parent_id = revision.supersedes_revision_id
            if parent_id is None:
                continue
            if parent_id == revision.revision_id:
                raise ValueError("proposal revision cannot supersede itself")
            parent = self.revisions.get(parent_id)
            if parent is None:
                raise ValueError("proposal revision supersedes an unknown revision")
            if parent.item_id != revision.item_id:
                raise ValueError("proposal revision crosses item ownership")
            if parent.created_at > revision.created_at:
                raise ValueError("proposal revision chronology moves backwards")
            if parent_id in successor_by_revision:
                raise ValueError("proposal revision history contains a branch")
            successor_by_revision[parent_id] = revision.revision_id

        for item in self.items:
            if item.group_id != self.group_id:
                raise ValueError("proposal item crosses group ownership")
            current = self.revisions.get(item.current_revision_id)
            if current is None:
                raise ValueError("proposal item current revision is missing")
            if current.item_id != item.item_id:
                raise ValueError(
                    "proposal item current revision crosses item ownership"
                )
            if current.status != item.status:
                raise ValueError("proposal item and current revision status disagree")
            if current.revision_id in successor_by_revision:
                raise ValueError(
                    "proposal item does not point at its revision chain tip"
                )

            reachable: set[str] = set()
            cursor: ProposalRevision | None = current
            while cursor is not None:
                if cursor.revision_id in reachable:
                    raise ValueError("proposal revision history contains a cycle")
                reachable.add(cursor.revision_id)
                parent_id = cursor.supersedes_revision_id
                cursor = self.revisions.get(parent_id) if parent_id else None
            if reachable != revisions_by_item[item.item_id]:
                raise ValueError("proposal revision history contains an orphan")
            for revision_id in reachable - {current.revision_id}:
                if self.revisions[revision_id].status != "superseded":
                    raise ValueError(
                        "non-current proposal revisions must be superseded"
                    )

        item_statuses = {item.status for item in self.items}
        expected_group_status = _group_status_for_item_statuses(item_statuses)
        if self.status == "expired":
            if "pending" in item_statuses:
                raise ValueError("expired proposal group contains a pending item")
        elif self.status != expected_group_status:
            raise ValueError("proposal group status disagrees with its items")
        return self

    def get_current_revision(self, item: ProposalItem) -> ProposalRevision | None:
        revision = self.revisions.get(item.current_revision_id)
        if revision is None or revision.item_id != item.item_id:
            return None
        return revision

    def require_revision(self, revision_id: str) -> ProposalRevision:
        rev = self.revisions.get(revision_id)
        if rev is None:
            raise KeyError(f"Revision {revision_id} not found")
        return rev

    def require_current_revision(self, item: ProposalItem) -> ProposalRevision:
        revision = self.get_current_revision(item)
        if revision is None:
            raise ValueError(
                f"Current revision {item.current_revision_id} does not belong to "
                f"proposal item {item.item_id}"
            )
        return revision


_TERMINAL_ITEM_STATUSES = {"approved", "rejected", "failed", "superseded"}


def _group_status_for_item_statuses(statuses: set[ItemStatus]) -> GroupStatus:
    if "failed" in statuses:
        return "failed"
    if statuses == {"approved"}:
        return "approved"
    if "approved" in statuses and statuses.issubset({"approved", "superseded"}):
        return "approved"
    if "pending" in statuses:
        return "pending"
    if "rejected" in statuses and "approved" in statuses:
        return "partially_approved"
    if "rejected" in statuses:
        return "rejected"
    if statuses == {"superseded"}:
        return "rejected"
    raise ValueError("proposal group has no valid item status topology")


def proposal_group_status_for_items(items: list[ProposalItem]) -> GroupStatus:
    return _group_status_for_item_statuses({item.status for item in items})


def validate_proposal_group_document(payload: Any) -> ProposalGroupDocument:
    """Revalidate even Pydantic instances created through unchecked model copies."""

    if isinstance(payload, ProposalGroupDocument):
        payload = payload.model_dump(mode="python")
    return ProposalGroupDocument.model_validate(payload)


def assert_proposal_document_successor(
    previous: ProposalGroupDocument,
    candidate: ProposalGroupDocument,
) -> None:
    """Reject history rewrites; only one validated lifecycle step may be persisted."""

    previous = validate_proposal_group_document(previous)
    candidate = validate_proposal_group_document(candidate)
    immutable_group_fields = (
        "group_id",
        "session_id",
        "actor",
        "kind",
        "title",
        "summary",
        "created_at",
        "expires_at",
    )
    for field_name in immutable_group_fields:
        if getattr(candidate, field_name) != getattr(previous, field_name):
            raise ValueError(f"proposal group {field_name} is immutable")
    if candidate.version != previous.version + 1:
        raise ValueError("proposal group version must advance by exactly one")

    if (
        previous.approval_grant is not None
        and candidate.approval_grant != previous.approval_grant
    ):
        raise ValueError("proposal approval grant is immutable")

    previous_items = {item.item_id: item for item in previous.items}
    candidate_items = {item.item_id: item for item in candidate.items}
    if candidate_items.keys() != previous_items.keys():
        raise ValueError("proposal group item identity set is immutable")
    for item_id, old_item in previous_items.items():
        new_item = candidate_items[item_id]
        for field_name in ("group_id", "display_order", "action_type"):
            if getattr(new_item, field_name) != getattr(old_item, field_name):
                raise ValueError(f"proposal item {field_name} is immutable")
        if new_item.status != old_item.status and (
            old_item.status != "pending"
            or new_item.status not in _TERMINAL_ITEM_STATUSES
        ):
            raise ValueError("proposal item status transition is not monotonic")
        if old_item.execution_result is not None and (
            new_item.execution_result != old_item.execution_result
        ):
            raise ValueError("proposal item execution result is immutable")
        if new_item.current_revision_id != old_item.current_revision_id:
            if new_item.current_revision_id in previous.revisions:
                raise ValueError("proposal item cannot move to an existing revision")
            new_current = candidate.require_current_revision(new_item)
            if new_current.supersedes_revision_id != old_item.current_revision_id:
                raise ValueError(
                    "proposal item current revision must append to its prior tip"
                )

    if not set(previous.revisions).issubset(candidate.revisions):
        raise ValueError("proposal revision history is append-only")
    immutable_revision_fields = (
        "revision_id",
        "item_id",
        "summary",
        "details",
        "impact_snapshot",
        "payload",
        "created_at",
        "supersedes_revision_id",
    )
    for revision_id, old_revision in previous.revisions.items():
        new_revision = candidate.revisions[revision_id]
        for field_name in immutable_revision_fields:
            if getattr(new_revision, field_name) != getattr(old_revision, field_name):
                raise ValueError(f"proposal revision {field_name} is append-only")
        if new_revision.status != old_revision.status and (
            old_revision.status != "pending"
            or new_revision.status not in _TERMINAL_ITEM_STATUSES
        ):
            raise ValueError("proposal revision status transition is not monotonic")


class ProposalToolRevision(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    revision_id: str = Field(min_length=1)
    supersedes_revision_id: str | None
    summary: str
    details: dict[str, Any]
    impact_snapshot: dict[str, Any]
    payload: dict[str, Any]
    status: RevisionStatus
    created_at: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_created_at(self) -> ProposalToolRevision:
        datetime.fromisoformat(self.created_at)
        return self


class ProposalToolItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    item_id: str = Field(min_length=1)
    display_order: int = Field(ge=1)
    action_type: str = Field(min_length=1)
    status: ItemStatus
    execution_result: ProposalJsonObject | None
    current_revision: ProposalToolRevision


class ProposalToolGroup(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    group_id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    status: GroupStatus
    title: str
    summary: str
    version: int = Field(ge=1)
    created_at: str = Field(min_length=1)
    approved_at: str | None
    executed_at: str | None
    expires_at: str | None
    approval_grant: ProposalApprovalPreferences | None = None
    automatic_approval_error: str | None = None
    items: list[ProposalToolItem] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_group_projection(self) -> ProposalToolGroup:
        for value in (
            self.created_at,
            self.approved_at,
            self.executed_at,
            self.expires_at,
        ):
            if value is not None:
                datetime.fromisoformat(value)
        item_ids = [item.item_id for item in self.items]
        if len(set(item_ids)) != len(item_ids):
            raise ValueError("proposal tool result contains duplicate item ids")
        for item in self.items:
            if item.status != item.current_revision.status:
                raise ValueError("proposal tool item and revision status disagree")
        if self.status != _group_status_for_item_statuses(
            {item.status for item in self.items}
        ):
            raise ValueError("proposal tool group status disagrees with its items")
        if self.status == "approved" and (
            not self.executed_at
            or not self.approved_at
            or any(
                item.status == "approved" and item.execution_result is None
                for item in self.items
            )
        ):
            raise ValueError("approved proposal requires committed execution receipts")
        display_order = [item.display_order for item in self.items]
        if display_order != list(range(1, len(self.items) + 1)):
            raise ValueError("proposal tool items are not in canonical display order")
        return self


class ProposalToolAnswerPart(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    type: Literal["proposal_ref"]
    group_id: str = Field(min_length=1)


class GroupedProposalToolResult(BaseModel):
    """Exact server-owned proposal interaction returned to the tool runtime."""

    model_config = ConfigDict(strict=True, extra="forbid")

    summary: str
    proposal_group: ProposalToolGroup
    answer_part: ProposalToolAnswerPart
    answer_token: str = Field(min_length=1)
    render_contract: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_anchor_identity(self) -> GroupedProposalToolResult:
        group_id = self.proposal_group.group_id
        if self.answer_part.group_id != group_id:
            raise ValueError("proposal answer part does not match proposal group")
        if self.answer_token != proposal_anchor(group_id):
            raise ValueError("proposal answer token does not match proposal group")
        if self.render_contract != BLOCK_ANCHOR_RENDER_CONTRACT:
            raise ValueError("proposal render contract is not canonical")
        return self


def validate_grouped_proposal_tool_result(payload: Any) -> dict[str, Any]:
    return GroupedProposalToolResult.model_validate(payload).model_dump(mode="json")


@lru_cache(maxsize=1)
def _grouped_proposal_tool_output_schema() -> dict[str, Any]:
    return GroupedProposalToolResult.model_json_schema()


def grouped_proposal_tool_output_schema() -> dict[str, Any]:
    """Reuse the static model schema while keeping each caller's copy isolated."""
    return deepcopy(_grouped_proposal_tool_output_schema())


def document_to_proposal_tool_group(
    document: ProposalGroupDocument,
) -> dict[str, Any]:
    """Project a newly-created group onto the canonical tool boundary."""

    projection = document_to_proposal_group_api(document)
    return ProposalToolGroup.model_validate(projection).model_dump(mode="json")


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
    """
    ts = created_at or datetime.now(UTC)
    group_id = new_group_id()
    items: list[ProposalItem] = []
    revisions: dict[str, ProposalRevision] = {}
    for idx, raw in enumerate(entries, start=1):
        action_type = str(raw["action_type"])
        payload = dict(raw["payload"])
        impact = dict(raw.get("impact_snapshot") or {})
        item_summary = str(raw.get("summary") or "")
        details = dict(raw.get("details") or {})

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
        rev = document.require_current_revision(item)
        details = rev.details
        if item.action_type == "create_installment":
            from vestry.application.services.installments import (
                InstallmentCommand,
                build_installment_preview,
            )

            preview = build_installment_preview(
                InstallmentCommand.from_mapping(rev.payload)
            )
            details = {
                **details,
                **{
                    key: float(value) if isinstance(value, Decimal) else value
                    for key, value in preview["summary"].items()
                },
                "schedule": [
                    {
                        key: float(value) if isinstance(value, Decimal) else value
                        for key, value in row.items()
                    }
                    for row in preview["schedule"]
                ],
            }
        items_out.append(
            {
                "item_id": item.item_id,
                "display_order": item.display_order,
                "action_type": item.action_type,
                "status": item.status,
                "execution_result": item.execution_result,
                "current_revision": {
                    "revision_id": rev.revision_id,
                    "supersedes_revision_id": rev.supersedes_revision_id,
                    "summary": rev.summary,
                    "details": details,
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
        "approval_grant": document.approval_grant.model_dump(mode="json")
        if document.approval_grant
        else None,
        "automatic_approval_error": document.automatic_approval_error,
        "items": items_out,
    }


def grouped_tool_result(
    *,
    document: ProposalGroupDocument,
    summary: str,
) -> dict[str, Any]:
    """LLM/tool output for grouped proposal approvals."""
    group_id = document.group_id
    if document.approval_grant and document.status == "approved":
        summary = "Approved and executed automatically by Approve for me."
    elif document.automatic_approval_error:
        summary = document.automatic_approval_error
    return validate_grouped_proposal_tool_result(
        {
            "summary": summary,
            "proposal_group": document_to_proposal_tool_group(document),
            "answer_part": {
                "type": "proposal_ref",
                "group_id": group_id,
            },
            "answer_token": proposal_anchor(group_id),
            "render_contract": BLOCK_ANCHOR_RENDER_CONTRACT,
        }
    )
