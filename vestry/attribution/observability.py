"""Typed read models for persisted attribution evaluation observability."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from typing import Literal, cast

from pydantic import Field, field_serializer, model_validator

from .contracts import AttributionModel
from .evaluation import (
    EvaluationMetric,
    LatencyAccumulator,
    LatencySummary,
    ShadowEvaluationResult,
)

MetricAvailability = Literal["available", "unavailable"]
MetricUnavailableReason = Literal["not_recorded", "zero_denominator"]
MetricCategory = Literal[
    "claim",
    "citation",
    "support",
    "retrieval",
    "localization",
    "formula",
    "performance",
]

# Every acceptance metric has a stable row, even when a run did not have the
# gold/reference data required to calculate it. API consumers never have to
# guess whether an omitted field means zero or unavailable.
OBSERVABILITY_METRIC_CATALOG: dict[str, MetricCategory] = {
    "claim_coverage": "claim",
    "citation_precision": "citation",
    "citation_recall": "citation",
    "support_rate": "support",
    "contradiction_rate": "support",
    "insufficient_rate": "support",
    "correctness_rate": "support",
    "evidence_necessity_rate": "citation",
    "redundant_evidence_rate": "citation",
    "redundant_citation_edge_rate": "citation",
    "retrieval_completeness": "retrieval",
    "response_completeness": "claim",
    "answer_span_mean_iou": "localization",
    "answer_span_f1": "localization",
    "evidence_span_mean_iou": "localization",
    "evidence_span_f1": "localization",
    "formula_provenance_completeness": "formula",
    "evaluation_latency_ms": "performance",
}


class AttributionMetricReading(AttributionModel):
    """One exact metric reading with explicit availability semantics."""

    name: str = Field(min_length=1)
    category: MetricCategory
    availability: MetricAvailability
    numerator: Decimal
    denominator: Decimal
    value: Decimal | None
    unavailable_reason: MetricUnavailableReason | None = None

    @field_serializer("numerator", "denominator", "value", when_used="json")
    def serialize_decimal(self, value: Decimal | None) -> str | None:
        return format(value, "f") if value is not None else None

    @model_validator(mode="after")
    def validate_availability(self) -> AttributionMetricReading:
        if self.numerator < 0 or self.denominator < 0:
            raise ValueError("metric counts cannot be negative")
        if self.availability == "available":
            if self.value is None or self.unavailable_reason is not None:
                raise ValueError("available metrics require a value and no reason")
            if self.denominator == 0 or self.value != self.numerator / self.denominator:
                raise ValueError("available metric must equal numerator / denominator")
        elif self.value is not None or self.unavailable_reason is None:
            raise ValueError("unavailable metrics require a reason and no value")
        return self

    @classmethod
    def from_metric(cls, metric: EvaluationMetric) -> AttributionMetricReading:
        if metric.value is None:
            return cls(
                name=metric.name,
                category=metric.category,
                availability="unavailable",
                numerator=metric.numerator,
                denominator=metric.denominator,
                value=None,
                unavailable_reason="zero_denominator",
            )
        return cls(
            name=metric.name,
            category=metric.category,
            availability="available",
            numerator=metric.numerator,
            denominator=metric.denominator,
            value=metric.value,
        )


class AttributionEvaluationRecord(AttributionModel):
    result: ShadowEvaluationResult
    created_at: datetime
    metrics: tuple[AttributionMetricReading, ...]

    @classmethod
    def from_result(
        cls,
        result: ShadowEvaluationResult,
        *,
        created_at: datetime,
    ) -> AttributionEvaluationRecord:
        observed = {metric.name: metric for metric in result.metrics}
        readings: list[AttributionMetricReading] = []
        for name, category in OBSERVABILITY_METRIC_CATALOG.items():
            metric = observed.pop(name, None)
            if metric is None:
                readings.append(
                    AttributionMetricReading(
                        name=name,
                        category=category,
                        availability="unavailable",
                        numerator=Decimal("0"),
                        denominator=Decimal("0"),
                        value=None,
                        unavailable_reason="not_recorded",
                    )
                )
            else:
                readings.append(AttributionMetricReading.from_metric(metric))
        readings.extend(
            AttributionMetricReading.from_metric(metric)
            for metric in sorted(observed.values(), key=lambda item: item.name)
        )
        return cls(result=result, created_at=created_at, metrics=tuple(readings))


class AttributionEvaluationPage(AttributionModel):
    items: tuple[AttributionEvaluationRecord, ...]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=200)
    offset: int = Field(ge=0)


class AttributionSupportStateCounts(AttributionModel):
    supports: int = Field(ge=0)
    contradicts: int = Field(ge=0)
    insufficient: int = Field(ge=0)
    correctness_not_evaluated: int = Field(ge=0)


class AttributionCitationCounts(AttributionModel):
    cited_edges: int = Field(ge=0)
    necessary_evidence_assignments: int = Field(ge=0)
    redundant_evidence_assignments: int = Field(ge=0)
    redundant_citation_edges: int | None = Field(default=None, ge=0)
    redundant_citation_edges_availability: MetricAvailability

    @model_validator(mode="after")
    def validate_redundant_edges(self) -> AttributionCitationCounts:
        if self.redundant_citation_edges_availability == "available":
            if self.redundant_citation_edges is None:
                raise ValueError("available redundant edge count requires a value")
        elif self.redundant_citation_edges is not None:
            raise ValueError("unavailable redundant edge count must be null")
        return self


class AttributionEvaluationAggregate(AttributionModel):
    result_count: int = Field(ge=0)
    claim_count: int = Field(ge=0)
    support_states: AttributionSupportStateCounts
    citations: AttributionCitationCounts
    metrics: tuple[AttributionMetricReading, ...]
    latency: LatencySummary
    failure_count: int = Field(ge=0)


class AttributionEvaluationAccumulator:
    """Streaming, exact reducer for an arbitrary number of persisted results."""

    def __init__(self) -> None:
        self._result_count = 0
        self._metric_sums: dict[
            str, tuple[MetricCategory, Decimal, Decimal]
        ] = {}
        self._support_states: Counter[str] = Counter()
        self._cited_edges = 0
        self._necessary_assignments = 0
        self._redundant_assignments = 0
        self._failure_count = 0
        self._claim_count = 0
        self._latency = LatencyAccumulator()

    def record(self, record: AttributionEvaluationRecord) -> None:
        result = record.result
        self._result_count += 1
        self._latency.record(result.duration_ms)
        self._failure_count += len(result.failures)
        self._claim_count += len(result.claims)
        for claim in result.claims:
            self._support_states[claim.support_relation] += 1
            self._support_states["correctness_not_evaluated"] += int(
                claim.correctness_relation is None
            )
            self._cited_edges += len(claim.cited_edge_ids)
            self._necessary_assignments += len(claim.necessary_evidence_ids)
            self._redundant_assignments += len(claim.redundant_evidence_ids)
        for metric in result.metrics:
            category, numerator, denominator = self._metric_sums.get(
                metric.name,
                (cast(MetricCategory, metric.category), Decimal("0"), Decimal("0")),
            )
            if category != metric.category:
                raise ValueError(
                    f"metric {metric.name!r} changed category across results"
                )
            self._metric_sums[metric.name] = (
                category,
                numerator + metric.numerator,
                denominator + metric.denominator,
            )

    def snapshot(self) -> AttributionEvaluationAggregate:
        metric_names = [
            *OBSERVABILITY_METRIC_CATALOG,
            *sorted(set(self._metric_sums) - set(OBSERVABILITY_METRIC_CATALOG)),
        ]
        readings: list[AttributionMetricReading] = []
        for name in metric_names:
            aggregate = self._metric_sums.get(name)
            if aggregate is None:
                readings.append(
                    AttributionMetricReading(
                        name=name,
                        category=OBSERVABILITY_METRIC_CATALOG[name],
                        availability="unavailable",
                        numerator=Decimal("0"),
                        denominator=Decimal("0"),
                        value=None,
                        unavailable_reason="not_recorded",
                    )
                )
                continue
            category, numerator, denominator = aggregate
            readings.append(
                AttributionMetricReading.from_metric(
                    EvaluationMetric(
                        name=name,
                        category=category,
                        numerator=numerator,
                        denominator=denominator,
                        value=(numerator / denominator if denominator else None),
                    )
                )
            )

        redundant_edge_metric = self._metric_sums.get(
            "redundant_citation_edge_rate"
        )
        redundant_edge_available = bool(
            redundant_edge_metric is not None and redundant_edge_metric[2] > 0
        )
        return AttributionEvaluationAggregate(
            result_count=self._result_count,
            claim_count=self._claim_count,
            support_states=AttributionSupportStateCounts(
                supports=self._support_states["supports"],
                contradicts=self._support_states["contradicts"],
                insufficient=self._support_states["insufficient"],
                correctness_not_evaluated=self._support_states[
                    "correctness_not_evaluated"
                ],
            ),
            citations=AttributionCitationCounts(
                cited_edges=self._cited_edges,
                necessary_evidence_assignments=self._necessary_assignments,
                redundant_evidence_assignments=self._redundant_assignments,
                redundant_citation_edges=(
                    int(redundant_edge_metric[1])
                    if redundant_edge_available
                    else None
                ),
                redundant_citation_edges_availability=(
                    "available" if redundant_edge_available else "unavailable"
                ),
            ),
            metrics=tuple(readings),
            latency=self._latency.snapshot(),
            failure_count=self._failure_count,
        )


def aggregate_evaluation_observability(
    records: Iterable[AttributionEvaluationRecord],
) -> AttributionEvaluationAggregate:
    """Aggregate persisted results with weighted ratios and exact percentiles."""

    accumulator = AttributionEvaluationAccumulator()
    for record in records:
        accumulator.record(record)
    return accumulator.snapshot()


__all__ = [
    "OBSERVABILITY_METRIC_CATALOG",
    "AttributionCitationCounts",
    "AttributionEvaluationAccumulator",
    "AttributionEvaluationAggregate",
    "AttributionEvaluationPage",
    "AttributionEvaluationRecord",
    "AttributionMetricReading",
    "AttributionSupportStateCounts",
    "MetricAvailability",
    "MetricUnavailableReason",
    "aggregate_evaluation_observability",
]
