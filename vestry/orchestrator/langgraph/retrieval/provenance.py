from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any, Literal

from vestry.infrastructure.rag.models import (
    CuratedMemory,
    Interaction,
    KnowledgeEntry,
    MemoryEntity,
    SessionDigest,
)
from vestry.runtime import ProvenanceLocator, ProvenanceRecord
from vestry.runtime.contracts import ProvenanceSourceKind, RetrievalSourceKind

from .types import (
    ProvenanceMap,
    ProvenanceMappingEntry,
    RetrievedItem,
    SelectedContextItem,
)

_DROP = object()
_LEGACY_KEYS = frozenset({"references", "parts"})
_LEGACY_REF_RE = re.compile(r"\s*\[ref:[^\]]+\]")
_LEGACY_CITATION_RE = re.compile(r"\[\[[^\]]+:[^\]]+:[^\]]+\]\]")
_HORIZONTAL_WHITESPACE_RE = re.compile(r"[ \t]+")
_MULTIBREAK_RE = re.compile(r"\n{3,}")
_STABLE_ID_COMPONENT_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def _strip_legacy_markup(text: str) -> str:
    sanitized = _LEGACY_REF_RE.sub("", text)
    sanitized = _LEGACY_CITATION_RE.sub("", sanitized)
    return sanitized


def sanitize_text(text: str | None) -> str | None:
    if text is None:
        return None
    sanitized = _strip_legacy_markup(text)
    sanitized = _HORIZONTAL_WHITESPACE_RE.sub(" ", sanitized)
    sanitized = _MULTIBREAK_RE.sub("\n\n", sanitized)
    sanitized = sanitized.strip()
    return sanitized or None


def sanitize_content_text(text: str | None) -> str | None:
    if text is None:
        return None
    sanitized = _strip_legacy_markup(text)
    sanitized = _MULTIBREAK_RE.sub("\n\n", sanitized)
    if sanitized.strip() == "":
        return None
    return sanitized


def build_snippet(text: str | None, *, max_chars: int = 240) -> str | None:
    sanitized = sanitize_text(text)
    if sanitized is None:
        return None
    if len(sanitized) <= max_chars:
        return sanitized
    return sanitized[: max_chars - 3].rstrip() + "..."


def clamp_score(score: float | None) -> float | None:
    if score is None:
        return None
    numeric = float(score)
    if numeric < 0.0:
        return 0.0
    if numeric > 1.0:
        return 1.0
    return numeric


def sanitize_json_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        sanitized = sanitize_text(value)
        return sanitized if sanitized is not None else _DROP
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "model_dump"):
        return sanitize_json_value(value.model_dump(mode="json", exclude_none=True))
    if isinstance(value, Mapping):
        sanitized_mapping: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                continue
            if key in _LEGACY_KEYS:
                continue
            sanitized_item = sanitize_json_value(item)
            if sanitized_item is _DROP:
                continue
            sanitized_mapping[key] = sanitized_item
        return sanitized_mapping
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        sanitized_items: list[Any] = []
        for item in value:
            sanitized_item = sanitize_json_value(item)
            if sanitized_item is _DROP:
                continue
            sanitized_items.append(sanitized_item)
        return sanitized_items
    return _DROP


def sanitize_metadata(metadata: Mapping[str, Any] | None) -> dict[str, Any]:
    if metadata is None:
        return {}
    sanitized = sanitize_json_value(metadata)
    if sanitized is _DROP or not isinstance(sanitized, dict):
        return {}
    return sanitized


def build_authoritative_metadata(
    *,
    canonical: Mapping[str, Any],
    upstream: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    authoritative = sanitize_metadata(canonical)
    upstream_metadata = sanitize_metadata(upstream)
    if upstream_metadata:
        authoritative["upstream_metadata"] = upstream_metadata
    return authoritative


def _isoformat(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()


def _build_locator(
    *,
    uri: str | None,
    path: str | None,
    record_key: str | None,
) -> ProvenanceLocator | None:
    if uri is None and path is None and record_key is None:
        return None
    return ProvenanceLocator(
        uri=uri,
        path=path,
        record_key=record_key,
    )


def _normalize_rag_row_id(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        normalized = value.strip()
        return normalized or None
    return str(value)


def _stable_id_component(value: str | None) -> str:
    if value is None:
        return "row"
    normalized = _STABLE_ID_COMPONENT_RE.sub("-", value).strip("-")
    return normalized or "row"


def _rag_row_signature(
    row: Mapping[str, Any],
    *,
    source: Literal["success_cases", "domain_knowledge"],
    metadata: Mapping[str, Any],
) -> str:
    payload = {
        "source": source,
        "row_id": _normalize_rag_row_id(row.get("id")),
        "document": sanitize_content_text(str(row.get("document") or "")),
        "metadata": metadata,
    }
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:12]


def _build_rag_row_identity(
    row: Mapping[str, Any],
    *,
    source: Literal["success_cases", "domain_knowledge"],
    metadata: Mapping[str, Any],
    occurrence_index: int,
) -> tuple[str, str, str | None, str]:
    raw_row_id = _normalize_rag_row_id(row.get("id"))
    signature = _rag_row_signature(row, source=source, metadata=metadata)
    item_id = f"{_stable_id_component(raw_row_id)}:{signature}:{occurrence_index}"
    provenance_id = f"{source}:{item_id}"
    return item_id, provenance_id, raw_row_id, signature


def _extract_query_preview_from_success_document(document: Any) -> str | None:
    if not isinstance(document, str):
        return None
    for line in document.splitlines():
        if line.lower().startswith("query:"):
            preview = line.split(":", 1)[1].strip()
            if preview:
                return preview
    return None


def _extract_tools_from_success_document(document: Any) -> list[str]:
    if not isinstance(document, str):
        return []
    for line in document.splitlines():
        if line.lower().startswith("tools:"):
            _, _, raw_tools = line.partition(":")
            return [tool.strip() for tool in raw_tools.split(",") if tool.strip()]
    return []


def _success_case_title(
    *,
    item_id: str,
    metadata: Mapping[str, Any],
    document: Any,
) -> str:
    tool_name = metadata.get("tool_name")
    tools_used = metadata.get("tools_used")
    query_preview = metadata.get("query_preview")

    tools: list[str] = []
    if isinstance(tool_name, str) and tool_name.strip():
        tools.append(tool_name.strip())
    if isinstance(tools_used, Sequence) and not isinstance(tools_used, (str, bytes, bytearray)):
        tools.extend(
            tool.strip()
            for tool in tools_used
            if isinstance(tool, str) and tool.strip()
        )
    if not tools:
        tools = _extract_tools_from_success_document(document)

    deduped_tools: list[str] = []
    for tool in tools:
        if tool not in deduped_tools:
            deduped_tools.append(tool)

    if not isinstance(query_preview, str) or not query_preview.strip():
        query_preview = _extract_query_preview_from_success_document(document)
    normalized_query_preview = (
        query_preview.strip()
        if isinstance(query_preview, str) and query_preview.strip()
        else None
    )

    if deduped_tools and normalized_query_preview:
        return f"{', '.join(deduped_tools)} for {normalized_query_preview}"
    if normalized_query_preview:
        return normalized_query_preview
    if deduped_tools:
        return ", ".join(deduped_tools)
    return f"Success case {item_id}"


def _build_retrieved_item(
    *,
    item_id: str,
    source: RetrievalSourceKind,
    item_kind: str,
    title: str | None,
    snippet: str | None,
    content: str | None,
    score: float | None,
    provenance_id: str,
    source_kind: ProvenanceSourceKind,
    locator_uri: str | None,
    locator_path: str | None,
    metadata: Mapping[str, Any] | None,
) -> RetrievedItem:
    safe_title = sanitize_text(title) or item_id
    safe_content = sanitize_content_text(content)
    safe_snippet = build_snippet(snippet or safe_content)
    safe_metadata = sanitize_metadata(metadata)
    provenance = ProvenanceRecord(
        provenance_id=provenance_id,
        source_kind=source_kind,
        title=safe_title,
        snippet=safe_snippet,
        locator=_build_locator(
            uri=locator_uri,
            path=locator_path,
            record_key=item_id,
        ),
        metadata=safe_metadata,
    )
    return RetrievedItem(
        item_id=item_id,
        source=source,
        item_kind=item_kind,
        title=safe_title,
        snippet=safe_snippet,
        content=safe_content,
        score=clamp_score(score),
        provenance=provenance,
        metadata=safe_metadata,
    )


def interaction_to_retrieved_item(
    interaction: Interaction,
    *,
    item_kind: Literal["session_interaction", "similar_interaction"],
) -> RetrievedItem:
    return _build_retrieved_item(
        item_id=interaction.interaction_id,
        source="memory",
        item_kind=item_kind,
        title=interaction.query,
        snippet=interaction.response_summary,
        content=interaction.markdown or interaction.response_summary,
        score=interaction.similarity,
        provenance_id=f"memory:{item_kind}:{interaction.interaction_id}",
        source_kind="memory",
        locator_uri=(
            f"memory://sessions/{interaction.session_id}/interactions/"
            f"{interaction.interaction_id}"
        ),
        locator_path="response_summary",
        metadata=build_authoritative_metadata(
            canonical={
                "retrieval_source": "memory",
                "item_kind": item_kind,
                "session_id": interaction.session_id,
                "tools_used": list(interaction.tools_used),
                "created_at": _isoformat(interaction.created_at),
                "similarity": interaction.similarity,
                "success": interaction.success,
            }
        ),
    )


def curated_memory_to_retrieved_item(memory: CuratedMemory) -> RetrievedItem:
    """Promote curated long-term rows into retrieval items for LangGraph synthesis.

    Mirrors how session digests are surfaced as ``source="memory"`` chunks.
    Including the markdown body ensures read-only prompts (\"what is my birthday?\")
    can be answered without invoking the ``remember`` write tool.
    """
    mem_id = str(memory.id)
    header = f"[{memory.memory_type}] {memory.title}".strip()
    content = f"## {header}\n\n{memory.body}".strip()
    return _build_retrieved_item(
        item_id=mem_id,
        source="memory",
        item_kind="curated_memory",
        title=header,
        snippet=memory.body[:280] + ("..." if len(memory.body) > 280 else ""),
        content=content,
        score=memory.confidence,
        provenance_id=f"memory:curated_memory:{mem_id}",
        source_kind="memory",
        locator_uri=f"memory://curated/{mem_id}",
        locator_path="body",
        metadata=build_authoritative_metadata(
            canonical={
                "retrieval_source": "memory",
                "item_kind": "curated_memory",
                "memory_type": memory.memory_type,
                "user_id": memory.user_id,
                "source": memory.source,
                "confidence": memory.confidence,
                "updated_at": _isoformat(memory.updated_at),
            }
        ),
    )


def dream_profile_sections_to_retrieved_item(
    sections: Sequence[Mapping[str, Any]],
) -> RetrievedItem:
    ordered = sorted(sections, key=lambda item: int(item.get("order", 0)))
    content_parts: list[str] = [
        "For financial profile, payments, risk constraints, and goals, prefer "
        "this Dream profile over curated user_profile memories."
    ]
    snippet_parts: list[str] = []
    for section in ordered:
        raw_title = section.get("title") or section.get("key")
        raw_content = section.get("content")
        title = sanitize_text(str(raw_title)) if raw_title is not None else None
        content = sanitize_content_text(str(raw_content)) if raw_content is not None else None
        if not title or not content:
            continue
        content_parts.append(f"## {title}\n\n{content}")
        snippet_parts.append(f"{title}: {content}")
    content = "\n\n".join(content_parts)
    snippet = " | ".join(snippet_parts)
    return _build_retrieved_item(
        item_id="dream-financial-profile",
        source="memory",
        item_kind="dream_financial_profile",
        title="Dream Financial Profile",
        snippet=snippet,
        content=content,
        score=1.0,
        provenance_id="memory:dream_financial_profile:current",
        source_kind="memory",
        locator_uri="memory://dream/profile",
        locator_path="sections",
        metadata=build_authoritative_metadata(
            canonical={
                "retrieval_source": "memory",
                "item_kind": "dream_financial_profile",
            }
        ),
    )


def session_digest_to_retrieved_item(digest: SessionDigest) -> RetrievedItem:
    content_lines = [digest.summary]
    for insight in digest.key_insights:
        content_lines.append(f"- {insight}")
    content = "\n".join(line for line in content_lines if line)
    return _build_retrieved_item(
        item_id=digest.id,
        source="memory",
        item_kind="session_digest",
        title=f"Session digest {digest.session_id}",
        snippet=digest.summary,
        content=content,
        score=digest.weighted_score,
        provenance_id=f"memory:session_digest:{digest.id}",
        source_kind="memory",
        locator_uri=f"memory://sessions/{digest.session_id}/digests/{digest.id}",
        locator_path="summary",
        metadata=build_authoritative_metadata(
            canonical={
                "retrieval_source": "memory",
                "item_kind": "session_digest",
                "session_id": digest.session_id,
                "key_insights": list(digest.key_insights),
                "interaction_count": digest.interaction_count,
                "query_themes": list(digest.query_themes),
                "weighted_score": digest.weighted_score,
                "created_at": _isoformat(digest.created_at),
                "session_start": _isoformat(digest.session_start),
                "session_end": _isoformat(digest.session_end),
            }
        ),
    )


def memory_entity_to_retrieved_item(entity: MemoryEntity) -> RetrievedItem:
    content = entity.entity_name
    if entity.entity_value:
        content = f"{content}: {entity.entity_value}"
    return _build_retrieved_item(
        item_id=entity.id,
        source="memory",
        item_kind="known_entity",
        title=entity.entity_name,
        snippet=entity.entity_value,
        content=content,
        score=entity.similarity if entity.similarity is not None else entity.confidence,
        provenance_id=f"memory:known_entity:{entity.id}",
        source_kind="memory",
        locator_uri=f"memory://entities/{entity.id}",
        locator_path="entity_value",
        metadata=build_authoritative_metadata(
            canonical={
                "retrieval_source": "memory",
                "item_kind": "known_entity",
                "entity_type": entity.entity_type,
                "entity_value": entity.entity_value,
                "entity_value_numeric": entity.entity_value_numeric,
                "source_type": entity.source_type,
                "source_session_id": entity.source_session_id,
                "source_interaction_id": entity.source_interaction_id,
                "confidence": entity.confidence,
                "corroboration_count": entity.corroboration_count,
                "similarity": entity.similarity,
                "tags": list(entity.tags),
            },
            upstream=entity.metadata,
        ),
    )


def knowledge_entry_to_retrieved_item(entry: KnowledgeEntry) -> RetrievedItem:
    return _build_retrieved_item(
        item_id=entry.id,
        source="knowledge",
        item_kind="knowledge_entry",
        title=entry.title,
        snippet=entry.content,
        content=entry.content,
        score=entry.similarity,
        provenance_id=f"knowledge:{entry.id}",
        source_kind="document",
        locator_uri=f"knowledge://entries/{entry.id}",
        locator_path="content",
        metadata=build_authoritative_metadata(
            canonical={
                "retrieval_source": "knowledge",
                "item_kind": "knowledge_entry",
                "category": entry.category,
                "knowledge_source": entry.source,
                "tags": list(entry.tags),
                "similarity": entry.similarity,
                "created_at": _isoformat(entry.created_at),
                "updated_at": _isoformat(entry.updated_at),
            },
            upstream=entry.metadata,
        ),
    )


def rag_document_to_retrieved_item(
    row: Mapping[str, Any],
    *,
    source: Literal["success_cases", "domain_knowledge"],
    occurrence_index: int = 1,
    upstream_metadata: Mapping[str, Any] | None = None,
) -> RetrievedItem:
    metadata = (
        sanitize_metadata(row.get("metadata"))
        if upstream_metadata is None
        else sanitize_metadata(upstream_metadata)
    )
    item_id, provenance_id, raw_row_id, signature = _build_rag_row_identity(
        row,
        source=source,
        metadata=metadata,
        occurrence_index=occurrence_index,
    )
    title = metadata.get("title")
    if not isinstance(title, str):
        title = (
            _success_case_title(
                item_id=item_id,
                metadata=metadata,
                document=row.get("document"),
            )
            if source == "success_cases"
            else f"{source.replace('_', ' ')} {item_id}"
        )
    return _build_retrieved_item(
        item_id=item_id,
        source=source,
        item_kind=source,
        title=title,
        snippet=str(row.get("document") or ""),
        content=str(row.get("document") or ""),
        score=float(row["similarity"]) if row.get("similarity") is not None else None,
        provenance_id=provenance_id,
        source_kind="derived" if source == "success_cases" else "document",
        locator_uri=f"rag://{source}/{item_id}",
        locator_path="document",
        metadata=build_authoritative_metadata(
            canonical={
                "retrieval_source": source,
                "item_kind": source,
                "similarity": row.get("similarity"),
                "rag_row_id": raw_row_id,
                "stable_signature": signature,
                "occurrence_index": occurrence_index,
            },
            upstream=metadata,
        ),
    )


def rag_documents_to_retrieved_items(
    rows: Sequence[Mapping[str, Any]],
    *,
    source: Literal["success_cases", "domain_knowledge"],
) -> tuple[RetrievedItem, ...]:
    occurrence_counts: dict[str, int] = {}
    items: list[RetrievedItem] = []
    for row in rows:
        metadata = sanitize_metadata(row.get("metadata"))
        signature = _rag_row_signature(row, source=source, metadata=metadata)
        occurrence_index = occurrence_counts.get(signature, 0) + 1
        occurrence_counts[signature] = occurrence_index
        items.append(
            rag_document_to_retrieved_item(
                row,
                source=source,
                occurrence_index=occurrence_index,
                upstream_metadata=metadata,
            )
        )
    return tuple(items)


def to_selected_context_item(item: RetrievedItem) -> SelectedContextItem:
    return SelectedContextItem(
        item_id=item.item_id,
        source=item.source,
        item_kind=item.item_kind,
        title=item.title,
        snippet=item.snippet,
        content=item.content,
        score=item.score,
        provenance_id=item.provenance.provenance_id,
        metadata=item.metadata,
    )


def to_provenance_mapping_entry(item: RetrievedItem) -> ProvenanceMappingEntry:
    return ProvenanceMappingEntry(
        provenance_id=item.provenance.provenance_id,
        source=item.source,
        item_id=item.item_id,
        item_kind=item.item_kind,
        source_kind=item.provenance.source_kind,
        title=item.provenance.title,
        locator=item.provenance.locator,
        metadata=sanitize_metadata(dict(item.provenance.metadata)),
    )


def build_provenance_map(items: Sequence[RetrievedItem]) -> ProvenanceMap:
    entries: dict[str, ProvenanceMappingEntry] = {}
    for item in items:
        provenance_id = item.provenance.provenance_id
        if provenance_id in entries:
            raise ValueError(
                "Duplicate provenance_id detected while building retrieval provenance map: "
                f"{provenance_id}"
            )
        entries[provenance_id] = to_provenance_mapping_entry(item)
    return ProvenanceMap(entries)


__all__ = [
    "build_authoritative_metadata",
    "build_provenance_map",
    "clamp_score",
    "curated_memory_to_retrieved_item",
    "dream_profile_sections_to_retrieved_item",
    "interaction_to_retrieved_item",
    "knowledge_entry_to_retrieved_item",
    "memory_entity_to_retrieved_item",
    "rag_document_to_retrieved_item",
    "rag_documents_to_retrieved_items",
    "sanitize_content_text",
    "sanitize_metadata",
    "sanitize_text",
    "session_digest_to_retrieved_item",
    "to_selected_context_item",
]
