from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator, Iterable, Mapping
from datetime import datetime, timezone
import re
from typing import Any

from vestry.infrastructure.rag import Interaction, MemoryService
from vestry.logging import get_logger
from vestry.orchestrator.langgraph.types import (
    GraphRunRequest,
    GraphRunResult,
    GraphRunStatus,
    ProviderName,
)
from vestry.runtime import (
    ArtifactEvent,
    EvidenceRecord,
    ProvenanceRecord,
    RetrievalEvent,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RuntimeStreamEvent,
    ToolCallEvent,
    ToolResultEvent,
    VerificationEvent,
)
from vestry.runtime.graph_service import GraphRuntimeService

logger = get_logger(__name__)
_FACT_TOKEN_RE = re.compile(r"\{\{FACT:([^}]+)\}\}")
_FACT_SOURCE_VALUES = {"quant", "calc", "scout"}
_FACT_KIND_VALUES = {"metric", "price", "ratio", "cashflow", "simulation", "derived"}
_FACT_SCOPE_VALUES = {"user_financial", "external_market", "derived"}


def _normalize_provider(provider: str | None) -> ProviderName:
    if provider == ProviderName.GEMINI.value:
        return ProviderName.GEMINI
    return ProviderName.XAI


def _next_sequence(events: Iterable[RuntimeStreamEvent]) -> int:
    last_sequence = -1
    for event in events:
        if event.sequence > last_sequence:
            last_sequence = event.sequence
    return last_sequence + 1


def _summarize_markdown(markdown: str) -> str:
    summary = markdown.strip() or "Analysis complete."
    if len(summary) <= 300:
        return summary
    return f"{summary[:297].rstrip()}..."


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


class LangGraphChatService:
    def __init__(
        self,
        *,
        runtime_service: GraphRuntimeService,
        memory_service: MemoryService | None = None,
    ) -> None:
        self._runtime_service = runtime_service
        self._memory_service = memory_service

    async def stream(
        self,
        *,
        query: str,
        session_id: str,
        provider: str | None,
        provider_model: str | None,
        actor: str,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        request = GraphRunRequest(
            run_id=str(uuid.uuid4()),
            query=query,
            provider=_normalize_provider(provider),
            provider_model=provider_model,
            thread_id=session_id,
            metadata={
                "session_id": session_id,
                "actor": actor,
                "surface": "agents.analyze.sse",
            },
        )

        emitted_events: list[RuntimeStreamEvent] = []
        final_result: GraphRunResult | None = None

        try:
            async for update in self._runtime_service.stream(request):
                for event in update.events:
                    emitted_events.append(event)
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
            logger.error("langgraph_chat_stream_missing_terminal_result", run_id=request.run_id)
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

        await self._persist_interaction(
            request,
            final_result,
            events=tuple(emitted_events) if emitted_events else final_result.events,
        )

    async def _persist_interaction(
        self,
        request: GraphRunRequest,
        result: GraphRunResult,
        *,
        events: tuple[RuntimeStreamEvent, ...],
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
        interaction = Interaction(
            interaction_id=request.run_id,
            session_id=request.thread_id or request.run_id,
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
            reasoning_text=None,
            references=None,
            formulas=None,
            parts=parts,
            facts=facts,
            verified_claims=verified_claims,
            formula_fact_ids=None,
            approvals=None,
            stream_version="langgraph_runtime_v1",
            success=success,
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


__all__ = ["LangGraphChatService"]
