"""The live authoring boundary preserves quantities and binds explicit occurrences."""

# ruff: noqa: RUF001
from decimal import Decimal

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.attribution.anchors import value_anchor
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.references import model_references_in, rebind_model_references
from vestry.attribution.run import AttributionRun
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


def test_source_citation_does_not_bind_an_adjacent_bare_amount(snapshot):
    answer, _ = compile_draft("月均收入 29,513.65 HKD/月 [cite:v1]。", snapshot)
    assert answer.document.plain_text.count("29,513.65") == 1
    assert "HKD 29,513.65/月" not in answer.document.plain_text
    report = GuardianAgent().validate(answer)
    assert "BARE_QUANTITY" in {issue.code for issue in report.issues}


@pytest.mark.parametrize(
    "label", ["4.07 pp", "4.07 percentage points", "4.07 个百分点"]
)
def test_percentage_points_bind_without_becoming_relative_percent(label):
    run = AttributionRun.open(run_id="points", session_id="points")
    run.ingest_tool_result(
        call_id="gap",
        tool_name="source",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Rate difference",
                display_value="4.07 pp",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("4.07"),
                    dimension="percentage",
                    canonical_unit="percentage_point",
                ),
                source_revision="points",
                locator="gap",
            )
        ],
    )
    answer, issues = compile_draft(f"目标差额 [{label}](value:v1)。", run.freeze())
    assert len(answer.attribution.edges) == 1
    assert not issues
    assert GuardianAgent().validate(answer).is_valid
    wrong, issues = compile_draft("目标差额 [4.07%](value:v1)。", run.freeze())
    assert not wrong.attribution.edges
    assert "VALUE_LABEL_MISMATCH" in {issue.code for issue in issues}


def test_value_selection_renders_only_the_selected_producer_quantity(snapshot):
    answer, _ = compile_draft("月均收入 [value:v1]。", snapshot)
    assert answer.document.plain_text == "月均收入 HKD 29,513.65/月。"
    assert len(answer.attribution.edges) == 1
    report = GuardianAgent().validate(answer)
    assert "BARE_QUANTITY" not in {issue.code for issue in report.issues}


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


@pytest.mark.parametrize(
    "label",
    ["HKD +29,513.65/月", "+29,513.65 HKD/月", "29,513.65 HKD/month"],
)
def test_explicit_positive_sign_preserves_the_quantity_reference(label, snapshot):
    answer, issues = compile_draft(f"收入 [{label}](value:v1)。", snapshot)
    assert answer.document.plain_text == "收入 HKD 29,513.65/月。"
    assert len(answer.attribution.edges) == 1
    assert "VALUE_LABEL_MISMATCH" not in {issue.code for issue in issues}


@pytest.mark.parametrize(
    "label",
    [
        "HKD -29,513.65/月",
        "HKD −29,513.65/月",
        "HKD +29,513.66/月",
        "USD +29,513.65/月",
        "HKD +29,513.65/年",
    ],
)
def test_sign_normalization_does_not_rewrite_number_currency_or_period(label, snapshot):
    answer, issues = compile_draft(f"收入 [{label}](value:v1)。", snapshot)
    assert answer.document.plain_text == f"收入 {label}。"
    assert not answer.attribution.edges
    assert "VALUE_LABEL_MISMATCH" in {issue.code for issue in issues}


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


def test_anchor_selects_identity_without_reauthoring_its_display():
    assert value_anchor("v1", "HKD 29,513.65/月") == "[HKD 29,513.65/月](value:v1)"


def test_recipe_rebinding_keeps_source_and_local_variable_scopes_separate():
    recipe = {
        "results": {
            "values": [
                {"key": "v9", "kind": "simulation", "value": "3", "unit": "month"},
                {
                    "key": "local_v9",
                    "kind": "simulation",
                    "value": "2",
                    "unit": "count",
                },
                {"key": "average", "derivation": {"expression": "v114 / v9"}},
                {
                    "key": "other",
                    "derivation": {
                        "expression": "round(v121 / local_v9, 2)",
                        "inputs": [{"name": "v121"}],
                    },
                },
            ]
        }
    }
    assert model_references_in(recipe) == {"v114", "v121"}
    rebound = rebind_model_references(recipe, {"v114": "v9", "v121": "v10"})
    values = rebound["results"]["values"]
    assert values[0]["key"] == "local_v9_"
    assert values[2]["derivation"]["expression"] == "v9 / local_v9_"
    assert values[3]["derivation"] == {
        "expression": "round(v10 / local_v9, 2)",
        "inputs": [{"name": "v10"}],
    }
    assert model_references_in(rebound) == {"v9", "v10"}
    assert recipe["results"]["values"][0]["key"] == "v9"


def test_rebinding_script_inputs_preserves_code_and_filename_aliases():
    arguments = {
        "cmd": "cat v1.json; echo '[value:v2]' > note.txt",
        "inputs": ["v1", {"name": "v2", "selection": "record", "evidence_ref": "v3"}],
        "results": {
            "values": [
                {
                    "key": "gap",
                    "derivation": {"expression": "v1 - v4", "inputs": ["v1", "v4"]},
                }
            ]
        },
    }
    assert model_references_in(arguments) == {"v1", "v3", "v4"}
    rebound = rebind_model_references(arguments, {"v1": "v2", "v3": "v1", "v4": "v5"})
    assert rebound["cmd"] == arguments["cmd"]
    assert rebound["inputs"] == [
        {"name": "v1", "selection": "value", "evidence_ref": "v2"},
        {"name": "v2", "selection": "record", "evidence_ref": "v1"},
        {"name": "v4", "selection": "value", "evidence_ref": "v5"},
    ]
    assert rebound["results"] == arguments["results"]


def test_failed_formula_rebinds_operands_without_accepting_invalid_arithmetic():
    from vestry.attribution.formula_semantics import evaluate_decimal_expression

    arguments = {
        "results": {
            "values": [{"key": "failed", "derivation": {"expression": "(v1 + v2"}}]
        }
    }
    assert model_references_in(arguments) == {"v1", "v2"}
    rebound = rebind_model_references(arguments, {"v1": "v8", "v2": "v9"})
    expression = rebound["results"]["values"][0]["derivation"]["expression"]
    assert expression == "(v8 + v9"
    with pytest.raises(ValueError, match="invalid expression syntax"):
        evaluate_decimal_expression(expression, ())
