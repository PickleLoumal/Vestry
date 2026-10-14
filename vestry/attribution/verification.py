"""Canonical issue publication for verified answers."""

from __future__ import annotations

import re

from vestry.attribution.contracts import AttributionGraphSnapshot, AttributionIssue

_CLAIM_LOCAL_VALIDATION_CODES = frozenset(
    {
        "BARE_QUANTITY",
        "LEGACY_VALUE_MARKER",
        "VALUE_LABEL_MISMATCH",
        "DETACHED_CITATION_MARKER",
        "DETACHED_VALUE_MARKER",
        "FORMULA_QUANTITY_IDENTITY_MISMATCH",
        "FORMULA_RESULT_MISMATCH",
        "INVALID_CITATION_MARKER",
        "INVALID_VALUE_MARKER",
        "MALFORMED_ATTRIBUTION_MARKER",
        "OMITTED_EXACT_VALUE_PLACEHOLDER",
        "OPAQUE_DERIVATION",
        "QUANTITY_DISPLAY_NOT_CANONICAL",
        "QUANTITY_UNIT_MISMATCH",
        "QUANTITY_VALUE_MISMATCH",
        "SEMANTIC_CHECK_PENDING",
        "UNCITED_VERIFIABLE_CLAIM",
        "UNKNOWN_EVIDENCE_ALIAS",
        "UNSUPPORTED_GENERATED_QUANTITY",
    }
)

_OMITTED_VALUE_PLACEHOLDER_RE = re.compile(
    r"(?:^|[\s:\uFF1A|为])(?:…|\.{3})(?=$|[\s|,\uFF0C\u3002;\uFF1B])",
    re.MULTILINE,
)


def omitted_value_placeholder_issues(
    graph: AttributionGraphSnapshot,
) -> tuple[AttributionIssue, ...]:
    """Expose omitted exact-value placeholders as claim-local authoring defects."""

    return tuple(
        AttributionIssue(
            code="OMITTED_EXACT_VALUE_PLACEHOLDER",
            severity="error",
            message=(
                "The answer contains an omitted exact-value "
                "placeholder; render an available value alias or omit the claim."
            ),
            claim_id=claim.claim_id,
        )
        for claim in graph.claims
        if _OMITTED_VALUE_PLACEHOLDER_RE.search(claim.claim_text)
    )


def dedupe_attribution_issues(
    issues: tuple[AttributionIssue, ...],
) -> tuple[AttributionIssue, ...]:
    return tuple(
        {
            (
                issue.code,
                issue.severity,
                issue.message,
                issue.claim_id,
                issue.evidence_id,
                issue.mention_id,
                issue.span_id,
            ): issue
            for issue in issues
        }.values()
    )


def apply_validation_issues(
    graph: AttributionGraphSnapshot,
    issues: tuple[AttributionIssue, ...],
) -> AttributionGraphSnapshot:
    force_unverifiable_codes = {
        "VERIFICATION_UNAVAILABLE",
    }
    degrade_by_claim: dict[str, set[str]] = {}
    for issue in issues:
        claim_ids: set[str] = set()
        if issue.claim_id is not None:
            claim_ids.add(issue.claim_id)
        elif issue.evidence_id is not None:
            claim_ids.update(
                edge.claim_id
                for edge in graph.edges
                if any(
                    binding.evidence_id == issue.evidence_id
                    for binding in edge.bindings
                )
            )
        if not claim_ids:
            continue
        if issue.severity == "error" or issue.code in _CLAIM_LOCAL_VALIDATION_CODES:
            for claim_id in claim_ids:
                degrade_by_claim.setdefault(claim_id, set()).add(issue.code)

    assessments = tuple(
        assessment.model_copy(
            update={
                "status": "unverifiable",
                "confidence": 0.0,
                "reason_codes": tuple(
                    dict.fromkeys(
                        (
                            *assessment.reason_codes,
                            *sorted(degrade_by_claim[assessment.claim_id]),
                        )
                    )
                ),
            }
        )
        if assessment.claim_id in degrade_by_claim
        and assessment.status != "contradicted"
        and (
            assessment.status not in {"unsupported", "unverifiable"}
            or bool(degrade_by_claim[assessment.claim_id] & force_unverifiable_codes)
        )
        else assessment
        for assessment in graph.assessments
    )
    if graph.issues == issues and graph.assessments == assessments:
        return graph
    preserved = {
        field_name: getattr(graph, field_name)
        for field_name in type(graph).model_fields
        if field_name not in {"schema_version", "graph_hash", "issues", "assessments"}
    }
    updated = type(graph).create(
        **preserved,
        issues=issues,
        assessments=assessments,
    )
    return updated
