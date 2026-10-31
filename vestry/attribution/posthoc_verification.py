"""Deterministic verification of cited numbers against generation-time proofs."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from contextlib import suppress
from datetime import date, datetime
from decimal import Decimal
from graphlib import CycleError, TopologicalSorter
from typing import Any, Literal

from pydantic import Field

from vestry.attribution.contracts import (
    DETERMINISTIC_FORMULA_TOOL_NAME,
    AttributedAnswer,
    AttributionGraphSnapshot,
    AttributionIssue,
    AttributionModel,
    EvidenceItem,
    StructuredEvidenceSpan,
    TextEvidenceSpan,
)
from vestry.attribution.dependencies import EvidenceDependencies
from vestry.attribution.quantity_parser import (
    normalize_visible_unit,
    parse_visible_quantities,
)
from vestry.attribution.scope import (
    canonical_scope_payload,
    is_ledger_independent_formula_scope,
)
from vestry.attribution.source_locator import (
    ResolvedSourceLocator,
    resolve_source_locator,
    resolve_source_locator_context,
    source_record_identifier,
)
from vestry.attribution.source_snapshot import ToolResultProofRef, ToolResultSnapshot
from vestry.attribution.tool_evidence import source_value_matches
from vestry.attribution.validation import validate_attribution
from vestry.canonical_json import canonical_json_bytes

POSTHOC_ALGORITHM_VERSION = "snapshot-source-v23"

VerificationStatus = Literal["passed", "failed", "unverifiable", "not_applicable"]
CheckStatus = Literal["passed", "failed", "unverifiable", "not_applicable"]


def required_tool_result_proof_refs(
    graph: AttributionGraphSnapshot,
) -> tuple[ToolResultProofRef, ...]:
    """Return the exact generation-proof closure required by an answer graph."""

    formula_output_ids = {formula.output_evidence_id for formula in graph.formulas}
    refs = {
        ToolResultProofRef.from_evidence(item)
        for item in graph.evidence
        if _requires_tool_result_proof(
            item,
            formula_output_ids=formula_output_ids,
        )
    }
    return tuple(sorted(refs, key=lambda ref: (ref.run_id, ref.call_id)))


def _requires_tool_result_proof(
    item: EvidenceItem,
    *,
    formula_output_ids: set[str],
) -> bool:
    return not (
        item.evidence_id in formula_output_ids
        and item.tool_name == DETERMINISTIC_FORMULA_TOOL_NAME
    )


class PostHocVerificationCheck(AttributionModel):
    code: str = Field(min_length=1)
    status: CheckStatus
    message: str = Field(min_length=1)


class PostHocEvidenceVerification(AttributionModel):
    evidence_id: str = Field(min_length=1)
    claim_ids: tuple[str, ...]
    generated_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    verified_confidence: Literal[0.0, 1.0] | None
    status: Literal["passed", "failed", "unverifiable"]
    reason_codes: tuple[str, ...]
    checks: tuple[PostHocVerificationCheck, ...]


class PostHocCitationVerification(AttributionModel):
    citation_group_id: str = Field(min_length=1)
    evidence_ids: tuple[str, ...]
    generated_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    verified_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    status: VerificationStatus
    reason_codes: tuple[str, ...]


class PostHocVerificationResult(AttributionModel):
    """Persisted result plane; the generation attribution remains immutable."""

    schema_version: Literal[2] = 2
    verification_id: str = Field(min_length=1)
    interaction_id: str = Field(min_length=1)
    graph_id: str = Field(min_length=1)
    graph_hash: str = Field(min_length=64, max_length=64)
    projection_graph_hash: str | None = Field(
        default=None, min_length=64, max_length=64
    )
    run_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    document_revision: int = Field(ge=1)
    algorithm_version: str = Field(min_length=1)
    input_digest: str = Field(min_length=64, max_length=64)
    status: VerificationStatus
    generated_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    verified_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    checked_citation_count: int = Field(ge=0)
    checked_numeric_evidence_count: int = Field(ge=0)
    citations: tuple[PostHocCitationVerification, ...]
    evidence: tuple[PostHocEvidenceVerification, ...]


class PostHocVerificationRecord(AttributionModel):
    result: PostHocVerificationResult
    verified_at: datetime


def _canonical_digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            allow_nan=False,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()


def _minimum_complete_confidence(values: Sequence[float | None]) -> float | None:
    if not values or any(value is None for value in values):
        return None
    return min(value for value in values if value is not None)


def _check(
    code: str,
    status: CheckStatus,
    message: str,
) -> PostHocVerificationCheck:
    return PostHocVerificationCheck(code=code, status=status, message=message)


def _period_check(
    item: EvidenceItem,
    *,
    source_record: Mapping[str, Any] | None,
) -> PostHocVerificationCheck:
    raw_start = item.metadata.get("period_start_date")
    raw_end = item.metadata.get("period_end_date")
    has_start = "period_start_date" in item.metadata
    has_end = "period_end_date" in item.metadata
    if not has_start and not has_end:
        temporal_scope = (
            item.quantity.temporal_scope if item.quantity is not None else None
        ) or item.metadata.get("period")
        temporal_source_field = item.metadata.get("temporal_source_field")
        if (
            temporal_scope not in (None, "")
            and isinstance(temporal_source_field, str)
            and temporal_source_field
        ):
            if source_record is None:
                return _check(
                    "TEMPORAL_SOURCE_RECORD_MISSING",
                    "unverifiable",
                    "The captured temporal scope has no bound source record.",
                )
            raw_source_date = source_record.get(temporal_source_field)
            if raw_source_date in (None, ""):
                return _check(
                    "TEMPORAL_SOURCE_FIELD_MISSING",
                    "failed",
                    "The bound source record has no canonical temporal field.",
                )
            temporal_matches = str(temporal_scope) == str(raw_source_date)[:10]
            return _check(
                "TEMPORAL_SCOPE_RECOMPUTED"
                if temporal_matches
                else "TEMPORAL_SCOPE_MISMATCH",
                "passed" if temporal_matches else "failed",
                "The temporal scope matches the bound source record."
                if temporal_matches
                else "The temporal scope does not match the bound source record.",
            )
        if temporal_scope not in (None, ""):
            return _check(
                "TEMPORAL_SCOPE_CAPTURED",
                "passed",
                "The canonical quantity retains its generation-time period scope.",
            )
        return _check(
            "PERIOD_NOT_APPLICABLE",
            "not_applicable",
            "The captured evidence has no explicit date range.",
        )
    if not has_start or not has_end:
        return _check(
            "PERIOD_RANGE_INCOMPLETE",
            "failed",
            "Both period endpoint declarations are required; null means unbounded.",
        )
    try:
        start = date.fromisoformat(raw_start) if raw_start is not None else None
        end = date.fromisoformat(raw_end) if raw_end is not None else None
    except (TypeError, ValueError):
        return _check(
            "PERIOD_RANGE_INVALID",
            "failed",
            "The generation-time period is not a valid ISO date range.",
        )
    if start is not None and end is not None and start > end:
        return _check(
            "PERIOD_RANGE_INVALID",
            "failed",
            "The generation-time period starts after it ends.",
        )
    if source_record is not None:
        raw_date = next(
            (
                source_record.get(key)
                for key in ("transaction_date", "date", "occurred_at")
                if source_record.get(key) not in (None, "")
            ),
            None,
        )
        if isinstance(raw_date, str):
            try:
                record_date = date.fromisoformat(raw_date[:10])
            except ValueError:
                return _check(
                    "SOURCE_RECORD_DATE_INVALID",
                    "failed",
                    "The bound source record has an invalid date.",
                )
            if (start is not None and record_date < start) or (
                end is not None and record_date > end
            ):
                return _check(
                    "SOURCE_RECORD_OUTSIDE_PERIOD",
                    "failed",
                    "The bound source record falls outside the captured period.",
                )
    return _check(
        "PERIOD_RANGE_VALID",
        "passed",
        "The declared period bounds are ordered and consistent with the source.",
    )


def _raw_fields_check(
    item: EvidenceItem,
    *,
    source_record: Mapping[str, Any] | None,
) -> PostHocVerificationCheck:
    raw_fields = item.metadata.get("raw_fields")
    if raw_fields in (None, "", [], {}):
        return _check(
            "RAW_FIELDS_NOT_APPLICABLE",
            "not_applicable",
            "No separate raw-field projection was captured.",
        )
    try:
        raw_fields_json = canonical_json_bytes(raw_fields)
    except (TypeError, ValueError):
        return _check(
            "RAW_FIELDS_INVALID",
            "failed",
            "The generation-time raw fields are not canonical JSON.",
        )
    if item.metadata.get("raw_fields_binding") == "source_record":
        if source_record is None:
            return _check(
                "RAW_FIELDS_SOURCE_MISSING",
                "unverifiable",
                "The raw-field projection has no bound canonical source record.",
            )
        source_record_matches = raw_fields_json == canonical_json_bytes(source_record)
        return _check(
            "RAW_FIELDS_RECOMPUTED" if source_record_matches else "RAW_FIELDS_MISMATCH",
            "passed" if source_record_matches else "failed",
            "The raw fields exactly match the bound canonical source record."
            if source_record_matches
            else "The raw fields differ from the bound canonical source record.",
        )
    return _check(
        "RAW_FIELDS_CAPTURED",
        "passed",
        "The generation-time raw-field projection is deterministic JSON.",
    )


def _count_source_check(
    item: EvidenceItem,
    *,
    snapshot: ToolResultSnapshot | None,
) -> PostHocVerificationCheck:
    locator = str(item.metadata.get("count_source_locator") or "").strip()
    if not locator:
        return _check(
            "COUNT_SOURCE_NOT_APPLICABLE",
            "not_applicable",
            "This evidence does not declare a count source frontier.",
        )
    if snapshot is None:
        return _check(
            "COUNT_SOURCE_SNAPSHOT_MISSING",
            "unverifiable",
            "The count source frontier has no generation-time tool snapshot.",
        )
    try:
        raw_values, _source_record = resolve_source_locator(
            snapshot.canonical_payload,
            locator,
        )
        source_payload = snapshot.canonical_payload
        if source_locator := item.metadata.get("source_result_locator"):
            source_payload = resolve_source_locator(source_payload, source_locator)[0]
    except (IndexError, KeyError, TypeError):
        return _check(
            "COUNT_SOURCE_UNRESOLVED",
            "failed",
            "The count source frontier cannot be resolved from the tool snapshot.",
        )
    if not isinstance(raw_values, list | tuple):
        return _check(
            "COUNT_SOURCE_INVALID",
            "failed",
            "The count source frontier is not an ordered record-key collection.",
        )
    expected_revision = str(item.metadata.get("source_revision") or "").strip()
    if expected_revision:
        frontier = source_payload.get("match_frontier")
        frontier_revision = (
            str(frontier.get("source_revision") or "").strip()
            if isinstance(frontier, Mapping)
            else ""
        )
        result_revision = str(source_payload.get("source_revision") or "").strip()
        if (
            not result_revision
            or expected_revision != result_revision
            or frontier_revision != result_revision
        ):
            return _check(
                "COUNT_SOURCE_REVISION_MISMATCH",
                "failed",
                (
                    "The count evidence, result, and complete frontier do not share "
                    "one source revision."
                ),
            )
    identity_field = str(item.metadata.get("count_source_identity") or "").strip()
    source_filter = item.metadata.get("count_source_filter", {})
    if not isinstance(source_filter, Mapping) or any(
        not isinstance(path, str)
        or not path
        or not isinstance(accepted, list | tuple)
        or not accepted
        or any(not isinstance(state, str) for state in accepted)
        for path, accepted in source_filter.items()
    ):
        return _check(
            "COUNT_SOURCE_INVALID_FILTER",
            "failed",
            "The count source filter must map source fields to accepted states.",
        )
    normalized_keys: list[str] = []
    aggregation = str(
        item.metadata.get("count_source_aggregation") or "records"
    ).strip()
    if aggregation == "positions":
        bounds = item.metadata.get("count_source_range")
        if (
            not isinstance(bounds, list | tuple)
            or len(bounds) != 2
            or any(type(value) is not int for value in bounds)
            or not 0 <= bounds[0] <= bounds[1] <= len(raw_values)
            or source_filter
            or identity_field
        ):
            return _check(
                "COUNT_SOURCE_INVALID_RANGE",
                "failed",
                "The ordered-position interval is invalid.",
            )
        expected = item.quantity.decimal_value if item.quantity else None
        matches = expected == Decimal(bounds[1] - bounds[0])
        return _check(
            "COUNT_SOURCE_RECOMPUTED" if matches else "COUNT_SOURCE_MISMATCH",
            "passed" if matches else "failed",
            "The ordered count resolves its interval in the complete shared frontier.",
        )
    for value in raw_values:
        selected = True
        for path, accepted in source_filter.items():
            try:
                state, _ = resolve_source_locator(value, path)
            except (IndexError, KeyError, TypeError):
                state = None
            if state not in accepted:
                selected = False
                break
        if not selected:
            continue
        if isinstance(value, Mapping):
            identity = (
                value.get(identity_field)
                if identity_field
                else source_record_identifier(value)
            )
            normalized_keys.append(
                "" if identity in (None, "") else str(identity).strip()
            )
        else:
            normalized_keys.append(str(value).strip())
    aggregation = str(
        item.metadata.get("count_source_aggregation") or "records"
    ).strip()
    if any(not value for value in normalized_keys):
        return _check(
            "COUNT_SOURCE_INVALID_KEYS",
            "failed",
            "The count source frontier contains an empty value.",
        )
    if aggregation == "distinct":
        recomputed = Decimal(len(set(normalized_keys)))
    else:
        if len(set(normalized_keys)) != len(normalized_keys):
            return _check(
                "COUNT_SOURCE_DUPLICATE_KEYS",
                "failed",
                "The count source frontier contains duplicate record keys.",
            )
        recomputed = Decimal(len(normalized_keys))
    expected = item.quantity.decimal_value if item.quantity is not None else None
    matches = expected == recomputed
    return _check(
        "COUNT_SOURCE_RECOMPUTED" if matches else "COUNT_SOURCE_MISMATCH",
        "passed" if matches else "failed",
        "The cited count was recomputed from the complete record-key frontier."
        if matches
        else "The cited count differs from the complete record-key frontier.",
    )


def _scope_check(
    item: EvidenceItem,
    *,
    snapshot: ToolResultSnapshot | None,
    resolved_source: ResolvedSourceLocator | None,
) -> PostHocVerificationCheck:
    scope_kind = str(item.metadata.get("scope_kind") or "").strip()
    if not scope_kind:
        return _check(
            "SCOPE_RECOMPUTE_NOT_APPLICABLE",
            "not_applicable",
            "This evidence does not declare a recomputable query scope.",
        )
    if snapshot is None:
        return _check(
            "SCOPE_SOURCE_SNAPSHOT_MISSING",
            "unverifiable",
            "The query scope has no generation-time tool snapshot.",
        )
    stored_scope = item.metadata.get("scope_payload")
    if not isinstance(stored_scope, Mapping):
        return _check(
            "SCOPE_PAYLOAD_MISSING",
            "failed",
            "The query scope payload is incomplete.",
        )
    try:
        stored_scope_payload = canonical_scope_payload(stored_scope)
    except (TypeError, ValueError):
        return _check(
            "SCOPE_PAYLOAD_INVALID",
            "failed",
            "The query scope is not canonical JSON.",
        )
    field_parent = resolved_source.field_parent if resolved_source is not None else None
    source_scope_owner: Mapping[str, Any] | None = None
    # A formula result may be virtual; its explicit source-result identity
    # still locates the immutable owner of the query scope.
    source_scope_locator = str(
        item.metadata.get("source_scope_locator")
        or (
            item.metadata.get("source_result_locator")
            if resolved_source is None and item.kind == "calculation"
            else ""
        )
        or ""
    ).strip()
    if source_scope_locator:
        try:
            located_scope = resolve_source_locator_context(
                snapshot.canonical_payload,
                source_scope_locator,
            ).value
        except (IndexError, KeyError, TypeError):
            located_scope = None
        source_scope_owner = (
            located_scope if isinstance(located_scope, Mapping) else None
        )
        source_scope = (
            (
                source_scope_owner.get("scope_payload")
                or source_scope_owner.get("query_scope")
                or source_scope_owner.get("derived_scope")
            )
            if source_scope_owner is not None
            else None
        )
    elif scope_kind == "formula_derivation" and field_parent is not None:
        source_scope = field_parent.get("derived_scope")
        source_scope_owner = field_parent
    else:
        nested_observation = (
            field_parent.get("observation")
            if field_parent is not None
            and isinstance(field_parent.get("observation"), Mapping)
            else None
        )
        if nested_observation is not None and isinstance(
            nested_observation.get("scope_payload"), Mapping
        ):
            source_scope = nested_observation.get("scope_payload")
            source_scope_owner = nested_observation
        elif resolved_source is not None and resolved_source.scope_record is not None:
            source_scope_owner = resolved_source.scope_record
            source_scope = (
                source_scope_owner.get("scope_payload")
                or source_scope_owner.get("query_scope")
                or source_scope_owner.get("derived_scope")
            )
        else:
            source_scope = snapshot.canonical_payload.get("query_scope")
            source_scope_owner = (
                source_scope if isinstance(source_scope, Mapping) else None
            )

    if not isinstance(source_scope, Mapping):
        return _check(
            "SCOPE_PAYLOAD_MISSING",
            "failed",
            "The query scope payload is incomplete.",
        )
    try:
        source_scope_payload = canonical_scope_payload(source_scope)
    except (TypeError, ValueError):
        return _check(
            "SCOPE_PAYLOAD_INVALID",
            "failed",
            "The query scope is not canonical JSON.",
        )
    query_entity_scope = str(
        source_scope_payload.get("entity_scope")
        or (
            f"ledger:{source_scope_payload['ledger_id']}"
            if source_scope_payload.get("ledger_id") not in (None, "")
            else ""
        )
    )
    snapshot_ledger_scope = (
        f"ledger:{snapshot.ledger_id}" if snapshot.ledger_id is not None else ""
    )
    ledger_scope_matches = (
        not snapshot_ledger_scope
        or snapshot_ledger_scope == query_entity_scope
        or (
            scope_kind == "formula_derivation"
            and is_ledger_independent_formula_scope(source_scope_payload)
        )
    )
    scope_matches = (
        stored_scope_payload == source_scope_payload and ledger_scope_matches
    )
    code_prefix = "OBLIGATION" if scope_kind == "obligation_query" else "QUERY"
    return _check(
        f"{code_prefix}_SCOPE_RECOMPUTED"
        if scope_matches
        else f"{code_prefix}_SCOPE_MISMATCH",
        "passed" if scope_matches else "failed",
        "The complete query scope and ledger identity match the source snapshot."
        if scope_matches
        else "The query scope or ledger identity is inconsistent with its snapshot.",
    )


def _issue_applies_to_evidence(
    issue: AttributionIssue,
    *,
    item: EvidenceItem,
    claim_ids: set[str],
) -> bool:
    if issue.severity != "error":
        return False
    if issue.evidence_id == item.evidence_id:
        return True
    if issue.claim_id is not None and issue.claim_id in claim_ids:
        return True
    return issue.span_id is not None and issue.span_id in item.source_span_ids


def _source_checks(
    *,
    item: EvidenceItem,
    snapshot: ToolResultSnapshot | None,
    expected_session_id: str,
    sources_by_id: Mapping[str, Any],
    spans_by_id: Mapping[str, Any],
) -> tuple[list[PostHocVerificationCheck], ResolvedSourceLocator | None]:
    if snapshot is None:
        return [
            _check(
                "TOOL_RESULT_SNAPSHOT_MISSING",
                "unverifiable",
                "No generation-time tool result proof was retained for this call.",
            )
        ], None

    checks: list[PostHocVerificationCheck] = []
    identity_matches = (
        snapshot.interaction_id == item.origin_run_id
        and snapshot.run_id == item.origin_run_id
        and snapshot.session_id == expected_session_id
        and snapshot.call_id == item.origin_call_id
        and snapshot.tool_name == item.tool_name
    )
    checks.append(
        _check(
            "TOOL_CALL_IDENTITY_BOUND"
            if identity_matches
            else "TOOL_CALL_IDENTITY_MISMATCH",
            "passed" if identity_matches else "failed",
            "The proof is strongly bound to the originating run, call, and tool."
            if identity_matches
            else "The proof identity does not match the originating tool call.",
        )
    )

    source_spans = [
        span
        for span_id in item.source_span_ids
        if isinstance(
            (span := spans_by_id.get(span_id)),
            (StructuredEvidenceSpan, TextEvidenceSpan),
        )
    ]
    source_hashes = {
        source.content_hash
        for span in source_spans
        if (source := sources_by_id.get(span.source_id)) is not None
    }
    hash_matches = source_hashes == {snapshot.payload_hash}
    checks.append(
        _check(
            "SOURCE_PAYLOAD_HASH_BOUND"
            if hash_matches
            else "SOURCE_PAYLOAD_HASH_MISMATCH",
            "passed" if hash_matches else "failed",
            "The citation source hash matches the canonical tool result payload."
            if hash_matches
            else "The citation source hash does not match its tool result proof.",
        )
    )

    span = source_spans[0] if source_spans else None
    if span is None:
        checks.append(
            _check(
                "STRUCTURED_SOURCE_SPAN_MISSING",
                "failed",
                "Evidence has no source span.",
            )
        )
        return checks, None
    if isinstance(span, TextEvidenceSpan):
        input_kind = str(item.metadata.get("input_kind") or "").strip()
        text_locator = str(item.metadata.get("source_text_locator") or "").strip()
        try:
            text_context = resolve_source_locator_context(
                snapshot.canonical_payload,
                text_locator,
            )
        except (IndexError, KeyError, TypeError):
            text_context = None
        source_text = text_context.value if text_context is not None else None
        text_hash = (
            hashlib.sha256(source_text.encode("utf-8")).hexdigest()
            if isinstance(source_text, str)
            else None
        )
        encoded_text = (
            source_text.encode("utf-8") if isinstance(source_text, str) else b""
        )
        try:
            source_quote = encoded_text[span.start_byte : span.end_byte].decode("utf-8")
        except UnicodeDecodeError:
            source_quote = None
        text_matches = (
            bool(input_kind)
            and snapshot.canonical_payload.get("kind") == input_kind
            and text_context is not None
            and isinstance(text_context.field_parent, Mapping)
            and text_context.field_parent.get("text_sha256") == text_hash
            and item.metadata.get("source_text_hash") == text_hash
            and item.source_revision == f"sha256:{text_hash}"
            and span.source_revision == item.source_revision
            and source_quote == span.quote
            and hashlib.sha256(span.quote.encode("utf-8")).hexdigest()
            == span.quote_hash
        )
        check_prefix = (
            "USER_QUERY_TEXT" if input_kind == "user_query" else "RETRIEVED_TEXT"
        )
        checks.append(
            _check(
                f"{check_prefix}_BOUND" if text_matches else f"{check_prefix}_MISMATCH",
                "passed" if text_matches else "failed",
                "The text value is bound to its immutable UTF-8 source span."
                if text_matches
                else "The text proof does not reproduce its source span.",
            )
        )
        locator = item.locator
    else:
        locator = span.locator
    expected_record_key = (
        (span.record_key if isinstance(span, StructuredEvidenceSpan) else None)
        or item.metadata.get("source_record_key")
        or item.metadata.get("transaction_id")
    )
    try:
        resolved_source = resolve_source_locator_context(
            snapshot.canonical_payload,
            locator,
            record_key=expected_record_key,
        )
    except (IndexError, KeyError, TypeError):
        if item.kind == "calculation":
            checks.append(
                _check(
                    "DERIVED_LOCATOR_NOT_MATERIALIZED",
                    "not_applicable",
                    "The derived value is verified through its stored derivation.",
                )
            )
            return checks, None
        if item.kind == "observation":
            checks.append(
                _check(
                    "DERIVATION_PROOF_MISSING",
                    "unverifiable",
                    (
                        "The derived value has neither a materialized source "
                        "field nor a stored derivation."
                    ),
                )
            )
            return checks, None
        checks.append(
            _check(
                "SOURCE_LOCATOR_UNRESOLVED",
                "failed",
                "The stored locator cannot be resolved in the canonical tool result.",
            )
        )
        return checks, None

    raw_value = resolved_source.value
    field_parent = resolved_source.field_parent
    source_record = resolved_source.source_record
    value_matches = source_value_matches(raw_value, item)
    value_code = "QUANTITY" if item.quantity is not None else "VALUE"
    checks.append(
        _check(
            f"SOURCE_{value_code}_RECOMPUTED"
            if value_matches
            else f"SOURCE_{value_code}_MISMATCH",
            "passed" if value_matches else "failed",
            "The canonical source value was reproduced from the stored source field."
            if value_matches
            else "The stored source field does not reproduce the cited value.",
        )
    )

    expected_currency = item.quantity.currency if item.quantity is not None else None
    if expected_currency is not None:
        currency_locator = item.metadata.get("source_currency_locator")
        if currency_locator:
            try:
                raw_currency = resolve_source_locator(
                    snapshot.canonical_payload, currency_locator
                )[0]
            except (IndexError, KeyError, TypeError):
                raw_currency = None
            if raw_currency in (None, ""):
                checks.append(
                    _check(
                        "SOURCE_CURRENCY_UNRESOLVED",
                        "failed",
                        "The declared currency field is absent from the stored source.",
                    )
                )
        else:
            raw_currency = (
                field_parent.get("currency")
                if field_parent is not None
                else snapshot.canonical_payload.get("currency")
            )
            if raw_currency in (None, ""):
                raw_currency = snapshot.canonical_payload.get("currency")
        if (
            not currency_locator
            and raw_currency in (None, "")
            and isinstance(raw_value, str)
        ):
            visible_quantities = parse_visible_quantities(raw_value)
            if len(visible_quantities) == 1:
                raw_currency = normalize_visible_unit(visible_quantities[0].unit)
        if raw_currency not in (None, ""):
            currency_matches = str(raw_currency).upper() == expected_currency
            checks.append(
                _check(
                    "SOURCE_CURRENCY_BOUND"
                    if currency_matches
                    else "SOURCE_CURRENCY_MISMATCH",
                    "passed" if currency_matches else "failed",
                    "The source currency matches the canonical quantity."
                    if currency_matches
                    else "The source currency does not match the cited quantity.",
                )
            )

    if expected_record_key not in (None, ""):
        actual_record_key = (
            source_record_identifier(source_record)
            if source_record is not None
            else None
        )
        key_matches = actual_record_key == str(expected_record_key)
        checks.append(
            _check(
                "SOURCE_RECORD_KEY_BOUND"
                if key_matches
                else "SOURCE_RECORD_KEY_MISMATCH",
                "passed" if key_matches else "failed",
                "The source field is bound to the expected source entity."
                if key_matches
                else ("The source field is not bound to the expected source entity."),
            )
        )
    return checks, resolved_source


def _status_from_checks(
    checks: Sequence[PostHocVerificationCheck],
) -> Literal["passed", "failed", "unverifiable"]:
    if any(check.status == "failed" for check in checks):
        return "failed"
    if any(check.status == "unverifiable" for check in checks):
        return "unverifiable"
    return "passed"


def verify_answer_snapshot(
    answer: AttributedAnswer,
    *,
    interaction_id: str,
    source_snapshots: Sequence[ToolResultSnapshot] = (),
    stored_graph_hash: str | None = None,
) -> PostHocVerificationResult:
    """Verify every cited evidence value against immutable generation-time state.

    Terminal citation groups are a presentation construct. Evidence rendered
    in tables and other structured blocks can have value mentions
    without a terminal citation marker, so verification coverage is derived
    from edge bindings as well as citation groups.

    A persistence reader may project an older graph schema. Its original digest
    continues to identify the stored input; the projection digest also enters
    the verification receipt. The store checks the original identity on save.
    """

    graph = answer.attribution
    input_graph_hash = stored_graph_hash or graph.graph_hash
    if interaction_id != graph.run_id:
        raise ValueError("post-hoc interaction_id must match attribution run_id")
    report = validate_attribution(document=answer.document, attribution=graph)
    evidence_dependencies = EvidenceDependencies(graph.evidence, graph.formulas)
    evidence_by_id = evidence_dependencies.evidence
    edge_by_id = {edge.edge_id: edge for edge in graph.edges}
    sources_by_id = {source.source_id: source for source in graph.sources}
    spans_by_id = {span.span_id: span for span in graph.evidence_spans}
    formulas_by_output = evidence_dependencies.formulas
    formula_output_ids = set(formulas_by_output)
    snapshots_by_ref: dict[ToolResultProofRef, ToolResultSnapshot] = {}
    duplicate_snapshot_refs: set[ToolResultProofRef] = set()
    for snapshot in source_snapshots:
        ref = ToolResultProofRef.from_snapshot(snapshot)
        if ref in snapshots_by_ref:
            duplicate_snapshot_refs.add(ref)
        snapshots_by_ref[ref] = snapshot

    citation_evidence: dict[str, tuple[str, ...]] = {}
    presented_evidence_ids: dict[str, None] = {}
    claims_by_evidence: dict[str, set[str]] = {}
    for edge in graph.edges:
        for binding in edge.bindings:
            claims_by_evidence.setdefault(binding.evidence_id, set()).add(edge.claim_id)
            item = evidence_by_id.get(binding.evidence_id)
            if item is not None and binding.value_mention_ids:
                presented_evidence_ids[binding.evidence_id] = None
    for group in graph.citation_groups:
        ids = tuple(
            dict.fromkeys(
                binding.evidence_id
                for edge_id in group.edge_ids
                if (edge := edge_by_id.get(edge_id)) is not None
                for binding in edge.bindings
                if (item := evidence_by_id.get(binding.evidence_id)) is not None
            )
        )
        citation_evidence[group.citation_group_id] = ids
        for evidence_id in ids:
            presented_evidence_ids[evidence_id] = None
    result_cache: dict[
        str, tuple[str, tuple[str, ...], tuple[PostHocVerificationCheck, ...]]
    ] = {}

    def verify_one(evidence_id):
        item = evidence_by_id[evidence_id]
        claim_ids = claims_by_evidence.get(evidence_id, set())
        applicable_issues = tuple(
            issue
            for issue in report.issues
            if _issue_applies_to_evidence(issue, item=item, claim_ids=claim_ids)
        )
        checks: list[PostHocVerificationCheck] = [
            _check(
                "ATTRIBUTION_INTEGRITY_VALID"
                if not applicable_issues
                else "ATTRIBUTION_INTEGRITY_FAILED",
                "passed" if not applicable_issues else "failed",
                (
                    "The immutable document and attribution graph are internally "
                    "consistent."
                )
                if not applicable_issues
                else "The immutable attribution graph contains a blocking error.",
            )
        ]
        proof_ref = ToolResultProofRef.from_evidence(item)
        requires_tool_result_proof = _requires_tool_result_proof(
            item,
            formula_output_ids=formula_output_ids,
        )
        if not requires_tool_result_proof:
            checks.append(
                _check(
                    "FORMULA_OUTPUT_SOURCE_PROOF_NOT_APPLICABLE",
                    "not_applicable",
                    (
                        "The compiler-derived output is verified by its stored "
                        "Decimal formula and generation-proven input proofs."
                    ),
                )
            )
            resolved_source = None
            source_snapshot = None
        elif proof_ref in duplicate_snapshot_refs:
            checks.append(
                _check(
                    "DUPLICATE_TOOL_CALL_PROOF",
                    "failed",
                    (
                        "Multiple tool result proofs claim the same provider call "
                        "identity."
                    ),
                )
            )
            resolved_source = None
            source_snapshot = None
        else:
            source_snapshot = snapshots_by_ref.get(proof_ref)
            source_checks, resolved_source = _source_checks(
                item=item,
                snapshot=source_snapshot,
                expected_session_id=graph.session_id,
                sources_by_id=sources_by_id,
                spans_by_id=spans_by_id,
            )
            checks.extend(source_checks)
        field_parent = (
            resolved_source.field_parent if resolved_source is not None else None
        )
        source_record = (
            resolved_source.source_record if resolved_source is not None else None
        )
        checks.extend(
            (
                _raw_fields_check(item, source_record=source_record),
                _count_source_check(item, snapshot=source_snapshot),
                _period_check(
                    item,
                    source_record=(
                        source_record if source_record is not None else field_parent
                    ),
                ),
                _scope_check(
                    item,
                    snapshot=source_snapshot,
                    resolved_source=resolved_source,
                ),
            )
        )

        formula = formulas_by_output.get(evidence_id)
        if formula is not None:
            dependency_results = [
                result_cache[input_id] for input_id in formula.input_evidence_ids
            ]
            dependency_statuses = [result[0] for result in dependency_results]
            if "failed" in dependency_statuses:
                checks.append(
                    _check(
                        "FORMULA_INPUT_PROOF_FAILED",
                        "failed",
                        "At least one stored formula input failed source verification.",
                    )
                )
            elif "unverifiable" in dependency_statuses:
                checks.append(
                    _check(
                        "FORMULA_INPUT_PROOF_MISSING",
                        "unverifiable",
                        (
                            "At least one stored formula input lacks a "
                            "generation-time proof."
                        ),
                    )
                )
            else:
                checks.append(
                    _check(
                        "FORMULA_INPUTS_VERIFIED",
                        "passed",
                        ("Every formula input was verified against its source proof."),
                    )
                )
        elif item.kind == "calculation":
            checks.append(
                _check(
                    "FORMULA_RECORD_MISSING",
                    "failed",
                    "Calculation evidence has no deterministic formula record.",
                )
            )

        reasons = tuple(
            dict.fromkeys(
                [issue.code for issue in applicable_issues]
                + [
                    check.code
                    for check in checks
                    if check.status in {"failed", "unverifiable"}
                ]
            )
        )
        status = _status_from_checks(checks)
        result = status, reasons, tuple(checks)
        result_cache[evidence_id] = result
        return result

    # Traverse the cited dependency closure once, without Python recursion.
    dependencies = {}
    pending = list(presented_evidence_ids)
    while pending:
        evidence_id = pending.pop()
        if evidence_id in dependencies:
            continue
        inputs = tuple(evidence_dependencies.inputs(evidence_id))
        dependencies[evidence_id] = inputs
        pending.extend(inputs)
    order = TopologicalSorter(dependencies)
    # Structural validation owns the cycle diagnosis. The sorter still yields
    # independent nodes; blocked dependencies remain failed.
    with suppress(CycleError):
        order.prepare()
    while order.is_active():
        ready = order.get_ready()
        for evidence_id in ready:
            verify_one(evidence_id)
        order.done(*ready)
    for evidence_id in dependencies.keys() - result_cache.keys():
        result_cache[evidence_id] = (
            "failed",
            ("FORMULA_DEPENDENCY_CYCLE",),
            (
                _check(
                    "FORMULA_DEPENDENCY_CYCLE",
                    "failed",
                    "Formula depends on a cyclic dependency graph.",
                ),
            ),
        )

    evidence_results: list[PostHocEvidenceVerification] = []
    result_by_evidence_id: dict[str, PostHocEvidenceVerification] = {}
    for evidence_id in presented_evidence_ids:
        item = evidence_by_id[evidence_id]
        claim_ids = claims_by_evidence.get(evidence_id, set())
        status, reason_codes, checks = result_cache[evidence_id]
        result = PostHocEvidenceVerification(
            evidence_id=evidence_id,
            claim_ids=tuple(sorted(claim_ids)),
            generated_confidence=item.confidence,
            verified_confidence=(
                1.0 if status == "passed" else 0.0 if status == "failed" else None
            ),
            status=status,
            reason_codes=reason_codes,
            checks=checks,
        )
        evidence_results.append(result)
        result_by_evidence_id[evidence_id] = result

    citation_results: list[PostHocCitationVerification] = []
    for group in graph.citation_groups:
        evidence_ids = citation_evidence[group.citation_group_id]
        items = [result_by_evidence_id[evidence_id] for evidence_id in evidence_ids]
        if not items:
            citation_results.append(
                PostHocCitationVerification(
                    citation_group_id=group.citation_group_id,
                    evidence_ids=(),
                    status="not_applicable",
                    reason_codes=(),
                )
            )
            continue
        status: VerificationStatus = (
            "failed"
            if any(item.status == "failed" for item in items)
            else "unverifiable"
            if any(item.status == "unverifiable" for item in items)
            else "passed"
        )
        citation_results.append(
            PostHocCitationVerification(
                citation_group_id=group.citation_group_id,
                evidence_ids=evidence_ids,
                generated_confidence=_minimum_complete_confidence(
                    [item.generated_confidence for item in items]
                ),
                verified_confidence=(
                    1.0 if status == "passed" else 0.0 if status == "failed" else None
                ),
                status=status,
                reason_codes=tuple(
                    dict.fromkeys(code for item in items for code in item.reason_codes)
                ),
            )
        )

    applicable_citations = [
        item for item in citation_results if item.status != "not_applicable"
    ]
    if not evidence_results:
        overall_status: VerificationStatus = "not_applicable"
        verified_confidence = None
        generated_confidence = None
    else:
        overall_status = (
            "failed"
            if any(item.status == "failed" for item in evidence_results)
            else "unverifiable"
            if any(item.status == "unverifiable" for item in evidence_results)
            else "passed"
        )
        verified_confidence = (
            1.0
            if overall_status == "passed"
            else 0.0
            if overall_status == "failed"
            else None
        )
        generated_confidence = _minimum_complete_confidence(
            [item.generated_confidence for item in evidence_results]
        )

    required_proof_refs = {
        ToolResultProofRef.from_evidence(evidence_by_id[evidence_id])
        for evidence_id in result_cache
        if _requires_tool_result_proof(
            evidence_by_id[evidence_id],
            formula_output_ids=formula_output_ids,
        )
    }
    proof_inputs = [
        {
            "snapshot_id": snapshot.snapshot_id,
            "run_id": snapshot.run_id,
            "call_id": snapshot.call_id,
            "tool_name": snapshot.tool_name,
            "arguments_hash": snapshot.arguments_hash,
            "payload_hash": snapshot.payload_hash,
        }
        for snapshot in sorted(source_snapshots, key=lambda value: value.snapshot_id)
        if ToolResultProofRef.from_snapshot(snapshot) in required_proof_refs
    ]
    input_digest = _canonical_digest(
        {
            "algorithm_version": POSTHOC_ALGORITHM_VERSION,
            "document_digest": answer.document.digest,
            "graph_hash": input_graph_hash,
            **(
                {"projection_graph_hash": graph.graph_hash}
                if input_graph_hash != graph.graph_hash
                else {}
            ),
            "source_proofs": proof_inputs,
        }
    )
    verification_digest = _canonical_digest(
        {"interaction_id": interaction_id, "input_digest": input_digest}
    )
    return PostHocVerificationResult(
        verification_id=f"phv_{verification_digest[:40]}",
        interaction_id=interaction_id,
        graph_id=graph.graph_id,
        graph_hash=input_graph_hash,
        projection_graph_hash=(
            graph.graph_hash if input_graph_hash != graph.graph_hash else None
        ),
        run_id=graph.run_id,
        session_id=graph.session_id,
        document_id=graph.document_id,
        document_revision=graph.revision,
        algorithm_version=POSTHOC_ALGORITHM_VERSION,
        input_digest=input_digest,
        status=overall_status,
        generated_confidence=generated_confidence,
        verified_confidence=verified_confidence,
        checked_citation_count=len(applicable_citations),
        checked_numeric_evidence_count=sum(
            evidence_by_id[item.evidence_id].quantity is not None
            for item in evidence_results
        ),
        citations=tuple(citation_results),
        evidence=tuple(evidence_results),
    )


__all__ = [
    "POSTHOC_ALGORITHM_VERSION",
    "PostHocCitationVerification",
    "PostHocEvidenceVerification",
    "PostHocVerificationCheck",
    "PostHocVerificationRecord",
    "PostHocVerificationResult",
    "required_tool_result_proof_refs",
    "verify_answer_snapshot",
]
