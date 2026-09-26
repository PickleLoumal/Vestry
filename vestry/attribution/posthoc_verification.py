"""Deterministic verification of cited numbers against generation-time proofs."""

from __future__ import annotations

from vestry.attribution.quantity_parser import parse_visible_quantities, normalize_visible_unit

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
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
from vestry.attribution.formula_constants import normalize_typed_formula_constant
from vestry.attribution.scope import (
    canonical_scope_payload,
    is_ledger_independent_formula_scope,
    scope_fingerprint,
)
from vestry.attribution.source_locator import (
    ResolvedSourceLocator,
    resolve_source_locator,
    resolve_source_locator_context,
    source_record_identifier,
)
from vestry.attribution.source_snapshot import ToolResultProofRef, ToolResultSnapshot
from vestry.attribution.validation import validate_attribution
from vestry.canonical_json import canonical_json_bytes

POSTHOC_ALGORITHM_VERSION = "snapshot-source-v17"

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
    if raw_start in (None, "") and raw_end in (None, ""):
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
    if not isinstance(raw_start, str) or not isinstance(raw_end, str):
        return _check(
            "PERIOD_RANGE_INCOMPLETE",
            "failed",
            "Both generation-time period boundaries are required.",
        )
    try:
        start = date.fromisoformat(raw_start)
        end = date.fromisoformat(raw_end)
    except ValueError:
        return _check(
            "PERIOD_RANGE_INVALID",
            "failed",
            "The generation-time period is not a valid ISO date range.",
        )
    if start > end:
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
            if not start <= record_date <= end:
                return _check(
                    "SOURCE_RECORD_OUTSIDE_PERIOD",
                    "failed",
                    "The bound source record falls outside the captured period.",
                )
    return _check(
        "PERIOD_RANGE_VALID",
        "passed",
        "The captured period is complete, ordered, and consistent.",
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
        frontier = snapshot.canonical_payload.get("match_frontier")
        frontier_revision = (
            str(frontier.get("source_revision") or "").strip()
            if isinstance(frontier, Mapping)
            else ""
        )
        result_revision = str(
            snapshot.canonical_payload.get("source_revision") or ""
        ).strip()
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
    normalized_keys: list[str] = []
    for value in raw_values:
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
    source_scope_locator = str(item.metadata.get("source_scope_locator") or "").strip()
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
            source_scope_owner.get("scope_payload")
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
            source_scope = source_scope_owner.get("scope_payload")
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
    expected = str(
        (
            source_scope_owner.get("scope_fingerprint")
            if source_scope_owner is not None
            else None
        )
        or source_scope.get("scope_fingerprint")
        or snapshot.canonical_payload.get("scope_fingerprint")
        or ""
    )
    recomputed = (
        scope_fingerprint(source_scope_payload)
        if expected
        else ""
    )
    evidence_fingerprint = str(item.metadata.get("scope_fingerprint") or "")
    record_fingerprint = (
        str(source_scope_owner.get("scope_fingerprint") or "")
        if source_scope_owner is not None
        else ""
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
        stored_scope_payload == source_scope_payload
        and bool(expected)
        and recomputed == expected == evidence_fingerprint
        and (not record_fingerprint or record_fingerprint == expected)
        and ledger_scope_matches
    )
    code_prefix = "OBLIGATION" if scope_kind == "obligation_query" else "QUERY"
    return _check(
        f"{code_prefix}_SCOPE_RECOMPUTED"
        if scope_matches
        else f"{code_prefix}_SCOPE_MISMATCH",
        "passed" if scope_matches else "failed",
        "The query scope, ledger identity, and fingerprint were reproduced "
        "from the snapshot."
        if scope_matches
        else "The query scope, ledger identity, or fingerprint is inconsistent "
        "with its snapshot.",
    )


def _formula_constant_check(
    item: EvidenceItem,
    *,
    source_record: Mapping[str, Any] | None,
) -> PostHocVerificationCheck:
    if item.quantity is None or item.quantity.semantic_role != "formula_constant":
        return _check(
            "FORMULA_CONSTANT_NOT_APPLICABLE",
            "not_applicable",
            "This evidence is not a typed formula constant.",
        )
    provenance = str(item.metadata.get("formula_constant_provenance") or "").strip()
    if not provenance:
        return _check(
            "FORMULA_CONSTANT_PROOF_MISSING",
            "unverifiable",
            "The typed formula constant has no canonical provenance.",
        )
    if source_record is None:
        return _check(
            "FORMULA_CONSTANT_PROOF_MISSING",
            "unverifiable",
            "The typed formula constant has no materialized source record.",
        )
    raw: dict[str, Any] = {
        "value": source_record.get("value"),
        "dimension": item.metadata.get("dimension"),
        "provenance": provenance,
    }
    if provenance == "analysis_horizon":
        raw.update(
            {
                "start_date": item.metadata.get("start_date"),
                "end_date": item.metadata.get("end_date"),
                **{
                    key: item.metadata[key]
                    for key in ("day_count", "month_count")
                    if key in item.metadata
                },
            }
        )
    elif provenance == "unit_conversion":
        raw["conversion"] = item.metadata.get("conversion")
    try:
        _, recomputed = normalize_typed_formula_constant(item.label, raw)
    except ValueError:
        return _check(
            "FORMULA_CONSTANT_RECOMPUTE_FAILED",
            "failed",
            "The typed formula constant does not match its declared provenance.",
        )
    matches = recomputed == item.quantity
    return _check(
        "FORMULA_CONSTANT_RECOMPUTED" if matches else "FORMULA_CONSTANT_MISMATCH",
        "passed" if matches else "failed",
        "The typed formula constant was recomputed from its provenance."
        if matches
        else "The typed formula constant identity differs from its provenance.",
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
    if issue.span_id is not None and issue.span_id in item.source_span_ids:
        return True
    return issue.code in {"DOCUMENT_DIGEST_MISMATCH", "ATTRIBUTION_HASH_MISMATCH"}


def _decimal_from_raw(value: Any) -> Decimal:
    if isinstance(value, bool):
        raise InvalidOperation
    if isinstance(value, Mapping):
        for key in ("amount", "value", "decimal_value"):
            if key in value:
                return _decimal_from_raw(value[key])
        raise InvalidOperation
    try:
        candidate = Decimal(str(value))
    except InvalidOperation:
        if not isinstance(value, str):
            raise
        quantities = parse_visible_quantities(value)
        if len(quantities) != 1:
            raise
        candidate = quantities[0].decimal_value
    if not candidate.is_finite():
        raise InvalidOperation
    return candidate


def _matches_canonical(raw_value: Any, item: EvidenceItem) -> bool:
    if item.literal is not None:
        if isinstance(raw_value, bool):
            candidate = "true" if raw_value else "false"
        else:
            candidate = str(raw_value).strip()
        return candidate == item.literal.lexical_value
    if item.quantity is None:
        if isinstance(raw_value, bool):
            expected = "yes" if raw_value else "no"
        else:
            expected = str(raw_value).strip().casefold()
        return expected == item.display_value.strip().casefold()
    try:
        raw_decimal = _decimal_from_raw(raw_value)
        return raw_decimal == item.quantity.decimal_value
    except (InvalidOperation, TypeError, ValueError):
        return False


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
    metadata_hash = item.metadata.get("source_content_hash")
    hash_matches = (
        source_hashes == {snapshot.payload_hash}
        and metadata_hash == snapshot.payload_hash
    )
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
    try:
        resolved_source = resolve_source_locator_context(
            snapshot.canonical_payload,
            locator,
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
    value_matches = _matches_canonical(raw_value, item)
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
        raw_currency = (
            field_parent.get("currency")
            if field_parent is not None
            else snapshot.canonical_payload.get("currency")
        )
        if raw_currency in (None, ""):
            raw_currency = snapshot.canonical_payload.get("currency")
        if raw_currency in (None, "") and isinstance(raw_value, str):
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

    expected_record_key = (
        (span.record_key if isinstance(span, StructuredEvidenceSpan) else None)
        or item.metadata.get("source_record_key")
        or item.metadata.get("transaction_id")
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
) -> PostHocVerificationResult:
    """Verify every cited evidence value against immutable generation-time state.

    Terminal citation groups are a presentation construct. Evidence rendered
    in tables and other structured blocks can have value mentions
    without a terminal citation marker, so verification coverage is derived
    from edge bindings as well as citation groups.
    """

    graph = answer.attribution
    if interaction_id != graph.run_id:
        raise ValueError("post-hoc interaction_id must match attribution run_id")
    report = validate_attribution(document=answer.document, attribution=graph)
    evidence_by_id = {item.evidence_id: item for item in graph.evidence}
    edge_by_id = {edge.edge_id: edge for edge in graph.edges}
    sources_by_id = {source.source_id: source for source in graph.sources}
    spans_by_id = {span.span_id: span for span in graph.evidence_spans}
    formulas_by_output = {
        formula.output_evidence_id: formula for formula in graph.formulas
    }
    formula_output_ids = set(formulas_by_output)
    snapshots_by_ref: dict[ToolResultProofRef, ToolResultSnapshot] = {}
    duplicate_snapshot_refs: set[ToolResultProofRef] = set()
    for snapshot in source_snapshots:
        ref = ToolResultProofRef.from_snapshot(snapshot)
        if ref in snapshots_by_ref:
            duplicate_snapshot_refs.add(ref)
        snapshots_by_ref[ref] = snapshot

    citation_evidence: dict[str, tuple[str, ...]] = {}
    presented_evidence_ids: list[str] = []
    for edge in graph.edges:
        for binding in edge.bindings:
            item = evidence_by_id.get(binding.evidence_id)
            if (
                item is not None
                and binding.value_mention_ids
                and binding.evidence_id not in presented_evidence_ids
            ):
                presented_evidence_ids.append(binding.evidence_id)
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
            if evidence_id not in presented_evidence_ids:
                presented_evidence_ids.append(evidence_id)
    result_cache: dict[
        str, tuple[str, tuple[str, ...], tuple[PostHocVerificationCheck, ...]]
    ] = {}
    visiting: set[str] = set()

    def verify_evidence(
        evidence_id: str,
    ) -> tuple[str, tuple[str, ...], tuple[PostHocVerificationCheck, ...]]:
        cached = result_cache.get(evidence_id)
        if cached is not None:
            return cached
        if evidence_id in visiting:
            result = (
                "failed",
                ("FORMULA_DEPENDENCY_CYCLE",),
                (
                    _check(
                        "FORMULA_DEPENDENCY_CYCLE",
                        "failed",
                        "Formula dependency cycle detected.",
                    ),
                ),
            )
            result_cache[evidence_id] = result
            return result
        visiting.add(evidence_id)
        item = evidence_by_id[evidence_id]
        claim_ids = {
            edge.claim_id
            for edge in graph.edges
            if any(binding.evidence_id == evidence_id for binding in edge.bindings)
        }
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
                _period_check(item, source_record=field_parent),
                _scope_check(
                    item,
                    snapshot=source_snapshot,
                    resolved_source=resolved_source,
                ),
                _formula_constant_check(item, source_record=field_parent),
            )
        )

        formula = formulas_by_output.get(evidence_id)
        if formula is not None:
            dependency_results = [
                verify_evidence(input_id) for input_id in formula.input_evidence_ids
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
        visiting.remove(evidence_id)
        result = status, reasons, tuple(checks)
        result_cache[evidence_id] = result
        return result

    evidence_results: list[PostHocEvidenceVerification] = []
    result_by_evidence_id: dict[str, PostHocEvidenceVerification] = {}
    for evidence_id in presented_evidence_ids:
        item = evidence_by_id[evidence_id]
        claim_ids = {
            edge.claim_id
            for edge in graph.edges
            if any(binding.evidence_id == evidence_id for binding in edge.bindings)
        }
        status, reason_codes, checks = verify_evidence(evidence_id)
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
            "graph_hash": graph.graph_hash,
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
        graph_hash=graph.graph_hash,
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
