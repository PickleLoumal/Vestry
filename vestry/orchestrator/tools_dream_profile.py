"""Runtime-owned Dream snapshot and structured commit capabilities."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from vestry.agents.dream.evidence import extract_dream_snapshot_evidence
from vestry.application.services.dream_identity import resolve_runtime_dream_identity
from vestry.orchestrator.runtime_context import (
    get_runtime_automation_attempt_id,
    get_runtime_automation_id,
    get_runtime_automation_run_id,
)
from vestry.orchestrator.tool_contract import (
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolEvidenceSpec,
    ToolResultSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_result_store import project_model_output

DREAM_PROFILE_SNAPSHOT_READ_TOOL_NAME = "dream_profile_snapshot_read"
DREAM_PROFILE_COMMIT_TOOL_NAME = "dream_profile_commit"
DREAM_PROFILE_SKILL_ID = "dream-profile"
_DREAM_SNAPSHOT_MODEL_MAX_CHARS = 48_000


_DREAM_SNAPSHOT_EVIDENCE = ToolEvidenceSpec(
    extractors=(extract_dream_snapshot_evidence,),
    default_summary="Reviewed the current Dream profile and financial context",
)


class DreamConsolidationServiceLike(Protocol):
    async def snapshot(self, *, user_id: str) -> Any: ...

    async def commit(self, **kwargs: Any) -> Any: ...


def _parse_optional_uuid(value: Any, *, field: str) -> UUID | None:
    if value in {None, ""}:
        return None
    try:
        return UUID(str(value))
    except ValueError as exc:
        raise ValueError(f"{field} must be a UUID or null") from exc


_OPERATION_SCHEMA = {
    "type": "object",
    "properties": {
        "op": {
            "type": "string",
            "enum": [
                "set_title",
                "replace_block",
                "insert_block_after",
                "remove_block",
            ],
        },
        "block_id": {"type": "string", "nullable": True},
        "expected_content_hash": {"type": "string", "nullable": True},
        "after_block_id": {"type": "string", "nullable": True},
        "markdown": {"type": "string", "nullable": True},
        "title": {"type": "string", "nullable": True},
        "expected_title_hash": {"type": "string", "nullable": True},
    },
    "required": ["op"],
    "additionalProperties": False,
}


class _DreamToolResult(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _DreamBlockResult(_DreamToolResult):
    block_id: str
    content_hash: str
    markdown: str


class _DreamSnapshotProfileResult(_DreamToolResult):
    title: str
    title_hash: str
    current_revision_id: str | None
    current_revision_no: int
    exists: bool
    document_hash: str
    blocks: list[_DreamBlockResult]


class _DreamContextSectionResult(_DreamToolResult):
    key: Literal["financial_position", "budget_plan", "installments", "goals"]
    availability: Literal["available", "unavailable"]
    source: str
    as_of: str
    observed_at: str
    value: dict[str, Any] | None
    reason: str | None


class _DreamContextResult(_DreamToolResult):
    as_of: str
    observed_at: str
    sections: dict[str, _DreamContextSectionResult]


class _DreamSnapshotResult(_DreamToolResult):
    schema_version: Literal[2]
    snapshot_id: str
    availability: Literal["available", "partial", "unavailable"]
    profile: _DreamSnapshotProfileResult
    context: _DreamContextResult
    context_fingerprint: str


class _DreamCommitIssueResult(_DreamToolResult):
    code: str
    message: str


class _DreamCommitProfileResult(_DreamToolResult):
    title: str
    current_revision_id: str | None
    current_revision_no: int
    document_hash: str
    exists: bool


class _DreamCommitResult(_DreamToolResult):
    decision: Literal["update", "no_change", "blocked"]
    created_revision: bool
    evaluation_id: str | None
    committed_revision_id: str | None
    conflicts: list[_DreamCommitIssueResult]
    profile: _DreamCommitProfileResult


def _project_dream_snapshot_for_model(output: Any) -> Any:
    """Keep complete Dream semantics or fail closed before provider context."""

    if not isinstance(output, dict):
        return output
    evidence_projection = project_model_output(output, "evidence_only")
    projected = {
        key: output[key]
        for key in (
            "schema_version",
            "snapshot_id",
            "availability",
            "profile",
            "context",
            "context_fingerprint",
            "summary",
            "tool_name",
        )
        if key in output
    }
    projected["projection"] = {
        "state": "complete",
        "max_chars": _DREAM_SNAPSHOT_MODEL_MAX_CHARS,
    }
    compact_evidence = evidence_projection.get("evidence")
    if isinstance(compact_evidence, list):
        projected["evidence"] = compact_evidence
    serialized = json.dumps(
        projected,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    if len(serialized) <= _DREAM_SNAPSHOT_MODEL_MAX_CHARS:
        return projected
    return {
        "schema_version": output.get("schema_version", 2),
        "availability": "unavailable",
        "tool_name": output.get("tool_name", DREAM_PROFILE_SNAPSHOT_READ_TOOL_NAME),
        "summary": output.get(
            "summary",
            "Dream snapshot is unavailable to the model for this attempt",
        ),
        "projection": {
            "state": "unavailable",
            "reason": "model_projection_limit_exceeded",
            "max_chars": _DREAM_SNAPSHOT_MODEL_MAX_CHARS,
        },
    }


def make_dream_profile_tool_defs(
    consolidation_service: DreamConsolidationServiceLike,
    *,
    user_id_resolver: Callable[[], str] = resolve_runtime_dream_identity,
) -> tuple[ToolDef, ToolDef]:
    """Build the complete Dream snapshot -> structured commit workflow."""

    async def snapshot_handler(_arguments: dict[str, Any]) -> dict[str, Any]:
        snapshot = await consolidation_service.snapshot(user_id=user_id_resolver())
        payload = _DreamSnapshotResult.model_validate(snapshot.to_dict()).model_dump(
            mode="json",
        )
        return payload

    async def commit_handler(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await consolidation_service.commit(
            user_id=user_id_resolver(),
            snapshot_id=arguments.get("snapshot_id"),
            base_revision_id=_parse_optional_uuid(
                arguments.get("base_revision_id"),
                field="base_revision_id",
            ),
            operations=arguments.get("operations"),
            evidence_refs=arguments.get("evidence_refs") or [],
            automation_id=get_runtime_automation_id(),
            automation_run_id=get_runtime_automation_run_id(),
            automation_attempt_id=get_runtime_automation_attempt_id(),
        )
        validated = _DreamCommitResult.model_validate(result.to_dict())
        return validated.model_dump(mode="json")

    snapshot_read = ToolDef(
        name=DREAM_PROFILE_SNAPSHOT_READ_TOOL_NAME,
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=snapshot_handler,
        description_builder=(
            "Read one immutable snapshot of the authenticated user's Dream profile "
            "and the authoritative financial context allowed to update it."
        ),
        semantics=ToolSemanticsSpec(is_read_only=lambda _request: True),
        results=ToolResultSpec(
            output_schema=_DreamSnapshotResult.model_json_schema(),
            max_result_chars=_DREAM_SNAPSHOT_MODEL_MAX_CHARS,
            persist_above_chars=None,
            never_persist=True,
            fetch_tool_name=None,
            model_projector=_project_dream_snapshot_for_model,
        ),
        evidence=_DREAM_SNAPSHOT_EVIDENCE,
        catalog=ToolCatalogSpec(
            namespace="dream_profile",
            contract_version="2",
            permission_class="read",
            resource_claims=(ResourceClaim("dream_profile", "*", "read"),),
        ),
        display=ToolDisplaySpec(
            user_facing_name="Dream profile snapshot",
            group="memory",
            capability_kind="read",
            result_kind="document",
        ),
    )
    commit = ToolDef(
        name=DREAM_PROFILE_COMMIT_TOOL_NAME,
        input_schema={
            "type": "object",
            "properties": {
                "snapshot_id": {"type": "string"},
                "base_revision_id": {"type": "string", "nullable": True},
                "operations": {
                    "type": "array",
                    "items": _OPERATION_SCHEMA,
                    "maxItems": 50,
                },
                "evidence_refs": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 100,
                },
            },
            "required": [
                "snapshot_id",
                "base_revision_id",
                "operations",
                "evidence_refs",
            ],
            "additionalProperties": False,
        },
        handler=commit_handler,
        description_builder=(
            "Validate and atomically apply structured edits against one Dream "
            "snapshot. Returns update, no_change, or blocked; never accepts a "
            "whole replacement document."
        ),
        semantics=ToolSemanticsSpec(is_read_only=lambda _request: False),
        results=ToolResultSpec(
            output_schema=_DreamCommitResult.model_json_schema(),
            persist_above_chars=None,
        ),
        catalog=ToolCatalogSpec(
            namespace="dream_profile",
            contract_version="2",
            permission_class="write",
            resource_claims=(ResourceClaim("dream_profile", "*", "write"),),
        ),
        display=ToolDisplaySpec(
            user_facing_name="Dream profile commit",
            group="memory",
            capability_kind="action",
        ),
    )
    return snapshot_read, commit


__all__ = [
    "DREAM_PROFILE_COMMIT_TOOL_NAME",
    "DREAM_PROFILE_SKILL_ID",
    "DREAM_PROFILE_SNAPSHOT_READ_TOOL_NAME",
    "make_dream_profile_tool_defs",
]
