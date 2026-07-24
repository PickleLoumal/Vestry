"""Runtime attachment of ToolDef-owned evidence contracts."""

from __future__ import annotations

from typing import Any

from vestry.attribution.scope import canonical_scope_payload, scope_fingerprint
from vestry.attribution.source_locator import resolve_source_locator
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observations_to_evidence,
    source_revision_for_tool_result,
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
                    confidence=1.0,
                    metadata={"health_status": health_status},
                )
            )
        raw_query_scope = enriched.get("query_scope")
        if isinstance(raw_query_scope, dict) and tool_name != "quant_eval_formula":
            scope_payload = canonical_scope_payload(raw_query_scope)
            query_fingerprint = str(
                raw_query_scope.get("scope_fingerprint") or ""
            ).strip()
            result_fingerprint = str(enriched.get("scope_fingerprint") or "").strip()
            declared_fingerprints = tuple(
                value
                for value in (query_fingerprint, result_fingerprint)
                if value
            )
            for declared in declared_fingerprints:
                expected = scope_fingerprint(
                    scope_payload,
                    digest_length=len(declared),
                )
                if declared != expected:
                    raise ValueError(
                        f"Tool '{tool_name}' query scope fingerprint does not "
                        "match its canonical scope"
                    )
            canonical_fingerprint = (
                query_fingerprint
                or result_fingerprint
                or scope_fingerprint(scope_payload)
            )
            scoped_observations: list[EvidenceObservation] = []
            for observation in observations:
                scoped_observations.append(
                    observation.model_copy(
                        update={
                            "metadata": {
                                **(observation.metadata or {}),
                                "scope_kind": (
                                    observation.metadata or {}
                                ).get("scope_kind", "financial_query"),
                                "scope_payload": scope_payload,
                                "scope_fingerprint": canonical_fingerprint,
                                "ledger_id": scope_payload.get("ledger_id"),
                            }
                        }
                    )
                )
            observations = scoped_observations
        verifiable_observations: list[EvidenceObservation] = []
        for observation in observations:
            locators = (
                tuple(
                    item.locator
                    for item in observation.derivation.inputs
                    if item.locator is not None
                )
                if observation.derivation is not None
                else (observation.locator,)
            )
            try:
                for locator in locators:
                    resolve_source_locator(enriched, locator)
            except (IndexError, KeyError, TypeError):
                logger.warning(
                    "tool_evidence_unverifiable_observation_dropped",
                    tool_name=tool_name,
                    label=observation.label,
                    locator=locator,
                )
                continue
            verifiable_observations.append(observation)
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
            drafts = tuple(
                draft.model_copy(
                    update={
                        "metadata": {
                            **draft.metadata,
                            "source_content_hash": source_content_hash,
                            "source_canonicalization_version": "tool-result-json-v1",
                        }
                    }
                )
                for draft in extracted_drafts
            )
            enriched["evidence"] = [draft.model_dump(mode="json") for draft in drafts]
    if spec.default_summary and not enriched.get("summary"):
        enriched["summary"] = spec.default_summary
    enriched.setdefault("tool_name", tool_name)
    return enriched


__all__ = ["attach_tool_evidence"]
