from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from vestry.automation.publication import AutomationFinalizationDraft

ToolReferenceKind = Literal["json_ref", "text_ref"]


@dataclass(frozen=True, slots=True)
class FinancialMissionBinding:
    """Turn-owned binding to the Mission and the Ledger revision it reads.

    ``ledger_revision`` is ``None`` for a Mission that was created while the
    revision service was unavailable. Such a Mission still binds the turn —
    the mutation guard must apply regardless of whether freshness tracking is
    pinned.
    """

    mission_id: str
    ledger_id: str
    ledger_revision: int | None

    def __post_init__(self) -> None:
        for field_name in ("mission_id", "ledger_id"):
            UUID(getattr(self, field_name))
        if self.ledger_revision is not None and self.ledger_revision < 0:
            raise ValueError("Financial Mission Ledger revision cannot be negative")

    def to_dict(self) -> dict[str, Any]:
        return {
            "mission_id": self.mission_id,
            "ledger_id": self.ledger_id,
            "ledger_revision": self.ledger_revision,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> FinancialMissionBinding:
        raw_revision = payload["ledger_revision"]
        return cls(
            mission_id=str(payload["mission_id"]),
            ledger_id=str(payload["ledger_id"]),
            ledger_revision=int(raw_revision) if raw_revision is not None else None,
        )


def financial_mission_binding_from_projection(
    payload: Mapping[str, Any],
) -> FinancialMissionBinding | None:
    """Read the turn binding from one Mission tool projection.

    Returns ``None`` only for a structurally malformed projection.
    """

    projection = payload.get("mission")
    mission = projection.get("mission") if isinstance(projection, Mapping) else None
    if not isinstance(mission, Mapping):
        return None
    try:
        raw_revision = mission["active_ledger_revision"]
        return FinancialMissionBinding(
            mission_id=str(mission["id"]),
            ledger_id=str(mission["ledger_id"]),
            ledger_revision=int(raw_revision) if raw_revision is not None else None,
        )
    except (KeyError, TypeError, ValueError):
        return None


@dataclass(frozen=True, slots=True)
class DiscoveredCapability:
    tool_ref: str
    schema_digest: str
    catalog_revision: str
    discovered_at_turn: int
    source: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool_ref": self.tool_ref,
            "schema_digest": self.schema_digest,
            "catalog_revision": self.catalog_revision,
            "discovered_at_turn": self.discovered_at_turn,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> DiscoveredCapability:
        return cls(
            tool_ref=str(payload["tool_ref"]),
            schema_digest=str(payload["schema_digest"]),
            catalog_revision=str(payload["catalog_revision"]),
            discovered_at_turn=int(payload["discovered_at_turn"]),
            source=str(payload["source"]),
        )


@dataclass(frozen=True, slots=True)
class ToolResultRef:
    reference_id: str
    session_id: str
    tool_name: str
    call_id: str
    path: str
    content_hash: str
    size_bytes: int
    created_at: str
    summary: str
    preview: dict[str, Any]
    reference_kind: ToolReferenceKind = "json_ref"
    fetch_tool_name: str | None = "tool_result_fetch"

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "kind": "tool_result_reference",
            "reference_id": self.reference_id,
            "tool_name": self.tool_name,
            "summary": self.summary,
            "preview": copy.deepcopy(self.preview),
            "reference_kind": self.reference_kind,
            "size_bytes": self.size_bytes,
            "content_hash": self.content_hash,
        }
        if self.fetch_tool_name is not None:
            payload["fetch_tool"] = self.fetch_tool_name
        return payload

    def to_dict(self) -> dict[str, Any]:
        return {
            "reference_id": self.reference_id,
            "session_id": self.session_id,
            "tool_name": self.tool_name,
            "call_id": self.call_id,
            "path": self.path,
            "content_hash": self.content_hash,
            "size_bytes": self.size_bytes,
            "created_at": self.created_at,
            "summary": self.summary,
            "preview": copy.deepcopy(self.preview),
            "reference_kind": self.reference_kind,
            "fetch_tool_name": self.fetch_tool_name,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ToolResultRef:
        preview = payload.get("preview")
        return cls(
            reference_id=str(payload["reference_id"]),
            session_id=str(payload["session_id"]),
            tool_name=str(payload["tool_name"]),
            call_id=str(payload["call_id"]),
            path=str(payload["path"]),
            content_hash=str(payload["content_hash"]),
            size_bytes=int(payload["size_bytes"]),
            created_at=str(payload["created_at"]),
            summary=str(payload.get("summary") or ""),
            preview=copy.deepcopy(preview) if isinstance(preview, dict) else {},
            reference_kind=str(payload.get("reference_kind") or "json_ref"),  # type: ignore[arg-type]
            fetch_tool_name=(
                str(payload["fetch_tool_name"])
                if payload.get("fetch_tool_name") is not None
                else None
            ),
        )


@dataclass(frozen=True, slots=True)
class ContentReplacementRecord:
    call_id: str
    tool_name: str
    persisted: bool
    original_char_count: int
    model_char_count: int
    reference_id: str | None = None
    replacement_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "call_id": self.call_id,
            "tool_name": self.tool_name,
            "persisted": self.persisted,
            "original_char_count": self.original_char_count,
            "model_char_count": self.model_char_count,
            "reference_id": self.reference_id,
            "replacement_reason": self.replacement_reason,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ContentReplacementRecord:
        return cls(
            call_id=str(payload["call_id"]),
            tool_name=str(payload["tool_name"]),
            persisted=bool(payload.get("persisted", False)),
            original_char_count=int(payload.get("original_char_count", 0)),
            model_char_count=int(payload.get("model_char_count", 0)),
            reference_id=(
                str(payload["reference_id"])
                if payload.get("reference_id") is not None
                else None
            ),
            replacement_reason=(
                str(payload["replacement_reason"])
                if payload.get("replacement_reason") is not None
                else None
            ),
        )


@dataclass(slots=True)
class ToolRuntimeState:
    discovered_capabilities: dict[str, DiscoveredCapability] = field(
        default_factory=dict
    )
    permission_overrides: dict[str, str] = field(default_factory=dict)
    invoked_skills: list[dict[str, Any]] = field(default_factory=list)
    # Canonical skill ids currently "active" (loaded by the LLM via the Skill
    # tool this turn). Distinct from `invoked_skills`, which is the historical
    # record. Active skills are turn-scoped telemetry/hook context only; they
    # must not restrict the available tool surface.
    active_skills: list[str] = field(default_factory=list)
    automation_finalization: AutomationFinalizationDraft | None = None
    financial_mission_binding: FinancialMissionBinding | None = None
    nonretryable_tool_failures: dict[str, str] = field(default_factory=dict)
    uncertain_tool_operations: dict[str, str] = field(default_factory=dict)
    # Model-step admission only. Never persisted or merged into discovery history:
    # each provider request replaces it from its actual declaration set.
    provider_exposed_tool_refs: frozenset[str] | None = None
    _content_replacements: dict[str, ContentReplacementRecord] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )
    _tool_result_refs: dict[str, ToolResultRef] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )

    def __post_init__(self) -> None:
        self.discovered_capabilities = {
            grant.tool_ref: grant
            for grant in self.discovered_capabilities.values()
            if grant.tool_ref and grant.schema_digest and grant.catalog_revision
        }
        self.permission_overrides = {
            str(call_id): str(decision)
            for call_id, decision in self.permission_overrides.items()
            if str(call_id).strip()
        }
        self.nonretryable_tool_failures = {
            str(tool_name).strip(): str(error_code).strip()
            for tool_name, error_code in self.nonretryable_tool_failures.items()
            if str(tool_name).strip() and str(error_code).strip()
        }
        seen: set[str] = set()
        deduped: list[str] = []
        for raw in self.active_skills:
            if not isinstance(raw, str):
                continue
            sid = raw.strip()
            if not sid or sid in seen:
                continue
            seen.add(sid)
            deduped.append(sid)
        self.active_skills = deduped

    def mark_skill_active(self, skill_id: str) -> None:
        sid = skill_id.strip()
        if not sid or sid in self.active_skills:
            return
        self.active_skills.append(sid)

    @property
    def content_replacements(self) -> tuple[ContentReplacementRecord, ...]:
        return tuple(self._content_replacements.values())

    @property
    def tool_result_refs(self) -> tuple[ToolResultRef, ...]:
        return tuple(self._tool_result_refs.values())

    @property
    def final_answer_markdown(self) -> str | None:
        if self.automation_finalization is not None:
            return self.automation_finalization.body_markdown.strip()
        return None

    @property
    def is_empty(self) -> bool:
        return not (
            self.discovered_capabilities
            or self.permission_overrides
            or self.invoked_skills
            or self.active_skills
            or self.automation_finalization is not None
            or self.financial_mission_binding is not None
            or self.nonretryable_tool_failures
            or self.uncertain_tool_operations
            or self._content_replacements
            or self._tool_result_refs
        )

    @property
    def has_persisted_state(self) -> bool:
        """Whether this turn has state needed by its durable frontier."""

        return bool(
            self.discovered_capabilities
            or self.permission_overrides
            or self.invoked_skills
            or self.active_skills
            or self.automation_finalization is not None
            or self.financial_mission_binding is not None
            or self.nonretryable_tool_failures
            or self.uncertain_tool_operations
            or self._tool_result_refs
            or self._content_replacements
        )

    @property
    def has_session_state(self) -> bool:
        """Whether a later, independent turn has reusable runtime state.

        Automation finalization is deliberately excluded. It is a terminal
        receipt for one provider/tool loop, not session continuation state.
        """

        return bool(
            self.discovered_capabilities
            or self.permission_overrides
            or self.invoked_skills
            or self._tool_result_refs
            or self._content_replacements
        )

    def record_invoked_skill(self, record: dict[str, Any]) -> None:
        self.invoked_skills.append(dict(record))

    def assert_automation_finalization_can_be_submitted(self) -> None:
        """Reject a second finalization before any external side effect."""

        if self.automation_finalization is not None:
            raise ValueError("Automation finalization was already submitted")

    def record_automation_finalization(
        self,
        draft: AutomationFinalizationDraft,
    ) -> None:
        if (
            self.automation_finalization is not None
            and self.automation_finalization != draft
        ):
            raise ValueError("Automation finalization was already submitted")
        self.automation_finalization = draft

    def bind_financial_mission(self, binding: FinancialMissionBinding) -> None:
        if (
            self.financial_mission_binding is not None
            and self.financial_mission_binding != binding
        ):
            raise ValueError("This turn is already bound to another Financial Mission")
        self.financial_mission_binding = binding

    def record_nonretryable_tool_failure(
        self,
        *,
        tool_name: str,
        error_code: str,
    ) -> None:
        """Quarantine a tool for the remainder of this durable turn."""

        normalized_tool = tool_name.strip()
        normalized_code = error_code.strip()
        if not normalized_tool or not normalized_code:
            raise ValueError("non-retryable tool failures require tool and error codes")
        self.nonretryable_tool_failures.setdefault(normalized_tool, normalized_code)

    def nonretryable_failure_for(self, tool_name: str) -> str | None:
        return self.nonretryable_tool_failures.get(tool_name.strip())

    def record_uncertain_operation(self, operation_key: str, error_code: str) -> None:
        """Retain a write's uncertainty until this durable intent ends."""

        self.uncertain_tool_operations.setdefault(operation_key, error_code)

    def grant_capability(self, grant: DiscoveredCapability) -> None:
        # Rediscovery refreshes recency without dropping historical capabilities.
        self.discovered_capabilities.pop(grant.tool_ref, None)
        self.discovered_capabilities[grant.tool_ref] = grant

    def replace_discovered_capabilities(
        self,
        grants: Iterable[DiscoveredCapability],
    ) -> None:
        """Replace session discoveries after validation against one catalog."""

        self.discovered_capabilities = {grant.tool_ref: grant for grant in grants}

    def capability_grant(self, tool_ref: str) -> DiscoveredCapability | None:
        return self.discovered_capabilities.get(tool_ref)

    def replacement_for_call(self, call_id: str) -> ContentReplacementRecord | None:
        return self._content_replacements.get(call_id)

    def reference_for_call(self, call_id: str) -> ToolResultRef | None:
        replacement = self._content_replacements.get(call_id)
        if replacement is None or replacement.reference_id is None:
            return None
        return self._tool_result_refs.get(replacement.reference_id)

    def reference_for_id(self, reference_id: str) -> ToolResultRef | None:
        return self._tool_result_refs.get(reference_id)

    def record_reference(
        self,
        *,
        call_id: str,
        tool_name: str,
        original_char_count: int,
        model_char_count: int,
        reference: ToolResultRef,
        replacement_reason: str,
    ) -> ContentReplacementRecord:
        existing = self._content_replacements.get(call_id)
        if existing is not None:
            return existing

        record = ContentReplacementRecord(
            call_id=call_id,
            tool_name=tool_name,
            persisted=True,
            original_char_count=original_char_count,
            model_char_count=model_char_count,
            reference_id=reference.reference_id,
            replacement_reason=replacement_reason,
        )
        self._content_replacements[call_id] = record
        self._tool_result_refs[reference.reference_id] = reference
        return record

    def record_passthrough(
        self,
        *,
        call_id: str,
        tool_name: str,
        original_char_count: int,
        model_char_count: int,
    ) -> ContentReplacementRecord:
        existing = self._content_replacements.get(call_id)
        if existing is not None:
            return existing

        record = ContentReplacementRecord(
            call_id=call_id,
            tool_name=tool_name,
            persisted=False,
            original_char_count=original_char_count,
            model_char_count=model_char_count,
        )
        self._content_replacements[call_id] = record
        return record

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "discovered_capabilities": [
                grant.to_dict() for grant in self.discovered_capabilities.values()
            ],
            "permission_overrides": dict(self.permission_overrides),
            "invoked_skills": [dict(x) for x in self.invoked_skills],
            "content_replacements": [
                record.to_dict() for record in self._content_replacements.values()
            ],
            "tool_result_refs": [
                reference.to_dict() for reference in self._tool_result_refs.values()
            ],
        }
        if self.active_skills:
            payload["active_skills"] = list(self.active_skills)
        if self.automation_finalization is not None:
            payload["automation_finalization"] = (
                self.automation_finalization.model_dump(mode="json")
            )
        if self.financial_mission_binding is not None:
            payload["financial_mission_binding"] = (
                self.financial_mission_binding.to_dict()
            )
        if self.nonretryable_tool_failures:
            payload["nonretryable_tool_failures"] = dict(
                self.nonretryable_tool_failures
            )
        if self.uncertain_tool_operations:
            payload["uncertain_tool_operations"] = dict(self.uncertain_tool_operations)
        return payload

    def to_session_dict(self) -> dict[str, Any] | None:
        """Project only state that is valid for a later independent turn."""

        if not self.has_session_state:
            return None
        payload = self.to_dict()
        payload.pop("active_skills", None)
        payload.pop("automation_finalization", None)
        payload.pop("financial_mission_binding", None)
        payload.pop("nonretryable_tool_failures", None)
        payload.pop("uncertain_tool_operations", None)
        return payload

    @classmethod
    def from_dict(cls, payload: dict[str, Any] | None) -> ToolRuntimeState:
        invoked: list[dict[str, Any]] = []
        active: list[str] = []
        if isinstance(payload, dict):
            raw_iv = payload.get("invoked_skills")
            if isinstance(raw_iv, list):
                invoked = [dict(x) for x in raw_iv if isinstance(x, dict)]
            raw_active = payload.get("active_skills")
            if isinstance(raw_active, list):
                active = [str(x) for x in raw_active if isinstance(x, str)]
        discovered: dict[str, DiscoveredCapability] = {}
        if isinstance(payload, dict):
            for raw_grant in payload.get("discovered_capabilities") or []:
                if not isinstance(raw_grant, dict):
                    continue
                grant = DiscoveredCapability.from_dict(raw_grant)
                discovered[grant.tool_ref] = grant
        state = cls(
            discovered_capabilities=discovered,
            permission_overrides=dict(payload.get("permission_overrides") or {})
            if isinstance(payload, dict)
            else {},
            invoked_skills=invoked,
            active_skills=active,
            automation_finalization=(
                AutomationFinalizationDraft.model_validate(
                    payload["automation_finalization"]
                )
                if isinstance(payload, dict)
                and isinstance(payload.get("automation_finalization"), dict)
                else None
            ),
            financial_mission_binding=(
                FinancialMissionBinding.from_dict(payload["financial_mission_binding"])
                if isinstance(payload, dict)
                and isinstance(payload.get("financial_mission_binding"), dict)
                else None
            ),
            nonretryable_tool_failures=(
                dict(payload.get("nonretryable_tool_failures") or {})
                if isinstance(payload, dict)
                else {}
            ),
            uncertain_tool_operations=(
                dict(payload.get("uncertain_tool_operations") or {})
                if isinstance(payload, dict)
                else {}
            ),
        )
        if not isinstance(payload, dict):
            return state

        for raw_reference in payload.get("tool_result_refs") or []:
            if not isinstance(raw_reference, dict):
                continue
            reference = ToolResultRef.from_dict(raw_reference)
            state._tool_result_refs[reference.reference_id] = reference

        for raw_record in payload.get("content_replacements") or []:
            if not isinstance(raw_record, dict):
                continue
            record = ContentReplacementRecord.from_dict(raw_record)
            state._content_replacements[record.call_id] = record

        return state


def merge_tool_runtime_state_payloads(
    payloads: Iterable[dict[str, Any] | None],
) -> dict[str, Any] | None:
    """Merge reusable session state from completed interactions or digests.

    Durable-intent restoration uses ``ToolRuntimeState.from_dict`` directly.
    This history merge must never revive a completed turn's Automation
    finalization in a new provider loop.
    """

    discovered_capabilities: dict[str, DiscoveredCapability] = {}
    permission_overrides: dict[str, str] = {}
    merged_invoked: list[dict[str, Any]] = []
    replacement_records: dict[str, ContentReplacementRecord] = {}
    references_by_id: dict[str, ToolResultRef] = {}
    found_state = False

    for raw_state in payloads:
        if not isinstance(raw_state, dict) or not raw_state:
            continue

        next_state = ToolRuntimeState.from_dict(raw_state)
        if not next_state.has_session_state:
            continue

        found_state = True
        for tool_ref, grant in next_state.discovered_capabilities.items():
            discovered_capabilities.pop(tool_ref, None)
            discovered_capabilities[tool_ref] = grant
        permission_overrides.update(next_state.permission_overrides)
        merged_invoked.extend(dict(x) for x in next_state.invoked_skills)
        for replacement in next_state.content_replacements:
            replacement_records.pop(replacement.call_id, None)
            replacement_records[replacement.call_id] = replacement
            if replacement.persisted and replacement.reference_id is not None:
                reference = next_state.reference_for_id(replacement.reference_id)
                if reference is not None:
                    references_by_id[reference.reference_id] = reference

    if not found_state:
        return None

    merged_state = ToolRuntimeState(
        discovered_capabilities=discovered_capabilities,
        permission_overrides=permission_overrides,
        invoked_skills=merged_invoked,
    )
    referenced_ids: set[str] = set()

    for replacement in replacement_records.values():
        merged_state._content_replacements[replacement.call_id] = replacement
        if replacement.persisted and replacement.reference_id is not None:
            reference = references_by_id.get(replacement.reference_id)
            if reference is not None:
                merged_state._tool_result_refs[reference.reference_id] = reference
                referenced_ids.add(reference.reference_id)

    if not merged_state.is_empty:
        merged_state._tool_result_refs = {
            reference_id: reference
            for reference_id, reference in merged_state._tool_result_refs.items()
            if reference_id in referenced_ids
        }

    if merged_state.is_empty:
        return None

    return merged_state.to_dict()


__all__ = [
    "ContentReplacementRecord",
    "DiscoveredCapability",
    "FinancialMissionBinding",
    "ToolResultRef",
    "ToolRuntimeState",
    "financial_mission_binding_from_projection",
    "merge_tool_runtime_state_payloads",
]
