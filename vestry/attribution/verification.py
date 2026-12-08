"""Canonical issue publication for verified answers."""

from __future__ import annotations

import re
from collections import Counter

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import AttributionGraphSnapshot, AttributionIssue, AttributionRunSnapshot
from vestry.attribution.validation import validate_attribution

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
        "INVALID_RESULT_POSITION",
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
        "UNSUPPORTED_WEB_QUANTITY",
        "WEB_DIRECTION_MISMATCH",
        "UNSUPPORTED_WEB_DIRECTION",
        "UNRESOLVED_WEB_CITATION",
    }
)

def is_local_citation_defect(issue: dict) -> bool:
    """A revision needs an addressable claim or a specific broken reference."""
    code = issue["code"]
    return (
        code in _CLAIM_LOCAL_VALIDATION_CODES
        and code != "SEMANTIC_CHECK_PENDING"
        and (bool(issue["claim"]) or code in {
            "UNRESOLVED_WEB_CITATION", "INVALID_CITATION_MARKER", "INVALID_VALUE_MARKER",
            "UNKNOWN_EVIDENCE_ALIAS", "DETACHED_CITATION_MARKER", "DETACHED_VALUE_MARKER",
            "MALFORMED_ATTRIBUTION_MARKER", "INVALID_RESULT_POSITION",
        })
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


def check_citation_draft(markdown: str, evidence: AttributionRunSnapshot) -> dict:
    """Compile the proposed answer with the same claim and binding rules as publication."""
    answer = AnswerAttributor.compile(raw_markdown=markdown, evidence=evidence)
    graph = answer.attribution
    report = validate_attribution(document=answer.document, attribution=graph)
    claims = {c.claim_id: c.claim_text for c in graph.claims}
    issues = [
        {
            "code": issue.code,
            "detail": issue.message,
            "claim": claims.get(issue.claim_id),
        }
        for issue in dedupe_attribution_issues(
            (*report.issues, *omitted_value_placeholder_issues(graph))
        )
        if issue.severity != "info"
    ]
    needs_revision = not report.is_valid or any(is_local_citation_defect(issue) for issue in issues)
    return {
        "status": "needs_revision" if needs_revision else "flagged" if issues else "passed",
        "checked_values": report.checked_mention_count,
        "checked_formulas": report.checked_formula_count,
        "checked_citation_groups": report.checked_citation_group_count,
        "issue_counts": dict(Counter(issue["code"] for issue in issues)),
        "issues": issues,
    }
