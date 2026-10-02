"""Offline claim-level attribution evaluation.

This module deliberately consumes an immutable :class:`AttributionGraphSnapshot`
and produces a separate result.  It is not part of answer validation and cannot
revise, block, or otherwise mutate a user-visible answer.  Deterministic metrics
remain available when an optional semantic checker or analytics store fails.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal, Protocol, runtime_checkable

from pydantic import Field, field_serializer, model_validator

from .contracts import (
    AnswerSpan,
    AtomicClaim,
    AttributionGraphSnapshot,
    AttributionModel,
    ClaimEvidenceEdge,
    DocPoint,
    EvidenceItem,
    StructuredEvidenceSpan,
    TextEvidenceSpan,
)

SemanticRelation = Literal["supports", "contradicts", "insufficient"]
SemanticCheckScope = Literal["citation_support", "claim_correctness"]


class ReferenceClaim(AttributionModel):
    """One gold/reference claim and its optional answer-claim alignment."""

    reference_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    claim_id: str | None = Field(default=None, min_length=1)


class AnswerSpanReference(AttributionModel):
    claim_id: str = Field(min_length=1)
    start: DocPoint
    end: DocPoint
    quote: str = Field(min_length=1)


class EvidenceSpanReference(AttributionModel):
    evidence_id: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    source_revision: str = Field(min_length=1)
    locator: str | None = Field(default=None, min_length=1)
    start_byte: int | None = Field(default=None, ge=0)
    end_byte: int | None = Field(default=None, ge=0)
    quote: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_location(self) -> EvidenceSpanReference:
        has_structured = self.locator is not None
        has_text = self.start_byte is not None or self.end_byte is not None
        if has_structured == has_text:
            raise ValueError(
                "EvidenceSpanReference requires exactly one structured or text locator"
            )
        if has_text:
            if self.start_byte is None or self.end_byte is None:
                raise ValueError(
                    "Text evidence references require both byte boundaries"
                )
            if self.end_byte < self.start_byte:
                raise ValueError("Evidence reference end precedes start")
        return self


class EvaluationReferenceSet(AttributionModel):
    """Optional gold data; absence never turns an unavailable metric into zero."""

    claims: tuple[ReferenceClaim, ...] = ()
    relevant_evidence_ids: tuple[str, ...] = ()
    retrieved_evidence_ids: tuple[str, ...] = ()
    answer_spans: tuple[AnswerSpanReference, ...] = ()
    evidence_spans: tuple[EvidenceSpanReference, ...] = ()

    @model_validator(mode="after")
    def validate_reference_ids(self) -> EvaluationReferenceSet:
        reference_ids = [item.reference_id for item in self.claims]
        if len(reference_ids) != len(set(reference_ids)):
            raise ValueError("Reference claim ids must be unique")
        return self


class ShadowEvaluationInput(AttributionModel):
    graph: AttributionGraphSnapshot
    references: EvaluationReferenceSet | None = None
    tags: dict[str, str] = Field(default_factory=dict)


class EvidenceNecessityResult(AttributionModel):
    evidence_id: str = Field(min_length=1)
    necessity: Literal["necessary", "redundant", "unknown"]
    confidence: Decimal | None = None

    @field_serializer("confidence", when_used="json")
    def serialize_confidence(self, value: Decimal | None) -> str | None:
        return format(value, "f") if value is not None else None

    @model_validator(mode="after")
    def validate_confidence(self) -> EvidenceNecessityResult:
        in_range = self.confidence is None or Decimal(
            "0"
        ) <= self.confidence <= Decimal("1")
        if not in_range:
            raise ValueError("confidence must be between zero and one")
        return self


class SemanticCheckRequest(AttributionModel):
    check_id: str = Field(min_length=1)
    scope: SemanticCheckScope
    claim: AtomicClaim
    edge: ClaimEvidenceEdge | None = None
    evidence: tuple[EvidenceItem, ...] = ()
    reference_text: str | None = None

    @model_validator(mode="after")
    def validate_scope(self) -> SemanticCheckRequest:
        if self.scope == "citation_support" and self.edge is None:
            raise ValueError("citation support checks require an evidence edge")
        if self.scope == "claim_correctness" and self.reference_text is None:
            raise ValueError("claim correctness checks require reference text")
        return self


class SemanticCheckResult(AttributionModel):
    check_id: str = Field(min_length=1)
    scope: SemanticCheckScope
    claim_id: str = Field(min_length=1)
    edge_id: str | None = None
    relation: SemanticRelation
    confidence: Decimal
    evaluator_version: str = Field(min_length=1)
    evidence_necessity: tuple[EvidenceNecessityResult, ...] = ()
    explanation: str | None = None

    @field_serializer("confidence", when_used="json")
    def serialize_confidence(self, value: Decimal) -> str:
        return format(value, "f")

    @model_validator(mode="after")
    def validate_result(self) -> SemanticCheckResult:
        if not Decimal("0") <= self.confidence <= Decimal("1"):
            raise ValueError("confidence must be between zero and one")
        if self.scope == "citation_support" and self.edge_id is None:
            raise ValueError("citation support results require edge_id")
        if self.scope == "claim_correctness" and self.edge_id is not None:
            raise ValueError("claim correctness results cannot identify an edge")
        return self


@runtime_checkable
class SemanticChecker(Protocol):
    """Pluggable SAFE/FActScore/ALCE-style semantic judge."""

    version: str

    async def check(self, request: SemanticCheckRequest) -> SemanticCheckResult: ...


class EvaluationMetric(AttributionModel):
    name: str = Field(min_length=1)
    category: Literal[
        "claim",
        "citation",
        "support",
        "retrieval",
        "localization",
        "formula",
        "performance",
    ]
    numerator: Decimal
    denominator: Decimal
    value: Decimal | None

    @field_serializer("numerator", "denominator", "value", when_used="json")
    def serialize_decimal(self, value: Decimal | None) -> str | None:
        return format(value, "f") if value is not None else None

    @model_validator(mode="after")
    def validate_ratio(self) -> EvaluationMetric:
        if self.numerator < 0 or self.denominator < 0:
            raise ValueError("metric counts cannot be negative")
        expected = self.numerator / self.denominator if self.denominator != 0 else None
        if self.value != expected:
            raise ValueError("metric value must equal numerator / denominator")
        return self


class ClaimEvaluation(AttributionModel):
    claim_id: str = Field(min_length=1)
    support_relation: SemanticRelation
    correctness_relation: SemanticRelation | None = None
    cited_edge_ids: tuple[str, ...] = ()
    evidence_ids: tuple[str, ...] = ()
    necessary_evidence_ids: tuple[str, ...] = ()
    redundant_evidence_ids: tuple[str, ...] = ()
    evaluator_versions: tuple[str, ...] = ()


class EvaluationFailure(AttributionModel):
    stage: Literal["semantic_check", "aggregation", "persistence"]
    message: str = Field(min_length=1)
    check_id: str | None = None
    claim_id: str | None = None
    exception_type: str = Field(min_length=1)


class ShadowEvaluationResult(AttributionModel):
    """Persistable result, separate from the authoritative attribution graph."""

    schema_version: Literal[1] = 1
    result_id: str = Field(min_length=1)
    graph_id: str = Field(min_length=1)
    graph_hash: str = Field(min_length=64, max_length=64)
    run_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    document_revision: int = Field(ge=1)
    evaluator_version: str = Field(min_length=1)
    checker_version: str | None = None
    input_digest: str = Field(min_length=64, max_length=64)
    duration_ms: Decimal = Field(ge=0)
    metrics: tuple[EvaluationMetric, ...]
    claims: tuple[ClaimEvaluation, ...]
    semantic_checks: tuple[SemanticCheckResult, ...] = ()
    failures: tuple[EvaluationFailure, ...] = ()
    tags: dict[str, str] = Field(default_factory=dict)

    @field_serializer("duration_ms", when_used="json")
    def serialize_duration(self, value: Decimal) -> str:
        return format(value, "f")


@runtime_checkable
class ShadowEvaluationStore(Protocol):
    async def save(self, result: ShadowEvaluationResult) -> None: ...


@dataclass(slots=True)
class LatencyAccumulator:
    """Small in-process P50/P90 accumulator using nearest-rank percentiles."""

    _samples: list[Decimal] = field(default_factory=list)

    def record(self, milliseconds: int | Decimal) -> None:
        value = Decimal(milliseconds)
        if value < 0:
            raise ValueError("latency must be non-negative")
        self._samples.append(value)

    def snapshot(self) -> LatencySummary:
        ordered = sorted(self._samples)
        return LatencySummary(
            count=len(ordered),
            p50_ms=_nearest_rank(ordered, Decimal("0.5")),
            p90_ms=_nearest_rank(ordered, Decimal("0.9")),
        )


class LatencySummary(AttributionModel):
    count: int = Field(ge=0)
    p50_ms: Decimal | None
    p90_ms: Decimal | None

    @field_serializer("p50_ms", "p90_ms", when_used="json")
    def serialize_percentile(self, value: Decimal | None) -> str | None:
        return format(value, "f") if value is not None else None


class ShadowEvaluationRunner:
    """Runs semantic checks out-of-band and degrades to deterministic metrics."""

    def __init__(
        self,
        *,
        checker: SemanticChecker | None = None,
        store: ShadowEvaluationStore | None = None,
        clock: Callable[[], float] = time.monotonic,
        max_concurrency: int = 8,
    ) -> None:
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be positive")
        self._checker = checker
        self._store = store
        self._clock = clock
        self._max_concurrency = max_concurrency

    async def run(self, evaluation: ShadowEvaluationInput) -> ShadowEvaluationResult:
        started = self._clock()
        checks: list[SemanticCheckResult] = []
        failures: list[EvaluationFailure] = []
        checker_enabled = self._checker is not None and (
            not callable(getattr(self._checker, "enabled", None))
            or bool(self._checker.enabled())
        )
        if checker_enabled and self._checker is not None:
            requests = build_semantic_check_requests(evaluation)
            semaphore = asyncio.Semaphore(self._max_concurrency)

            async def execute(
                request: SemanticCheckRequest,
            ) -> SemanticCheckResult | EvaluationFailure:
                try:
                    async with semaphore:
                        result = await self._checker.check(request)
                    _validate_checker_result(request, result)
                    return result
                except Exception as exc:  # checker failures are shadow-only
                    return EvaluationFailure(
                        stage="semantic_check",
                        message=str(exc) or "semantic checker failed",
                        check_id=request.check_id,
                        claim_id=request.claim.claim_id,
                        exception_type=type(exc).__name__,
                    )

            outcomes = await asyncio.gather(*(execute(item) for item in requests))
            for outcome in outcomes:
                if isinstance(outcome, EvaluationFailure):
                    failures.append(outcome)
                else:
                    checks.append(outcome)

        duration_ms = _elapsed_ms(started, self._clock())
        result = aggregate_shadow_evaluation(
            evaluation,
            semantic_checks=tuple(checks),
            failures=tuple(failures),
            duration_ms=duration_ms,
            checker_version=(
                self._checker.version
                if checker_enabled and self._checker is not None
                else None
            ),
        )
        if self._store is not None:
            try:
                await self._store.save(result)
            except Exception as exc:  # persistence must not affect the answer path
                persistence_failure = EvaluationFailure(
                    stage="persistence",
                    message=str(exc) or "shadow evaluation persistence failed",
                    exception_type=type(exc).__name__,
                )
                result = result.model_copy(
                    update={"failures": (*result.failures, persistence_failure)}
                )
        return result

    def submit(
        self,
        evaluation: ShadowEvaluationInput,
        *,
        task_factory: Callable[[Awaitable[ShadowEvaluationResult]], asyncio.Task] = (
            asyncio.create_task
        ),
    ) -> asyncio.Task:
        """Schedule evaluation without awaiting it on the response hot path."""

        return task_factory(self.run(evaluation))


def build_semantic_check_requests(
    evaluation: ShadowEvaluationInput,
) -> tuple[SemanticCheckRequest, ...]:
    """Build citation and correctness requests as independent evaluation axes."""

    graph = evaluation.graph
    claim_index = {claim.claim_id: claim for claim in graph.claims}
    evidence_index = {item.evidence_id: item for item in graph.evidence}
    requests: list[SemanticCheckRequest] = []
    for edge in graph.edges:
        if not edge.bindings:
            continue
        claim = claim_index[edge.claim_id]
        bound_evidence = tuple(
            evidence_index[binding.evidence_id] for binding in edge.bindings
        )
        requests.append(
            SemanticCheckRequest(
                check_id=_check_id("citation_support", claim.claim_id, edge.edge_id),
                scope="citation_support",
                claim=claim,
                edge=edge,
                evidence=bound_evidence,
            )
        )

    if evaluation.references is not None:
        for reference in evaluation.references.claims:
            if reference.claim_id is None or reference.claim_id not in claim_index:
                continue
            claim = claim_index[reference.claim_id]
            requests.append(
                SemanticCheckRequest(
                    check_id=_check_id(
                        "claim_correctness", claim.claim_id, reference.reference_id
                    ),
                    scope="claim_correctness",
                    claim=claim,
                    reference_text=reference.text,
                )
            )
    return tuple(requests)


def aggregate_shadow_evaluation(
    evaluation: ShadowEvaluationInput,
    *,
    semantic_checks: tuple[SemanticCheckResult, ...] = (),
    failures: tuple[EvaluationFailure, ...] = (),
    duration_ms: Decimal = Decimal("0"),
    evaluator_version: str = "claim-attribution-eval-v1",
    checker_version: str | None = None,
) -> ShadowEvaluationResult:
    """Aggregate deterministic and optional semantic judgments without conflation."""

    graph = evaluation.graph
    checks_by_edge = {
        check.edge_id: check
        for check in semantic_checks
        if check.scope == "citation_support" and check.edge_id is not None
    }
    correctness_by_claim = {
        check.claim_id: check
        for check in semantic_checks
        if check.scope == "claim_correctness"
    }
    edges_by_claim: dict[str, list[ClaimEvidenceEdge]] = defaultdict(list)
    for edge in graph.edges:
        edges_by_claim[edge.claim_id].append(edge)

    claim_results: list[ClaimEvaluation] = []
    verifiable_claim_ids = {
        claim.claim_id for claim in graph.claims if claim.verifiability == "verifiable"
    }
    supported_claim_ids: set[str] = set()
    contradicted_claim_ids: set[str] = set()
    insufficient_claim_ids: set[str] = set()
    cited_supported_claim_ids: set[str] = set()
    cited_edges = 0
    supported_cited_edges = 0
    necessity = Counter()
    redundant_citation_edges = 0
    necessity_judged_edges = 0

    for claim in graph.claims:
        edges = edges_by_claim[claim.claim_id]
        relation = _claim_support_relation(claim, edges, checks_by_edge, graph)
        cited = tuple(edge for edge in edges if edge.bindings)
        if claim.claim_id in verifiable_claim_ids:
            if relation == "supports":
                supported_claim_ids.add(claim.claim_id)
            elif relation == "contradicts":
                contradicted_claim_ids.add(claim.claim_id)
            else:
                insufficient_claim_ids.add(claim.claim_id)
        if cited and relation == "supports":
            cited_supported_claim_ids.add(claim.claim_id)

        necessary_ids: set[str] = set()
        redundant_ids: set[str] = set()
        all_evidence_ids: set[str] = set()
        evaluator_versions: set[str] = set()
        for edge in cited:
            cited_edges += 1
            edge_check = checks_by_edge.get(edge.edge_id)
            edge_relation = edge_check.relation if edge_check else edge.relation
            if edge_relation == "supports":
                supported_cited_edges += 1
            evaluator_versions.add(
                edge_check.evaluator_version if edge_check else edge.evaluator
            )
            semantic_necessity = (
                {
                    item.evidence_id: item.necessity
                    for item in edge_check.evidence_necessity
                }
                if edge_check
                else {}
            )
            edge_necessity: list[str] = []
            for binding in edge.bindings:
                all_evidence_ids.add(binding.evidence_id)
                binding_necessity = semantic_necessity.get(
                    binding.evidence_id, binding.necessity
                )
                edge_necessity.append(binding_necessity)
                if binding_necessity == "necessary":
                    necessary_ids.add(binding.evidence_id)
                    necessity["necessary"] += 1
                elif binding_necessity == "redundant":
                    redundant_ids.add(binding.evidence_id)
                    necessity["redundant"] += 1
            judged_necessity = [
                item for item in edge_necessity if item in {"necessary", "redundant"}
            ]
            if judged_necessity:
                necessity_judged_edges += 1
                redundant_citation_edges += int(
                    len(judged_necessity) == len(edge_necessity)
                    and all(item == "redundant" for item in judged_necessity)
                )
        correctness = correctness_by_claim.get(claim.claim_id)
        if correctness is not None:
            evaluator_versions.add(correctness.evaluator_version)
        claim_results.append(
            ClaimEvaluation(
                claim_id=claim.claim_id,
                support_relation=relation,
                correctness_relation=(correctness.relation if correctness else None),
                cited_edge_ids=tuple(edge.edge_id for edge in cited),
                evidence_ids=tuple(sorted(all_evidence_ids)),
                necessary_evidence_ids=tuple(sorted(necessary_ids)),
                redundant_evidence_ids=tuple(sorted(redundant_ids)),
                evaluator_versions=tuple(sorted(evaluator_versions)),
            )
        )

    metrics = [
        _ratio_metric(
            "claim_coverage",
            "claim",
            len(supported_claim_ids),
            len(verifiable_claim_ids),
        ),
        _ratio_metric(
            "citation_precision",
            "citation",
            supported_cited_edges,
            cited_edges,
        ),
        _ratio_metric(
            "citation_recall",
            "citation",
            len(cited_supported_claim_ids & verifiable_claim_ids),
            len(verifiable_claim_ids),
        ),
        _ratio_metric(
            "support_rate",
            "support",
            len(supported_claim_ids),
            len(verifiable_claim_ids),
        ),
        _ratio_metric(
            "contradiction_rate",
            "support",
            len(contradicted_claim_ids),
            len(verifiable_claim_ids),
        ),
        _ratio_metric(
            "insufficient_rate",
            "support",
            len(insufficient_claim_ids),
            len(verifiable_claim_ids),
        ),
        _ratio_metric(
            "evidence_necessity_rate",
            "citation",
            necessity["necessary"],
            necessity["necessary"] + necessity["redundant"],
        ),
        _ratio_metric(
            "redundant_evidence_rate",
            "citation",
            necessity["redundant"],
            necessity["necessary"] + necessity["redundant"],
        ),
        _ratio_metric(
            "redundant_citation_edge_rate",
            "citation",
            redundant_citation_edges,
            necessity_judged_edges,
        ),
    ]

    correctness_checks = tuple(correctness_by_claim.values())
    metrics.append(
        _ratio_metric(
            "correctness_rate",
            "support",
            sum(check.relation == "supports" for check in correctness_checks),
            len(correctness_checks),
        )
    )
    metrics.extend(_reference_metrics(evaluation))
    metrics.append(_formula_metric(graph))
    metrics.append(
        _ratio_metric(
            "evaluation_latency_ms",
            "performance",
            duration_ms,
            Decimal("1"),
        )
    )

    input_digest = _input_digest(evaluation)
    return ShadowEvaluationResult(
        result_id=f"eval_{graph.graph_id}_{uuid.uuid4().hex}",
        graph_id=graph.graph_id,
        graph_hash=graph.graph_hash,
        run_id=graph.run_id,
        session_id=graph.session_id,
        document_id=graph.document_id,
        document_revision=graph.revision,
        evaluator_version=evaluator_version,
        checker_version=checker_version,
        input_digest=input_digest,
        duration_ms=duration_ms,
        metrics=tuple(metrics),
        claims=tuple(claim_results),
        semantic_checks=semantic_checks,
        failures=failures,
        tags={
            **evaluation.tags,
            "semantic_check_status": (
                "not_configured"
                if checker_version is None
                else "partial"
                if semantic_checks
                and any(f.stage == "semantic_check" for f in failures)
                else "failed"
                if any(f.stage == "semantic_check" for f in failures)
                else "completed"
                if semantic_checks
                else "no_eligible_claims"
            ),
            "semantic_checks_completed": str(len(semantic_checks)),
            "semantic_checks_failed": str(
                sum(f.stage == "semantic_check" for f in failures)
            ),
        },
    )


def _claim_support_relation(
    claim: AtomicClaim,
    edges: list[ClaimEvidenceEdge],
    checks_by_edge: dict[str, SemanticCheckResult],
    graph: AttributionGraphSnapshot,
) -> SemanticRelation:
    relations = [
        checks_by_edge[edge.edge_id].relation
        if edge.edge_id in checks_by_edge
        else edge.relation
        for edge in edges
    ]
    if "supports" in relations:
        return "supports"
    if "contradicts" in relations:
        return "contradicts"
    if relations:
        return "insufficient"
    assessment = next(
        (
            item
            for item in graph.assessments
            if item.claim_id == claim.claim_id and item.authoritative
        ),
        None,
    )
    if assessment and assessment.status in {
        "verified_direct",
        "verified_derived",
        "supported_external",
        "user_supplied",
    }:
        return "supports"
    if assessment and assessment.status == "contradicted":
        return "contradicts"
    return "insufficient"


def _reference_metrics(evaluation: ShadowEvaluationInput) -> list[EvaluationMetric]:
    references = evaluation.references
    if references is None:
        return [
            _ratio_metric("retrieval_completeness", "retrieval", 0, 0),
            _ratio_metric("response_completeness", "claim", 0, 0),
            _ratio_metric("answer_span_mean_iou", "localization", 0, 0),
            _ratio_metric("answer_span_f1", "localization", 0, 0),
            _ratio_metric("evidence_span_mean_iou", "localization", 0, 0),
            _ratio_metric("evidence_span_f1", "localization", 0, 0),
        ]

    claim_ids = {claim.claim_id for claim in evaluation.graph.claims}
    matched_references = sum(
        reference.claim_id in claim_ids
        for reference in references.claims
        if reference.claim_id is not None
    )
    relevant = set(references.relevant_evidence_ids)
    retrieved = set(references.retrieved_evidence_ids)
    answer_iou, answer_exact = _answer_localization(evaluation.graph, references)
    evidence_iou, evidence_exact = _evidence_localization(evaluation.graph, references)
    return [
        _ratio_metric(
            "retrieval_completeness",
            "retrieval",
            len(relevant & retrieved),
            len(relevant),
        ),
        _ratio_metric(
            "response_completeness",
            "claim",
            matched_references,
            len(references.claims),
        ),
        _ratio_metric(
            "answer_span_mean_iou",
            "localization",
            answer_iou,
            len(references.answer_spans),
        ),
        _ratio_metric(
            "answer_span_f1",
            "localization",
            Decimal(2 * answer_exact),
            Decimal(len(references.answer_spans) + len(references.answer_spans)),
        ),
        _ratio_metric(
            "evidence_span_mean_iou",
            "localization",
            evidence_iou,
            len(references.evidence_spans),
        ),
        _ratio_metric(
            "evidence_span_f1",
            "localization",
            Decimal(2 * evidence_exact),
            Decimal(len(references.evidence_spans) + len(references.evidence_spans)),
        ),
    ]


def _answer_localization(
    graph: AttributionGraphSnapshot,
    references: EvaluationReferenceSet,
) -> tuple[Decimal, int]:
    predicted = {span.claim_id: span for span in graph.answer_spans}
    total_iou = Decimal("0")
    exact = 0
    for expected in references.answer_spans:
        actual = predicted.get(expected.claim_id)
        if actual is None:
            continue
        total_iou += _answer_span_iou(actual, expected)
        if (
            actual.start == expected.start
            and actual.end == expected.end
            and actual.quote == expected.quote
        ):
            exact += 1
    return total_iou, exact


def _answer_span_iou(actual: AnswerSpan, expected: AnswerSpanReference) -> Decimal:
    if (
        actual.start.block_id != expected.start.block_id
        or actual.end.block_id != expected.end.block_id
        or actual.start.leaf_id != expected.start.leaf_id
        or actual.end.leaf_id != expected.end.leaf_id
    ):
        return Decimal("0")
    if actual.start.leaf_id != actual.end.leaf_id:
        return (
            Decimal("1")
            if (actual.start, actual.end)
            == (
                expected.start,
                expected.end,
            )
            else Decimal("0")
        )
    return _interval_iou(
        actual.start.utf8_offset,
        actual.end.utf8_offset,
        expected.start.utf8_offset,
        expected.end.utf8_offset,
    )


def _evidence_localization(
    graph: AttributionGraphSnapshot,
    references: EvaluationReferenceSet,
) -> tuple[Decimal, int]:
    span_index = {span.span_id: span for span in graph.evidence_spans}
    evidence_index = {item.evidence_id: item for item in graph.evidence}
    total_iou = Decimal("0")
    exact = 0
    for expected in references.evidence_spans:
        evidence = evidence_index.get(expected.evidence_id)
        if evidence is None:
            continue
        candidates = [
            span_index[span_id]
            for span_id in evidence.source_span_ids
            if span_id in span_index
        ]
        candidate_scores = [
            _evidence_span_iou(candidate, expected) for candidate in candidates
        ]
        best = max(candidate_scores, default=Decimal("0"))
        total_iou += best
        exact += int(best == Decimal("1"))
    return total_iou, exact


def _evidence_span_iou(
    actual: TextEvidenceSpan | StructuredEvidenceSpan,
    expected: EvidenceSpanReference,
) -> Decimal:
    if (
        actual.source_id != expected.source_id
        or actual.source_revision != expected.source_revision
    ):
        return Decimal("0")
    if isinstance(actual, StructuredEvidenceSpan):
        return Decimal("1") if expected.locator == actual.locator else Decimal("0")
    if expected.start_byte is None or expected.end_byte is None:
        return Decimal("0")
    return _interval_iou(
        actual.start_byte,
        actual.end_byte,
        expected.start_byte,
        expected.end_byte,
    )


def _interval_iou(
    left_start: int,
    left_end: int,
    right_start: int,
    right_end: int,
) -> Decimal:
    intersection = max(0, min(left_end, right_end) - max(left_start, right_start))
    union = max(left_end, right_end) - min(left_start, right_start)
    if union == 0:
        return Decimal("1") if left_start == right_start else Decimal("0")
    return Decimal(intersection) / Decimal(union)


def _formula_metric(graph: AttributionGraphSnapshot) -> EvaluationMetric:
    evidence_ids = {item.evidence_id for item in graph.evidence}
    formula_index = {formula.formula_id: formula for formula in graph.formulas}
    derived_claims = [claim for claim in graph.claims if claim.claim_type == "derived"]
    complete = 0
    for claim in derived_claims:
        edges = [
            edge
            for edge in graph.edges
            if edge.claim_id == claim.claim_id and edge.support_mode == "derived"
        ]
        if any(
            edge.formula_id in formula_index
            and formula_index[edge.formula_id].output_evidence_id in evidence_ids
            and bool(formula_index[edge.formula_id].input_evidence_ids)
            and not (
                set(formula_index[edge.formula_id].input_evidence_ids) - evidence_ids
            )
            for edge in edges
            if edge.formula_id is not None
        ):
            complete += 1
    return _ratio_metric(
        "formula_provenance_completeness",
        "formula",
        complete,
        len(derived_claims),
    )


def _ratio_metric(
    name: str,
    category: Literal[
        "claim",
        "citation",
        "support",
        "retrieval",
        "localization",
        "formula",
        "performance",
    ],
    numerator: int | Decimal,
    denominator: int | Decimal,
) -> EvaluationMetric:
    numerator_decimal = Decimal(numerator)
    denominator_decimal = Decimal(denominator)
    value = (
        numerator_decimal / denominator_decimal if denominator_decimal != 0 else None
    )
    return EvaluationMetric(
        name=name,
        category=category,
        numerator=numerator_decimal,
        denominator=denominator_decimal,
        value=value,
    )


def _input_digest(evaluation: ShadowEvaluationInput) -> str:
    encoded = json.dumps(
        evaluation.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _check_id(scope: str, claim_id: str, discriminator: str) -> str:
    digest = hashlib.sha256(
        f"{scope}\x00{claim_id}\x00{discriminator}".encode()
    ).hexdigest()
    return f"check_{digest[:24]}"


def _validate_checker_result(
    request: SemanticCheckRequest,
    result: SemanticCheckResult,
) -> None:
    if result.check_id != request.check_id:
        raise ValueError("semantic checker returned a mismatched check_id")
    if result.scope != request.scope or result.claim_id != request.claim.claim_id:
        raise ValueError("semantic checker returned a mismatched request identity")
    expected_edge_id = request.edge.edge_id if request.edge else None
    if result.edge_id != expected_edge_id:
        raise ValueError("semantic checker returned a mismatched edge_id")
    requested_evidence = {item.evidence_id for item in request.evidence}
    returned_evidence = {item.evidence_id for item in result.evidence_necessity}
    if returned_evidence - requested_evidence:
        raise ValueError("semantic checker judged evidence outside the request")


def _elapsed_ms(started: float, finished: float) -> Decimal:
    return Decimal(str(max(0.0, finished - started))) * Decimal("1000")


def _nearest_rank(values: list[Decimal], percentile: Decimal) -> Decimal | None:
    if not values:
        return None
    rank = max(1, math.ceil(float(percentile * len(values))))
    return values[rank - 1]


__all__ = [
    "AnswerSpanReference",
    "EvaluationFailure",
    "EvaluationMetric",
    "EvaluationReferenceSet",
    "EvidenceNecessityResult",
    "EvidenceSpanReference",
    "LatencyAccumulator",
    "LatencySummary",
    "ReferenceClaim",
    "SemanticCheckRequest",
    "SemanticCheckResult",
    "SemanticChecker",
    "ShadowEvaluationInput",
    "ShadowEvaluationResult",
    "ShadowEvaluationRunner",
    "ShadowEvaluationStore",
    "aggregate_shadow_evaluation",
    "build_semantic_check_requests",
]
