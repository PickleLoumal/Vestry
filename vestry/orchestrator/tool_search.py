from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Any

from vestry.orchestrator.tool_contract import ToolDef, ToolHandler
from vestry.orchestrator.tool_pool import ToolRegistry
from vestry.runtime.json_types import thaw_json_value

SEARCHABLE_TOOL_NAMES: frozenset[str] = frozenset(
    {
        # Skill-gated proposal tools: their calling contract already requires a
        # Skill load first (unified prompt rules 17-19), so the schema resolves
        # via tool_search (exact-name lookup) instead of riding in every turn.
        # propose_transaction / propose_transactions stay direct: cold-start
        # daily bookkeeping is the hot path.
        "propose_goal_definition_change",
        "propose_goal_lifecycle_transition",
        "propose_goal_funding_binding_change",
        "propose_goal_funds_transfer",
        "propose_goal_archive",
        "goal_portfolio_read",
        "goal_definition_read",
        "goal_factor_catalog_read",
        "goal_health_series_read",
        "propose_budget_plan",
        "propose_installment",
        "propose_subscription_change",
        "dream_profile_snapshot_read",
        "dream_profile_commit",
        # Automation discovery/preflight remains direct, while the large,
        # low-frequency mutation union is discovered only when management is
        # actually requested.
        "automation_manage",
        # Specialized reads and read-before-write flows remain in the same
        # registry and execution snapshot, but their schemas are discovered
        # only for the task that needs them.
        "propose_credit_card_payment",
        "propose_credit_card_statement_control",
        "propose_account_reconciliation",
        "propose_account_change",
        "bookkeeping_suggest_defaults",
        "subscription_search",
        "ledger_merchant_spending_summary",
        "ledger_subscriptions_read",
        "ledger_installments_read",
        "ledger_card_statement_read",
        "ledger_credit_card_payment_options_read",
        "ledger_upcoming_payments_read",
        # Lower-frequency analysis and provider reads.
        "quant_deep_scan",
        "budget_history_read",
        "market_quote_history",
        "market_fx_rates",
        "market_macro_indicators",
    }
)

_TOKEN_RE = re.compile(r"[\w.-]+", re.UNICODE)
_SEARCH_RESULT_BYTES = 16_000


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
            tool_def
            for tool_def in registry.tool_defs
            if tool_def.catalog.exposure == "searchable"
        )
        self._weighted_terms = {
            tool_def.tool_ref: _weighted_terms(tool_def) for tool_def in self._documents
        }
        self._document_frequency: Counter[str] = Counter()
        for terms in self._weighted_terms.values():
            self._document_frequency.update(set(terms))
        lengths = [sum(terms.values()) for terms in self._weighted_terms.values()]
        self._average_length = sum(lengths) / len(lengths) if lengths else 1.0

    def search(
        self,
        *,
        query: str,
        namespace: str | None,
        exact: str | None,
        offset: int,
        limit: int,
    ) -> tuple[list[tuple[float, ToolDef]], str]:
        candidates = [
            tool_def
            for tool_def in self._documents
            if namespace is None or tool_def.catalog.namespace == namespace
        ]
        known_name = exact or query
        exact_match = self.registry.resolve_ref(known_name) or self.registry.get(
            known_name
        )
        if exact or exact_match is not None:
            if exact_match is None or exact_match not in candidates:
                return [], "none"
            return [(1.0, exact_match)], "exact"
        query_terms = _tokens(query)
        if not query_terms:
            page = sorted(
                candidates, key=lambda item: (item.catalog.namespace, item.name)
            )
            return [(1.0, item) for item in page[offset : offset + limit]], "browse"

        scored = [
            (self._bm25(tool_def, query_terms), tool_def) for tool_def in candidates
        ]
        scored.sort(key=lambda item: (-item[0], item[1].name))
        positive = [item for item in scored if item[0] > 0]
        confidence = "high" if positive and positive[0][0] >= 4.0 else "low"
        # Low-confidence searches expand the candidate set instead of silently
        # returning an empty result. The score remains explicit to the model.
        selected = positive if positive else scored
        return selected[offset : offset + limit], confidence if selected else "none"

    def _bm25(self, tool_def: ToolDef, query_terms: list[str]) -> float:
        frequencies = self._weighted_terms[tool_def.tool_ref]
        document_length = max(1.0, float(sum(frequencies.values())))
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

    def __init__(self, registry: ToolRegistry | None = None) -> None:
        self._index: CapabilitySearchIndex | None = None
        self._discovery_catalog_revision: str | None = None
        if registry is not None:
            self.bind_registry(registry)

    def bind_registry(self, registry: ToolRegistry) -> None:
        if self._index is not None:
            raise RuntimeError("capability search handler is already bound")
        self._index = CapabilitySearchIndex(registry)
        self._discovery_catalog_revision = registry.discovery_catalog_revision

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
        )
        # Keep every returned capability callable with its complete schema.
        # Page the candidate list, rather than truncating individual schemas or
        # making the model consume an unbounded catalog for a broad query.
        results = []
        result_bytes = 0
        for score, tool_def in matches:
            payload = tool_search_result_payload(tool_def, score=score)
            size = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            if results and result_bytes + size > _SEARCH_RESULT_BYTES:
                break
            results.append(payload)
            result_bytes += size
        has_more = confidence != "exact" and (
            len(results) < len(matches) or len(matches) == limit
        )
        matches = matches[: len(results)]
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
        ]
        status = (
            "partial"
            if any(tool_def.catalog.readiness != "ready" for _, tool_def in matches)
            else "ready"
        )
        return {
            "summary": f"Found {len(results)} callable capabilities.",
            "query": query,
            "namespace": namespace,
            "results": results,
            "discovery_grants": grants,
            "catalog_revision": self._discovery_catalog_revision,
            "confidence": confidence,
            "status": status,
            "next_offset": offset + len(results) if has_more else None,
        }


def build_tool_search_handler(registry: ToolRegistry) -> ToolHandler:
    return CapabilitySearchHandler(registry)


def normalize_tool_search_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    """Return the single canonical search request shape used at runtime."""

    return {
        "query": str(arguments.get("query") or "").strip(),
        "namespace": _optional_string(arguments.get("namespace")),
        "exact": _optional_string(arguments.get("exact")),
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
        "input_schema": thaw_json_value(
            tool_def.input_schema or {"type": "object", "properties": {}}
        ),
        "schema_digest": tool_def.schema_digest,
        "readiness": tool_def.catalog.readiness,
        "permission_class": tool_def.catalog.permission_class,
        "aliases": list(tool_def.semantics.aliases),
    }
    if score is not None:
        payload["score"] = round(score, 6)
    return payload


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
