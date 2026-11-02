"""Runtime attachment of ToolDef-owned evidence contracts."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from decimal import DecimalException
from functools import cache
from typing import Any

from vestry.attribution.contracts import EvidenceDraft, EvidenceReference
from vestry.attribution.financial_evidence import extract_availability_evidence
from vestry.attribution.formula_semantics import evaluate_decimal_expression
from vestry.attribution.scope import ScopePool, scope_fingerprint
from vestry.attribution.source_locator import resolve_source_locator
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    ToolResultContent,
    observations_to_evidence,
    source_value_matches,
)
from vestry.logging import get_logger
from vestry.orchestrator.tool_contract import ToolEvidenceSpec

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class MaterializedToolResult:
    output: dict[str, Any]
    drafts: tuple[EvidenceDraft | EvidenceReference, ...]
    source: ToolResultContent

    @property
    def payload(self) -> dict[str, Any]:
        """Serialize drafts only for callers requesting their JSON representation.

        Runtime publication uses ``source``/``drafts``; the generic handler uses
        ``output`` and serializes its final EvidenceItems after ingestion.
        """
        return {
            **self.output,
            "evidence": [draft.model_dump(mode="json") for draft in self.drafts],
        }


def materialize_tool_evidence(
    tool_name: str,
    payload: dict[str, Any],
    spec: ToolEvidenceSpec,
    *,
    evidence_id_for_source: Callable[[str], str | None] | None = None,
) -> MaterializedToolResult:
    """Capture one source and materialize its evidence without a JSON round trip."""

    source = ToolResultContent.capture(tool_name, payload)
    scope_pool = ScopePool()
    drafts: list[EvidenceDraft | EvidenceReference] = []
    enriched = dict(payload)
    # Evidence is owned by ToolDef. Producer-authored drafts are never trusted
    # across live execution or durable replay.
    enriched["evidence"] = []
    if spec.extractors:
        extracted: list[EvidenceObservation | EvidenceReference] = []
        for extractor in spec.extractors:
            extracted.extend(extractor(enriched))
        extracted.extend(extract_availability_evidence(enriched))
        ordered: list[EvidenceDraft | EvidenceReference | None] = [
            None for _ in extracted
        ]
        observations = []
        observation_positions = []
        for position, observation in enumerate(extracted):
            if isinstance(observation, EvidenceReference):
                ordered[position] = observation
            elif (
                evidence_id_for_source is not None
                and (identity := (observation.metadata or {}).get("source_identity"))
                and (evidence_id := evidence_id_for_source(identity)) is not None
            ):
                # The run already owns this captured fact and its proof. Keep
                # the new result's coordinate, reuse the original evidence ID.
                ordered[position] = EvidenceReference(
                    locator=observation.locator, evidence_id=evidence_id
                )
            else:
                observations.append(observation)
                observation_positions.append(position)
        raw_query_scope = enriched.get("query_scope")
        if isinstance(raw_query_scope, dict):
            query_scope_payload = scope_pool.canonical(raw_query_scope)
            query_fingerprint = str(raw_query_scope.get("scope_fingerprint") or "")
            query_fingerprint = query_fingerprint or scope_fingerprint(
                query_scope_payload
            )

            raw_result_scope = enriched.get("scope_payload")
            result_fingerprint = str(enriched.get("scope_fingerprint") or "").strip()
            if isinstance(raw_result_scope, dict):
                result_scope_payload = scope_pool.canonical(raw_result_scope)
                fallback_scope = result_scope_payload
                fallback_fingerprint = result_fingerprint or scope_fingerprint(
                    result_scope_payload
                )
            else:
                fallback_scope = query_scope_payload
                fallback_fingerprint = result_fingerprint or query_fingerprint
            scoped_observations: list[EvidenceObservation] = []
            for observation in observations:
                observation_metadata = dict(observation.metadata or {})
                raw_observation_scope = observation_metadata.get("scope_payload")
                if isinstance(raw_observation_scope, dict):
                    observation_scope = scope_pool.canonical(raw_observation_scope)
                    observation_fingerprint = str(
                        observation_metadata.get("scope_fingerprint") or ""
                    ).strip()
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
                    evidence_fingerprint = observation_fingerprint or scope_fingerprint(
                        observation_scope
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

        @cache
        def resolve(locator: str):
            # One immutable result, one path resolution. Keep this cache local
            # so another invocation always resolves its own source values.
            return resolve_source_locator(enriched, locator)

        verifiable_observations: list[EvidenceObservation] = []
        verifiable_positions = []
        for position, observation in zip(
            observation_positions, observations, strict=True
        ):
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
                    resolve(locator)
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
            verifiable_positions.append(position)
        empty_result = (
            spec.is_empty_result(enriched)
            if spec.is_empty_result is not None
            else False
        )
        if (
            not verifiable_observations
            and not any(ordered)
            and spec.requires_evidence
            and not empty_result
        ):
            raise ValueError(
                f"Tool '{tool_name}' returned an available factual result "
                "without verifiable evidence"
            )
        if verifiable_observations:
            source_content_hash = source.payload_hash
            extracted_drafts = observations_to_evidence(
                verifiable_observations,
                source_revision=source.source_revision,
                source_override=spec.source_override,
            )
            matched_quantities = {}
            source_matches = []
            for draft in extracted_drafts:
                source_match = False
                if draft.source_authority != "parametric_unattributed":
                    with suppress(IndexError, KeyError, TypeError):
                        source_match = source_value_matches(
                            resolve(draft.locator)[0], draft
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
                    if (
                        confidence_basis is None
                        and derivation is not None
                        and derivation.kind == "decimal_expression"
                    ):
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
        # Evidence ordinals belong to the source/extractor order. Reusing an
        # existing fact must not move the remaining facts to different IDs.
        for position, draft in zip(verifiable_positions, drafts, strict=True):
            ordered[position] = draft
        drafts = [draft for draft in ordered if draft is not None]
    if spec.default_summary and not enriched.get("summary"):
        enriched["summary"] = spec.default_summary
    enriched["tool_name"] = tool_name
    return MaterializedToolResult(enriched, tuple(drafts), source)


__all__ = ["MaterializedToolResult", "materialize_tool_evidence"]
