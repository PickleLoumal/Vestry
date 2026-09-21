from __future__ import annotations

import hashlib
from vestry.attribution.identity import source_record_id, evidence_content_fingerprint, formula_record_id
from decimal import Decimal

import pytest

from vestry.attribution.contracts import (
    AnswerSpan,
    AtomicClaim,
    AttributionGraphSnapshot,
    ClaimAssessment,
    ClaimEvidenceEdge,
    DocPoint,
    EvidenceBinding,
    EvidenceItem,
    FormulaRecord,
    SourceRecord,
    StructuredEvidenceSpan,
)
from vestry.attribution.evaluation import (
    AnswerSpanReference,
    EvaluationReferenceSet,
    EvidenceSpanReference,
    LatencyAccumulator,
    ReferenceClaim,
    SemanticCheckRequest,
    SemanticCheckResult,
    ShadowEvaluationInput,
    ShadowEvaluationRunner,
    aggregate_shadow_evaluation,
)


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _graph() -> AttributionGraphSnapshot:
    source = SourceRecord(
        source_id="source-1",
        source_kind="ledger",
        title="Ledger snapshot",
        source_revision="rev-1",
        content_hash=_sha("source"),
        metadata={"origin_run_id": "run-1"},
    )
    source = source.model_copy(update={"source_id": source_record_id(source=source)})
    evidence = []
    evidence_spans = []
    for ordinal in range(1, 7):
        evidence_id = f"e{ordinal}"
        span_id = f"es{ordinal}"
        evidence_spans.append(
            StructuredEvidenceSpan(
                span_id=span_id,
                source_id=source.source_id,
                source_revision=source.source_revision,
                locator=f"$.facts[{ordinal}]",
                value_hash=_sha(f"value-{ordinal}"),
            )
        )
        evidence.append(
            EvidenceItem(
                evidence_id=evidence_id,
                origin_run_id="run-1",
                origin_call_id="call-1",
                tool_name="ledger_query",
                source="ledger",
                kind="fact",
                label=f"Fact {ordinal}",
                display_value=str(ordinal),
                source_revision="rev-1",
                locator=f"$.facts[{ordinal}]",
                fingerprint=_sha(evidence_id),
                source_span_ids=(span_id,),
            )
        )

    claim_specs = (
        ("c1", "Direct fact", "numeric", "verified_direct"),
        ("c2", "Joint conclusion", "comparative", "verified_direct"),
        ("c3", "Unsupported statement", "qualitative", "unsupported"),
        ("c4", "Contradicted statement", "qualitative", "contradicted"),
        ("c5", "Derived result", "derived", "verified_derived"),
    )
    claims = []
    answer_spans = []
    for ordinal, (claim_id, text, claim_type, _) in enumerate(claim_specs):
        span_id = f"as{ordinal + 1}"
        leaf_id = f"leaf-{ordinal + 1}"
        claims.append(
            AtomicClaim(
                claim_id=claim_id,
                ordinal=ordinal,
                claim_text=text,
                answer_span_id=span_id,
                claim_type=claim_type,
                verifiability="verifiable",
            )
        )
        answer_spans.append(
            AnswerSpan(
                span_id=span_id,
                claim_id=claim_id,
                start=DocPoint(
                    block_id=f"block-{ordinal + 1}",
                    container_id=f"block-{ordinal + 1}",
                    leaf_id=leaf_id,
                    utf8_offset=0,
                    affinity="before",
                ),
                end=DocPoint(
                    block_id=f"block-{ordinal + 1}",
                    container_id=f"block-{ordinal + 1}",
                    leaf_id=leaf_id,
                    utf8_offset=len(text.encode("utf-8")),
                    affinity="after",
                ),
                quote=text,
                quote_hash=_sha(text),
            )
        )

    def binding(evidence_id: str, necessity: str = "unknown") -> EvidenceBinding:
        ordinal = int(evidence_id[1:])
        return EvidenceBinding(
            evidence_id=evidence_id,
            value_mention_ids=(f"m-{evidence_id}",),
            evidence_span_ids=(f"es{ordinal}",),
            necessity=necessity,
        )

    edges = (
        ClaimEvidenceEdge(
            edge_id="edge-1",
            claim_id="c1",
            relation="supports",
            support_mode="direct",
            bindings=(binding("e1", "necessary"),),
            confidence=1.0,
            evaluator="deterministic",
        ),
        ClaimEvidenceEdge(
            edge_id="edge-2",
            claim_id="c2",
            relation="supports",
            support_mode="joint",
            bindings=(binding("e2", "necessary"), binding("e3", "redundant")),
            confidence=0.9,
            evaluator="semantic",
        ),
        ClaimEvidenceEdge(
            edge_id="edge-3",
            claim_id="c3",
            relation="insufficient",
            support_mode="direct",
            confidence=1.0,
            evaluator="deterministic",
        ),
        ClaimEvidenceEdge(
            edge_id="edge-4",
            claim_id="c4",
            relation="contradicts",
            support_mode="direct",
            bindings=(binding("e4"),),
            confidence=0.95,
            evaluator="semantic",
        ),
        ClaimEvidenceEdge(
            edge_id="edge-5",
            claim_id="c5",
            relation="supports",
            support_mode="derived",
            bindings=(
                binding("e5", "necessary"),
                binding("e1", "necessary"),
            ),
            formula_id="formula-1",
            confidence=1.0,
            evaluator="formula",
        ),
    )
    statuses = {claim_id: status for claim_id, _, _, status in claim_specs}
    assessments = tuple(
        ClaimAssessment(
            assessment_id=f"assessment-{claim.claim_id}",
            claim_id=claim.claim_id,
            status=statuses[claim.claim_id],
            edge_ids=tuple(
                edge.edge_id for edge in edges if edge.claim_id == claim.claim_id
            ),
            confidence=1.0,
        )
        for claim in claims
    )
    formula = FormulaRecord(
        formula_id="formula-1",
        output_evidence_id="e5",
        input_evidence_ids=("e1", "e2"),
        expression="e1 + e2",
        evaluator_version="decimal-expression-v1",
    )
    evidence = [item.model_copy(update={"fingerprint": evidence_content_fingerprint(item)}) for item in evidence]
    formula = formula.model_copy(update={"formula_id": formula_record_id(formula)})
    edges = tuple(edge.model_copy(update={"formula_id": formula.formula_id}) if edge.formula_id else edge for edge in edges)
    return AttributionGraphSnapshot.create(
        graph_id="graph-1",
        run_id="run-1",
        session_id="session-1",
        document_id="document-1",
        revision=1,
        sources=(source,),
        evidence=tuple(evidence),
        evidence_spans=tuple(evidence_spans),
        claims=tuple(claims),
        answer_spans=tuple(answer_spans),
        edges=edges,
        assessments=assessments,
        formulas=(formula,),
        issues=(),
        metrics=(),
    )


def _references(graph: AttributionGraphSnapshot) -> EvaluationReferenceSet:
    answer_span = graph.answer_spans[0]
    return EvaluationReferenceSet(
        claims=(
            ReferenceClaim(reference_id="r1", claim_id="c1", text="Direct fact"),
            ReferenceClaim(reference_id="r2", claim_id="c2", text="Joint conclusion"),
            ReferenceClaim(reference_id="r3", claim_id="c5", text="Derived result"),
            ReferenceClaim(reference_id="r4", text="A missing expected claim"),
        ),
        relevant_evidence_ids=("e1", "e2", "outside-evidence"),
        retrieved_evidence_ids=("e1", "e2", "e6"),
        answer_spans=(
            AnswerSpanReference(
                claim_id="c1",
                start=answer_span.start,
                end=answer_span.end,
                quote=answer_span.quote,
            ),
        ),
        evidence_spans=(
            EvidenceSpanReference(
                evidence_id="e1",
                source_id=graph.sources[0].source_id,
                source_revision="rev-1",
                locator="$.facts[1]",
            ),
        ),
    )


def test_deterministic_aggregation_keeps_claim_citation_and_retrieval_axes_separate():
    graph = _graph()
    result = aggregate_shadow_evaluation(
        ShadowEvaluationInput(graph=graph, references=_references(graph))
    )

    metrics = {metric.name: metric for metric in result.metrics}
    assert metrics["claim_coverage"].value == Decimal("0.6")
    assert metrics["citation_precision"].value == Decimal("0.75")
    assert metrics["citation_recall"].value == Decimal("0.6")
    assert metrics["support_rate"].value == Decimal("0.6")
    assert metrics["contradiction_rate"].value == Decimal("0.2")
    assert metrics["insufficient_rate"].value == Decimal("0.2")
    assert metrics["evidence_necessity_rate"].value == Decimal("0.8")
    assert metrics["redundant_evidence_rate"].value == Decimal("0.2")
    assert metrics["redundant_citation_edge_rate"].value == Decimal("0")
    assert metrics["retrieval_completeness"].value == Decimal(
        "0.6666666666666666666666666667"
    )
    assert metrics["response_completeness"].value == Decimal("0.75")
    assert metrics["formula_provenance_completeness"].value == Decimal("1")
    assert metrics["answer_span_mean_iou"].value == Decimal("1")
    assert metrics["answer_span_f1"].value == Decimal("1")
    assert metrics["evidence_span_mean_iou"].value == Decimal("1")
    assert metrics["evidence_span_f1"].value == Decimal("1")
    assert metrics["correctness_rate"].value is None

    by_claim = {claim.claim_id: claim for claim in result.claims}
    assert by_claim["c2"].support_relation == "supports"
    assert by_claim["c2"].necessary_evidence_ids == ("e2",)
    assert by_claim["c2"].redundant_evidence_ids == ("e3",)
    assert by_claim["c3"].support_relation == "insufficient"
    assert by_claim["c4"].support_relation == "contradicts"


class _Checker:
    version = "test-checker-v1"

    def __init__(self, failing_claim_ids: set[str] | None = None):
        self.failing_claim_ids = failing_claim_ids or set()

    async def check(self, request: SemanticCheckRequest) -> SemanticCheckResult:
        if request.claim.claim_id in self.failing_claim_ids:
            raise RuntimeError("checker unavailable")
        relation = (
            "contradicts" if request.claim.claim_id in {"c4", "c5"} else "supports"
        )
        return SemanticCheckResult(
            check_id=request.check_id,
            scope=request.scope,
            claim_id=request.claim.claim_id,
            edge_id=request.edge.edge_id if request.edge else None,
            relation=relation,
            confidence=Decimal("0.9"),
            evaluator_version=self.version,
        )


class _Store:
    def __init__(self, *, fail: bool = False):
        self.fail = fail
        self.saved = []

    async def save(self, result):
        if self.fail:
            raise RuntimeError("warehouse unavailable")
        self.saved.append(result)


@pytest.mark.asyncio
async def test_shadow_runner_is_fail_open_and_never_mutates_the_attribution_graph():
    graph = _graph()
    original_hash = graph.graph_hash
    store = _Store(fail=True)
    runner = ShadowEvaluationRunner(
        checker=_Checker(failing_claim_ids={"c4"}),
        store=store,
        clock=lambda: 100.0,
    )

    result = await runner.run(
        ShadowEvaluationInput(graph=graph, references=_references(graph))
    )

    assert graph.graph_hash == original_hash
    assert {failure.stage for failure in result.failures} == {
        "semantic_check",
        "persistence",
    }
    assert any(check.scope == "citation_support" for check in result.semantic_checks)
    assert any(check.scope == "claim_correctness" for check in result.semantic_checks)
    metrics = {metric.name: metric for metric in result.metrics}
    assert metrics["correctness_rate"].value == Decimal(
        "0.6666666666666666666666666667"
    )


def test_latency_accumulator_reports_nearest_rank_percentiles():
    accumulator = LatencyAccumulator()
    for value in (10, 20, 30, 40, 100):
        accumulator.record(value)

    summary = accumulator.snapshot()

    assert summary.count == 5
    assert summary.p50_ms == Decimal("30")
    assert summary.p90_ms == Decimal("100")
