from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from vestry.attribution.evaluation import (
    ClaimEvaluation,
    EvaluationMetric,
    ShadowEvaluationResult,
)
from vestry.attribution.observability import (
    AttributionEvaluationRecord,
    aggregate_evaluation_observability,
)


def _metric(
    name: str,
    category: str,
    numerator: int,
    denominator: int,
) -> EvaluationMetric:
    return EvaluationMetric(
        name=name,
        category=category,
        numerator=Decimal(numerator),
        denominator=Decimal(denominator),
        value=(Decimal(numerator) / Decimal(denominator) if denominator else None),
    )


def _result(
    *,
    suffix: str,
    duration_ms: int,
    metrics: tuple[EvaluationMetric, ...],
    claims: tuple[ClaimEvaluation, ...],
) -> ShadowEvaluationResult:
    return ShadowEvaluationResult(
        result_id=f"eval-{suffix}",
        graph_id=f"graph-{suffix}",
        graph_hash=suffix.ljust(64, "0")[:64],
        run_id=f"run-{suffix}",
        session_id="session-1",
        document_id=f"document-{suffix}",
        document_revision=1,
        evaluator_version="eval-v1",
        input_digest=suffix.ljust(64, "f")[:64],
        duration_ms=Decimal(duration_ms),
        metrics=metrics,
        claims=claims,
    )


def test_observability_uses_weighted_metrics_and_explicit_unavailability() -> None:
    first = _result(
        suffix="a",
        duration_ms=10,
        metrics=(
            _metric("claim_coverage", "claim", 1, 2),
            _metric("answer_span_mean_iou", "localization", 0, 0),
            _metric("redundant_citation_edge_rate", "citation", 1, 2),
        ),
        claims=(
            ClaimEvaluation(
                claim_id="c1",
                support_relation="supports",
                cited_edge_ids=("edge-1",),
                necessary_evidence_ids=("e1",),
            ),
            ClaimEvaluation(
                claim_id="c2",
                support_relation="insufficient",
                cited_edge_ids=("edge-2",),
                redundant_evidence_ids=("e2",),
            ),
        ),
    )
    second = _result(
        suffix="b",
        duration_ms=90,
        metrics=(_metric("claim_coverage", "claim", 2, 3),),
        claims=(
            ClaimEvaluation(
                claim_id="c3",
                support_relation="contradicts",
                correctness_relation="contradicts",
            ),
        ),
    )
    created_at = datetime(2026, 7, 20, tzinfo=UTC)
    records = tuple(
        AttributionEvaluationRecord.from_result(item, created_at=created_at)
        for item in (first, second)
    )

    aggregate = aggregate_evaluation_observability(records)

    metrics = {metric.name: metric for metric in aggregate.metrics}
    assert metrics["claim_coverage"].value == Decimal("0.6")
    assert metrics["answer_span_mean_iou"].availability == "unavailable"
    assert metrics["answer_span_mean_iou"].unavailable_reason == "zero_denominator"
    assert metrics["citation_precision"].availability == "unavailable"
    assert metrics["citation_precision"].unavailable_reason == "not_recorded"
    assert aggregate.support_states.supports == 1
    assert aggregate.support_states.contradicts == 1
    assert aggregate.support_states.insufficient == 1
    assert aggregate.support_states.correctness_not_evaluated == 2
    assert aggregate.citations.cited_edges == 2
    assert aggregate.citations.necessary_evidence_assignments == 1
    assert aggregate.citations.redundant_evidence_assignments == 1
    assert aggregate.citations.redundant_citation_edges == 1
    assert aggregate.latency.p50_ms == Decimal("10")
    assert aggregate.latency.p90_ms == Decimal("90")


def test_empty_observability_does_not_report_zeros_as_measured_values() -> None:
    aggregate = aggregate_evaluation_observability(())

    assert aggregate.result_count == 0
    assert aggregate.latency.p50_ms is None
    assert all(metric.availability == "unavailable" for metric in aggregate.metrics)
    assert aggregate.citations.redundant_citation_edges is None
