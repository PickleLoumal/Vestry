from __future__ import annotations

import heapq
import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import asdict, replace
from itertools import islice
from types import MappingProxyType
from typing import Any

from vestry.orchestrator.tool_contract import ToolDef, ToolHandler, ToolSearchDocument
from vestry.orchestrator.tool_pool import (
    MAX_ACTIVE_SEARCHABLE_SCHEMA_BYTES,
    ToolPoolRequest,
    ToolRegistry,
    is_discoverable_tool_admitted,
    is_tool_admitted,
)

SEARCHABLE_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "vql_propose",
        "vql_write",
        "dream_profile_snapshot_read",
        "dream_profile_commit",
        # Automation discovery/preflight remains direct, while the large,
        # low-frequency mutation union is discovered only when management is
        # actually requested.
        "automation_manage",
        # Lower-frequency analysis and provider reads.
        "market_quote_history",
        "market_fx_rates",
        "market_macro_indicators",
    }
)

_TOKEN_RE = re.compile(r"[\w.-]+", re.UNICODE)
_SEARCH_RESULT_BYTES = 16_000
PLUGIN_FILTER_FIELDS = (
    "package_id",
    "installation_id",
    "connector_id",
    "connection_id",
)


def apply_catalog_exposure_policy(tool_defs: Iterable[ToolDef]) -> tuple[ToolDef, ...]:
    """Assign the production direct/searchable boundary in the catalog itself."""
    updated: list[ToolDef] = []
    for tool_def in tool_defs:
        exposure = (
            "searchable"
            if tool_def.name in SEARCHABLE_TOOL_NAMES
            else tool_def.catalog.exposure
        )
        namespace = (
            tool_def.display.group
            if tool_def.catalog.namespace == "vestry" and tool_def.display.group
            else tool_def.catalog.namespace
        )
        updated.append(
            replace(
                tool_def,
                catalog=replace(
                    tool_def.catalog,
                    namespace=namespace,
                    exposure=exposure,
                ),
            )
        )
    return tuple(updated)


class CapabilitySearchIndex:
    """Small, in-process BM25 index over the immutable capability catalog."""

    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry
        self._documents = tuple(
            sorted(
                (
                    tool
                    for tool in registry.tool_defs
                    if tool.catalog.exposure == "searchable"
                    or (tool.is_native and tool.catalog.exposure == "direct")
                ),
                key=lambda tool: (tool.catalog.namespace, tool.name),
            )
        )
        namespaces: dict[str, list[ToolDef]] = defaultdict(list)
        self._by_ref = {tool.tool_ref: tool for tool in self._documents}
        for tool in self._documents:
            namespaces[tool.catalog.namespace].append(tool)
        self._by_namespace = {name: tuple(items) for name, items in namespaces.items()}
        self._namespace_refs = {
            name: frozenset(item.tool_ref for item in items)
            for name, items in namespaces.items()
        }
        plugin_filters: dict[str, dict[str, set[str]]] = {
            field: defaultdict(set) for field in PLUGIN_FILTER_FIELDS
        }
        for tool in self._documents:
            source = tool.catalog.plugin
            if source is not None:
                for field, values in plugin_filters.items():
                    values[getattr(source, field)].add(tool.tool_ref)
        self._plugin_refs = {
            field: {value: frozenset(refs) for value, refs in values.items()}
            for field, values in plugin_filters.items()
        }
        self._metadata = {
            tool.tool_ref: _search_document(tool) for tool in self._documents
        }
        self._document_frequency: Counter[str] = Counter()
        postings: dict[str, set[str]] = defaultdict(set)
        for reference, document in self._metadata.items():
            self._document_frequency.update(document.terms.keys())
            for term in document.terms:
                postings[term].add(reference)
        self._postings = {term: frozenset(refs) for term, refs in postings.items()}
        self._average_length = (
            sum(document.length for document in self._metadata.values())
            / len(self._metadata)
            if self._metadata
            else 1.0
        )

    def search(
        self,
        *,
        query: str,
        namespace: str | None,
        exact: str | None,
        offset: int,
        limit: int,
        request: ToolPoolRequest | None = None,
        plugin_filters: Mapping[str, str] | None = None,
    ) -> tuple[list[tuple[float, ToolDef]], str]:
        request = request or ToolPoolRequest()
        scoped_refs = (
            self._namespace_refs.get(namespace, frozenset())
            if namespace is not None
            else None
        )
        for field, value in (plugin_filters or {}).items():
            matches = self._plugin_refs[field].get(value, frozenset())
            scoped_refs = matches if scoped_refs is None else scoped_refs & matches

        def available(tool: ToolDef) -> bool:
            return (scoped_refs is None or tool.tool_ref in scoped_refs) and (
                is_tool_admitted(tool, request)
                if tool.is_native
                else is_discoverable_tool_admitted(tool, request)
            )

        known_name = exact or query
        exact_match = self.registry.resolve_ref(known_name) or self.registry.get(
            known_name
        )
        if exact or exact_match is not None:
            if (
                exact_match is None
                or exact_match.tool_ref not in self._by_ref
                or not available(exact_match)
            ):
                return [], "none"
            return [(1.0, exact_match)], "exact"
        query_terms = _tokens(query)
        if not query_terms:
            page = (
                self._documents
                if namespace is None
                else self._by_namespace.get(namespace, ())
            )
            return [
                (1.0, item)
                for item in islice(
                    (tool for tool in page if available(tool)), offset, offset + limit
                )
            ], "browse"
        references: set[str] = set()
        for term in query_terms:
            postings = self._postings.get(term, frozenset())
            references.update(
                postings if scoped_refs is None else postings & scoped_refs
            )
        candidates = (
            self._by_ref[ref] for ref in references if available(self._by_ref[ref])
        )
        selected = heapq.nsmallest(
            offset + limit,
            ((self._bm25(tool, query_terms), tool) for tool in candidates),
            key=lambda item: (-item[0], item[1].name),
        )
        confidence = "high" if selected and selected[0][0] >= 4.0 else "low"
        return selected[offset : offset + limit], confidence if selected else "none"

    def _bm25(self, tool_def: ToolDef, query_terms: list[str]) -> float:
        document = self._metadata[tool_def.tool_ref]
        frequencies = document.terms
        document_length = max(1.0, float(document.length))
        document_count = max(1, len(self._documents))
        score = 0.0
        for term in query_terms:
            frequency = frequencies.get(term, 0)
            if frequency <= 0:
                continue
            document_frequency = self._document_frequency.get(term, 0)
            inverse_frequency = math.log(
                1
                + (document_count - document_frequency + 0.5)
                / (document_frequency + 0.5)
            )
            denominator = frequency + 1.2 * (
                1 - 0.75 + 0.75 * document_length / self._average_length
            )
            score += inverse_frequency * (frequency * 2.2) / denominator
        return score


class CapabilitySearchHandler:
    """One bind-once search adapter over the final canonical ToolRegistry."""

    def __init__(
        self,
        registry: ToolRegistry | None = None,
        *,
        request: ToolPoolRequest | None = None,
    ) -> None:
        self._request = request or ToolPoolRequest()
        self._index: CapabilitySearchIndex | None = None
        self._discovery_catalog_revision: str | None = None
        if registry is not None:
            self.bind_registry(registry)

    def bind_registry(self, registry: ToolRegistry) -> None:
        if self._index is not None:
            raise RuntimeError("capability search handler is already bound")
        if registry._search_index is None:
            object.__setattr__(
                registry, "_search_index", CapabilitySearchIndex(registry)
            )
        self._index = registry._search_index
        self._discovery_catalog_revision = registry.discovery_catalog_revision

    def for_request(self, request: ToolPoolRequest) -> CapabilitySearchHandler:
        """Bind request admission without duplicating the immutable search index."""
        if self._index is None:
            raise RuntimeError("capability search handler is not bound")
        return CapabilitySearchHandler(self._index.registry, request=request)

    async def __call__(self, arguments: dict[str, Any]) -> dict[str, Any]:
        if self._index is None or self._discovery_catalog_revision is None:
            raise RuntimeError("capability search handler is not bound")
        normalized = normalize_tool_search_arguments(arguments)
        query = normalized["query"]
        namespace = normalized["namespace"]
        exact = normalized["exact"]
        limit = normalized["limit"]
        offset = normalized["offset"]
        matches, confidence = self._index.search(
            query=query,
            namespace=namespace,
            exact=exact,
            offset=offset,
            limit=limit,
            request=self._request,
            plugin_filters=normalized["plugin_filters"],
        )
        # Schemas are loaded as native tool declarations, not repeated in results.
        results = []
        accepted_matches = []
        omitted = []
        result_bytes = 0
        schema_bytes = 0
        server_contexts: dict[tuple[str, str], dict[str, Any]] = {}
        for score, tool_def in matches:
            payload = tool_search_result_payload(tool_def, score=score)
            size = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            source = tool_def.catalog.plugin
            context_key = (
                (source.installation_id, source.connection_id)
                if source is not None
                else None
            )
            context = None
            if (
                context_key is not None
                and context_key not in server_contexts
                and tool_def.catalog.server_instructions
            ):
                context = {
                    "plugin": asdict(source),
                    "instructions": tool_def.catalog.server_instructions,
                    "trust": "external_untrusted",
                }
                size += len(json.dumps(context, ensure_ascii=False).encode("utf-8"))
            schema_size = self._index._metadata[tool_def.tool_ref].schema_bytes
            if (
                result_bytes + size > _SEARCH_RESULT_BYTES
                or schema_bytes + schema_size > MAX_ACTIVE_SEARCHABLE_SCHEMA_BYTES
            ):
                omitted.append(tool_def.tool_ref)
                continue
            results.append(payload)
            accepted_matches.append((score, tool_def))
            if context is not None:
                server_contexts[context_key] = context
            result_bytes += size
            schema_bytes += schema_size
        consumed = len(matches)
        has_more = confidence != "exact" and consumed == limit
        matches = accepted_matches
        grants = [
            {
                "tool_ref": tool_def.tool_ref,
                "schema_digest": tool_def.schema_digest,
                "catalog_revision": self._discovery_catalog_revision,
                "source": "bm25"
                if confidence not in {"exact", "browse"}
                else confidence,
            }
            for _, tool_def in matches
            if tool_def.catalog.exposure == "searchable"
        ]
        status = "partial" if omitted else "ready"
        return {
            "summary": f"Found {len(results)} callable capabilities.",
            "query": query,
            "namespace": namespace,
            **normalized["plugin_filters"],
            "results": results,
            "discovery_grants": grants,
            "catalog_revision": self._discovery_catalog_revision,
            "confidence": confidence,
            "status": status,
            "next_offset": offset + consumed if has_more else None,
            **(
                {"server_contexts": list(server_contexts.values())}
                if server_contexts
                else {}
            ),
            **(
                {
                    "omitted_tool_refs": omitted,
                    "omission_reason": "discovery_budget_exceeded",
                }
                if omitted
                else {}
            ),
        }


def build_tool_search_handler(registry: ToolRegistry) -> ToolHandler:
    return CapabilitySearchHandler(registry)


def normalize_tool_search_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    """Return the single canonical search request shape used at runtime."""

    return {
        "query": str(arguments.get("query") or "").strip(),
        "namespace": _optional_string(arguments.get("namespace")),
        "exact": _optional_string(arguments.get("exact")),
        "plugin_filters": {
            field: value
            for field in PLUGIN_FILTER_FIELDS
            if (value := _optional_string(arguments.get(field))) is not None
        },
        "limit": _bounded_int(arguments.get("limit"), default=5, minimum=1, maximum=20),
        "offset": _bounded_int(
            arguments.get("offset"), default=0, minimum=0, maximum=10_000
        ),
    }


def tool_search_result_payload(
    tool_def: ToolDef,
    *,
    score: float | None = None,
) -> dict[str, Any]:
    """Project one canonical registry entry in the tool-search result shape."""

    payload = {
        "tool_ref": tool_def.tool_ref,
        "name": tool_def.name,
        "namespace": tool_def.catalog.namespace,
        "description": tool_def.render_description(),
        **(
            {"execution": "provider_native", "already_available": True}
            if tool_def.is_native
            else {}
        ),
        "schema_digest": tool_def.schema_digest,
        "readiness": tool_def.catalog.readiness,
        "permission_class": tool_def.catalog.permission_class,
        "aliases": list(tool_def.semantics.aliases),
        **(
            {"plugin": asdict(tool_def.catalog.plugin)}
            if tool_def.catalog.plugin is not None
            else {}
        ),
    }
    if score is not None:
        payload["score"] = round(score, 6)
    return payload


def _search_document(tool_def: ToolDef) -> ToolSearchDocument:
    if tool_def._search_document is not None:
        return tool_def._search_document
    terms = _weighted_terms(tool_def)
    document = ToolSearchDocument(
        schema_bytes=len(
            json.dumps(
                tool_def.render_tool(), ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
        ),
        terms=MappingProxyType(terms),
        length=sum(terms.values()),
    )
    # Native declarations and callable descriptions may depend on live context.
    if (
        tool_def._frozen
        and isinstance(tool_def.description_builder, str)
        and not tool_def.is_native
    ):
        object.__setattr__(tool_def, "_search_document", document)
    return document


def _weighted_terms(tool_def: ToolDef) -> Counter[str]:
    weighted = Counter()
    fields = (
        (tool_def.name, 8),
        (tool_def.catalog.namespace, 6),
        (" ".join(tool_def.semantics.aliases), 7),
        (tool_def.display.user_facing_name, 5),
        (tool_def.display.search_hint, 4),
        (tool_def.render_description(), 3),
        (" ".join(_schema_property_names(tool_def.input_schema)), 2),
    )
    for text, weight in fields:
        for token in _tokens(text):
            weighted[token] += weight
    if tool_def.catalog.plugin is not None:
        for text in asdict(tool_def.catalog.plugin).values():
            for token in _tokens(text):
                weighted[token] += 6
    return weighted


def _schema_property_names(schema: Mapping[str, Any] | None) -> list[str]:
    properties = schema.get("properties") if isinstance(schema, Mapping) else None
    return list(properties) if isinstance(properties, Mapping) else []


def _tokens(value: str) -> list[str]:
    normalized = value.lower().replace("_", " ").replace("/", " ")
    return _TOKEN_RE.findall(normalized)


def _optional_string(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _bounded_int(value: object, *, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value) if value is not None else default
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(parsed, maximum))


__all__ = [
    "SEARCHABLE_TOOL_NAMES",
    "CapabilitySearchIndex",
    "apply_catalog_exposure_policy",
    "build_tool_search_handler",
    "normalize_tool_search_arguments",
    "tool_search_result_payload",
]
