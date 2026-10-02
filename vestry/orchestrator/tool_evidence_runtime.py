"""Runtime attachment of ToolDef-owned evidence contracts."""

from __future__ import annotations

from contextlib import suppress
from decimal import DecimalException
from typing import Any

from vestry.attribution.formula_semantics import evaluate_decimal_expression
from vestry.attribution.scope import canonical_scope_payload, scope_fingerprint
from vestry.attribution.source_locator import resolve_source_locator
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observations_to_evidence,
    source_revision_for_tool_result,
    source_value_matches,
    tool_result_payload_hash,
)
from vestry.logging import get_logger
from vestry.orchestrator.tool_contract import ToolEvidenceSpec

logger = get_logger(__name__)


def attach_tool_evidence(
    tool_name: str,
    payload: dict[str, Any],
    spec: ToolEvidenceSpec,
) -> dict[str, Any]:
    """Attach canonical evidence drafts using a ToolDef-owned specification."""

    enriched = dict(payload)
    # Evidence is owned by ToolDef. Producer-authored drafts are never trusted
    # across live execution or durable replay.
    enriched["evidence"] = []
    if enriched.get("error") is True:
        if spec.default_summary and not enriched.get("summary"):
            enriched["summary"] = spec.default_summary
        enriched["tool_name"] = tool_name
        return enriched
    if spec.extractors:
        observations: list[EvidenceObservation] = []
        for extractor in spec.extractors:
            observations.extend(extractor(enriched))
        health = enriched.get("health")
        health_status = (
            str(health.get("status") or "").strip().lower()
            if isinstance(health, dict)
            else ""
        )
        if health_status in {"partial", "empty", "unavailable"}:
            observations.append(
                EvidenceObservation(
                    source="ledger",
                    kind="context",
                    label="Data availability",
                    display_value=health_status.title(),
                    locator="health.status",
                    scope="user_financial",
                    captured_at=enriched.get("retrieved_at"),
                    metadata={
                        "health_status": health_status,
                        "retrieved_at": enriched.get("retrieved_at"),
                        "source_issues": enriched.get("source_issues") or [],
                    },
                )
            )
        raw_query_scope = enriched.get("query_scope")
        if isinstance(raw_query_scope, dict):
            query_scope_payload = canonical_scope_payload(raw_query_scope)
            query_fingerprint = str(
                raw_query_scope.get("scope_fingerprint") or ""
            ).strip()
            expected_query_fingerprint = scope_fingerprint(
                query_scope_payload,
            )
            if query_fingerprint and query_fingerprint != expected_query_fingerprint:
                raise ValueError(
                    f"Tool '{tool_name}' query scope fingerprint does not "
                    "match its canonical scope"
                )

            raw_result_scope = enriched.get("scope_payload")
            result_fingerprint = str(enriched.get("scope_fingerprint") or "").strip()
            if isinstance(raw_result_scope, dict):
                result_scope_payload = canonical_scope_payload(raw_result_scope)
                expected_result_fingerprint = scope_fingerprint(
                    result_scope_payload,
                )
                if (
                    result_fingerprint
                    and result_fingerprint != expected_result_fingerprint
                ):
                    raise ValueError(
                        f"Tool '{tool_name}' producer scope fingerprint does not "
                        "match its canonical scope"
                    )
                fallback_scope = result_scope_payload
                fallback_fingerprint = result_fingerprint or expected_result_fingerprint
            else:
                if (
                    result_fingerprint
                    and result_fingerprint != expected_query_fingerprint
                ):
                    raise ValueError(
                        f"Tool '{tool_name}' result scope fingerprint does not "
                        "match its canonical query scope"
                    )
                fallback_scope = query_scope_payload
                fallback_fingerprint = (
                    query_fingerprint
                    or result_fingerprint
                    or expected_query_fingerprint
                )
            scoped_observations: list[EvidenceObservation] = []
            for observation in observations:
                observation_metadata = dict(observation.metadata or {})
                raw_observation_scope = observation_metadata.get("scope_payload")
                if isinstance(raw_observation_scope, dict):
                    observation_scope = canonical_scope_payload(raw_observation_scope)
                    observation_fingerprint = str(
                        observation_metadata.get("scope_fingerprint") or ""
                    ).strip()
                    expected_observation_fingerprint = scope_fingerprint(
                        observation_scope,
                    )
                    if (
                        observation_fingerprint
                        and observation_fingerprint != expected_observation_fingerprint
                    ):
                        raise ValueError(
                            f"Tool '{tool_name}' observation scope fingerprint "
                            "does not match its canonical scope"
                        )
                    query_ledger_id = query_scope_payload.get("ledger_id")
                    observation_ledger_id = observation_scope.get("ledger_id")
                    if (
                        query_ledger_id not in (None, "")
                        and observation_ledger_id != query_ledger_id
                    ):
                        raise ValueError(
                            f"Tool '{tool_name}' observation belongs to another ledger"
                        )
                    evidence_scope = observation_scope
                    evidence_fingerprint = (
                        observation_fingerprint or expected_observation_fingerprint
                    )
                else:
                    evidence_scope = fallback_scope
                    evidence_fingerprint = fallback_fingerprint
                scoped_observations.append(
                    observation.model_copy(
                        update={
                            "metadata": {
                                **observation_metadata,
                                "scope_kind": observation_metadata.get(
                                    "scope_kind",
                                    "financial_query",
                                ),
                                "scope_payload": evidence_scope,
                                "scope_fingerprint": evidence_fingerprint,
                                "ledger_id": evidence_scope.get("ledger_id"),
                            }
                        }
                    )
                )
            observations = scoped_observations
        verifiable_observations: list[EvidenceObservation] = []
        for observation in observations:
            derivation = observation.derivation
            if derivation is not None:
                locators = tuple(
                    item.locator
                    for item in derivation.inputs
                    if item.locator is not None
                )
            else:
                locators = (observation.locator,)
            try:
                for locator in locators:
                    resolve_source_locator(enriched, locator)
            except (IndexError, KeyError, TypeError) as exc:
                if spec.fail_on_unresolved_locator:
                    raise ValueError(
                        f"Tool '{tool_name}' evidence locator {locator!r} "
                        "does not resolve against its immutable result payload"
                    ) from exc
                logger.warning(
                    "tool_evidence_unverifiable_observation_dropped",
                    tool_name=tool_name,
                    label=observation.label,
                    locator=locator,
                )
                continue
            verifiable_observations.append(observation)
        empty_result = (
            spec.is_empty_result(enriched)
            if spec.is_empty_result is not None
            else False
        )
        if not verifiable_observations and spec.requires_evidence and not empty_result:
            raise ValueError(
                f"Tool '{tool_name}' returned an available factual result "
                "without verifiable evidence"
            )
        if verifiable_observations:
            source_revision = source_revision_for_tool_result(
                tool_name=tool_name,
                payload=enriched,
            )
            source_content_hash = tool_result_payload_hash(
                tool_name=tool_name,
                payload=enriched,
            )
            extracted_drafts = observations_to_evidence(
                verifiable_observations,
                source_revision=source_revision,
                source_override=spec.source_override,
            )
            matched_quantities = {}
            source_matches = []
            for draft in extracted_drafts:
                source_match = False
                if draft.source_authority != "parametric_unattributed":
                    with suppress(IndexError, KeyError, TypeError):
                        source_match = source_value_matches(
                            resolve_source_locator(enriched, draft.locator)[0], draft
                        )
                source_matches.append(source_match)
                if source_match and draft.quantity is not None:
                    matched_quantities[draft.locator] = draft.quantity.decimal_value
            drafts = []
            for draft, source_match in zip(
                extracted_drafts, source_matches, strict=True
            ):
                # This score reports exact agreement with the source field,
                # not confidence in the model's interpretation of that value.
                confidence_basis = None
                if (
                    draft.confidence is None
                    and draft.source_authority != "parametric_unattributed"
                ):
                    if source_match:
                        confidence_basis = "source_value_match"
                    # Producer formulas need not duplicate their result as a
                    # raw payload field. Compare the existing expression with
                    # its independently matched source operands instead.
                    derivation = draft.derivation
                    if confidence_basis is None and derivation is not None:
                        with suppress(KeyError, ValueError, DecimalException):
                            result, used, _ = evaluate_decimal_expression(
                                derivation.expression,
                                tuple(
                                    matched_quantities[item.locator]
                                    for item in derivation.inputs
                                ),
                                precision=derivation.precision,
                                rounding_mode=derivation.rounding_mode,
                            )
                            if used == set(range(len(derivation.inputs))) and (
                                source_value_matches(result, draft)
                            ):
                                confidence_basis = "source_calculation_match"
                drafts.append(
                    draft.model_copy(
                        update={
                            "confidence": 1.0 if confidence_basis else draft.confidence,
                            "metadata": {
                                **draft.metadata,
                                **(
                                    {"confidence_basis": confidence_basis}
                                    if confidence_basis
                                    else {}
                                ),
                                "source_content_hash": source_content_hash,
                                "source_canonicalization_version": (
                                    "tool-result-json-v1"
                                ),
                            },
                        }
                    )
                )
            enriched["evidence"] = [draft.model_dump(mode="json") for draft in drafts]
    if spec.default_summary and not enriched.get("summary"):
        enriched["summary"] = spec.default_summary
    enriched["tool_name"] = tool_name
    return enriched


__all__ = ["attach_tool_evidence"]
