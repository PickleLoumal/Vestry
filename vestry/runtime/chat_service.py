from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import AsyncGenerator, Callable, Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from vestry.application.services.session_titles import SessionTitleService
from vestry.automation.session_identity import automation_attempt_title
from vestry.infrastructure.rag import Interaction, MemoryService
from vestry.logging import get_logger
from vestry.orchestrator.ask_user_question import (
    ASK_USER_QUESTION_TOOL_NAME,
    merge_user_answers_into_arguments,
)
from vestry.orchestrator.langgraph.nodes import _request_scoped_tool_registry
from vestry.orchestrator.langgraph.types import (
    GraphRunRequest,
    GraphRunResult,
    GraphRunStatus,
    ProviderName,
    ResolvedProvider,
    thaw_json_object,
    thaw_json_value,
)
from vestry.orchestrator.onboarding_runtime import (
    fail_closed_onboarding_turn_context,
    is_onboarding_route,
    prepare_onboarding_turn_context,
)
from vestry.orchestrator.tool_display import (
    build_tool_call_display,
    build_tool_permission_request_display,
    build_tool_permission_resolved_display,
    build_tool_result_display,
)
from vestry.orchestrator.tool_outcome import ToolOutcomeAdapter
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolInvocation,
    PendingToolPermission,
    PermissionDecision,
    ToolPermissionContext,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.orchestrator.tool_result_store import (
    FileToolResultStore,
)
from vestry.orchestrator.tool_runtime_state import (
    ToolRuntimeState,
    merge_tool_runtime_state_payloads,
)
from vestry.orchestrator.tool_scheduler import (
    BufferedToolCall,
    SchedulerEvent,
    SchedulerPermissionRequest,
    SchedulerToolResult,
    SchedulerToolStart,
    ToolSchedulerV2,
)
from vestry.orchestrator.tools import ResponseToolRegistry
from vestry.runtime import (
    AnswerDeltaEvent,
    ArtifactEvent,
    EvidenceRecord,
    ProvenanceRecord,
    ReasoningDeltaEvent,
    ReasoningEvent,
    RetrievalEvent,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RuntimeStreamEvent,
    ToolCallEvent,
    ToolExecutionGroup,
    ToolPermissionRequestEvent,
    ToolPermissionResolvedEvent,
    ToolResultEvent,
    VerificationEvent,
)
from vestry.runtime.answer_parts import (
    analysis_parts_from_markdown,
    dump_analysis_parts,
)
from vestry.runtime.graph_service import GraphRuntimeService
from vestry.runtime.model_routing import (
    UserModelPreferences,
    load_user_model_preferences,
    preferences_scope,
)
from vestry.runtime.permission_session import (
    DurableToolContinuationState,
    PermissionSession,
)
from vestry.runtime.provider_credentials import (
    load_actor_provider_credentials,
    provider_credentials_scope,
)
from vestry.runtime.turn_context import RuntimeTurnContext

if TYPE_CHECKING:
    from vestry.orchestrator.langgraph.memory_extractor import (
        MemoryExtractorNodeService,
    )
    from vestry.orchestrator.onboarding_runtime import OnboardingFacadeFactory

logger = get_logger(__name__)
# Tool name the agent calls to curate a memory inline (PR3). Kept as a
# string constant here so this module does not pull in tools_remember
# (which would create an import cycle at startup since tools.py also
# imports it). Must match ``REMEMBER_TOOL_NAME`` over there.
_REMEMBER_TOOL_NAME = "remember"

_FACT_TOKEN_RE = re.compile(r"\{\{FACT:([^}]+)\}\}")
_FACT_SOURCE_VALUES = {"quant", "calc", "scout"}
_FACT_KIND_VALUES = {"metric", "price", "ratio", "cashflow", "simulation", "derived"}
_FACT_SCOPE_VALUES = {"user_financial", "external_market", "derived"}


@dataclass(frozen=True, slots=True)
class _ResumedToolCallCompleted:
    pending_tool_outputs: tuple[dict[str, Any], ...]
    pending_permission_requests: tuple[dict[str, Any], ...] = ()
    deferred_calls: tuple[BufferedToolCall, ...] = ()
    collected_facts: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True, slots=True)
class _ResumedToolCallFailed:
    error: BaseException


def _automation_session_registration(
    metadata: Mapping[str, Any] | None,
) -> dict[str, str] | None:
    if not isinstance(metadata, Mapping):
        return None
    automation_id = metadata.get("automation_id")
    attempt_id = metadata.get("automation_attempt_id")
    if not isinstance(automation_id, str) or not isinstance(attempt_id, str):
        return None
    raw_name = metadata.get("automation_name")
    name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else "Automation"
    raw_started = metadata.get("automation_started_at")
    started_at: datetime | None = None
    if isinstance(raw_started, str) and raw_started.strip():
        try:
            started_at = datetime.fromisoformat(raw_started.replace("Z", "+00:00"))
        except ValueError:
            started_at = None
    if started_at is None:
        started_at = datetime.now(timezone.utc)
    raw_attempt_no = metadata.get("automation_attempt_no")
    attempt_no = raw_attempt_no if isinstance(raw_attempt_no, int) else 1
    raw_timezone = metadata.get("automation_timezone")
    title_timezone = (
        raw_timezone.strip()
        if isinstance(raw_timezone, str) and raw_timezone.strip()
        else None
    )
    return {
        "title": automation_attempt_title(
            automation_name=name,
            started_at=started_at,
            attempt_no=attempt_no,
            timezone=title_timezone,
        ),
        "source_kind": "automation",
        "automation_id": automation_id,
        "automation_name": name,
        "automation_run_id": str(metadata.get("automation_run_id") or ""),
        "automation_attempt_id": attempt_id,
    }


def _normalize_provider(provider: str | None) -> ProviderName:
    if provider == ProviderName.GEMINI.value:
        return ProviderName.GEMINI
    if provider == ProviderName.GLM.value:
        return ProviderName.GLM
    return ProviderName.XAI


def _tool_runtime_state_from_history(
    interactions: Iterable[Interaction | object],
) -> dict[str, Any] | None:
    raw_states: list[dict[str, Any] | None] = []
    interaction_list = list(interactions)
    interaction_list.reverse()

    for interaction in interaction_list:
        interaction_metadata = getattr(interaction, "interaction_metadata", None)
        if interaction_metadata is None and isinstance(interaction, Mapping):
            interaction_metadata = interaction.get("interaction_metadata")
        if not isinstance(interaction_metadata, dict):
            continue
        raw_tool_runtime_state = interaction_metadata.get("tool_runtime_state")
        raw_states.append(
            raw_tool_runtime_state if isinstance(raw_tool_runtime_state, dict) else None
        )

    return merge_tool_runtime_state_payloads(raw_states)


def _merge_discovered_tool_names_from_prepared_outputs(
    tool_runtime_state: ToolRuntimeState,
    prepared_outputs: Iterable[dict[str, Any]],
) -> None:
    for prepared_output in prepared_outputs:
        if prepared_output.get("type") != "function_call_output":
            continue
        raw_output = prepared_output.get("output")
        if not isinstance(raw_output, str):
            continue
        try:
            parsed_output = json.loads(raw_output)
        except json.JSONDecodeError:
            continue
        if not isinstance(parsed_output, dict):
            continue
        discovered_tool_names = parsed_output.get("discovered_tool_names")
        if not isinstance(discovered_tool_names, list):
            continue
        for raw_name in discovered_tool_names:
            if isinstance(raw_name, str) and raw_name.strip():
                tool_runtime_state.discovered_tool_names.add(raw_name.strip())


def _next_sequence(events: Iterable[RuntimeStreamEvent]) -> int:
    last_sequence = -1
    for event in events:
        if event.sequence > last_sequence:
            last_sequence = event.sequence
    return last_sequence + 1


def _has_call_output(
    prepared_outputs: Iterable[dict[str, object]],
    *,
    call_id: str,
) -> bool:
    return any(
        output.get("type") == "function_call_output"
        and output.get("call_id") == call_id
        for output in prepared_outputs
        if isinstance(output, dict)
    )


def _summarize_markdown(markdown: str) -> str:
    summary = markdown.strip() or "Analysis complete."
    if len(summary) <= 300:
        return summary
    return f"{summary[:297].rstrip()}..."


def _analysis_parts_from_markdown(markdown: str) -> list[dict[str, Any]]:
    return dump_analysis_parts(analysis_parts_from_markdown(markdown))


def _display_markdown_from_parts(
    parts: list[dict[str, str]],
    facts: list[dict[str, object]] | None,
) -> str:
    if not parts:
        return ""
    fact_lookup = {
        fact["id"]: fact.get("display_value")
        for fact in facts or []
        if isinstance(fact.get("id"), str)
    }
    fragments: list[str] = []
    for part in parts:
        if part.get("type") == "text":
            text = part.get("text")
            if isinstance(text, str):
                fragments.append(text)
            continue
        if part.get("type") == "ref":
            fact_id = part.get("fact_id")
            if isinstance(fact_id, str):
                display_value = fact_lookup.get(fact_id)
                if isinstance(display_value, str) and display_value:
                    fragments.append(display_value)
                else:
                    fragments.append(f"[{fact_id}]")
    return "".join(fragments)


def _normalized_string(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    return normalized or None


def _string_from_mapping(mapping: Mapping[str, object] | None, key: str) -> str | None:
    if mapping is None:
        return None
    return _normalized_string(mapping.get(key))


def _number_from_mapping(
    mapping: Mapping[str, object] | None, key: str
) -> int | float | None:
    if mapping is None:
        return None
    value = mapping.get(key)
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int | float) else None


def _string_list_from_mapping(
    mapping: Mapping[str, object] | None,
    key: str,
) -> list[str] | None:
    if mapping is None:
        return None
    value = mapping.get(key)
    if not isinstance(value, list | tuple):
        return None
    normalized = [
        item.strip() for item in value if isinstance(item, str) and item.strip()
    ]
    return normalized or None


def _fact_source_from_mapping(
    mapping: Mapping[str, object] | None,
    key: str = "source",
) -> str | None:
    value = _string_from_mapping(mapping, key)
    return value if value in _FACT_SOURCE_VALUES else None


def _fact_kind_from_mapping(
    mapping: Mapping[str, object] | None,
    key: str = "fact_kind",
) -> str | None:
    value = _string_from_mapping(mapping, key)
    return value if value in _FACT_KIND_VALUES else None


def _fact_scope_from_mapping(
    mapping: Mapping[str, object] | None,
    key: str = "fact_scope",
) -> str | None:
    value = _string_from_mapping(mapping, key)
    return value if value in _FACT_SCOPE_VALUES else None


def _fact_source(value: object) -> str | None:
    normalized = _normalized_string(value)
    return normalized if normalized in _FACT_SOURCE_VALUES else None


def _fact_kind(value: object) -> str | None:
    normalized = _normalized_string(value)
    return normalized if normalized in _FACT_KIND_VALUES else None


def _fact_scope(value: object) -> str | None:
    normalized = _normalized_string(value)
    return normalized if normalized in _FACT_SCOPE_VALUES else None


def _evidence_kind_from_fact_kind(fact_kind: str | None) -> str:
    if fact_kind in {"ratio", "cashflow", "simulation", "derived"}:
        return "calculation"
    return "metric"


def _provenance_source_kind_for_fact(
    *,
    fact_source: str | None,
    fact_kind: str | None,
    tool_name: str | None,
) -> str:
    if fact_source == "quant":
        return "ledger"
    if fact_source == "calc":
        return "derived"
    if fact_source == "scout":
        if fact_kind == "price" or (tool_name or "").startswith("market_"):
            return "market"
        return "web"
    if fact_kind == "price" or (tool_name or "").startswith("market_"):
        return "market"
    return "tool"


def _fallback_fact_uri(
    *,
    source_kind: str,
    tool_name: str | None,
    record_id: str,
) -> str:
    tool_segment = (tool_name or "fact").strip() or "fact"
    return f"{source_kind}://{tool_segment}/{record_id}"


def _build_fact_provenance(
    *,
    record_id: str,
    label: str,
    summary_text: str,
    fact_source: str | None,
    fact_kind: str | None,
    tool_name: str | None,
    url: str | None,
    field_path: str | None,
    api_endpoint: str | None,
) -> ProvenanceRecord:
    source_kind = _provenance_source_kind_for_fact(
        fact_source=fact_source,
        fact_kind=fact_kind,
        tool_name=tool_name,
    )
    locator_uri = (
        url
        or (api_endpoint if api_endpoint and "://" in api_endpoint else None)
        or _fallback_fact_uri(
            source_kind=source_kind,
            tool_name=tool_name,
            record_id=record_id,
        )
    )
    return ProvenanceRecord(
        provenance_id=f"fact:{record_id}",
        source_kind=source_kind,
        title=label or tool_name or record_id,
        snippet=summary_text or None,
        locator={
            "uri": locator_uri,
            "path": field_path,
            "record_key": record_id,
        },
        metadata={
            key: value
            for key, value in {
                "tool_name": tool_name,
                "api_endpoint": api_endpoint,
                "source": fact_source,
                "fact_kind": fact_kind,
            }.items()
            if value is not None
        },
    )


def _evidence_from_runtime_facts(
    facts: Iterable[dict[str, Any]],
    *,
    fallback_tool_name: str,
) -> tuple[list[EvidenceRecord], list[ProvenanceRecord]]:
    evidence_records: list[EvidenceRecord] = []
    provenance_records: list[ProvenanceRecord] = []

    for fact in facts:
        if not isinstance(fact, dict):
            continue
        record_id = fact.get("id") or str(uuid.uuid4())[:8]
        label = str(fact.get("label", fact.get("tool_name", fallback_tool_name)))
        display_value = fact.get("display_value", "")
        summary_text = _normalized_string(fact.get("summary")) or str(display_value)
        numeric_value = fact.get("numeric_value")
        value: Any = numeric_value if numeric_value is not None else display_value
        tool_name = _normalized_string(fact.get("tool_name")) or fallback_tool_name
        url = _normalized_string(fact.get("url"))
        field_path = _normalized_string(fact.get("field_path"))
        api_endpoint = _normalized_string(fact.get("api_endpoint"))
        fact_source = _fact_source(fact.get("source"))
        fact_kind = _fact_kind(fact.get("kind"))
        fact_scope = _fact_scope(fact.get("fact_scope"))
        display_metadata = (
            dict(fact["metadata"])
            if isinstance(fact.get("metadata"), Mapping)
            else None
        )
        provenance = _build_fact_provenance(
            record_id=str(record_id),
            label=label,
            summary_text=summary_text,
            fact_source=fact_source,
            fact_kind=fact_kind,
            tool_name=tool_name,
            url=url,
            field_path=field_path,
            api_endpoint=api_endpoint,
        )
        provenance_records.append(provenance)
        evidence_records.append(
            EvidenceRecord(
                record_id=str(record_id),
                kind=_evidence_kind_from_fact_kind(fact_kind),
                label=label,
                summary=summary_text or label,
                value=value,
                confidence=fact.get("confidence"),
                provenance_ids=(provenance.provenance_id,),
                metadata={
                    k: v
                    for k, v in {
                        "tool_name": tool_name,
                        "display_value": str(display_value) if display_value else None,
                        "unit": fact.get("unit"),
                        "currency": fact.get("currency"),
                        "query_timestamp": _normalized_string(
                            fact.get("query_timestamp")
                        ),
                        "api_endpoint": api_endpoint,
                        "field_path": field_path,
                        "raw_fields": _string_list_from_mapping(fact, "raw_fields"),
                        "url": url,
                        "calculation_method": _normalized_string(
                            fact.get("calculation_method")
                        ),
                        "source": fact_source,
                        "fact_kind": fact_kind,
                        "fact_scope": fact_scope,
                        "group": fact.get("group"),
                        "metadata": display_metadata,
                        "display_order": fact.get("display_order"),
                    }.items()
                    if v is not None
                },
            )
        )

    return evidence_records, provenance_records


def _first_primitive_entry(
    value: object,
) -> tuple[str | None, str | int | float | bool] | None:
    if isinstance(value, str | int | float | bool):
        return (None, value)

    if not isinstance(value, Mapping):
        return None

    for key, candidate in value.items():
        if isinstance(candidate, str | int | float | bool) and isinstance(key, str):
            return (key, candidate)

    return None


def _source_from_evidence(
    record: EvidenceRecord,
    provenance: ProvenanceRecord | None,
) -> str:
    metadata = record.metadata if isinstance(record.metadata, Mapping) else None
    explicit = _fact_source_from_mapping(metadata)
    if explicit is not None:
        return explicit
    if provenance is not None and provenance.source_kind == "ledger":
        return "quant"
    if provenance is not None and provenance.source_kind in {
        "web",
        "market",
        "document",
    }:
        return "scout"
    if record.kind == "metric":
        return "quant"
    return "calc"


def _kind_from_evidence(
    record: EvidenceRecord,
    provenance: ProvenanceRecord | None,
) -> str:
    metadata = record.metadata if isinstance(record.metadata, Mapping) else None
    explicit = _fact_kind_from_mapping(metadata)
    if explicit is not None:
        return explicit
    if provenance is not None and provenance.source_kind == "market":
        return "price"
    if record.kind == "metric":
        return "metric"
    return "derived"


def _fact_scope_from_provenance(
    record: EvidenceRecord,
    provenance: ProvenanceRecord | None,
) -> str:
    metadata = record.metadata if isinstance(record.metadata, Mapping) else None
    explicit = _fact_scope_from_mapping(metadata)
    if explicit is not None:
        return explicit
    if provenance is not None and provenance.source_kind == "ledger":
        return "user_financial"
    if provenance is not None and provenance.source_kind in {
        "web",
        "market",
        "document",
    }:
        return "external_market"
    return "derived"


def _url_from_evidence(
    record: EvidenceRecord,
    provenance: ProvenanceRecord | None,
) -> str | None:
    metadata = record.metadata if isinstance(record.metadata, Mapping) else None
    explicit = _string_from_mapping(metadata, "url")
    if explicit is not None:
        return explicit
    locator = provenance.locator if provenance is not None else None
    return _normalized_string(locator.uri) if locator is not None else None


def _numeric_value_from_evidence(record: EvidenceRecord) -> float | None:
    if isinstance(record.value, bool):
        return None
    if isinstance(record.value, int | float):
        return float(record.value)
    primitive = _first_primitive_entry(record.value)
    if primitive is None:
        return None
    if isinstance(primitive[1], bool):
        return None
    return float(primitive[1]) if isinstance(primitive[1], int | float) else None


def _display_value_from_evidence(record: EvidenceRecord) -> tuple[str, str | None]:
    metadata = record.metadata if isinstance(record.metadata, Mapping) else None
    explicit_display = _string_from_mapping(metadata, "display_value")
    unit = _string_from_mapping(metadata, "unit")
    if explicit_display is not None:
        return explicit_display, unit

    primitive = _first_primitive_entry(record.value)
    if primitive is None:
        return record.summary, unit

    primitive_value = str(primitive[1])
    if unit is not None:
        if isinstance(primitive[1], int | float) and not isinstance(primitive[1], bool):
            return f"{primitive_value} {unit}", unit
        return primitive_value, unit

    if (
        primitive[0] is not None
        and isinstance(primitive[1], int | float)
        and not isinstance(primitive[1], bool)
    ):
        derived_unit = primitive[0].replace("_", " ").strip()
        return f"{primitive_value} {derived_unit}", derived_unit

    return primitive_value, None


def _linked_provenance(
    record: EvidenceRecord,
    provenance_index: dict[str, ProvenanceRecord],
) -> ProvenanceRecord | None:
    for provenance_id in record.provenance_ids:
        linked = provenance_index.get(provenance_id)
        if linked is not None:
            return linked
    return None


def _fact_rows_from_records(
    records: Iterable[EvidenceRecord],
    provenance_records: Iterable[ProvenanceRecord],
    *,
    fallback_tool_name: str | None = None,
) -> list[dict[str, object]]:
    provenance_index = {record.provenance_id: record for record in provenance_records}
    fallback_timestamp = datetime.now(timezone.utc).isoformat()
    facts: list[dict[str, object]] = []

    for index, record in enumerate(records, start=1):
        metadata = record.metadata if isinstance(record.metadata, Mapping) else None
        provenance = _linked_provenance(record, provenance_index)
        display_value, unit = _display_value_from_evidence(record)
        locator = provenance.locator if provenance is not None else None
        url = _url_from_evidence(record, provenance)
        field_path = _string_from_mapping(metadata, "field_path")
        if field_path is None and locator is not None:
            field_path = _normalized_string(locator.path)
        display_metadata = (
            dict(metadata["metadata"])
            if isinstance(metadata, Mapping)
            and isinstance(metadata.get("metadata"), Mapping)
            else None
        )

        facts.append(
            {
                "id": record.record_id,
                "source": _source_from_evidence(record, provenance),
                "kind": _kind_from_evidence(record, provenance),
                "label": record.label,
                "numeric_value": _numeric_value_from_evidence(record),
                "display_value": display_value,
                "unit": unit,
                "currency": _string_from_mapping(metadata, "currency"),
                "query_timestamp": _string_from_mapping(metadata, "query_timestamp")
                or fallback_timestamp,
                "tool_name": _string_from_mapping(metadata, "tool_name")
                or fallback_tool_name,
                "api_endpoint": _string_from_mapping(metadata, "api_endpoint"),
                "field_path": field_path,
                "raw_fields": _string_list_from_mapping(metadata, "raw_fields"),
                "url": url,
                "calculation_method": _string_from_mapping(
                    metadata,
                    "calculation_method",
                )
                or (record.summary if record.kind == "calculation" else None),
                "confidence": record.confidence,
                "fact_scope": _fact_scope_from_provenance(record, provenance),
                "group": _string_from_mapping(metadata, "group"),
                "metadata": display_metadata,
                "display_order": (
                    int(display_order)
                    if (
                        display_order := _number_from_mapping(
                            metadata,
                            "display_order",
                        )
                    )
                    is not None
                    else index
                ),
            }
        )

    return facts


def _upsert_fact_row(
    existing: list[dict[str, object]],
    next_fact: dict[str, object],
) -> list[dict[str, object]]:
    next_id = next_fact.get("id")
    if not isinstance(next_id, str):
        return existing

    for index, previous in enumerate(existing):
        previous_id = previous.get("id")
        if previous_id != next_id:
            continue

        merged = dict(previous)
        merged.update(next_fact)
        for key in ("source", "kind", "fact_scope"):
            if previous.get(key) is not None:
                merged[key] = previous.get(key)
        for key in (
            "numeric_value",
            "unit",
            "currency",
            "tool_name",
            "api_endpoint",
            "field_path",
            "raw_fields",
            "url",
            "calculation_method",
            "confidence",
            "group",
            "display_order",
        ):
            if next_fact.get(key) is None:
                merged[key] = previous.get(key)
        if not next_fact.get("query_timestamp"):
            merged["query_timestamp"] = previous.get("query_timestamp")

        return [*existing[:index], merged, *existing[index + 1 :]]

    return [*existing, next_fact]


def _merge_collected_fact_rows(
    *groups: Iterable[Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    merged: list[dict[str, Any]] = []
    index_by_id: dict[str, int] = {}
    for group in groups:
        for raw_fact in group:
            fact = dict(raw_fact)
            fact_id = fact.get("id")
            if isinstance(fact_id, str) and fact_id:
                existing_index = index_by_id.get(fact_id)
                if existing_index is not None:
                    merged[existing_index] = {**merged[existing_index], **fact}
                    continue
                index_by_id[fact_id] = len(merged)
            merged.append(fact)
    return tuple(merged)


def _loop_state_with_facts(
    loop_state: Mapping[str, Any] | None,
    facts: Iterable[Mapping[str, Any]],
) -> dict[str, Any] | None:
    if loop_state is None:
        return None
    updated = dict(loop_state)
    updated["accumulated_facts"] = [dict(fact) for fact in facts]
    return updated


def _loop_state_after_user_answer(
    loop_state: Mapping[str, Any] | None,
    *,
    deferred_call_count: int,
) -> dict[str, Any] | None:
    """Start a fresh tool-call budget after a real human answer."""

    if loop_state is None:
        return None
    updated = dict(loop_state)
    updated["executed_tool_call_count"] = max(0, deferred_call_count)
    updated["onboarding_text_only_closeout"] = False
    return updated


def _loop_state_with_tool_outputs(
    loop_state: Mapping[str, Any] | None,
    outputs: Iterable[Mapping[str, Any]],
) -> dict[str, Any] | None:
    """Commit cold-resume outputs into the canonical typed transcript state."""

    if loop_state is None:
        return None
    updated = dict(loop_state)
    raw_items = updated.get("response_items")
    if not isinstance(raw_items, list):
        return updated
    response_items = [
        dict(item)
        for item in raw_items
        if isinstance(item, Mapping)
    ]
    calls_by_id = {
        str(item["call_id"]): item
        for item in response_items
        if item.get("type") == "function_call"
        and isinstance(item.get("call_id"), str)
        and item.get("call_id")
    }
    recorded_outputs = {
        str(item["call_id"])
        for item in response_items
        if item.get("type") == "function_call_output"
        and isinstance(item.get("call_id"), str)
        and item.get("call_id")
    }
    for output in outputs:
        call_id = output.get("call_id")
        model_output = output.get("output")
        if (
            not isinstance(call_id, str)
            or not call_id
            or call_id in recorded_outputs
            or not isinstance(model_output, str)
            or not model_output
        ):
            continue
        call = calls_by_id.get(call_id)
        if call is None:
            continue
        response_items.append(
            {
                "type": "function_call_output",
                "call_id": call_id,
                "output": model_output,
                **{
                    key: value
                    for key, value in {
                        "run_id": call.get("run_id"),
                        "response_id": call.get("response_id"),
                        "item_id": f"{call.get('item_id') or call_id}:output",
                        "output_index": call.get("output_index"),
                        "provider_turn": call.get("provider_turn"),
                    }.items()
                    if value is not None
                },
            }
        )
        recorded_outputs.add(call_id)
    updated["response_items"] = response_items
    return updated


def _facts_from_events(
    events: Iterable[RuntimeStreamEvent],
    result: GraphRunResult,
) -> list[dict[str, object]] | None:
    facts: list[dict[str, object]] = []

    for event in events:
        if isinstance(event, ToolResultEvent):
            for fact in _fact_rows_from_records(
                event.evidence,
                event.provenance,
                fallback_tool_name=event.tool_name,
            ):
                facts = _upsert_fact_row(facts, fact)
            continue

        if isinstance(event, VerificationEvent):
            for fact in _fact_rows_from_records(
                event.evidence,
                event.provenance,
            ):
                facts = _upsert_fact_row(facts, fact)

    if result.output is not None:
        for fact in _fact_rows_from_records(
            result.output.evidence.records,
            result.output.evidence.provenance,
        ):
            facts = _upsert_fact_row(facts, fact)

    return facts or None


def _verified_claims_from_events(
    events: Iterable[RuntimeStreamEvent],
) -> list[dict[str, object]] | None:
    claims: list[dict[str, object]] = []
    seen_fact_ids: set[str] = set()
    for event in events:
        if not isinstance(event, VerificationEvent):
            continue
        for claim in event.claims:
            if claim.fact_id in seen_fact_ids:
                continue
            seen_fact_ids.add(claim.fact_id)
            claims.append(claim.model_dump(mode="json"))
    return claims or None


def _artifacts_from_events(
    events: Iterable[RuntimeStreamEvent],
    result: GraphRunResult,
) -> list[dict[str, object]] | None:
    artifacts: list[dict[str, object]] = []
    seen: set[str] = set()

    def add_artifact(artifact: Any) -> None:
        artifact_id = getattr(artifact, "artifact_id", None)
        if not isinstance(artifact_id, str) or not artifact_id or artifact_id in seen:
            return
        seen.add(artifact_id)
        artifacts.append(artifact.model_dump(mode="json"))

    for event in events:
        if isinstance(event, ToolResultEvent):
            for artifact in event.artifacts:
                add_artifact(artifact)
            continue
        if isinstance(event, ArtifactEvent):
            add_artifact(event.artifact)

    if result.output is not None:
        for artifact in result.output.artifacts:
            add_artifact(artifact)

    return artifacts or None


def _tool_permission_status(decision: str) -> str:
    if decision == "ask":
        return "pending"
    if decision == "deny":
        return "denied"
    if decision == "passthrough":
        return "passthrough"
    return "allowed"


def _legacy_runtime_event_interaction_kind(
    event: RuntimeStreamEvent,
) -> str:
    """One compatibility boundary for pre-v2 session events.

    New events carry an authored interaction kind in ``display``. Historical
    rows predate that contract, so their old protocol identifiers are translated
    here and nowhere in the render/projection layers.
    """

    if getattr(event, "tool_name", None) == ASK_USER_QUESTION_TOOL_NAME:
        return "question"
    if isinstance(event, ToolResultEvent) and event.output is not None:
        out = thaw_json_value(event.output)
        if isinstance(out, Mapping):
            if out.get("kind") == "ask_user_question_result":
                return "question"
            if isinstance(out.get("proposal_group"), Mapping) or isinstance(
                out.get("proposal"), Mapping
            ):
                return "proposal"
    return "none"


def _runtime_event_interaction_kind(event: RuntimeStreamEvent) -> str:
    display = getattr(event, "display", None)
    if display is not None and display.schema_version == 2:
        return str(display.interaction_kind or "none")
    return _legacy_runtime_event_interaction_kind(event)


def _tool_permissions_from_events(
    events: Iterable[RuntimeStreamEvent],
) -> list[dict[str, object]] | None:
    snapshots: dict[str, dict[str, object]] = {}
    order: list[str] = []

    for event in events:
        if isinstance(event, ToolPermissionRequestEvent):
            snapshot = {
                "call_id": event.call_id,
                "tool_name": event.tool_name,
                "arguments": thaw_json_object(event.arguments),
                "decision": "ask",
                "status": "pending",
                "reason": event.reason,
                "matched_rule": event.matched_rule,
            }
        elif isinstance(event, ToolPermissionResolvedEvent):
            previous = snapshots.get(event.call_id)
            snapshot = {
                "call_id": event.call_id,
                "tool_name": event.tool_name,
                "arguments": (
                    thaw_json_object(previous.get("arguments", {}))
                    if previous and isinstance(previous.get("arguments"), Mapping)
                    else {}
                ),
                "decision": event.decision,
                "status": _tool_permission_status(event.decision),
                "reason": event.reason,
                "matched_rule": event.matched_rule,
            }
        elif isinstance(event, ToolResultEvent):
            if (
                _runtime_event_interaction_kind(event) != "question"
                or event.status != "success"
            ):
                continue
            out_raw = event.output
            if out_raw is None:
                continue
            out_any = thaw_json_value(out_raw)
            if not isinstance(out_any, dict):
                continue
            answers_any = out_any.get("answers_by_id", out_any.get("answers"))
            if not isinstance(answers_any, dict):
                continue
            previous = snapshots.get(event.call_id)
            if previous is None:
                continue
            args = dict(thaw_json_object(previous.get("arguments", {})))
            args["answers"] = {str(k): str(v) for k, v in answers_any.items()}
            snapshot = {**previous, "arguments": args}
        else:
            continue

        if event.call_id not in snapshots:
            order.append(event.call_id)
        snapshots[event.call_id] = snapshot

    return [snapshots[call_id] for call_id in order] or None


def _proposal_approvals_from_events(
    events: Iterable[RuntimeStreamEvent],
) -> list[dict[str, Any]] | None:
    """Build approval rows for session replay from typed proposal results."""
    by_id: dict[str, dict[str, Any]] = {}
    for event in events:
        if not isinstance(event, ToolResultEvent):
            continue
        if event.status != "success":
            continue
        if _runtime_event_interaction_kind(event) != "proposal":
            continue
        out_raw = event.output
        if out_raw is None or not isinstance(out_raw, Mapping):
            continue
        out_any = thaw_json_value(out_raw)
        if not isinstance(out_any, dict):
            continue
        out: dict[str, Any] = out_any
        if out.get("kind") == "tool_result_reference":
            continue
        proposal_any = out.get("proposal")
        if not isinstance(proposal_any, dict):
            continue
        proposal: dict[str, Any] = proposal_any
        pid = proposal.get("proposal_id")
        action_type = proposal.get("action_type")
        if not isinstance(pid, str) or not isinstance(action_type, str):
            continue
        summary_outer = out.get("summary")
        summary_inner = proposal.get("summary")
        if isinstance(summary_outer, str) and summary_outer.strip():
            summary = summary_outer.strip()
        elif isinstance(summary_inner, str) and summary_inner.strip():
            summary = summary_inner.strip()
        else:
            summary = "Ledger proposal"
        raw_details = proposal.get("details")
        details = raw_details if isinstance(raw_details, dict) else {}
        raw_impact = proposal.get("impact_snapshot")
        impact = raw_impact if isinstance(raw_impact, dict) else None
        raw_status = proposal.get("status")
        status = (
            raw_status
            if raw_status in ("pending", "approved", "rejected")
            else "pending"
        )
        by_id[pid] = {
            "proposal_id": pid,
            "action_type": action_type,
            "summary": summary,
            "details": details,
            "impact": impact,
            "status": status,
        }
    return list(by_id.values()) if by_id else None


def _proposal_groups_from_events(
    events: Iterable[RuntimeStreamEvent],
) -> list[dict[str, Any]] | None:
    """Collect latest proposal-group snapshots from typed proposal results."""
    by_gid: dict[str, dict[str, Any]] = {}
    for event in events:
        if not isinstance(event, ToolResultEvent):
            continue
        if event.status != "success":
            continue
        if _runtime_event_interaction_kind(event) != "proposal":
            continue
        out_raw = event.output
        if out_raw is None or not isinstance(out_raw, Mapping):
            continue
        out_any = thaw_json_value(out_raw)
        if not isinstance(out_any, dict):
            continue
        out: dict[str, Any] = out_any
        if out.get("kind") == "tool_result_reference":
            continue
        pg = out.get("proposal_group")
        if not isinstance(pg, dict):
            continue
        gid = pg.get("group_id")
        if isinstance(gid, str) and gid:
            by_gid[gid] = pg
    return list(by_gid.values()) if by_gid else None


def _reasoning_text_from_events(
    events: Iterable[RuntimeStreamEvent],
) -> str | None:
    """Do not persist provider reasoning text."""
    del events
    return None


def _is_reasoning_runtime_event(event: RuntimeStreamEvent) -> bool:
    return isinstance(event, ReasoningDeltaEvent | ReasoningEvent)


def _public_runtime_events(
    events: Iterable[RuntimeStreamEvent],
) -> tuple[RuntimeStreamEvent, ...]:
    return tuple(event for event in events if not _is_reasoning_runtime_event(event))


def _tool_permission_history_query(tool_name: str, *, approved: bool) -> str:
    action = "Approved" if approved else "Denied"
    return f"{action} tool permission for {tool_name}."


def _tool_result_status(output: Any) -> str:
    if isinstance(output, Mapping):
        if output.get("error") is True:
            return "error"
        if output.get("kind") in {"tool_error", "tool_cancelled", "tool_timeout"}:
            return "error"
    return "success"


def _tool_permission_interaction_metadata(
    *,
    call_id: str,
    tool_name: str,
    decision: str,
    approved: bool,
    reason: str | None,
    matched_rule: str | None,
) -> dict[str, object]:
    return {
        "call_id": call_id,
        "tool_name": tool_name,
        "decision": decision,
        "approved": approved,
        "reason": reason,
        "matched_rule": matched_rule,
    }


class LangGraphChatService:
    def __init__(
        self,
        *,
        runtime_service: GraphRuntimeService,
        memory_service: MemoryService | None = None,
        tool_permission_store: InMemoryToolPermissionStore | None = None,
        tool_result_store: FileToolResultStore | None = None,
        tool_registry_factory: Callable[[ToolPoolRequest], ResponseToolRegistry]
        | None = None,
        provider_resolver: (
            Callable[[str, str | None], ResolvedProvider]
            | Callable[..., ResolvedProvider]
            | None
        ) = None,
        memory_extractor: MemoryExtractorNodeService | None = None,
        session_title_service: SessionTitleService | None = None,
        background_tasks: set[asyncio.Task[Any]] | None = None,
        onboarding_facade_factory: OnboardingFacadeFactory | None = None,
    ) -> None:
        self._runtime_service = runtime_service
        self._memory_service = memory_service
        self._tool_permission_store = tool_permission_store
        self._permission_session = PermissionSession(
            store=tool_permission_store,
            memory_service=memory_service,
        )
        self._tool_result_store = tool_result_store
        self._tool_registry_factory = tool_registry_factory
        self._provider_resolver = provider_resolver
        self._memory_extractor = memory_extractor
        self._session_title_service = session_title_service
        self._onboarding_facade_factory = onboarding_facade_factory
        # Caller-provided set so app shutdown can drain in-flight tasks
        # before exiting. ``None`` means "we'll keep our own private set"
        # which keeps unit tests + scripts working without extra wiring.
        self._background_tasks: set[asyncio.Task[Any]] = (
            background_tasks if background_tasks is not None else set()
        )

    async def _load_model_preferences(self, actor: str) -> UserModelPreferences:
        return await load_user_model_preferences(
            self._memory_service, actor=actor
        )

    async def stream(
        self,
        *,
        query: str,
        session_id: str,
        provider: str | None,
        provider_model: str | None,
        actor: str,
        provider_options: dict[str, Any] | None = None,
        user_id: str | None = None,
        current_route: str | None = None,
        active_ledger_id: str | None = None,
        enable_web_search: bool = False,
        mentions: list[dict[str, Any]] | None = None,
        expected_active_tip_interaction_id: str | None = None,
        _run_id: str | None = None,
        _surface: str = "agents.ws.user_turn",
        _runtime_metadata: Mapping[str, Any] | None = None,
        _parent_interaction_id: str | None = None,
        _branch_id: str | None = None,
        _branch_origin_id: str | None = None,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        await self._assert_expected_active_tip(
            session_id=session_id,
            expected_active_tip_interaction_id=expected_active_tip_interaction_id,
        )
        data_user_id = user_id or actor
        if self._memory_service is not None:
            try:
                registration = _automation_session_registration(_runtime_metadata)
                if registration is None:
                    await self._memory_service.register_session(
                        session_id,
                        user_id=data_user_id,
                    )
                else:
                    await self._memory_service.register_session(
                        session_id,
                        user_id=data_user_id,
                        **registration,
                    )
            except Exception as exc:
                logger.warning("session_register_failed", error=str(exc))
        # Bind actor model preferences before any slot-resolving work: the
        # session-title task copies this context at create_task time, and
        # onboarding turn preparation resolves ModelSlot.ONBOARDING.
        model_preferences = await self._load_model_preferences(actor)
        provider_credentials = await load_actor_provider_credentials(actor)
        with (
            preferences_scope(model_preferences),
            provider_credentials_scope(provider_credentials),
        ):
            await self._maybe_schedule_session_title_generation(
                session_id=session_id,
                user_id=data_user_id,
                first_user_query=query,
                assistant_response_excerpt="",
            )
        restored_tool_runtime_state = await self._restore_tool_runtime_state(
            session_id,
            user_id=data_user_id,
        )
        from vestry.application.services.profiles import ProfileService

        actor_timezone = await ProfileService().get_timezone(data_user_id)
        turn_context = RuntimeTurnContext.from_chat_stream(
            run_id=_run_id or str(uuid.uuid4()),
            query=query,
            provider=_normalize_provider(provider),
            provider_model=provider_model,
            provider_options=provider_options,
            session_id=session_id,
            actor=actor,
            user_id=data_user_id,
            timezone=actor_timezone,
            current_route=current_route,
            active_ledger_id=active_ledger_id,
            enable_web_search=enable_web_search,
            mentions=mentions,
            surface=_surface,
            parent_interaction_id=_parent_interaction_id,
            branch_id=_branch_id,
            branch_origin_id=_branch_origin_id,
            tool_runtime_state=restored_tool_runtime_state,
            extra_metadata=_runtime_metadata,
        )
        with (
            preferences_scope(model_preferences),
            provider_credentials_scope(provider_credentials),
        ):
            if self._onboarding_facade_factory is not None:
                try:
                    turn_context = await prepare_onboarding_turn_context(
                        turn_context,
                        facade_factory=self._onboarding_facade_factory,
                    )
                except Exception as exc:
                    logger.exception(
                        "onboarding_runtime_context_load_failed",
                        user_id=data_user_id,
                        session_id=session_id,
                        error=str(exc),
                    )
                    turn_context = fail_closed_onboarding_turn_context(
                        turn_context,
                        reason="state_unavailable",
                    )
            elif is_onboarding_route(turn_context.current_route):
                turn_context = fail_closed_onboarding_turn_context(
                    turn_context,
                    reason="service_unavailable",
                )
        request = turn_context.to_graph_request()

        emitted_events: list[RuntimeStreamEvent] = []
        final_result: GraphRunResult | None = None

        # actor is the bearer-token auth identity; curated/tiered memory
        # must be scoped to the canonical data tenant (default_user_id) so
        # the admin UI sees writes back. RuntimeTurnContext keeps actor because
        # that's an auth context, not a data-ownership context.
        with turn_context.install_runtime_scopes(
            memory_service=self._memory_service,
            model_preferences=model_preferences,
            provider_credentials=provider_credentials,
        ):
            try:
                async for update in self._runtime_service.stream(request):
                    for event in update.events:
                        if _is_reasoning_runtime_event(event):
                            continue
                        emitted_events.append(event)
                        if (
                            isinstance(event, ToolPermissionRequestEvent)
                            and self._tool_permission_store is not None
                        ):
                            await self._persist_pending_interaction(
                                request,
                                events=tuple(emitted_events),
                                parent_interaction_id=_parent_interaction_id,
                                branch_id=_branch_id,
                                branch_origin_id=_branch_origin_id,
                            )
                            # Reaching a later blocker proves every earlier
                            # resolved blocker in this event prefix was
                            # consumed. Retire those leases before the new
                            # request becomes public, so a crash cannot replay
                            # the already-executed predecessor after expiry.
                            await self._permission_session.complete_resolved_for_events(
                                tuple(emitted_events),
                                session_id=session_id,
                                actor=actor,
                                user_id=data_user_id,
                            )
                            self._permission_session.clear_resolved(
                                tuple(emitted_events),
                                session_id=session_id,
                                actor=actor,
                            )
                        yield event
                    if update.result is not None:
                        final_result = update.result
            except Exception as exc:
                logger.exception("langgraph_chat_stream_failed", error=str(exc))
                failure_event = RunFailedEvent(
                    run_id=request.run_id,
                    sequence=_next_sequence(emitted_events),
                    error=RunError(
                        code="CHAT_STREAM_FAILED",
                        message=str(exc).strip() or "LangGraph chat stream failed",
                        retryable=False,
                    ),
                )
                emitted_events.append(failure_event)
                yield failure_event
                final_result = GraphRunResult(
                    request=request,
                    provider=None,
                    status=GraphRunStatus.FAILED,
                    phase_history=(),
                    events=tuple(emitted_events),
                    context={},
                    output=None,
                    error=failure_event.error,
                )

            if final_result is None:
                logger.error(
                    "langgraph_chat_stream_missing_terminal_result",
                    run_id=request.run_id,
                )
                failure_event = RunFailedEvent(
                    run_id=request.run_id,
                    sequence=_next_sequence(emitted_events),
                    error=RunError(
                        code="CHAT_STREAM_INCOMPLETE",
                        message="LangGraph chat stream ended without a terminal result",
                        retryable=False,
                    ),
                )
                emitted_events.append(failure_event)
                yield failure_event
                final_result = GraphRunResult(
                    request=request,
                    provider=None,
                    status=GraphRunStatus.FAILED,
                    phase_history=(),
                    events=tuple(emitted_events),
                    context={},
                    output=None,
                    error=failure_event.error,
                )

            stream_events = _public_runtime_events(
                tuple(emitted_events) if emitted_events else final_result.events
            )

            await self._persist_interaction(
                request,
                final_result,
                events=stream_events,
                parent_interaction_id=_parent_interaction_id,
                branch_id=_branch_id,
                branch_origin_id=_branch_origin_id,
            )
            if final_result.status is GraphRunStatus.COMPLETED:
                await self._permission_session.complete_resolved_for_events(
                    stream_events,
                    session_id=session_id,
                    actor=actor,
                    user_id=data_user_id,
                )
                self._permission_session.clear_resolved(
                    stream_events,
                    session_id=session_id,
                    actor=actor,
                )

            if not is_onboarding_route(turn_context.current_route):
                self._maybe_schedule_memory_extraction(
                    user_id=actor,
                    session_id=session_id,
                    query=query,
                    events=stream_events,
                )

    async def stream_edit(
        self,
        *,
        session_id: str,
        interaction_id: str,
        query: str,
        provider: str | None,
        provider_model: str | None,
        actor: str,
        provider_options: dict[str, Any] | None = None,
        user_id: str | None = None,
        current_route: str | None = None,
        active_ledger_id: str | None = None,
        enable_web_search: bool = False,
        mentions: list[dict[str, Any]] | None = None,
        expected_active_tip_interaction_id: str | None = None,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        target = await self._get_branch_target(
            session_id=session_id,
            interaction_id=interaction_id,
            user_id=user_id or actor,
        )
        await self._assert_expected_active_tip(
            session_id=session_id,
            expected_active_tip_interaction_id=expected_active_tip_interaction_id,
            user_id=user_id or actor,
        )
        async for event in self.stream(
            query=query,
            session_id=session_id,
            provider=provider,
            provider_model=provider_model,
            provider_options=provider_options,
            actor=actor,
            user_id=user_id,
            current_route=current_route,
            active_ledger_id=active_ledger_id,
            enable_web_search=enable_web_search,
            mentions=mentions,
            expected_active_tip_interaction_id=None,
            _surface="agents.ws.edit",
            _parent_interaction_id=target.parent_interaction_id,
            _branch_id=f"branch-{uuid.uuid4()}",
            _branch_origin_id=target.interaction_id,
        ):
            yield event

    async def stream_regenerate(
        self,
        *,
        session_id: str,
        interaction_id: str,
        provider: str | None,
        provider_model: str | None,
        actor: str,
        provider_options: dict[str, Any] | None = None,
        user_id: str | None = None,
        current_route: str | None = None,
        active_ledger_id: str | None = None,
        enable_web_search: bool = False,
        mentions: list[dict[str, Any]] | None = None,
        expected_active_tip_interaction_id: str | None = None,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        target = await self._get_branch_target(
            session_id=session_id,
            interaction_id=interaction_id,
            user_id=user_id or actor,
        )
        await self._assert_expected_active_tip(
            session_id=session_id,
            expected_active_tip_interaction_id=expected_active_tip_interaction_id,
            user_id=user_id or actor,
        )
        async for event in self.stream(
            query=target.query,
            session_id=session_id,
            provider=provider,
            provider_model=provider_model,
            provider_options=provider_options,
            actor=actor,
            user_id=user_id,
            current_route=current_route,
            active_ledger_id=active_ledger_id,
            enable_web_search=enable_web_search,
            mentions=mentions,
            expected_active_tip_interaction_id=None,
            _surface="agents.ws.regenerate",
            _parent_interaction_id=target.parent_interaction_id,
            _branch_id=f"branch-{uuid.uuid4()}",
            _branch_origin_id=target.interaction_id,
        ):
            yield event

    async def stream_tool_permission_continuation(
        self,
        *,
        session_id: str,
        call_id: str,
        approved: bool,
        actor: str,
        user_id: str | None = None,
        answers: dict[str, str] | None = None,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        # Bind actor model preferences for the entire resumed turn: the
        # approved tool handler, onboarding preparation, the graph resume,
        # and the post-turn memory-extraction task all resolve model slots.
        model_preferences = await self._load_model_preferences(actor)
        provider_credentials = await load_actor_provider_credentials(actor)
        with (
            preferences_scope(model_preferences),
            provider_credentials_scope(provider_credentials),
        ):
            async for event in self._stream_tool_permission_continuation_impl(
                session_id=session_id,
                call_id=call_id,
                approved=approved,
                actor=actor,
                user_id=user_id,
                answers=answers,
                model_preferences=model_preferences,
                provider_credentials=provider_credentials,
            ):
                yield event

    async def _stream_tool_permission_continuation_impl(
        self,
        *,
        session_id: str,
        call_id: str,
        approved: bool,
        actor: str,
        user_id: str | None,
        answers: dict[str, str] | None,
        model_preferences: UserModelPreferences,
        provider_credentials: dict[str, str],
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        if self._tool_permission_store is None:
            raise RuntimeError("Tool permission resolution is not configured")

        data_user_id = user_id or actor
        pending = await self._permission_session.get_or_restore_pending(
            session_id=session_id,
            call_id=call_id,
            actor=actor,
            user_id=data_user_id,
        )
        durable_resolution = self._permission_session.claimed_resolution(
            session_id=session_id,
            call_id=call_id,
            actor=actor,
        )
        if durable_resolution is not None:
            approved = durable_resolution.approved
            answers = durable_resolution.answers
        query = pending.original_query or _tool_permission_history_query(
            pending.tool_name,
            approved=approved,
        )
        run_id = pending.run_id or str(uuid.uuid4())
        emitted_events: list[RuntimeStreamEvent] = []
        final_result: GraphRunResult | None = None
        prepared_outputs = [dict(output) for output in pending.prepared_outputs]

        restored_tool_runtime_state = await self._restore_tool_runtime_state(
            session_id,
            user_id=data_user_id,
        )
        tool_runtime_state = ToolRuntimeState.from_dict(restored_tool_runtime_state)
        _merge_discovered_tool_names_from_prepared_outputs(
            tool_runtime_state,
            prepared_outputs,
        )
        from vestry.application.services.profiles import ProfileService

        actor_timezone = await ProfileService().get_timezone(data_user_id)
        turn_context = RuntimeTurnContext.from_tool_permission_resume(
            run_id=run_id,
            query=query,
            session_id=session_id,
            provider=pending.provider,
            provider_model=pending.provider_model,
            actor=actor,
            user_id=data_user_id,
            timezone=actor_timezone,
            tool_runtime_state=tool_runtime_state.to_dict(),
            extra_metadata=pending.runtime_metadata,
        )
        if self._onboarding_facade_factory is not None:
            try:
                turn_context = await prepare_onboarding_turn_context(
                    turn_context,
                    facade_factory=self._onboarding_facade_factory,
                )
            except Exception as exc:
                logger.exception(
                    "onboarding_runtime_resume_context_load_failed",
                    user_id=data_user_id,
                    session_id=session_id,
                    error=str(exc),
                )
                turn_context = fail_closed_onboarding_turn_context(
                    turn_context,
                    reason="state_unavailable",
                )
        elif is_onboarding_route(turn_context.current_route):
            turn_context = fail_closed_onboarding_turn_context(
                turn_context,
                reason="service_unavailable",
            )

        request_metadata = turn_context.to_graph_metadata()
        tool_registry = self._tool_registry_for_turn(turn_context, request_metadata)
        tool_def = tool_registry.get_tool_def(pending.tool_name)
        sequence = 0
        decision = "allow" if approved else "deny"
        resolved_reason = (
            "User approved the action." if approved else "User denied the action."
        )
        resolved_event = ToolPermissionResolvedEvent(
            run_id=run_id,
            sequence=sequence,
            node="tool_permission",
            call_id=pending.call_id,
            tool_name=pending.tool_name,
            item_id=pending.item_id,
            output_index=pending.output_index,
            provider_turn=pending.provider_turn,
            decision=decision,
            reason=resolved_reason,
            matched_rule="user-decision",
            display=build_tool_permission_resolved_display(
                tool_def,
                tool_name=pending.tool_name,
                decision=decision,
                reason=resolved_reason,
            ),
        )
        emitted_events.append(resolved_event)
        yield resolved_event
        sequence += 1
        collected_facts = tuple(dict(fact) for fact in pending.collected_facts)
        loop_state = (
            dict(pending.loop_state) if pending.loop_state is not None else None
        )

        try:
            execute_current = approved and not _has_call_output(
                prepared_outputs,
                call_id=pending.call_id,
            )
            if not approved:
                denial = PermissionDecision.deny(
                    reason=resolved_reason,
                    rule_id="user-decision",
                )
                if not _has_call_output(prepared_outputs, call_id=pending.call_id):
                    prepared_outputs.append(
                        ToolOutcomeAdapter.function_call_output(
                            call_id=pending.call_id,
                            output=ToolOutcomeAdapter.permission_payload(
                                tool_name=pending.tool_name,
                                decision=denial,
                            ),
                        )
                    )
            elif not execute_current:
                _merge_discovered_tool_names_from_prepared_outputs(
                    tool_runtime_state,
                    prepared_outputs,
                )

            resumed_batch: _ResumedToolCallCompleted | None = None
            if execute_current or pending.deferred_calls:
                async for tool_update in self._execute_resumed_tool_call(
                    pending=pending,
                    tool_registry=tool_registry,
                    tool_runtime_state=tool_runtime_state,
                    session_id=session_id,
                    answers=answers,
                    run_id=run_id,
                    sequence=sequence,
                    execute_current=execute_current,
                ):
                    if isinstance(tool_update, _ResumedToolCallCompleted):
                        resumed_batch = tool_update
                        prepared_outputs.extend(
                            dict(output)
                            for output in tool_update.pending_tool_outputs
                        )
                        continue
                    emitted_events.append(tool_update)
                    yield tool_update
                    sequence = max(sequence, tool_update.sequence + 1)

            collected_facts = _merge_collected_fact_rows(
                pending.collected_facts,
                resumed_batch.collected_facts if resumed_batch is not None else (),
            )
            loop_state = _loop_state_with_facts(
                pending.loop_state,
                collected_facts,
            )
            loop_state = _loop_state_with_tool_outputs(
                loop_state,
                prepared_outputs,
            )
            if approved and pending.tool_name == ASK_USER_QUESTION_TOOL_NAME:
                loop_state = _loop_state_after_user_answer(
                    loop_state,
                    deferred_call_count=len(pending.deferred_calls),
                )

            if resumed_batch is not None and resumed_batch.pending_permission_requests:
                next_request = resumed_batch.pending_permission_requests[0]
                next_call_id = str(next_request["call_id"])
                next_tool_name = str(next_request["tool_name"])
                next_arguments = dict(next_request["arguments"])
                next_pending = PendingToolPermission(
                    session_id=session_id,
                    actor=actor,
                    call_id=next_call_id,
                    tool_name=next_tool_name,
                    arguments=next_arguments,
                    previous_response_id=pending.previous_response_id,
                    provider=pending.provider,
                    provider_model=pending.provider_model,
                    continuation_state=pending.continuation_state,
                    prepared_outputs=tuple(prepared_outputs),
                    deferred_calls=tuple(
                        PendingToolInvocation(
                            index=call.index,
                            call_id=call.call_id,
                            tool_name=call.tool_name,
                            arguments=dict(call.arguments),
                            item_id=call.item_id,
                            output_index=call.output_index,
                            provider_turn=call.provider_turn,
                            raw_arguments=call.raw_arguments,
                        )
                        for call in resumed_batch.deferred_calls
                    ),
                    collected_facts=collected_facts,
                    original_query=pending.original_query,
                    run_id=run_id,
                    runtime_metadata={
                        **(pending.runtime_metadata or {}),
                        "tool_runtime_state": tool_runtime_state.to_dict(),
                    },
                    loop_state=loop_state,
                    item_id=(
                        next_request.get("item_id")
                        if isinstance(next_request.get("item_id"), str)
                        else None
                    ),
                    output_index=(
                        next_request.get("output_index")
                        if isinstance(next_request.get("output_index"), int)
                        else None
                    ),
                    provider_turn=(
                        int(next_request.get("provider_turn", 0))
                        if isinstance(next_request.get("provider_turn", 0), int)
                        else 0
                    ),
                    raw_arguments=(
                        next_request.get("raw_arguments")
                        if isinstance(next_request.get("raw_arguments"), str)
                        else None
                    ),
                )
                self._permission_session.put_pending(next_pending)
                with suppress(KeyError):
                    self._permission_session.pop_pending(
                        session_id=session_id,
                        call_id=pending.call_id,
                        actor=actor,
                    )
                next_tool_def = tool_registry.get_tool_def(next_tool_name)
                next_permission_event = ToolPermissionRequestEvent(
                    run_id=run_id,
                    sequence=sequence,
                    node="tool_permission",
                    call_id=next_call_id,
                    tool_name=next_tool_name,
                    item_id=next_pending.item_id,
                    output_index=next_pending.output_index,
                    provider_turn=next_pending.provider_turn,
                    arguments=next_arguments,
                    reason=(
                        str(next_request["reason"])
                        if next_request.get("reason") is not None
                        else None
                    ),
                    matched_rule=(
                        str(next_request["matched_rule"])
                        if next_request.get("matched_rule") is not None
                        else None
                    ),
                    display=build_tool_permission_request_display(
                        next_tool_def,
                        tool_name=next_tool_name,
                        arguments=next_arguments,
                        reason=(
                            str(next_request["reason"])
                            if next_request.get("reason") is not None
                            else None
                        ),
                    ),
                )
                emitted_events.append(next_permission_event)
                request = turn_context.to_graph_request()
                await self._persist_pending_interaction(
                    request,
                    events=_public_runtime_events(emitted_events),
                    parent_interaction_id=turn_context.parent_interaction_id,
                    branch_id=turn_context.branch_id,
                    branch_origin_id=turn_context.branch_origin_id,
                )
                # The private continuation checkpoint must exist before this
                # permission request can become observable.  If the process
                # dies after the actor publishes the event, a restarted actor
                # can therefore recover the exact next blocker instead of
                # replaying the already-executed tool batch.
                await self._permission_session.complete_pending(
                    session_id=session_id,
                    call_id=pending.call_id,
                    actor=actor,
                    user_id=data_user_id,
                )
                yield next_permission_event
                return

            resume_payload = {
                "call_id": pending.call_id,
                "tool_name": pending.tool_name,
                "approved": approved,
                "previous_response_id": pending.previous_response_id,
                "continuation_state": pending.continuation_state,
                "prepared_outputs": prepared_outputs,
                "collected_facts_before_permission": [
                    dict(fact) for fact in collected_facts
                ],
                "loop_state": loop_state,
            }
            resumed_context = turn_context.with_tool_permission_resume(
                resume_payload,
                tool_runtime_state=tool_runtime_state.to_dict(),
            )
            request = resumed_context.to_graph_request()

            with resumed_context.install_runtime_scopes(
                memory_service=self._memory_service,
                model_preferences=model_preferences,
                provider_credentials=provider_credentials,
            ):
                try:
                    async for update in self._runtime_service.stream(request):
                        for event in update.events:
                            if _is_reasoning_runtime_event(event):
                                continue
                            if int(event.sequence) != sequence:
                                event = event.model_copy(update={"sequence": sequence})
                            emitted_events.append(event)
                            if isinstance(event, ToolPermissionRequestEvent):
                                await self._persist_pending_interaction(
                                    request,
                                    events=_public_runtime_events(emitted_events),
                                    parent_interaction_id=(
                                        resumed_context.parent_interaction_id
                                    ),
                                    branch_id=resumed_context.branch_id,
                                    branch_origin_id=resumed_context.branch_origin_id,
                                )
                                await (
                                    self._permission_session
                                    .complete_resolved_for_events(
                                        tuple(emitted_events),
                                        session_id=session_id,
                                        actor=actor,
                                        user_id=data_user_id,
                                    )
                                )
                                self._permission_session.clear_resolved(
                                    tuple(emitted_events),
                                    session_id=session_id,
                                    actor=actor,
                                )
                            yield event
                            sequence += 1
                        if update.result is not None:
                            final_result = update.result
                except Exception as exc:
                    logger.exception(
                        "langgraph_tool_permission_continuation_failed",
                        error=str(exc),
                        session_id=session_id,
                        call_id=call_id,
                    )
                    failure_event = RunFailedEvent(
                        run_id=run_id,
                        sequence=sequence,
                        error=RunError(
                            code="TOOL_PERMISSION_CONTINUATION_FAILED",
                            message=str(exc).strip()
                            or "Tool permission continuation failed",
                            retryable=False,
                        ),
                    )
                    emitted_events.append(failure_event)
                    yield failure_event
                    final_result = GraphRunResult(
                        request=request,
                        provider=None,
                        status=GraphRunStatus.FAILED,
                        phase_history=(),
                        events=tuple(emitted_events),
                        context={"tool_runtime_state": tool_runtime_state.to_dict()},
                        output=None,
                        error=failure_event.error,
                    )

            if final_result is None:
                failure_event = RunFailedEvent(
                    run_id=run_id,
                    sequence=sequence,
                    error=RunError(
                        code="TOOL_PERMISSION_CONTINUATION_INCOMPLETE",
                        message=(
                            "Tool permission continuation ended without a "
                            "terminal result"
                        ),
                        retryable=False,
                    ),
                )
                emitted_events.append(failure_event)
                yield failure_event
                final_result = GraphRunResult(
                    request=request,
                    provider=None,
                    status=GraphRunStatus.FAILED,
                    phase_history=(),
                    events=tuple(emitted_events),
                    context={"tool_runtime_state": tool_runtime_state.to_dict()},
                    output=None,
                    error=failure_event.error,
                )

            stream_events = _public_runtime_events(emitted_events)
            if final_result.status is GraphRunStatus.COMPLETED:
                with suppress(KeyError):
                    self._permission_session.pop_pending(
                        session_id=session_id,
                        call_id=pending.call_id,
                        actor=actor,
                    )
            else:
                self._permission_session.put_pending(
                    replace(
                        pending,
                        prepared_outputs=tuple(prepared_outputs),
                        collected_facts=collected_facts,
                        loop_state=loop_state,
                    )
                )
            await self._persist_interaction(
                request,
                final_result,
                events=stream_events,
                parent_interaction_id=resumed_context.parent_interaction_id,
                branch_id=resumed_context.branch_id,
                branch_origin_id=resumed_context.branch_origin_id,
            )
            if final_result.status is GraphRunStatus.COMPLETED:
                await self._permission_session.complete_pending(
                    session_id=session_id,
                    call_id=pending.call_id,
                    actor=actor,
                    user_id=data_user_id,
                )
            else:
                await self._permission_session.release_pending(
                    session_id=session_id,
                    call_id=pending.call_id,
                    actor=actor,
                    user_id=data_user_id,
                )
            if not is_onboarding_route(resumed_context.current_route):
                self._maybe_schedule_memory_extraction(
                    user_id=actor,
                    session_id=session_id,
                    query=query,
                    events=stream_events,
                )
        except Exception:
            self._permission_session.put_pending(
                replace(
                    pending,
                    prepared_outputs=tuple(prepared_outputs),
                    collected_facts=collected_facts,
                    loop_state=loop_state,
                )
            )
            await self._permission_session.release_pending(
                session_id=session_id,
                call_id=pending.call_id,
                actor=actor,
                user_id=data_user_id,
            )
            raise

    async def _get_branch_target(
        self,
        *,
        session_id: str,
        interaction_id: str,
        user_id: str | None = None,
    ) -> Interaction:
        if self._memory_service is None:
            raise KeyError(interaction_id)
        get_interaction = getattr(self._memory_service, "get_interaction", None)
        if not callable(get_interaction):
            raise KeyError(interaction_id)
        target = await get_interaction(
            session_id=session_id,
            interaction_id=interaction_id,
            user_id=user_id,
        )
        if target.interaction_kind not in {None, "", "chat_turn"}:
            raise ValueError("Only chat turns can be branched")
        return target

    async def _assert_expected_active_tip(
        self,
        *,
        session_id: str,
        expected_active_tip_interaction_id: str | None,
        user_id: str | None = None,
    ) -> None:
        if not expected_active_tip_interaction_id or self._memory_service is None:
            return
        get_active_tip = getattr(
            self._memory_service,
            "get_active_tip_interaction_id",
            None,
        )
        if not callable(get_active_tip):
            return
        active_tip = await get_active_tip(session_id, user_id=user_id)
        if active_tip and active_tip != expected_active_tip_interaction_id:
            raise ValueError("Session changed before the branch could start")

    def _tool_registry_for_turn(
        self,
        turn_context: RuntimeTurnContext,
        request_metadata: Mapping[str, Any],
    ) -> ResponseToolRegistry:
        request_ctx = turn_context.tool_pool_request()
        if self._tool_registry_factory is None:
            return ResponseToolRegistry(
                tools=[],
                custom_tool_handlers={},
                request_ctx=request_ctx,
            )
        return _request_scoped_tool_registry(
            self._tool_registry_factory(request_ctx),
            request_metadata=request_metadata,
        )

    async def _execute_resumed_tool_call(
        self,
        *,
        pending,
        tool_registry: ResponseToolRegistry,
        tool_runtime_state: ToolRuntimeState,
        session_id: str,
        answers: dict[str, str] | None,
        run_id: str,
        sequence: int,
        execute_current: bool = True,
    ) -> AsyncGenerator[RuntimeStreamEvent | _ResumedToolCallCompleted, None]:
        handler = tool_registry.custom_tool_handlers.get(pending.tool_name)
        if handler is None:
            raise KeyError(f"No handler registered for tool {pending.tool_name!r}")
        arguments = dict(pending.arguments)
        if pending.tool_name == ASK_USER_QUESTION_TOOL_NAME:
            arguments = merge_user_answers_into_arguments(arguments, answers or {})
        elif answers:
            raise ValueError("answers may only be set when resolving ask_user_question")
        tool_def = tool_registry.get_tool_def(pending.tool_name)
        scheduler = ToolSchedulerV2(
            tool_runtime_state=tool_runtime_state,
            tool_result_store=self._tool_result_store,
        )
        call = BufferedToolCall(
            index=0,
            call_id=pending.call_id,
            tool_name=pending.tool_name,
            arguments=arguments,
            tool_def=tool_def,
            handler=handler,
            permission=None,
            item_id=pending.item_id,
            output_index=pending.output_index,
            provider_turn=pending.provider_turn,
            raw_arguments=pending.raw_arguments,
        )
        calls: list[BufferedToolCall] = [call] if execute_current else []
        policy_engine = build_default_tool_policy_engine()
        request_ctx = tool_registry.request_ctx or ToolPoolRequest()
        for deferred in pending.deferred_calls:
            deferred_handler = tool_registry.custom_tool_handlers.get(
                deferred.tool_name
            )
            if deferred_handler is None:
                raise KeyError(
                    f"No handler registered for tool {deferred.tool_name!r}"
                )
            deferred_tool_def = tool_registry.get_tool_def(deferred.tool_name)
            deferred_permission = None
            is_concurrent_safe = True
            interrupt_behavior = "block"
            deadline_seconds = None
            if deferred_tool_def is not None:
                deferred_permission = policy_engine.evaluate(
                    ToolPermissionContext(
                        call_id=deferred.call_id,
                        tool_name=deferred.tool_name,
                        arguments=dict(deferred.arguments),
                        tool_def=deferred_tool_def,
                        request_ctx=request_ctx,
                    )
                )
                is_concurrent_safe = bool(
                    deferred_tool_def.semantics.is_concurrent_safe(request_ctx)
                )
                interrupt_behavior = deferred_tool_def.semantics.interrupt_behavior
                deadline_seconds = deferred_tool_def.semantics.deadline_seconds
            calls.append(
                BufferedToolCall(
                    index=deferred.index,
                    call_id=deferred.call_id,
                    tool_name=deferred.tool_name,
                    arguments=dict(deferred.arguments),
                    tool_def=deferred_tool_def,
                    handler=deferred_handler,
                    permission=deferred_permission,
                    is_concurrent_safe=is_concurrent_safe,
                    interrupt_behavior=interrupt_behavior,
                    deadline_seconds=deadline_seconds,
                    item_id=deferred.item_id,
                    output_index=deferred.output_index,
                    provider_turn=deferred.provider_turn,
                    raw_arguments=deferred.raw_arguments,
                )
            )
        queue: asyncio.Queue[
            SchedulerEvent | _ResumedToolCallCompleted | _ResumedToolCallFailed
        ] = asyncio.Queue()

        async def _execute() -> None:
            def _publish(event: SchedulerEvent) -> None:
                # Persist the next resumable snapshot before exposing another
                # user-actionable blocker.
                if isinstance(event, SchedulerPermissionRequest):
                    return
                queue.put_nowait(event)

            try:
                result = await scheduler.execute_turn(
                    tuple(calls),
                    session_id=session_id,
                    event_sink=_publish,
                )
            except BaseException as exc:
                queue.put_nowait(_ResumedToolCallFailed(error=exc))
                return
            queue.put_nowait(
                _ResumedToolCallCompleted(
                    pending_tool_outputs=tuple(result.pending_tool_outputs),
                    pending_permission_requests=tuple(
                        result.pending_permission_requests
                    ),
                    deferred_calls=tuple(result.deferred_calls),
                    collected_facts=tuple(
                        dict(fact)
                        for event in result.events
                        if isinstance(event, SchedulerToolResult)
                        for fact in event.facts or ()
                        if isinstance(fact, Mapping)
                    ),
                )
            )

        task = asyncio.create_task(_execute())
        try:
            while True:
                scheduler_update = await queue.get()
                if isinstance(scheduler_update, _ResumedToolCallFailed):
                    raise scheduler_update.error
                if isinstance(scheduler_update, _ResumedToolCallCompleted):
                    yield scheduler_update
                    return
                if isinstance(scheduler_update, SchedulerToolStart):
                    update_tool_def = (
                        scheduler_update.tool_def
                        or tool_registry.get_tool_def(scheduler_update.tool_name)
                    )
                    yield ToolCallEvent(
                        run_id=run_id,
                        sequence=sequence,
                        node="tool_permission",
                        call_id=scheduler_update.call_id,
                        tool_name=scheduler_update.tool_name,
                        item_id=scheduler_update.item_id,
                        output_index=scheduler_update.output_index,
                        provider_turn=scheduler_update.provider_turn,
                        arguments=dict(scheduler_update.arguments),
                        display=build_tool_call_display(
                            update_tool_def,
                            tool_name=scheduler_update.tool_name,
                            arguments=dict(scheduler_update.arguments),
                        ),
                        execution_group=(
                            ToolExecutionGroup(
                                id=scheduler_update.execution_group.id,
                                mode=scheduler_update.execution_group.mode,
                                index=scheduler_update.execution_group.index,
                                size=scheduler_update.execution_group.size,
                            )
                            if scheduler_update.execution_group is not None
                            else None
                        ),
                    )
                    sequence += 1
                    continue
                if isinstance(scheduler_update, SchedulerPermissionRequest):
                    update_tool_def = (
                        scheduler_update.tool_def
                        or tool_registry.get_tool_def(scheduler_update.tool_name)
                    )
                    yield ToolPermissionRequestEvent(
                        run_id=run_id,
                        sequence=sequence,
                        node="tool_permission",
                        call_id=scheduler_update.call_id,
                        tool_name=scheduler_update.tool_name,
                        item_id=scheduler_update.item_id,
                        output_index=scheduler_update.output_index,
                        provider_turn=scheduler_update.provider_turn,
                        arguments=dict(scheduler_update.arguments),
                        reason=scheduler_update.reason,
                        matched_rule=scheduler_update.matched_rule,
                        display=build_tool_permission_request_display(
                            update_tool_def,
                            tool_name=scheduler_update.tool_name,
                            arguments=dict(scheduler_update.arguments),
                            reason=scheduler_update.reason,
                        ),
                    )
                    sequence += 1
                    continue
                if isinstance(scheduler_update, SchedulerToolResult):
                    update_tool_def = (
                        scheduler_update.tool_def
                        or tool_registry.get_tool_def(scheduler_update.tool_name)
                    )
                    status = _tool_result_status(scheduler_update.output)
                    yield ToolResultEvent(
                        run_id=run_id,
                        sequence=sequence,
                        node="tool_permission",
                        call_id=scheduler_update.call_id,
                        tool_name=scheduler_update.tool_name,
                        item_id=scheduler_update.item_id,
                        output_index=scheduler_update.output_index,
                        provider_turn=scheduler_update.provider_turn,
                        status=status,
                        summary=scheduler_update.summary,
                        output=scheduler_update.output,
                        duration_ms=scheduler_update.duration_ms,
                        display=build_tool_result_display(
                            update_tool_def,
                            tool_name=scheduler_update.tool_name,
                            summary=scheduler_update.summary,
                            output=scheduler_update.output,
                            status=status,
                        ),
                        execution_group=(
                            ToolExecutionGroup(
                                id=scheduler_update.execution_group.id,
                                mode=scheduler_update.execution_group.mode,
                                index=scheduler_update.execution_group.index,
                                size=scheduler_update.execution_group.size,
                            )
                            if scheduler_update.execution_group is not None
                            else None
                        ),
                    )
                    sequence += 1
        finally:
            if not task.done():
                task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    # ------------------------------------------------------------------
    # Post-stream memory extraction (PR3)
    # ------------------------------------------------------------------

    def _maybe_schedule_memory_extraction(
        self,
        *,
        user_id: str,
        session_id: str,
        query: str,
        events: Iterable[RuntimeStreamEvent],
    ) -> None:
        """Schedule a post-turn ``MemoryExtractorNodeService.run`` task.

        Fire-and-forget: the user has already received their reply and
        the interaction has been persisted. A failing extractor must
        never re-raise into the chat-service caller.

        The extractor is invoked with ``skip_reason="agent_already_remembered"``
        when the agent called the ``remember`` tool this turn, so the
        two write paths cannot double-curate the same insight.
        """
        extractor = self._memory_extractor
        if extractor is None:
            return
        if not user_id:
            return

        events_seq = tuple(events)
        remember_called = self._remember_called_in_events(events_seq)
        skip_reason = "agent_already_remembered" if remember_called else None
        messages = self._collect_turn_messages(events_seq, query=query)

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # No event loop — would only happen in synchronous test
            # harnesses calling stream() outside asyncio. Silently skip.
            logger.warning("memory_extractor_not_scheduled_no_loop")
            return

        task = loop.create_task(
            self._safe_extractor_run(
                extractor=extractor,
                user_id=user_id,
                session_id=session_id,
                messages=messages,
                skip_reason=skip_reason,
            ),
            name=f"memory-extract-{session_id}",
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _safe_extractor_run(
        self,
        *,
        extractor: MemoryExtractorNodeService,
        user_id: str,
        session_id: str,
        messages: list[dict[str, Any]],
        skip_reason: str | None,
    ) -> None:
        try:
            result = await extractor.run(
                user_id=user_id,
                session_id=session_id,
                messages_since_cursor=messages,
                skip_reason=skip_reason,
            )
            logger.info(
                "memory_extractor_completed",
                user_id=user_id,
                session_id=session_id,
                status=result.status,
                reason=result.reason,
                ops_applied=result.ops_applied,
                ops_proposed=result.ops_proposed,
            )
        except Exception as exc:
            logger.warning(
                "memory_extractor_task_failed",
                user_id=user_id,
                session_id=session_id,
                error=str(exc),
            )

    @staticmethod
    def _remember_called_in_events(events: Iterable[RuntimeStreamEvent]) -> bool:
        for event in events:
            if (
                isinstance(event, (ToolCallEvent, ToolResultEvent))
                and event.tool_name == _REMEMBER_TOOL_NAME
            ):
                return True
        return False

    @staticmethod
    def _collect_turn_messages(
        events: Iterable[RuntimeStreamEvent],
        *,
        query: str,
    ) -> list[dict[str, Any]]:
        """Build the post-turn transcript fed to the memory extractor.

        Format: a list of ``{"role": "user"|"assistant", "content": str}``
        dicts. Tool calls are collapsed to a single ``[tool: name]`` line
        so the extractor sees what happened without paging through raw
        JSON. The user's original query is always the first entry.
        """
        messages: list[dict[str, Any]] = [{"role": "user", "content": query}]
        assistant_chunks: list[str] = []
        for event in events:
            if isinstance(event, AnswerDeltaEvent):
                payload = event.delta
                # AnswerDeltaEvent.delta is a string fragment of the
                # final reply — concatenate everything for the extractor.
                if isinstance(payload, str):
                    assistant_chunks.append(payload)
            elif isinstance(event, ToolCallEvent):
                tool_name = getattr(event, "tool_name", "")
                if tool_name:
                    assistant_chunks.append(f"\n[tool: {tool_name}]")
        if assistant_chunks:
            messages.append(
                {"role": "assistant", "content": "".join(assistant_chunks).strip()}
            )
        return messages

    async def _restore_tool_runtime_state(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> dict[str, Any] | None:
        if self._memory_service is None:
            return None
        raw_states: list[dict[str, Any] | None] = []
        retrieve_latest_digest = getattr(
            self._memory_service,
            "retrieve_latest_digest_for_session",
            None,
        )
        if callable(retrieve_latest_digest):
            try:
                latest_digest = await retrieve_latest_digest(
                    session_id=session_id,
                    user_id=user_id,
                )
            except Exception as exc:
                logger.warning(
                    "langgraph_chat_restore_tool_runtime_state_from_digest_failed",
                    error=str(exc),
                    session_id=session_id,
                )
            else:
                digest_state = getattr(latest_digest, "tool_runtime_state", None)
                raw_states.append(
                    digest_state if isinstance(digest_state, dict) else None
                )
        retrieve_session_history = getattr(
            self._memory_service,
            "retrieve_session_history",
            None,
        )
        if not callable(retrieve_session_history):
            return None
        try:
            interactions = await retrieve_session_history(
                session_id=session_id,
                limit=10,
                user_id=user_id,
            )
        except Exception as exc:
            logger.warning(
                "langgraph_chat_restore_tool_runtime_state_failed",
                error=str(exc),
                session_id=session_id,
            )
            interactions = []
        raw_states.append(_tool_runtime_state_from_history(interactions))
        return merge_tool_runtime_state_payloads(raw_states)

    async def _persist_pending_interaction(
        self,
        request: GraphRunRequest,
        *,
        events: tuple[RuntimeStreamEvent, ...],
        parent_interaction_id: str | None = None,
        branch_id: str | None = None,
        branch_origin_id: str | None = None,
    ) -> None:
        pending_result = GraphRunResult(
            request=request,
            provider=None,
            status=GraphRunStatus.RUNNING,
            phase_history=(),
            events=events,
            context={},
            output=None,
            error=None,
        )
        await self._persist_interaction(
            request,
            pending_result,
            events=events,
            parent_interaction_id=parent_interaction_id,
            branch_id=branch_id,
            branch_origin_id=branch_origin_id,
        )

    async def _persist_interaction(
        self,
        request: GraphRunRequest,
        result: GraphRunResult,
        *,
        events: tuple[RuntimeStreamEvent, ...],
        parent_interaction_id: str | None = None,
        branch_id: str | None = None,
        branch_origin_id: str | None = None,
    ) -> None:
        if self._memory_service is None:
            return

        events = _public_runtime_events(events)
        markdown = self._markdown_from_result(result)
        success = result.status is GraphRunStatus.COMPLETED
        facts = (
            [fact.model_dump(mode="json") for fact in result.collected_facts]
            if success and result.collected_facts
            else _facts_from_events(events, result)
            if success
            else None
        )
        verified_claims = (
            [claim.model_dump(mode="json") for claim in result.verified_claims]
            if success and result.verified_claims
            else _verified_claims_from_events(events)
            if success
            else None
        )
        parts = (
            dump_analysis_parts(result.output.parts)
            if success and result.output is not None and result.output.parts
            else _analysis_parts_from_markdown(markdown)
            if success
            else None
        )
        response_markdown = (
            _display_markdown_from_parts(parts or [], facts) if success else markdown
        )
        source_urls = self._collect_source_urls(events) if success else []
        context_payload = thaw_json_object(result.context)
        raw_tool_runtime_state = context_payload.get("tool_runtime_state")
        interaction_metadata: dict[str, Any] = {}
        if isinstance(raw_tool_runtime_state, dict) and raw_tool_runtime_state:
            interaction_metadata["tool_runtime_state"] = raw_tool_runtime_state
        try:
            turn_context = RuntimeTurnContext.from_graph_request(request)
        except TypeError:
            turn_context = RuntimeTurnContext(
                run_id=request.run_id,
                query=request.query,
                provider=ProviderName.XAI.value,
                session_id=request.thread_id or request.run_id,
            )
        if turn_context.user_id is not None:
            interaction_metadata["user_id"] = turn_context.user_id
        if turn_context.actor is not None and turn_context.session_id is not None:
            await self._permission_session.persist_pending_for_events(
                events,
                session_id=turn_context.session_id,
                actor=turn_context.actor,
                user_id=turn_context.user_id,
            )
        if turn_context.mentions:
            interaction_metadata["mentions"] = [
                dict(mention) for mention in turn_context.mentions
            ]
        proposal_groups = _proposal_groups_from_events(events)
        if proposal_groups:
            interaction_metadata["proposal_groups"] = proposal_groups
        artifacts = _artifacts_from_events(events, result) if success else None
        if artifacts:
            interaction_metadata["artifacts"] = artifacts
        interaction_meta_out = interaction_metadata if interaction_metadata else None
        approval_rows = _proposal_approvals_from_events(events)
        interaction = Interaction(
            interaction_id=request.run_id,
            session_id=request.thread_id or request.run_id,
            parent_interaction_id=parent_interaction_id,
            branch_id=branch_id,
            branch_origin_id=branch_origin_id,
            query=request.query,
            response_summary=_summarize_markdown(response_markdown or markdown),
            tools_used=self._collect_tool_names(events),
            output_schema="langgraph_runtime",
            markdown=markdown,
            source_urls=source_urls,
            thinking_steps=[
                event.model_dump(mode="json", exclude_none=True) for event in events
            ],
            thinking_start_ms=None,
            reasoning_text=_reasoning_text_from_events(events),
            references=None,
            formulas=None,
            parts=parts,
            facts=facts,
            verified_claims=verified_claims,
            formula_fact_ids=None,
            interaction_kind="chat_turn",
            interaction_metadata=interaction_meta_out,
            approvals=approval_rows,
            tool_permissions=_tool_permissions_from_events(events),
            stream_version="langgraph_runtime_v2",
            success=success,
        )

        try:
            await self._memory_service.store_interaction(interaction)
        except Exception as exc:
            logger.warning("langgraph_chat_persist_failed", error=str(exc))
            return

    async def _maybe_schedule_session_title_generation(
        self,
        *,
        session_id: str,
        user_id: str | None,
        first_user_query: str,
        assistant_response_excerpt: str,
    ) -> None:
        title_service = self._session_title_service
        memory = self._memory_service
        if title_service is None or memory is None:
            return
        if not session_id or not first_user_query.strip():
            return
        prepare = getattr(memory, "prepare_session_title_generation", None)
        complete = getattr(memory, "complete_session_title_generation", None)
        if not callable(prepare) or not callable(complete):
            return

        try:
            eligible = await memory.prepare_session_title_generation(
                session_id,
                user_id=user_id,
            )
        except Exception as exc:
            logger.warning(
                "session_title_pending_failed",
                session_id=session_id,
                error=str(exc),
            )
            return
        if not eligible:
            return

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            logger.warning("session_title_not_scheduled_no_loop")
            return

        task = loop.create_task(
            self._safe_session_title_generation(
                session_id=session_id,
                user_id=user_id,
                first_user_query=first_user_query,
                assistant_response_excerpt=assistant_response_excerpt,
            ),
            name=f"session-title-{session_id}",
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _safe_session_title_generation(
        self,
        *,
        session_id: str,
        user_id: str | None,
        first_user_query: str,
        assistant_response_excerpt: str,
    ) -> None:
        title_service = self._session_title_service
        memory = self._memory_service
        if title_service is None or memory is None:
            return

        try:
            from vestry.infrastructure.ai_usage import ai_usage_scope

            with ai_usage_scope(
                user_id=user_id,
                scenario="session_title",
                session_id=session_id,
            ):
                result = await title_service.generate_title(
                    first_user_query=first_user_query,
                    assistant_response_excerpt=(
                        _summarize_markdown(assistant_response_excerpt)
                        if assistant_response_excerpt.strip()
                        else ""
                    ),
                )
            await memory.complete_session_title_generation(
                session_id,
                title=result.title,
                title_status=result.status,
                title_source=result.source,
                title_error=result.error,
                user_id=user_id,
            )
        except Exception as exc:
            logger.warning(
                "session_title_generation_failed",
                session_id=session_id,
                error=str(exc),
            )
            fail = getattr(memory, "fail_session_title_generation", None)
            if callable(fail):
                with suppress(Exception):
                    await fail(
                        session_id,
                        title_error=str(exc),
                        user_id=user_id,
                    )

    @staticmethod
    def _markdown_from_result(result: GraphRunResult) -> str:
        if result.output is not None:
            answer = result.output.answer.text.strip()
            if answer:
                return answer
        if result.error is not None:
            return f"## Run failed\n\n{result.error.message}"
        return "## Run incomplete\n\nNo final answer was produced."

    @staticmethod
    def _collect_tool_names(events: Iterable[RuntimeStreamEvent]) -> list[str]:
        names: list[str] = []
        for event in events:
            if (
                isinstance(event, (ToolCallEvent, ToolResultEvent))
                and event.tool_name not in names
            ):
                names.append(event.tool_name)
        return names

    @staticmethod
    def _collect_source_urls(events: Iterable[RuntimeStreamEvent]) -> list[str]:
        urls: list[str] = []

        def add_url(value: str | None) -> None:
            if value is None or not value.startswith(("http://", "https://")):
                return
            if value not in urls:
                urls.append(value)

        for event in events:
            if isinstance(event, RetrievalEvent):
                for item in event.items:
                    locator = item.provenance.locator
                    add_url(locator.uri if locator is not None else None)
                continue
            if isinstance(event, ToolResultEvent):
                for provenance in event.provenance:
                    locator = provenance.locator
                    add_url(locator.uri if locator is not None else None)
                continue
            if isinstance(event, VerificationEvent):
                for provenance in event.provenance:
                    locator = provenance.locator
                    add_url(locator.uri if locator is not None else None)
                continue
            if isinstance(event, ArtifactEvent):
                for provenance in event.provenance:
                    locator = provenance.locator
                    add_url(locator.uri if locator is not None else None)
                continue
            if isinstance(event, RunCompletedEvent):
                for provenance in event.output.evidence.provenance:
                    locator = provenance.locator
                    add_url(locator.uri if locator is not None else None)

        return urls

    def _resolve_provider(
        self,
        *,
        provider: str,
        provider_model: str | None,
    ) -> ResolvedProvider:
        resolver = self._provider_resolver
        if resolver is None:
            raise RuntimeError("Provider resolver is not configured")
        try:
            return resolver(provider=provider, provider_model=provider_model)
        except TypeError:
            return resolver(provider, provider_model)

    async def resolve_tool_permission(
        self,
        *,
        session_id: str,
        call_id: str,
        approved: bool,
        actor: str,
        user_id: str | None = None,
        answers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        if self._tool_permission_store is None:
            raise RuntimeError("Tool permission resolution is not configured")
        result = await self._permission_session.resolve(
            session_id=session_id,
            call_id=call_id,
            actor=actor,
            approved=approved,
            user_id=user_id,
            answers=answers,
        )
        return result.to_response_payload()

    async def list_tool_continuation_states(
        self,
        *,
        session_id: str,
        user_id: str,
    ) -> tuple[DurableToolContinuationState, ...]:
        """Return private continuation identities used by cold actor recovery."""

        return await self._permission_session.list_durable_states(
            session_id=session_id,
            user_id=user_id,
        )


__all__ = ["LangGraphChatService"]
