"""Runtime attachment of ToolDef-owned evidence contracts."""

from __future__ import annotations

from typing import Any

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
        verifiable_observations: list[EvidenceObservation] = []
        for observation in observations:
            if observation.numeric_value is None or observation.derivation is not None:
                verifiable_observations.append(observation)
                continue
            try:
                resolve_source_locator(payload, observation.locator)
            except (IndexError, KeyError, TypeError):
                logger.warning(
                    "tool_evidence_unverifiable_observation_dropped",
                    tool_name=tool_name,
                    label=observation.label,
                    locator=observation.locator,
                )
                continue
            verifiable_observations.append(observation)
        if verifiable_observations:
            source_revision = source_revision_for_tool_result(
                tool_name=tool_name,
                payload=payload,
            )
            source_content_hash = tool_result_payload_hash(
                tool_name=tool_name,
                payload=payload,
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
