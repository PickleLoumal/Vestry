"""The live authoring boundary preserves quantities and binds explicit occurrences."""

# ruff: noqa: RUF001
from decimal import Decimal

import pytest

from vestry.attribution.run import AttributionRun
from vestry.attribution.anchors import value_anchor
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.references import model_references_in, rebind_model_references
from vestry.runtime.loop.execution import _compile_answer_for_delivery


@pytest.fixture
def snapshot():
    run = AttributionRun.open(run_id="visible-values", session_id="placement")
    run.ingest_tool_result(
        call_id="monthly",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label=month,
                display_value="HKD 29,513.65/月",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("29513.65"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    per_unit="month",
                    temporal_scope=month,
                ),
                source_revision="fixture-1",
                locator=f"months/{month}",
            )
            for month in ("2026-04", "2026-05", "2026-06")
        ],
    )
    return run.freeze()


def compile_draft(draft, snapshot):
    answer, issues = _compile_answer_for_delivery(
        draft=draft, snapshot=snapshot, visibility="user"
    )
    return answer, (*issues, *answer.attribution.issues)


def test_monthly_values_keep_every_independent_and_repeated_occurrence(snapshot):
    draft = (
        "4 月收入 [HKD 29,513.65/月](value:v1)。\n\n"
        "5、6 月收入分别是 [HKD 29,513.65/月](value:v2)、"
        "[HKD 29,513.65/月](value:v3)。\n\n"
        "再次列出 4 月收入 [HKD 29,513.65/月](value:v1)。"
    )
    answer, issues = compile_draft(draft, snapshot)
    nodes = [
        n
        for block in answer.document.blocks
        for n in block.inlines
        if n.type == "evidence_value"
    ]
    assert answer.document.plain_text.count("29,513.65") == 4
    assert len(nodes) == len({n.mention_id for n in nodes}) == 4
    assert len({n.evidence_id for n in nodes}) == 3
    assert not {issue.code for issue in issues} & {
        "DETACHED_VALUE_MARKER",
        "ADJACENT_IDENTICAL_VALUE_DISPLAY",
    }


@pytest.mark.parametrize(
    "draft",
    [
        "月均收入 29,513.65 HKD/月 [value:v1]。",
        "月均收入 29,513.65 HKD/月，储蓄空间有限 [value:v1][value:v2][value:v3]。",
    ],
)
def test_legacy_textless_references_cannot_insert_any_amount(draft, snapshot):
    answer, issues = compile_draft(draft, snapshot)
    assert answer.document.plain_text.count("29,513.65") == 1
    assert "HKD 29,513.65/月" not in answer.document.plain_text
    assert "LEGACY_VALUE_MARKER" in {issue.code for issue in issues}


@pytest.mark.parametrize(
    ("label", "ref", "code"),
    [
        ("HKD 99.00", "v1", "VALUE_LABEL_MISMATCH"),
        ("HKD 29,513.65/月", "v999", "UNKNOWN_EVIDENCE_ALIAS"),
    ],
)
def test_invalid_annotation_keeps_authored_value_unbound(label, ref, code, snapshot):
    answer, issues = compile_draft(f"收入 [{label}](value:{ref})。", snapshot)
    assert answer.document.plain_text == f"收入 {label}。"
    assert not answer.attribution.edges
    matching = [issue for issue in issues if issue.code == code]
    assert matching and matching[0].claim_id == answer.attribution.claims[0].claim_id


def test_equal_values_on_their_own_line_remain_visible(snapshot):
    answer, _ = compile_draft(
        "各月收入如下。\n\n[HKD 29,513.65/月](value:v1)、"
        "[HKD 29,513.65/月](value:v2)。",
        snapshot,
    )
    assert answer.document.plain_text.count("29,513.65") == 2


def test_authoring_keeps_user_assumptions_and_period_units(snapshot):
    answer, _ = compile_draft(
        "2026 年按 30% 计算，月收入 [HKD 29,513.65/月](value:v1)。", snapshot
    )
    assert answer.document.plain_text == "2026 年按 30% 计算，月收入 HKD 29,513.65/月。"
    assert len(answer.attribution.edges) == 1


def test_value_annotation_in_a_table_header_keeps_its_binding(snapshot):
    answer, _ = compile_draft(
        "| 收入 [HKD 29,513.65/月](value:v1) |\n|---|\n| 明细 |", snapshot
    )
    assert any(
        node.type == "evidence_value"
        for cell in answer.document.blocks[0].header
        for node in cell.inlines
    )


def test_incomplete_annotation_preserves_label_without_exposing_destination(snapshot):
    answer, issues = compile_draft("收入 [HKD 29,513.65/月](value:v", snapshot)
    assert answer.document.plain_text == "收入 HKD 29,513.65/月"
    assert "MALFORMED_ATTRIBUTION_MARKER" in {issue.code for issue in issues}


def test_rebinding_changes_only_reference_destinations():
    text = "收入 [HKD 29,513.65/月](value:v1)，对比 [cite:v2]。"
    assert model_references_in(text) == {"v1", "v2"}
    assert rebind_model_references(text, {"v1": "v7", "v2": "v8"}) == (
        "收入 [HKD 29,513.65/月](value:v7)，对比 [cite:v8]。"
    )
    with pytest.raises(KeyError):
        rebind_model_references(text, {"v2": "v8"})


def test_anchor_escapes_markdown_label_without_changing_quantity():
    assert value_anchor("v1", "HKD 29,513.65/月").endswith("](value:v1)")
