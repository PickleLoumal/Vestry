"""The live authoring boundary preserves quantities and binds explicit occurrences."""

# ruff: noqa: RUF001
import json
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
    ("separator", "invalid"),
    [(" / CNY [value:v2]", False), (" / CNY", True), (" / USD [value:v2]", True)],
)
def test_currency_pair_separator_is_not_an_exchange_rate_unit(separator, invalid):
    run = AttributionRun.open(run_id="currency-pair", session_id="placement")
    run.ingest_tool_result(
        call_id="principal",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label=f"{currency} principal",
                display_value=f"{amount} {currency}",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(amount),
                    dimension="currency",
                    canonical_unit=currency,
                    currency=currency,
                ),
                source_revision="plans-v1",
                locator=f"principal.{currency}",
            )
            for currency, amount in (("HKD", "9612.92"), ("CNY", "1067.84"))
        ],
    )
    answer, issues = compile_draft("本金 HKD [value:v1]" + separator, run.freeze())
    assert ("VALUE_LABEL_MISMATCH" in {issue.code for issue in issues}) == invalid
    if not invalid:
        assert "BARE_QUANTITY" not in {
            i.code for i in GuardianAgent().validate(answer).issues
        }
        assert (
            sum(
                node.type == "evidence_value"
                for block in answer.document.blocks
                for node in block.inlines
            )
            == 2
        )


@pytest.mark.parametrize("bind_balance", [True, False])
def test_source_entity_names_are_not_mistaken_for_unbound_quantities(bind_balance):
    run = AttributionRun.open(run_id="entity-names", session_id="names")
    run.ingest_tool_result(
        call_id="accounts",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Account balance",
                display_value="10.00 HKD",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="accounts-v1",
                locator="accounts.0.balance",
                metadata={"account_name": "汇丰2", "name": "iPhone 18 购机分期"},
            )
        ],
    )
    draft = (
        "汇丰2。iPhone 18 购机分期。\n\n"
        "另外支出100 HKD，预算16000，汇丰2100，iPhone 18 购机分期仍有20笔。"
    )
    answer, _ = compile_draft(
        draft + ("汇丰2 余额 [10.00 HKD](value:v1)。" if bind_balance else ""),
        run.freeze(),
    )
    report = GuardianAgent().validate(answer)
    leaks = [i.message for i in report.issues if i.code == "BARE_QUANTITY"]
    assert len(leaks) == 4
    assert all(
        any(token in message for message in leaks)
        for token in ("100 HKD", "16000", "2100", "20笔")
    )
    assert "汇丰2" in answer.document.plain_text
    assert "iPhone 18 购机分期" in answer.document.plain_text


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


@pytest.mark.parametrize("quantity", ["80%", "收入的80%", "收入 29,513.65 HKD"])
def test_financial_quantity_in_table_header_requires_evidence(snapshot, quantity):
    answer, _ = compile_draft(
        f"| 情景 | 允许支出（{quantity}） |\n|---|---|\n| 基线 | 待计算 |", snapshot
    )
    assert "BARE_QUANTITY" in {
        issue.code for issue in GuardianAgent().validate(answer).issues
    }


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


def test_tool_replay_keeps_retrieved_source_references_in_their_original_scope():
    output = {
        "content": 'Historical [80](value:v267) and [cite:v1]. {"ref":"v1"}',
        "stdout": "[90](value:v999)",
        "evidence": [{"ref": "v1", "value_marker": "[10](value:v1)"}],
    }
    assert model_references_in(output, field="tool_output") == {"v1"}
    rebound = rebind_model_references(output, {"v1": "v7"}, field="tool_output")
    assert rebound["content"] == output["content"]
    assert rebound["stdout"] == output["stdout"]
    assert rebound["evidence"] == [{"ref": "v7", "value_marker": "[10](value:v7)"}]
    envelope = {"type": "function_call_output", "output": json.dumps(output)}
    assert model_references_in(envelope) == {"v1"}
    assert (
        json.loads(rebind_model_references(envelope, {"v1": "v7"})["output"]) == rebound
    )
    with pytest.raises(KeyError):
        rebind_model_references(output, {}, field="tool_output")


def test_recipe_rebinding_keeps_source_and_local_variable_scopes_separate():
    recipe = {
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
    assert model_references_in(recipe) == {"v114", "v121"}
    rebound = rebind_model_references(recipe, {"v114": "v9", "v121": "v10"})
    values = rebound["values"]
    assert values[0]["key"] == "local_v9_"
    assert values[2]["derivation"]["expression"] == "v9 / local_v9_"
    assert values[3]["derivation"] == {
        "expression": "round(v10 / local_v9, 2)",
        "inputs": [{"name": "v10"}],
    }
    assert model_references_in(rebound) == {"v9", "v10"}
    assert recipe["values"][0]["key"] == "v9"


def test_rebinding_script_inputs_preserves_code_and_filename_aliases():
    arguments = {
        "cmd": "cat v1.json; echo '[value:v2]' > note.txt",
        "inputs": ["v1", {"name": "v2", "selection": "record", "evidence_ref": "v3"}],
        "values": [
            {
                "key": "gap",
                "derivation": {"expression": "v1 - v4", "inputs": ["v1", "v4"]},
            }
        ],
    }
    assert model_references_in(arguments) == {"v1", "v3", "v4"}
    rebound = rebind_model_references(arguments, {"v1": "v2", "v3": "v1", "v4": "v5"})
    assert rebound["cmd"] == arguments["cmd"]
    assert rebound["inputs"] == [
        {"name": "v1", "selection": "value", "evidence_ref": "v2"},
        {"name": "v2", "selection": "record", "evidence_ref": "v1"},
        {"name": "v4", "selection": "value", "evidence_ref": "v5"},
    ]
    assert rebound["values"] == arguments["values"]


def test_failed_formula_rebinds_operands_without_accepting_invalid_arithmetic():
    from vestry.attribution.formula_semantics import evaluate_decimal_expression

    arguments = {
        "values": [{"key": "failed", "derivation": {"expression": "(v1 + v2"}}]
    }
    assert model_references_in(arguments) == {"v1", "v2"}
    rebound = rebind_model_references(arguments, {"v1": "v8", "v2": "v9"})
    expression = rebound["values"][0]["derivation"]["expression"]
    assert expression == "(v8 + v9"
    with pytest.raises(ValueError, match="invalid expression syntax"):
        evaluate_decimal_expression(expression, ())


@pytest.mark.parametrize(
    "following", ["(说明)", "(detail with spaces)", "[说明]", "。"]
)
def test_value_marker_wins_over_markdown_link_syntax(snapshot, following):
    answer, issues = compile_draft(f"月收入 [value:v1]{following}", snapshot)
    assert not issues
    assert answer.document.plain_text == f"月收入 HKD 29,513.65/月{following}"
    assert (
        sum(n.type == "evidence_value" for n in answer.document.blocks[0].inlines) == 1
    )
    assert all(n.type != "link" for n in answer.document.blocks[0].inlines)


@pytest.mark.parametrize(
    "currency,valid", [("HKD", True), ("港元", True), ("USD", False)]
)
def test_currency_prefix_is_checked_and_not_rendered_twice(snapshot, currency, valid):
    answer, issues = compile_draft(f"月收入 {currency} [value:v1]。", snapshot)
    assert ("VALUE_LABEL_MISMATCH" in {i.code for i in issues}) is not valid
    if valid:
        assert answer.document.plain_text == "月收入 HKD 29,513.65/月。"


@pytest.mark.parametrize(
    "prefix,valid", [("每美元", True), ("美元", True), ("USD", True), ("EUR", False)]
)
def test_fx_prefix_can_name_the_source_currency(prefix, valid):
    run = AttributionRun.open(run_id="fx-prefix", session_id="placement")
    run.ingest_tool_result(
        call_id="fx",
        tool_name="market_fx_rates",
        drafts=[
            EvidenceDraft(
                source="market",
                kind="fact",
                label="USD to HKD",
                display_value="7.846420 HKD/USD",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("7.846420"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    per_unit="USD",
                ),
                source_revision="fx-observation",
                locator="rates.USD.HKD",
            )
        ],
    )
    answer, issues = compile_draft(f"汇率为{prefix} [value:v1]。", run.freeze())
    assert ("VALUE_LABEL_MISMATCH" in {issue.code for issue in issues}) is not valid
    assert sum(
        node.type == "evidence_value"
        for block in answer.document.blocks
        for node in block.inlines
    ) == int(valid)
    if valid:
        assert "7.846420 HKD/USD" in answer.document.plain_text


@pytest.mark.parametrize("label", ["29,513.65 HKD/月", "**29,513.65 HKD/月**"])
def test_explicit_postfix_value_slot_owns_its_single_matching_label(snapshot, label):
    answer, issues = compile_draft(f"收入 {label} [value:v1]。", snapshot)
    assert answer.document.plain_text.count("29,513.65") == 1
    assert not {i.code for i in issues}
    assert not GuardianAgent().validate(answer).issues
    node = next(
        n
        for b in answer.document.blocks
        for n in b.inlines
        if n.type == "evidence_value"
    )
    assert node.evidence_id == snapshot.evidence[0].evidence_id
    assert ("strong" in node.marks) == label.startswith("**")


@pytest.mark.parametrize(
    "label", ["29,999 HKD/月", "29,513.65 USD/月", "29,513.65 HKD/年"]
)
def test_explicit_postfix_value_slot_does_not_overwrite_conflicting_label(
    snapshot, label
):
    answer, issues = compile_draft(f"收入 {label} [value:v1]。", snapshot)
    assert label in answer.document.plain_text
    assert not any(
        n.type == "evidence_value" for b in answer.document.blocks for n in b.inlines
    )
    assert "VALUE_LABEL_MISMATCH" in {i.code for i in issues}
    assert "BARE_QUANTITY" in {i.code for i in GuardianAgent().validate(answer).issues}


def test_postfix_slots_do_not_bind_quantities_across_prose_or_punctuation(snapshot):
    answer, _ = compile_draft("目标 10 HKD。收入 [value:v1]。", snapshot)
    assert "10 HKD" in answer.document.plain_text
    assert "BARE_QUANTITY" in {i.code for i in GuardianAgent().validate(answer).issues}


def test_postfix_count_slot_preserves_its_classifier():
    run = AttributionRun.open(run_id="counts", session_id="placement")
    run.ingest_tool_result(
        call_id="counts",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Active count",
                display_value="19",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(19), dimension="count", canonical_unit="count"
                ),
                source_revision="counts-v1",
                locator="state_counts.active",
            )
        ],
    )
    answer, issues = compile_draft("共 19 项 [value:v1]。", run.freeze())
    assert answer.document.plain_text == "共 19 项。"
    assert not issues
    assert not GuardianAgent().validate(answer).issues
