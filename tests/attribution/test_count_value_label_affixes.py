"""Explicit count labels retain lexical affixes and exact quantity identity."""

from decimal import Decimal

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    AttributedAnswer,
    CanonicalQuantity,
    EvidenceDraft,
)
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.run import AttributionRun
from vestry.runtime.loop.execution import _compile_answer_for_delivery
from vestry.runtime.transcript_items import model_visible_answer_text


def _source(*values, dimension="count"):
    dimensions = (dimension,) * len(values) if isinstance(dimension, str) else dimension
    run = AttributionRun.open(
        run_id="count-affixes", session_id="count-affixes-session"
    )
    handles = run.ingest_tool_result(
        call_id="synthetic-count-source",
        tool_name="ledger",
        drafts=tuple(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Synthetic record count",
                display_value=value,
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(value),
                    dimension=source_dimension,
                    canonical_unit="count" if source_dimension == "count" else "1",
                    measure="record_count" if source_dimension == "count" else None,
                    entity_scope=f"synthetic:record-{index}",
                ),
                source_revision="synthetic-count-revision",
                locator=f"records.{index}.count",
            )
            for index, (value, source_dimension) in enumerate(
                zip(values, dimensions, strict=True)
            )
        ),
    )
    return run.freeze(), handles


def _model_compile(markdown, snapshot):
    return _compile_answer_for_delivery(
        draft=markdown, snapshot=snapshot, visibility="user"
    )[0]


def _bindings(answer):
    return tuple(
        binding for edge in answer.attribution.edges for binding in edge.bindings
    )


@pytest.mark.parametrize(
    ("value", "dimension", "unit", "per_unit", "display", "label", "valid"),
    [
        ("80", "currency", "CNY", "quarter", "80.00 CNY/quarter", "80 CNY/季", True),
        ("80", "currency", "CNY", "quarter", "80.00 CNY/quarter", "80 CNY/月", False),
        ("9.1425939306358", "ratio", "ratio", None, "9.14", "9.14倍", True),
        ("9.1425939306358", "ratio", "ratio", None, "9.14", "9.14 times", True),
        ("9.1425939306358", "ratio", "ratio", None, "9.14", "9.15倍", False),
        ("9.14", "scalar", "1", None, "9.14", "9.14倍", False),
        ("788", "currency", "HKD", None, "788.00 HKD", "788.00 HKD/年", False),
        (
            "-13234.11",
            "currency",
            "HKD",
            None,
            "-13,234.11 HKD",
            "13,234.11 HKD",
            False,
        ),
    ],
)
def test_quantity_affixes_preserve_the_producer_dimension_and_frequency(
    value, dimension, unit, per_unit, display, label, valid
):
    run = AttributionRun.open(run_id="quantity-labels", session_id="synthetic")
    (handle,) = run.ingest_tool_result(
        call_id="source",
        tool_name="ledger",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Scoped value",
                display_value=display,
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(value),
                    dimension=dimension,
                    canonical_unit=unit,
                    per_unit=per_unit,
                    currency=unit if dimension == "currency" else None,
                ),
                source_revision="synthetic-v1",
                locator="value",
            ),
        ),
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"Result: {value_anchor(handle.alias, label)}.",
        evidence=run.freeze(),
    )
    codes = {issue.code for issue in answer.attribution.issues}
    if valid:
        assert not codes
        assert len(_bindings(answer)) == 1
        assert _bindings(answer)[0].evidence_id == handle.evidence_id
        if dimension == "ratio":
            assert answer.document.plain_text == f"Result: {label}."
    else:
        assert "VALUE_LABEL_MISMATCH" in codes
        assert not _bindings(answer)


@pytest.mark.parametrize("layout", ["prose", "table", "bold"])
@pytest.mark.parametrize(
    ("value", "label"),
    [
        ("2", "第 2 期"),
        ("2", "第  2  期"),
        ("2", "第2期"),
        ("24", "24 期"),
        ("24", "24期"),
        ("24", "24 笔"),
        ("24", "24 transactions"),
    ],
)
def test_explicit_count_affixes_survive_compiler_and_model_visible_roundtrip(
    value, label, layout
):
    snapshot, (handle,) = _source(value)
    (item,) = snapshot.evidence
    original_snapshot = snapshot.model_dump_json()
    marker = value_anchor(handle.alias, label)
    if layout == "table":
        draft = f"| Count |\n| --- |\n| {marker} |"
        expected_plain = "Count\n" + label
    elif layout == "bold":
        draft = f"**{marker}**"
        expected_plain = label
    else:
        draft = f"Synthetic count: {marker}."
        expected_plain = f"Synthetic count: {label}."

    before = AnswerAttributor.compile(raw_markdown=draft, evidence=snapshot)
    assert before.document.plain_text == expected_plain
    rendered = model_visible_answer_text(
        before.document,
        before.attribution,
        evidence_references={item.evidence_id: "v1"},
    )
    after = _model_compile(rendered, snapshot)
    for answer in (before, after):
        assert answer.document.plain_text == expected_plain
        assert not answer.attribution.issues
        assert answer.attribution.evidence == (item,)
        (binding,) = _bindings(answer)
        assert binding.evidence_id == item.evidence_id
        assert binding.evidence_span_ids == item.source_span_ids
        assert binding.role == "premise"
        assert len(binding.value_mention_ids) == 1
        report = GuardianAgent().validate(answer)
        assert report.checked_mention_count == 1
        assert not report.issues
        nodes = (
            answer.document.blocks[0].rows[0][0].inlines
            if layout == "table"
            else answer.document.blocks[0].inlines
        )
        (value_node,) = [node for node in nodes if node.type == "evidence_value"]
        assert value_node.evidence_id == item.evidence_id
        if layout == "bold":
            assert all(
                node.marks == ("strong",)
                for node in nodes
                if node.type in {"text", "evidence_value"}
            )
        assert AttributedAnswer.model_validate_json(answer.model_dump_json()) == answer
    assert snapshot.model_dump_json() == original_snapshot


@pytest.mark.parametrize(
    ("value", "label"),
    [
        ("2", "第 3 期"),
        ("24", "23 期"),
        ("24", "-24 期"),
        ("24", "\u221224 笔"),
        ("24", "24 HKD"),
        ("24", "24 months"),
        ("24", "24%"),
        ("24", "24 期 / 2 期"),
        ("24", "24 transactions completed"),
        ("24", "Already completed 24 transactions"),
        ("24.4", "24 笔"),
        ("23.6", "24 transactions"),
        ("2", "第 2.0 期"),
        ("24", "24.0 期"),
        ("24", "24.00 笔"),
        ("2", "第 2.5 期"),
        ("2", "第 02 期"),
    ],
    ids=[
        "wrong-ordinal",
        "wrong-count",
        "wrong-sign",
        "unicode-minus",
        "currency",
        "duration",
        "percent",
        "multiple-numbers",
        "trailing-predicate",
        "leading-predicate",
        "rounded-down-count",
        "rounded-up-count",
        "decimal-ordinal",
        "decimal-count",
        "decimal-existing-classifier",
        "fractional-ordinal",
        "leading-zero-ordinal",
    ],
)
def test_count_label_cannot_change_quantity_sign_dimension_or_claim_content(
    value, label
):
    snapshot, (handle,) = _source(value)
    answer = AnswerAttributor.compile(
        raw_markdown=value_anchor(handle.alias, label), evidence=snapshot
    )
    assert answer.document.plain_text == label
    assert answer.attribution.evidence == ()
    assert _bindings(answer) == ()
    assert "VALUE_LABEL_MISMATCH" in {issue.code for issue in answer.attribution.issues}
    assert GuardianAgent().validate(answer).checked_mention_count == 0


def test_wrong_reference_does_not_switch_to_other_source_with_matching_count():
    snapshot, (_, other) = _source("24", "2")
    answer = AnswerAttributor.compile(
        raw_markdown=value_anchor(other.alias, "24 期"), evidence=snapshot
    )
    assert answer.document.plain_text == "24 期"
    assert answer.attribution.evidence == ()
    assert _bindings(answer) == ()
    assert "VALUE_LABEL_MISMATCH" in {issue.code for issue in answer.attribution.issues}


def test_equal_number_wrong_dimension_reference_cannot_switch_to_the_count_source():
    snapshot, (_, scalar) = _source("24", "24", dimension=("count", "scalar"))
    answer = AnswerAttributor.compile(
        raw_markdown=value_anchor(scalar.alias, "24 期"), evidence=snapshot
    )
    assert answer.document.plain_text == "24 期"
    assert answer.attribution.evidence == ()
    assert _bindings(answer) == ()
    assert "VALUE_LABEL_MISMATCH" in {issue.code for issue in answer.attribution.issues}


@pytest.mark.parametrize("label", ["第 2 期", "2 期", "2 笔"])
def test_scalar_cannot_gain_count_semantics_from_an_authored_classifier(label):
    snapshot, (handle,) = _source("2", dimension="scalar")
    answer = AnswerAttributor.compile(
        raw_markdown=value_anchor(handle.alias, label), evidence=snapshot
    )
    assert answer.document.plain_text == label
    assert answer.attribution.evidence == ()
    assert _bindings(answer) == ()
    assert "VALUE_LABEL_MISMATCH" in {issue.code for issue in answer.attribution.issues}


def test_bound_count_label_cannot_fabricate_missing_source_proof():
    snapshot, (handle,) = _source("2")
    answer = AnswerAttributor.compile(
        raw_markdown=value_anchor(handle.alias, "第 2 期"), evidence=snapshot
    )
    assert answer.document.plain_text == "第 2 期"
    assert GuardianAgent().validate(answer).checked_mention_count == 1
    checked = verify_answer_snapshot(
        answer, interaction_id=snapshot.run_id, source_snapshots=()
    )
    assert checked.status == "unverifiable"
    (evidence,) = checked.evidence
    assert evidence.evidence_id == handle.evidence_id
    assert evidence.status == "unverifiable"
    assert evidence.verified_confidence is None
    assert "TOOL_RESULT_SNAPSHOT_MISSING" in evidence.reason_codes


@pytest.mark.parametrize("layout", ["prose", "table", "bold"])
@pytest.mark.parametrize(
    ("label", "suffix"),
    [("第 2", " HKD"), ("2 期", " / HKD"), ("第 2 期", " / HKD")],
    ids=[
        "ordinal-currency",
        "classifier-per-currency",
        "ordinal-classifier-per-currency",
    ],
)
def test_count_affix_demotion_preserves_original_text_without_duplicate_affixes(
    label, suffix, layout
):
    snapshot, (handle,) = _source("2")
    authored = label + suffix
    annotated = value_anchor(handle.alias, label) + suffix
    if layout == "table":
        draft = f"| Count |\n| --- |\n| {annotated} |"
        expected_plain = "Count\n" + authored
    else:
        draft = f"**{annotated}**" if layout == "bold" else annotated
        expected_plain = authored

    before = AnswerAttributor.compile(raw_markdown=draft, evidence=snapshot)
    assert before.document.plain_text == expected_plain
    assert any(
        issue.code == "VALUE_LABEL_MISMATCH" and issue.evidence_id == handle.evidence_id
        for issue in before.attribution.issues
    )
    report = GuardianAgent().validate(before)
    assert "VALUE_LABEL_MISMATCH" in {issue.code for issue in report.issues}
    assert report.checked_mention_count == 0
    assert AttributedAnswer.model_validate_json(before.model_dump_json()) == before

    rendered = model_visible_answer_text(
        before.document,
        before.attribution,
        evidence_references={handle.evidence_id: "v1"},
    )
    after = _model_compile(rendered, snapshot)
    # Markdown replay contains the downgraded text, not the rejected value link.
    for answer in (before, after):
        assert answer.document.plain_text == expected_plain
        assert answer.attribution.evidence == ()
        assert _bindings(answer) == ()
        assert GuardianAgent().validate(answer).checked_mention_count == 0
        nodes = (
            answer.document.blocks[0].rows[0][0].inlines
            if layout == "table"
            else answer.document.blocks[0].inlines
        )
        assert not any(node.type == "evidence_value" for node in nodes)
        if layout == "bold":
            assert all(
                node.marks == ("strong",) for node in nodes if node.type == "text"
            )
