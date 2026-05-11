from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import AsyncGenerator, Callable, Iterable, Mapping
from dataclasses import replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from vestry.agents.ledger import proposal_runtime_context
from vestry.application.services.facts import FactCollector
from vestry.infrastructure.rag import Interaction, MemoryService
from vestry.ledger.tenancy import set_ledger_owner_user_id
from vestry.logging import get_logger
from vestry.orchestrator.ask_user_question import merge_user_answers_into_arguments
from vestry.orchestrator.citation_normalizer import CitationNormalizer
from vestry.orchestrator.langgraph.types import (
    GraphRunRequest,
    GraphRunResult,
    GraphRunStatus,
    ProviderName,
    ResolvedProvider,
    thaw_json_object,
    thaw_json_value,
)
from vestry.orchestrator.responses_loop import (
    ResponsesAgentLoop,
    RuntimeCompleted,
    RuntimeTextDelta,
    RuntimeToolEnd,
    RuntimeToolPermissionRequest,
    RuntimeToolPermissionResolved,
    RuntimeToolStart,
)
from vestry.orchestrator.runtime_context import set_runtime_identity
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolPermission,
    PermissionDecision,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    build_langgraph_tool_pool_request,
)
from vestry.orchestrator.tool_result_store import (
    FileToolResultStore,
    prepare_tool_result,
)
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tool_runtime_state import (
    ToolRuntimeState,
    merge_tool_runtime_state_payloads,
)
from vestry.orchestrator.tools import ResponseToolRegistry
from vestry.runtime import (
    AnswerDeltaEvent,
    AnswerPayload,
    ArtifactEvent,
    EvidencePayload,
    EvidenceRecord,
    ProvenanceRecord,
    ReasoningDeltaEvent,
    RetrievalEvent,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunOutput,
    RuntimeStreamEvent,
    ToolCallEvent,
    ToolPermissionRequestEvent,
    ToolPermissionResolvedEvent,
    ToolResultEvent,
    VerificationEvent,
)
from vestry.runtime.graph_service import GraphRuntimeService
from vestry.runtime.skills.context import skill_invocation_scope

if TYPE_CHECKING:
    from vestry.orchestrator.langgraph.memory_extractor import (
        MemoryExtractorNodeService,
    )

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


def _normalize_provider(provider: str | None) -> ProviderName:
    if provider == ProviderName.GEMINI.value:
        return ProviderName.GEMINI
    return ProviderName.XAI


def _sanitize_chat_mentions(
    mentions: Iterable[Mapping[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Keep only well-formed structured mentions safe for runtime metadata."""
    out: list[dict[str, Any]] = []
    if mentions is None:
        return out
    for raw in mentions:
        if not isinstance(raw, Mapping):
            continue
        if raw.get("type") != "account":
            continue
        mention_id = raw.get("id")
        label_snapshot = raw.get("label_snapshot")
        if not isinstance(mention_id, str) or not mention_id.strip():
            continue
        if not isinstance(label_snapshot, str) or not label_snapshot.strip():
            continue
        mention: dict[str, Any] = {
            "type": "account",
            "id": mention_id.strip(),
            "label_snapshot": label_snapshot.strip(),
        }
        for key in ("account_type", "subtype", "currency_code"):
            value = raw.get(key)
            if isinstance(value, str) and value.strip():
                mention[key] = value.strip()
        out.append(mention)
    return out


def _mentioned_account_ids(mentions: Iterable[Mapping[str, Any]]) -> list[str]:
    seen: set[str] = set()
    ids: list[str] = []
    for mention in mentions:
        if mention.get("type") != "account":
            continue
        account_id = mention.get("id")
        if not isinstance(account_id, str) or account_id in seen:
            continue
        seen.add(account_id)
        ids.append(account_id)
    return ids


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
        output.get("type") == "function_call_output" and output.get("call_id") == call_id
        for output in prepared_outputs
        if isinstance(output, dict)
    )


def _summarize_markdown(markdown: str) -> str:
    summary = markdown.strip() or "Analysis complete."
    if len(summary) <= 300:
        return summary
    return f"{summary[:297].rstrip()}..."


def _runtime_tool_summary(tool_name: str, output: object) -> str:
    if isinstance(output, dict):
        summary = output.get("summary")
        if isinstance(summary, str) and summary.strip():
            return summary.strip()
    return f"Completed {tool_name}"


def _analysis_parts_from_markdown(markdown: str) -> list[dict[str, str]]:
    if not markdown.strip():
        return []

    parts: list[dict[str, str]] = []
    last_index = 0
    for match in _FACT_TOKEN_RE.finditer(markdown):
        token_index = match.start()
        fact_id = (match.group(1) or "").strip()
        if token_index > last_index:
            parts.append({"type": "text", "text": markdown[last_index:token_index]})
        if fact_id:
            parts.append({"type": "ref", "fact_id": fact_id})
        else:
            parts.append({"type": "text", "text": match.group(0)})
        last_index = match.end()

    if last_index < len(markdown):
        parts.append({"type": "text", "text": markdown[last_index:]})

    return parts if parts else [{"type": "text", "text": markdown}]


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


def _number_from_mapping(mapping: Mapping[str, object] | None, key: str) -> int | float | None:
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
    normalized = [item.strip() for item in value if isinstance(item, str) and item.strip()]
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
                        "query_timestamp": _normalized_string(fact.get("query_timestamp")),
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
    if provenance is not None and provenance.source_kind in {"web", "market", "document"}:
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
    if provenance is not None and provenance.source_kind in {"web", "market", "document"}:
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
    provenance_index = {
        record.provenance_id: record for record in provenance_records
    }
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
            if event.tool_name != "ask_user_question" or event.status != "success":
                continue
            out_raw = event.output
            if out_raw is None:
                continue
            out_any = thaw_json_value(out_raw)
            if not isinstance(out_any, dict):
                continue
            answers_any = out_any.get("answers")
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


def _serialize_pending_tool_permission(
    pending: PendingToolPermission,
) -> dict[str, Any]:
    return {
        "session_id": pending.session_id,
        "actor": pending.actor,
        "call_id": pending.call_id,
        "tool_name": pending.tool_name,
        "arguments": thaw_json_object(pending.arguments),
        "previous_response_id": pending.previous_response_id,
        "provider": pending.provider,
        "provider_model": pending.provider_model,
        "prepared_outputs": [
            thaw_json_object(output) for output in pending.prepared_outputs
        ],
        "collected_facts": [
            thaw_json_object(fact) for fact in pending.collected_facts
        ],
        "original_query": pending.original_query,
    }


def _pending_tool_permissions_from_store(
    events: Iterable[RuntimeStreamEvent],
    *,
    store: InMemoryToolPermissionStore | None,
    session_id: str,
    actor: str,
) -> list[dict[str, Any]] | None:
    if store is None:
        return None
    snapshots: list[dict[str, Any]] = []
    seen: set[str] = set()
    for event in events:
        if not isinstance(event, ToolPermissionRequestEvent):
            continue
        if event.call_id in seen:
            continue
        try:
            pending = store.get(
                session_id=session_id,
                call_id=event.call_id,
                actor=actor,
            )
        except KeyError:
            continue
        snapshots.append(_serialize_pending_tool_permission(pending))
        seen.add(event.call_id)
    return snapshots or None


def _pending_tool_permission_from_payload(
    payload: object,
    *,
    session_id: str,
    call_id: str,
    actor: str,
) -> PendingToolPermission | None:
    if not isinstance(payload, Mapping):
        return None
    if payload.get("session_id") != session_id:
        return None
    if payload.get("call_id") != call_id:
        return None
    if payload.get("actor") != actor:
        return None
    tool_name = payload.get("tool_name")
    arguments = payload.get("arguments")
    previous_response_id = payload.get("previous_response_id")
    provider = payload.get("provider")
    provider_model = payload.get("provider_model")
    prepared_outputs = payload.get("prepared_outputs")
    collected_facts = payload.get("collected_facts")
    original_query = payload.get("original_query")
    if not (
        isinstance(tool_name, str)
        and tool_name.strip()
        and isinstance(arguments, Mapping)
        and isinstance(previous_response_id, str)
        and previous_response_id.strip()
        and isinstance(provider, str)
        and provider.strip()
    ):
        return None
    return PendingToolPermission(
        session_id=session_id,
        actor=actor,
        call_id=call_id,
        tool_name=tool_name,
        arguments=thaw_json_object(arguments),
        previous_response_id=previous_response_id,
        provider=provider,
        provider_model=provider_model if isinstance(provider_model, str) else None,
        prepared_outputs=(
            tuple(thaw_json_object(item) for item in prepared_outputs)
            if isinstance(prepared_outputs, list)
            else ()
        ),
        collected_facts=(
            tuple(thaw_json_object(item) for item in collected_facts)
            if isinstance(collected_facts, list)
            else ()
        ),
        original_query=original_query if isinstance(original_query, str) else None,
    )


def _proposal_approvals_from_events(
    events: Iterable[RuntimeStreamEvent],
) -> list[dict[str, Any]] | None:
    """Build approval rows for session replay from propose_* tool_result events."""
    by_id: dict[str, dict[str, Any]] = {}
    for event in events:
        if not isinstance(event, ToolResultEvent):
            continue
        if event.status != "success":
            continue
        if not str(event.tool_name).startswith("propose_"):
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
    """Collect latest proposal_group snapshots from propose_* tool results."""
    by_gid: dict[str, dict[str, Any]] = {}
    for event in events:
        if not isinstance(event, ToolResultEvent):
            continue
        if event.status != "success":
            continue
        if not str(event.tool_name).startswith("propose_"):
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
    """Aggregate all ReasoningDeltaEvent deltas into a single reasoning_text string.

    ReasoningEvent (terminal summary) carries only a token count, not the raw
    text, so we reconstruct the full trace from the ordered delta stream.
    Zero-token turns (bootstrap suppression) produce no deltas, so they are
    naturally excluded.
    """
    parts: list[str] = []
    for event in events:
        if isinstance(event, ReasoningDeltaEvent) and event.delta:
            parts.append(event.delta)
    return "".join(parts) or None


def _tool_permission_history_query(tool_name: str, *, approved: bool) -> str:
    action = "Approved" if approved else "Denied"
    return f"{action} tool permission for {tool_name}."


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
        tool_registry_factory: Callable[[ToolPoolRequest], ResponseToolRegistry] | None = None,
        provider_resolver: (
            Callable[[str, str | None], ResolvedProvider]
            | Callable[..., ResolvedProvider]
            | None
        ) = None,
        memory_extractor: "MemoryExtractorNodeService | None" = None,
        background_tasks: set[asyncio.Task[Any]] | None = None,
    ) -> None:
        self._runtime_service = runtime_service
        self._memory_service = memory_service
        self._tool_permission_store = tool_permission_store
        self._tool_result_store = tool_result_store
        self._tool_registry_factory = tool_registry_factory
        self._provider_resolver = provider_resolver
        self._memory_extractor = memory_extractor
        # Caller-provided set so app shutdown can drain in-flight tasks
        # before exiting. ``None`` means "we'll keep our own private set"
        # which keeps unit tests + scripts working without extra wiring.
        self._background_tasks: set[asyncio.Task[Any]] = (
            background_tasks if background_tasks is not None else set()
        )

    async def stream(
        self,
        *,
        query: str,
        session_id: str,
        provider: str | None,
        provider_model: str | None,
        actor: str,
        user_id: str | None = None,
        current_route: str | None = None,
        active_ledger_id: str | None = None,
        enable_web_search: bool = False,
        mentions: list[dict[str, Any]] | None = None,
        expected_active_tip_interaction_id: str | None = None,
        _surface: str = "agents.analyze.sse",
        _parent_interaction_id: str | None = None,
        _branch_id: str | None = None,
        _branch_origin_id: str | None = None,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        await self._assert_expected_active_tip(
            session_id=session_id,
            expected_active_tip_interaction_id=expected_active_tip_interaction_id,
        )
        data_user_id = user_id or actor
        request_metadata: dict[str, object] = {
            "session_id": session_id,
            "actor": actor,
            "user_id": data_user_id,
            "surface": _surface,
            "native_web_search_enabled": enable_web_search,
        }
        if _branch_id:
            request_metadata["branch_id"] = _branch_id
        if _parent_interaction_id:
            request_metadata["parent_interaction_id"] = _parent_interaction_id
        if _branch_origin_id:
            request_metadata["branch_origin_id"] = _branch_origin_id
        sanitized_mentions = _sanitize_chat_mentions(mentions)
        mentioned_account_ids = _mentioned_account_ids(sanitized_mentions)
        if sanitized_mentions:
            request_metadata["mentions"] = sanitized_mentions
        if mentioned_account_ids:
            request_metadata["mentioned_account_ids"] = mentioned_account_ids
        normalized_route = current_route.strip() if isinstance(current_route, str) else None
        if normalized_route:
            request_metadata["current_route"] = normalized_route
        normalized_ledger = (
            active_ledger_id.strip() if isinstance(active_ledger_id, str) else None
        )
        if normalized_ledger:
            request_metadata["active_ledger_id"] = normalized_ledger
        restored_tool_runtime_state = await self._restore_tool_runtime_state(
            session_id,
            user_id=data_user_id,
        )
        if restored_tool_runtime_state is not None:
            request_metadata["tool_runtime_state"] = restored_tool_runtime_state
        request = GraphRunRequest(
            run_id=str(uuid.uuid4()),
            query=query,
            provider=_normalize_provider(provider),
            provider_model=provider_model,
            thread_id=session_id,
            metadata=request_metadata,
        )

        emitted_events: list[RuntimeStreamEvent] = []
        final_result: GraphRunResult | None = None

        # actor is the bearer-token auth identity; curated/tiered memory
        # must be scoped to the canonical data tenant (default_user_id) so
        # the admin UI sees writes back. skill_invocation_scope keeps actor
        # because that's an auth context, not a data-ownership context.
        with set_runtime_identity(user_id=data_user_id, session_id=session_id), \
                skill_invocation_scope(actor=actor, memory_service=self._memory_service):
            set_ledger_owner_user_id(data_user_id)
            try:
                async for update in self._runtime_service.stream(request):
                    for event in update.events:
                        emitted_events.append(event)
                        if isinstance(event, ToolPermissionRequestEvent):
                            await self._persist_pending_interaction(
                                request,
                                events=tuple(emitted_events),
                                parent_interaction_id=_parent_interaction_id,
                                branch_id=_branch_id,
                                branch_origin_id=_branch_origin_id,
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

            stream_events = tuple(emitted_events) if emitted_events else final_result.events

            if final_result.status is GraphRunStatus.COMPLETED:
                self._clear_resolved_tool_permissions(
                    stream_events,
                    session_id=session_id,
                    actor=actor,
                )
            await self._persist_interaction(
                request,
                final_result,
                events=stream_events,
                parent_interaction_id=_parent_interaction_id,
                branch_id=_branch_id,
                branch_origin_id=_branch_origin_id,
            )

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
        )
        await self._assert_expected_active_tip(
            session_id=session_id,
            expected_active_tip_interaction_id=expected_active_tip_interaction_id,
        )
        async for event in self.stream(
            query=query,
            session_id=session_id,
            provider=provider,
            provider_model=provider_model,
            actor=actor,
            user_id=user_id,
            current_route=current_route,
            active_ledger_id=active_ledger_id,
            enable_web_search=enable_web_search,
            mentions=mentions,
            expected_active_tip_interaction_id=None,
            _surface="agents.edit.sse",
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
        user_id: str | None = None,
        current_route: str | None = None,
        active_ledger_id: str | None = None,
        enable_web_search: bool = False,
        expected_active_tip_interaction_id: str | None = None,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        target = await self._get_branch_target(
            session_id=session_id,
            interaction_id=interaction_id,
        )
        await self._assert_expected_active_tip(
            session_id=session_id,
            expected_active_tip_interaction_id=expected_active_tip_interaction_id,
        )
        async for event in self.stream(
            query=target.query,
            session_id=session_id,
            provider=provider,
            provider_model=provider_model,
            actor=actor,
            user_id=user_id,
            current_route=current_route,
            active_ledger_id=active_ledger_id,
            enable_web_search=enable_web_search,
            mentions=None,
            expected_active_tip_interaction_id=None,
            _surface="agents.regenerate.sse",
            _parent_interaction_id=target.parent_interaction_id,
            _branch_id=f"branch-{uuid.uuid4()}",
            _branch_origin_id=target.interaction_id,
        ):
            yield event

    async def _get_branch_target(
        self,
        *,
        session_id: str,
        interaction_id: str,
    ) -> Interaction:
        if self._memory_service is None:
            raise KeyError(interaction_id)
        get_interaction = getattr(self._memory_service, "get_interaction", None)
        if not callable(get_interaction):
            raise KeyError(interaction_id)
        target = await get_interaction(
            session_id=session_id,
            interaction_id=interaction_id,
        )
        if target.interaction_kind not in {None, "", "chat_turn"}:
            raise ValueError("Only chat turns can be branched")
        return target

    async def _assert_expected_active_tip(
        self,
        *,
        session_id: str,
        expected_active_tip_interaction_id: str | None,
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
        active_tip = await get_active_tip(session_id)
        if active_tip and active_tip != expected_active_tip_interaction_id:
            raise ValueError("Session changed before the branch could start")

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
        extractor: "MemoryExtractorNodeService",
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
        except Exception as exc:  # noqa: BLE001 - background task isolation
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
                latest_digest = await retrieve_latest_digest(session_id=session_id)
            except Exception as exc:
                logger.warning(
                    "langgraph_chat_restore_tool_runtime_state_from_digest_failed",
                    error=str(exc),
                    session_id=session_id,
                )
            else:
                digest_state = getattr(latest_digest, "tool_runtime_state", None)
                raw_states.append(digest_state if isinstance(digest_state, dict) else None)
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

    async def _restore_pending_tool_permission(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
        user_id: str | None = None,
    ) -> PendingToolPermission | None:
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
                limit=25,
                user_id=user_id or actor,
            )
        except Exception as exc:
            logger.warning(
                "langgraph_pending_permission_restore_failed",
                error=str(exc),
                session_id=session_id,
                call_id=call_id,
            )
            return None
        for interaction in interactions:
            metadata = getattr(interaction, "interaction_metadata", None)
            if not isinstance(metadata, Mapping):
                continue
            pending_items = metadata.get("pending_tool_permissions")
            if not isinstance(pending_items, list):
                continue
            for item in pending_items:
                pending = _pending_tool_permission_from_payload(
                    item,
                    session_id=session_id,
                    call_id=call_id,
                    actor=actor,
                )
                if pending is not None:
                    return pending
        return None

    async def resolve_tool_permission_stream(
        self,
        *,
        session_id: str,
        call_id: str,
        approved: bool,
        actor: str,
        user_id: str | None = None,
        answers: dict[str, str] | None = None,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        if (
            self._tool_permission_store is None
            or self._tool_registry_factory is None
            or self._provider_resolver is None
        ):
            raise RuntimeError("Tool permission resumption is not configured")

        try:
            pending = self._tool_permission_store.get(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
            )
        except KeyError:
            restored_pending = await self._restore_pending_tool_permission(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
                user_id=user_id,
            )
            if restored_pending is None:
                raise
            pending = self._tool_permission_store.put(restored_pending)
        restored_tool_runtime_state = await self._restore_tool_runtime_state(
            session_id,
            user_id=user_id or actor,
        )
        tool_runtime_state = ToolRuntimeState.from_dict(restored_tool_runtime_state)
        _merge_discovered_tool_names_from_prepared_outputs(
            tool_runtime_state,
            pending.prepared_outputs,
        )
        request_ctx = build_langgraph_tool_pool_request(
            provider=pending.provider,
            model=pending.provider_model,
            discovered_tool_names=frozenset(tool_runtime_state.discovered_tool_names),
        )
        tool_registry = self._tool_registry_factory(request_ctx)
        resolved_provider = self._resolve_provider(
            provider=pending.provider,
            provider_model=pending.provider_model,
        )
        runtime_handlers = build_runtime_tool_handlers(
            custom_tool_handlers=tool_registry.custom_tool_handlers,
            fact_collector=FactCollector(id_prefix="q", pad_width=3),
        )
        loop = ResponsesAgentLoop(
            client=resolved_provider.client,
            tool_registry=tool_registry,
            custom_tool_handlers=runtime_handlers,
            tool_permission_store=self._tool_permission_store,
            tool_result_store=self._tool_result_store,
            tool_runtime_state=tool_runtime_state,
        )
        loop_input = list(pending.prepared_outputs)
        data_user_id = user_id or actor
        runtime_metadata = {
            "session_id": session_id,
            "actor": actor,
            "user_id": data_user_id,
            "surface": "agents.tool-permissions.resolve.sse",
            "provider": pending.provider,
        }
        tool_output: Any = None
        # Mirror stream(): the permission-resume path also has to install
        # set_runtime_identity, otherwise the remember tool runs with no
        # runtime user_id and silently returns "no_runtime_identity" while
        # the LLM tells the user "已记录".
        with set_runtime_identity(user_id=data_user_id, session_id=session_id), \
                skill_invocation_scope(actor=actor, memory_service=self._memory_service):
            set_ledger_owner_user_id(data_user_id)
            with proposal_runtime_context(session_id=session_id, actor=actor):
                if approved:
                    if not _has_call_output(loop_input, call_id=pending.call_id):
                        handler = runtime_handlers.get(pending.tool_name)
                        if handler is None:
                            raise KeyError(f"No handler registered for tool {pending.tool_name!r}")
                        exec_arguments = dict(pending.arguments)
                        if pending.tool_name == "ask_user_question":
                            exec_arguments = merge_user_answers_into_arguments(
                                exec_arguments,
                                answers or {},
                            )
                        elif answers:
                            raise ValueError(
                                "answers may only be set when resolving ask_user_question"
                            )
                        tool_output = await handler(exec_arguments)
                        prepared_output = prepare_tool_result(
                            call_id=pending.call_id,
                            tool_name=pending.tool_name,
                            output=tool_output,
                            tool_def=tool_registry.get_tool_def(pending.tool_name),
                            tool_result_store=self._tool_result_store,
                            tool_runtime_state=tool_runtime_state,
                            session_id=session_id,
                            summary=_runtime_tool_summary(pending.tool_name, tool_output),
                        )
                        loop_input.append(
                            {
                                "type": "function_call_output",
                                "call_id": pending.call_id,
                                "output": _serialize_runtime_output(
                                    prepared_output.model_output
                                ),
                            }
                        )
                        pending = replace(pending, prepared_outputs=tuple(loop_input))
                        self._tool_permission_store.put(pending)
                    decision = "allow"
                    reason = "User approved the action."
                else:
                    decision = "deny"
                    reason = "User denied the action."
                    loop_input.append(
                        {
                            "type": "function_call_output",
                            "call_id": pending.call_id,
                            "output": _serialize_runtime_output(
                                {
                                    "kind": "tool_permission",
                                    "tool_name": pending.tool_name,
                                    "decision": PermissionDecision.deny(
                                        reason=reason,
                                        rule_id="user-decision",
                                    ).decision,
                                    "status": "resolved",
                                    "reason": reason,
                                    "matched_rule": "user-decision",
                                }
                            ),
                        }
                    )

                run_id = str(uuid.uuid4())
                sequence = 0
                emitted_events: list[RuntimeStreamEvent] = []
                initial_resolved_event = ToolPermissionResolvedEvent(
                    run_id=run_id,
                    sequence=sequence,
                    call_id=pending.call_id,
                    tool_name=pending.tool_name,
                    decision=decision,
                    reason=reason,
                    matched_rule="user-decision",
                )
                emitted_events.append(initial_resolved_event)
                yield initial_resolved_event
                sequence += 1

                # When a proposal tool was just executed, emit an inline ToolResultEvent so
                # the frontend onToolResult handler receives the proposal payload and can
                # render the ApprovalCard without waiting for LLM text.
                if tool_output is not None:
                    inline_result_event = ToolResultEvent(
                        run_id=run_id,
                        sequence=sequence,
                        call_id=pending.call_id,
                        tool_name=pending.tool_name,
                        status="success",
                        summary=_runtime_tool_summary(pending.tool_name, tool_output),
                        output=tool_output,
                        provenance=(),
                        evidence=(),
                        artifacts=(),
                        duration_ms=None,
                    )
                    emitted_events.append(inline_result_event)
                    yield inline_result_event
                    sequence += 1

                resume_metadata: dict[str, Any] = {
                    "session_id": session_id,
                    "actor": actor,
                    "user_id": data_user_id,
                    "surface": "agents.tool-permissions.resolve.sse",
                    "provider": pending.provider,
                    "tool_runtime_state": tool_runtime_state.to_dict(),
                    "tool_permission_resume": {
                        "call_id": pending.call_id,
                        "tool_name": pending.tool_name,
                        "approved": approved,
                        "previous_response_id": pending.previous_response_id,
                        "prepared_outputs": loop_input,
                        "collected_facts_before_permission": [
                            dict(fact) for fact in pending.collected_facts
                        ],
                    },
                }
                original_query = (
                    pending.original_query
                    or f"Continue the existing run after the user resolved "
                    f"{pending.tool_name}."
                )
                graph_request = GraphRunRequest(
                    run_id=run_id,
                    query=original_query,
                    provider=_normalize_provider(pending.provider),
                    provider_model=pending.provider_model,
                    thread_id=session_id,
                    metadata=resume_metadata,
                )
                graph_result: GraphRunResult | None = None
                try:
                    async for update in self._runtime_service.stream(graph_request):
                        for event in update.events:
                            emitted_events.append(event)
                            yield event
                        if update.result is not None:
                            graph_result = update.result
                except Exception as exc:
                    logger.exception("tool_permission_graph_resume_failed", error=str(exc))
                    failure_event = RunFailedEvent(
                        run_id=run_id,
                        sequence=_next_sequence(emitted_events),
                        error=RunError(
                            code="TOOL_PERMISSION_GRAPH_RESUME_FAILED",
                            message=str(exc).strip()
                            or "Tool permission graph resume failed",
                            retryable=False,
                        ),
                    )
                    emitted_events.append(failure_event)
                    yield failure_event
                    graph_result = GraphRunResult(
                        request=graph_request,
                        provider=None,
                        status=GraphRunStatus.FAILED,
                        phase_history=(),
                        events=tuple(emitted_events),
                        context={},
                        output=None,
                        error=failure_event.error,
                    )

                if graph_result is not None:
                    if graph_result.status is GraphRunStatus.COMPLETED:
                        self._tool_permission_store.pop(
                            session_id=session_id,
                            call_id=call_id,
                            actor=actor,
                        )
                    events_tuple = tuple(emitted_events)
                    await self._persist_interaction(
                        graph_request,
                        graph_result,
                        events=events_tuple,
                    )
                    self._maybe_schedule_memory_extraction(
                        user_id=actor,
                        session_id=session_id,
                        query=original_query,
                        events=events_tuple,
                    )
                    return

                streamed_text_chunks: list[str] = []
                known_fact_ids: set[str] = set()
                normalizer = CitationNormalizer(known_fact_ids)
                collected_evidence: list[EvidenceRecord] = []
                collected_provenance: list[ProvenanceRecord] = []
                completed = False
                answer_visibility = "user"

                async for event in loop.run(
                    model=resolved_provider.model,
                    input=loop_input,
                    tools=tool_registry.tools,
                    include=(
                        ["reasoning.encrypted_content"]
                        if resolved_provider.capabilities.supports_reasoning_encryption
                        else None
                    ),
                    metadata=runtime_metadata,
                    previous_response_id=pending.previous_response_id,
                ):
                    if isinstance(event, RuntimeToolPermissionResolved):
                        resolved_event = ToolPermissionResolvedEvent(
                            run_id=run_id,
                            sequence=sequence,
                            call_id=event.call_id,
                            tool_name=event.tool_name,
                            decision=event.decision,
                            reason=event.reason,
                            matched_rule=event.matched_rule,
                        )
                        emitted_events.append(resolved_event)
                        yield resolved_event
                        sequence += 1
                        continue
                    if isinstance(event, RuntimeToolPermissionRequest):
                        request_event = ToolPermissionRequestEvent(
                            run_id=run_id,
                            sequence=sequence,
                            call_id=event.call_id,
                            tool_name=event.tool_name,
                            arguments=event.arguments,
                            reason=event.reason,
                            matched_rule=event.matched_rule,
                        )
                        emitted_events.append(request_event)
                        yield request_event
                        sequence += 1
                        continue
                    if isinstance(event, RuntimeToolStart):
                        call_event = ToolCallEvent(
                            run_id=run_id,
                            sequence=sequence,
                            call_id=event.call_id,
                            tool_name=event.tool_name,
                            arguments={},
                        )
                        emitted_events.append(call_event)
                        yield call_event
                        sequence += 1
                        continue
                    if isinstance(event, RuntimeToolEnd):
                        event_facts = event.facts or []
                        fresh_ids = {
                            str(fact.get("id"))
                            for fact in event_facts
                            if isinstance(fact, dict) and fact.get("id")
                        }
                        if fresh_ids:
                            known_fact_ids.update(fresh_ids)
                            normalizer.register_known_ids(fresh_ids)
                        evidence_records, provenance_records = _evidence_from_runtime_facts(
                            event_facts,
                            fallback_tool_name=event.tool_name,
                        )
                        collected_evidence.extend(evidence_records)
                        collected_provenance.extend(provenance_records)
                        result_event = ToolResultEvent(
                            run_id=run_id,
                            sequence=sequence,
                            call_id=event.call_id,
                            tool_name=event.tool_name,
                            status="success",
                            summary=event.summary,
                            output=event.output,
                            provenance=tuple(provenance_records),
                            evidence=tuple(evidence_records),
                            artifacts=(),
                            duration_ms=event.duration_ms,
                        )
                        emitted_events.append(result_event)
                        yield result_event
                        sequence += 1
                        continue
                    if isinstance(event, RuntimeTextDelta):
                        normalized_text = normalizer.feed(event.text)
                        if not normalized_text:
                            continue
                        if event.visibility == "transient" and not streamed_text_chunks:
                            answer_visibility = "transient"
                        elif event.visibility == "user":
                            answer_visibility = "user"
                        streamed_text_chunks.append(normalized_text)
                        delta_event = AnswerDeltaEvent(
                            run_id=run_id,
                            sequence=sequence,
                            delta=normalized_text,
                            visibility=event.visibility,
                        )
                        emitted_events.append(delta_event)
                        yield delta_event
                        sequence += 1
                        continue
                    if isinstance(event, RuntimeCompleted):
                        normalized_tail = normalizer.flush()
                        if normalized_tail:
                            streamed_text_chunks.append(normalized_tail)
                            tail_delta_event = AnswerDeltaEvent(
                                run_id=run_id,
                                sequence=sequence,
                                delta=normalized_tail,
                                visibility=answer_visibility,
                            )
                            emitted_events.append(tail_delta_event)
                            yield tail_delta_event
                            sequence += 1
                        answer_text = "".join(streamed_text_chunks).strip() or "Permission resolution completed."
                        completed_event = RunCompletedEvent(
                            run_id=run_id,
                            sequence=sequence,
                            output=RunOutput(
                                answer=AnswerPayload(
                                    format="markdown",
                                    text=answer_text,
                                    visibility=answer_visibility,
                                ),
                                evidence=EvidencePayload(
                                    records=tuple(collected_evidence),
                                    provenance=tuple(collected_provenance),
                                ),
                                usage=event.usage,
                                duration_ms=0,
                            ),
                        )
                        emitted_events.append(completed_event)
                        yield completed_event
                        completed = True
                        sequence += 1
                        continue

                if completed:
                    self._tool_permission_store.pop(
                        session_id=session_id,
                        call_id=call_id,
                        actor=actor,
                    )
                    await self._persist_tool_permission_interaction(
                        interaction_id=run_id,
                        session_id=session_id,
                        call_id=pending.call_id,
                        tool_name=pending.tool_name,
                        approved=approved,
                        reason=reason,
                        matched_rule="user-decision",
                        markdown="".join(streamed_text_chunks).strip()
                        or "Permission resolution completed.",
                        events=tuple(emitted_events),
                        tool_runtime_state=tool_runtime_state,
                        user_id=data_user_id,
                    )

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

    def _clear_resolved_tool_permissions(
        self,
        events: Iterable[RuntimeStreamEvent],
        *,
        session_id: str,
        actor: str,
    ) -> None:
        if self._tool_permission_store is None:
            return
        requested: set[str] = set()
        resolved: set[str] = set()
        for event in events:
            if isinstance(event, ToolPermissionRequestEvent):
                requested.add(event.call_id)
            elif isinstance(event, ToolPermissionResolvedEvent):
                resolved.add(event.call_id)
        for call_id in requested & resolved:
            try:
                self._tool_permission_store.pop(
                    session_id=session_id,
                    call_id=call_id,
                    actor=actor,
                )
            except KeyError:
                continue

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

        markdown = self._markdown_from_result(result)
        success = result.status is GraphRunStatus.COMPLETED
        facts = (
            [fact.model_dump(mode="json") for fact in result.collected_facts]
            if success and result.collected_facts
            else _facts_from_events(events, result) if success else None
        )
        verified_claims = (
            [claim.model_dump(mode="json") for claim in result.verified_claims]
            if success and result.verified_claims
            else _verified_claims_from_events(events) if success else None
        )
        parts = _analysis_parts_from_markdown(markdown) if success else None
        response_markdown = (
            _display_markdown_from_parts(parts or [], facts) if success else markdown
        )
        source_urls = self._collect_source_urls(events) if success else []
        context_payload = thaw_json_object(result.context)
        raw_tool_runtime_state = context_payload.get("tool_runtime_state")
        interaction_metadata: dict[str, Any] = {}
        if isinstance(raw_tool_runtime_state, dict) and raw_tool_runtime_state:
            interaction_metadata["tool_runtime_state"] = raw_tool_runtime_state
        request_metadata = getattr(request, "metadata", None)
        if isinstance(request_metadata, Mapping):
            raw_user_id = request_metadata.get("user_id")
            if isinstance(raw_user_id, str) and raw_user_id.strip():
                interaction_metadata["user_id"] = raw_user_id.strip()
            raw_actor = request_metadata.get("actor")
            raw_session_id = request_metadata.get("session_id")
            if (
                isinstance(raw_actor, str)
                and raw_actor.strip()
                and isinstance(raw_session_id, str)
                and raw_session_id.strip()
            ):
                pending_permissions = _pending_tool_permissions_from_store(
                    events,
                    store=self._tool_permission_store,
                    session_id=raw_session_id.strip(),
                    actor=raw_actor.strip(),
                )
                if pending_permissions:
                    interaction_metadata["pending_tool_permissions"] = pending_permissions
            raw_mentions = request_metadata.get("mentions")
            if isinstance(raw_mentions, (list, tuple)):
                mentions = _sanitize_chat_mentions(raw_mentions)
                if mentions:
                    interaction_metadata["mentions"] = mentions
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
                event.model_dump(mode="json", exclude_none=True)
                for event in events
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
            stream_version="langgraph_runtime_v1",
            success=success,
        )

        try:
            await self._memory_service.store_interaction(interaction)
        except Exception as exc:
            logger.warning("langgraph_chat_persist_failed", error=str(exc))

    async def _persist_tool_permission_interaction(
        self,
        *,
        interaction_id: str,
        session_id: str,
        call_id: str,
        tool_name: str,
        approved: bool,
        reason: str | None,
        matched_rule: str | None,
        markdown: str,
        events: tuple[RuntimeStreamEvent, ...],
        tool_runtime_state: ToolRuntimeState | None = None,
        user_id: str | None = None,
    ) -> None:
        if self._memory_service is None:
            return

        normalized_markdown = markdown.strip() or "Permission resolution completed."
        interaction_metadata = _tool_permission_interaction_metadata(
            call_id=call_id,
            tool_name=tool_name,
            decision="allow" if approved else "deny",
            approved=approved,
            reason=reason,
            matched_rule=matched_rule,
        )
        if tool_runtime_state is not None and tool_runtime_state.has_persisted_state:
            interaction_metadata["tool_runtime_state"] = tool_runtime_state.to_dict()
        if isinstance(user_id, str) and user_id.strip():
            interaction_metadata["user_id"] = user_id.strip()
        if approved:
            proposal_groups = _proposal_groups_from_events(events)
            if proposal_groups:
                interaction_metadata["proposal_groups"] = proposal_groups
        approval_rows = (
            _proposal_approvals_from_events(events) if approved else None
        )
        interaction = Interaction(
            interaction_id=interaction_id,
            session_id=session_id,
            query=_tool_permission_history_query(tool_name, approved=approved),
            response_summary=_summarize_markdown(normalized_markdown),
            tools_used=[tool_name] if approved else [],
            output_schema="langgraph_runtime",
            markdown=normalized_markdown,
            source_urls=self._collect_source_urls(events),
            thinking_steps=[
                event.model_dump(mode="json", exclude_none=True)
                for event in events
            ],
            thinking_start_ms=None,
            reasoning_text=_reasoning_text_from_events(events),
            references=None,
            formulas=None,
            parts=_analysis_parts_from_markdown(normalized_markdown),
            facts=None,
            verified_claims=None,
            formula_fact_ids=None,
            interaction_kind="tool_permission_decision",
            interaction_metadata=interaction_metadata,
            approvals=approval_rows,
            tool_permissions=_tool_permissions_from_events(events),
            stream_version="langgraph_runtime_v1",
            success=True,
        )

        try:
            await self._memory_service.store_interaction(interaction)
        except Exception as exc:
            logger.warning("langgraph_chat_persist_failed", error=str(exc))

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
            if isinstance(event, (ToolCallEvent, ToolResultEvent)) and event.tool_name not in names:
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
        try:
            live_waiter_notified = self._tool_permission_store.resolve(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
                approved=approved,
                answers=answers,
            )
        except KeyError:
            restored_pending = await self._restore_pending_tool_permission(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
                user_id=user_id,
            )
            if restored_pending is None:
                raise
            self._tool_permission_store.put(restored_pending)
            live_waiter_notified = False
        return {
            "status": (
                "live_waiter_notified"
                if live_waiter_notified
                else "continuation_required"
            ),
            "session_id": session_id,
            "call_id": call_id,
        }

__all__ = ["LangGraphChatService"]


def _serialize_runtime_output(output: Any) -> str:
    return json.dumps(
        output,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
