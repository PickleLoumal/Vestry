"""Runtime-owned Dream snapshot and structured commit capabilities."""
# ruff: noqa: RUF001

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from typing import Any, Literal, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.agents.dream.evidence import extract_dream_snapshot_evidence
from vestry.application.services.dream_identity import resolve_runtime_dream_identity
from vestry.attribution.scope import scope_fingerprint
from vestry.automation.publication import AutomationFinalizationDraft
from vestry.orchestrator.runtime_context import (
    get_runtime_automation_attempt_id,
    get_runtime_automation_id,
    get_runtime_automation_run_id,
    get_runtime_run_id,
)
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolEvidenceSpec,
    ToolResultSpec,
    ToolRuntimeSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_result_store import project_model_output

DREAM_PROFILE_SNAPSHOT_READ_TOOL_NAME = "dream_profile_snapshot_read"
DREAM_PROFILE_COMMIT_TOOL_NAME = "dream_profile_commit"
DREAM_PROFILE_SKILL_ID = "dream-profile"
_DREAM_SNAPSHOT_MODEL_MAX_CHARS = 48_000
_SHA256_PATTERN = r"^[a-f0-9]{64}$"


_DREAM_SNAPSHOT_EVIDENCE = ToolEvidenceSpec(
    extractors=(extract_dream_snapshot_evidence,),
    default_summary="Reviewed the current Dream profile and financial context",
    requires_evidence=True,
)


class DreamConsolidationServiceLike(Protocol):
    async def snapshot(self, *, user_id: str) -> Any: ...

    async def commit(self, **kwargs: Any) -> Any: ...


class AutomationMemoryStagerLike(Protocol):
    async def stage_memory_update(
        self,
        *,
        chat_run_id: str,
        bullets: tuple[str, ...],
    ) -> Any: ...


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
        "block_id": {"type": ["string", "null"]},
        "after_block_id": {"type": ["string", "null"]},
        "markdown": {"type": ["string", "null"]},
        "title": {"type": ["string", "null"]},
        "basis": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["snapshot_evidence", "profile_maintenance"],
                },
                "refs": {
                    "type": ["array", "null"],
                    "items": {"type": "string"},
                    "maxItems": 100,
                },
                "reason": {
                    "anyOf": [
                        {
                            "type": "string",
                            "enum": [
                                "deduplicate",
                                "remove_stale",
                                "narrow_claim",
                                "restructure",
                            ],
                        },
                        {"type": "null"},
                    ],
                },
            },
            "required": ["kind"],
            "additionalProperties": False,
        },
    },
    "required": ["op", "basis"],
    "additionalProperties": False,
}


class _DreamToolResult(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _DreamBlockResult(_DreamToolResult):
    block_id: str
    content_hash: str = Field(pattern=_SHA256_PATTERN)
    markdown: str


class _DreamSnapshotProfileResult(_DreamToolResult):
    title: str
    title_hash: str = Field(pattern=_SHA256_PATTERN)
    current_revision_id: str | None
    current_revision_no: int
    exists: bool
    document_hash: str = Field(pattern=_SHA256_PATTERN)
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
    timezone: str
    observed_at: str
    sections: dict[str, _DreamContextSectionResult]


class _DreamQueryScopeResult(_DreamToolResult):
    ledger_id: str
    entity_scope: str
    as_of: str
    timezone: str
    reporting_currency: str | None
    source_types: list[str]
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_scope_identity(self) -> _DreamQueryScopeResult:
        if self.entity_scope != f"ledger:{self.ledger_id}":
            raise ValueError("Dream query scope ledger identity mismatch")
        date.fromisoformat(self.as_of)
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Dream query scope timezone is invalid") from exc
        if self.reporting_currency is not None and (
            len(self.reporting_currency) != 3
            or not self.reporting_currency.isalpha()
            or not self.reporting_currency.isupper()
        ):
            raise ValueError("Dream query scope currency is not canonical")
        expected = scope_fingerprint(self.model_dump(exclude={"scope_fingerprint"}))
        if self.scope_fingerprint != expected:
            raise ValueError("Dream query scope fingerprint mismatch")
        return self


class _DreamSnapshotResult(_DreamToolResult):
    schema_version: Literal[3]
    snapshot_id: str = Field(pattern=_SHA256_PATTERN)
    availability: Literal["available", "partial", "unavailable"]
    profile: _DreamSnapshotProfileResult
    context: _DreamContextResult
    context_fingerprint: str = Field(pattern=_SHA256_PATTERN)
    query_scope: _DreamQueryScopeResult
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_scope_fingerprint(self) -> _DreamSnapshotResult:
        if self.scope_fingerprint != self.query_scope.scope_fingerprint:
            raise ValueError("Dream result scope fingerprint mismatch")
        return self


class _DreamCommitIssueResult(_DreamToolResult):
    code: Literal[
        "snapshot_not_found",
        "stale_profile_revision",
        "concurrent_revision",
    ]
    message: str


class _DreamCommitProfileResult(_DreamToolResult):
    title: str
    current_revision_id: str | None
    current_revision_no: int
    document_hash: str = Field(pattern=_SHA256_PATTERN)
    exists: bool


class _DreamCommitResult(_DreamToolResult):
    decision: Literal["update", "no_change", "blocked"]
    created_revision: bool
    evaluation_id: str | None
    committed_revision_id: str | None
    conflicts: list[_DreamCommitIssueResult]
    profile: _DreamCommitProfileResult


def _project_dream_snapshot_for_model(output: Any) -> Any:
    """Keep identity and bounded edit context without leaking raw ledger numbers."""

    if not isinstance(output, dict):
        return output
    evidence_projection = project_model_output(output, "evidence_only")
    raw_profile = output.get("profile")
    profile = dict(raw_profile) if isinstance(raw_profile, dict) else {}
    raw_blocks = profile.pop("blocks", [])
    profile.pop("title_hash", None)
    profile.pop("document_hash", None)
    blocks = raw_blocks if isinstance(raw_blocks, list) else []
    raw_context = output.get("context")
    context: dict[str, Any] = {}
    if isinstance(raw_context, dict):
        context = {
            key: raw_context[key]
            for key in ("as_of", "timezone", "observed_at")
            if key in raw_context
        }
        raw_sections = raw_context.get("sections")
        if isinstance(raw_sections, dict):
            context["sections"] = {
                key: {
                    field: section[field]
                    for field in (
                        "key",
                        "availability",
                        "source",
                        "as_of",
                        "observed_at",
                        "reason",
                    )
                    if isinstance(section, dict) and field in section
                }
                for key, section in raw_sections.items()
                if isinstance(section, dict)
            }

    projected = {
        key: output[key]
        for key in (
            "schema_version",
            "snapshot_id",
            "availability",
            "query_scope",
            "scope_fingerprint",
            "summary",
            "tool_name",
        )
        if key in output
    }
    projected["profile"] = profile
    projected["context"] = context
    compact_evidence = evidence_projection.get("evidence")
    model_evidence = (
        [
            {
                **item,
                "dream_ref": _dream_evidence_ref(item.get("field")),
            }
            for item in compact_evidence
            if isinstance(item, dict)
        ]
        if isinstance(compact_evidence, list)
        else []
    )

    projected_blocks: list[dict[str, Any]] = []
    omitted_block_ids: list[str] = []
    projection = {
        "state": "complete",
        "max_chars": _DREAM_SNAPSHOT_MODEL_MAX_CHARS,
        "omitted_block_ids": omitted_block_ids,
        "omitted_evidence_count": 0,
    }
    projected["projection"] = projection
    for raw_block in blocks:
        if not isinstance(raw_block, dict):
            continue
        candidate = {
            key: raw_block[key] for key in ("block_id", "markdown") if key in raw_block
        }
        trial = {
            **projected,
            "profile": {**profile, "blocks": [*projected_blocks, candidate]},
        }
        if _json_chars(trial) <= _DREAM_SNAPSHOT_MODEL_MAX_CHARS:
            projected_blocks.append(candidate)
            continue
        block_id = str(candidate.get("block_id") or "").strip()
        omitted_block_ids.append(block_id)
        placeholder = {
            "block_id": block_id,
            "markdown": "",
            "projection_state": "omitted",
        }
        placeholder_trial = {
            **projected,
            "profile": {**profile, "blocks": [*projected_blocks, placeholder]},
        }
        if _json_chars(placeholder_trial) <= _DREAM_SNAPSHOT_MODEL_MAX_CHARS:
            projected_blocks.append(placeholder)
    projected["profile"] = {**profile, "blocks": projected_blocks}
    if omitted_block_ids:
        projection["state"] = "partial"

    # The profile document is the editable input and therefore owns the model
    # budget before its supporting evidence catalog. Add the complete compact
    # catalog only after every fitting profile block has been retained, then
    # trim the deterministic tail. This prevents evidence that will be omitted
    # anyway from crowding out an otherwise-small editable block.
    projected["evidence"] = model_evidence
    evidence = projected["evidence"]
    while _json_chars(projected) > _DREAM_SNAPSHOT_MODEL_MAX_CHARS and evidence:
        evidence.pop()
        projection["state"] = "partial"
        projection["omitted_evidence_count"] += 1

    if _json_chars(projected) > _DREAM_SNAPSHOT_MODEL_MAX_CHARS:
        projected["profile"]["blocks"] = []
        projection["state"] = "partial"
        projection["all_blocks_omitted"] = True
    if _json_chars(projected) > _DREAM_SNAPSHOT_MODEL_MAX_CHARS:
        projected.pop("summary", None)
        projected["profile"].pop("title", None)
        projection["omitted_profile_text"] = True
    if _json_chars(projected) > _DREAM_SNAPSHOT_MODEL_MAX_CHARS:
        # Pathological metadata must still degrade to a usable immutable
        # identity rather than returning an over-limit or anonymous result.
        projected = {
            key: projected[key]
            for key in (
                "schema_version",
                "snapshot_id",
                "availability",
                "query_scope",
                "scope_fingerprint",
                "tool_name",
            )
            if key in projected
        }
        projected["profile"] = {
            key: profile[key]
            for key in (
                "current_revision_id",
                "current_revision_no",
                "exists",
            )
            if key in profile
        }
        projected["context"] = {
            key: context[key]
            for key in ("as_of", "timezone", "observed_at")
            if key in context
        }
        projected["projection"] = {
            "state": "partial",
            "max_chars": _DREAM_SNAPSHOT_MODEL_MAX_CHARS,
            "all_text_omitted": True,
        }
    return projected


def _json_chars(value: Any) -> int:
    return len(
        json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
            default=str,
        )
    )


def _dream_evidence_ref(value: Any) -> str | None:
    locator = str(value or "").strip()
    prefix = "context.sections."
    marker = ".value."
    if not locator.startswith(prefix) or marker not in locator:
        return None
    section_and_path = locator[len(prefix) :]
    section, path = section_and_path.split(marker, 1)
    return f"{section}.{path}" if section and path else None


def _dream_automation_finalization(
    result: _DreamCommitResult,
) -> AutomationFinalizationDraft:
    if result.decision == "update":
        return AutomationFinalizationDraft(
            title="Dream profile 已完成更新",
            summary="本次整理已形成新的画像版本，后续 Dream 将以更新后的长期信息为准。",
            body_markdown=(
                "- 状态：已更新\n"
                "- 变更摘要：\n"
                "  - 已依据本次不可变快照完成画像整理并写入。\n"
                "- Profile revision：已创建新版本。"
            ),
        )
    return AutomationFinalizationDraft(
        title="Dream profile 当前无需更新",
        summary="本次整理未发现足以产生画像写入的变化，现有版本保持不变。",
        body_markdown=(
            "- 状态：无需更新\n"
            "- 变更摘要：\n"
            "  - 本次快照未产生需要写入的画像变更。\n"
            "- Profile revision：未创建新版本。"
        ),
    )


def _dream_automation_memory_bullets(
    result: _DreamCommitResult,
) -> tuple[str, ...]:
    if result.decision == "update":
        return ("Dream profile consolidation committed an updated profile revision.",)
    return (
        "Dream profile consolidation recorded a no-change evaluation and retained "
        "the current profile revision.",
    )


def make_dream_profile_tool_defs(
    consolidation_service: DreamConsolidationServiceLike,
    *,
    automation_service: AutomationMemoryStagerLike | None = None,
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
            operations=arguments.get("operations"),
            automation_id=get_runtime_automation_id(),
            automation_run_id=get_runtime_automation_run_id(),
            automation_attempt_id=get_runtime_automation_attempt_id(),
        )
        validated = _DreamCommitResult.model_validate(result.to_dict())
        return validated.model_dump(mode="json")

    async def resolve_automation_completion(
        output: dict[str, Any],
    ) -> AutomationFinalizationDraft | None:
        result = _DreamCommitResult.model_validate(output)
        if result.decision == "blocked" or not get_runtime_automation_id():
            return None
        if automation_service is None:
            raise RuntimeError(
                "Dream Automation terminalization requires Automation storage"
            )
        chat_run_id = get_runtime_run_id()
        if not chat_run_id:
            raise RuntimeError(
                "Dream Automation terminalization requires an active run"
            )
        await automation_service.stage_memory_update(
            chat_run_id=chat_run_id,
            bullets=_dream_automation_memory_bullets(result),
        )
        return _dream_automation_finalization(result)

    snapshot_read = ToolDef(
        name=DREAM_PROFILE_SNAPSHOT_READ_TOOL_NAME,
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=snapshot_handler,
        description_builder=(
            "Issue and persist one immutable generation-time snapshot of the "
            "authenticated user's Dream profile and authoritative financial evidence."
        ),
        semantics=ToolSemanticsSpec(),
        results=ToolResultSpec(
            output_schema=_DreamSnapshotResult.model_json_schema(),
            validate_output=_DreamSnapshotResult.model_validate,
            persist_above_chars=None,
            never_persist=True,
            fetch_tool_name=None,
            model_projector=_project_dream_snapshot_for_model,
        ),
        evidence=_DREAM_SNAPSHOT_EVIDENCE,
        catalog=ToolCatalogSpec(
            namespace="dream_profile",
            contract_version="5",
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
                "operations": {
                    "type": "array",
                    "items": _OPERATION_SCHEMA,
                    "maxItems": 50,
                },
            },
            "required": ["snapshot_id", "operations"],
            "additionalProperties": False,
        },
        handler=commit_handler,
        description_builder=(
            "Load an issued Dream snapshot, validate each edit's typed basis, and "
            "atomically apply structured edits when its Profile revision is still "
            "current. Returns update, no_change, or blocked; never accepts a whole "
            "replacement document."
        ),
        semantics=ToolSemanticsSpec(),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        results=ToolResultSpec(
            output_schema=_DreamCommitResult.model_json_schema(),
            validate_output=_DreamCommitResult.model_validate,
            persist_above_chars=None,
            automation_completion_resolver=resolve_automation_completion,
        ),
        catalog=ToolCatalogSpec(
            namespace="dream_profile",
            contract_version="5",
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
