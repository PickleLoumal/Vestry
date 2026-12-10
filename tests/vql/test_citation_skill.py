"""Compile the citation skill's examples with the production answer publisher."""

import json
import re
from decimal import Decimal

import pytest

from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import engine
from vestry.agents.guardian import GuardianAgent
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.references import rebind_model_references
from vestry.attribution.run import AttributionRun
from vestry.attribution.verification import check_citation_draft
from vestry.orchestrator.tool_runtime_context import (
    reset_active_tool_runtime_state,
    set_active_tool_runtime_state,
)
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.loop.execution import _compile_answer_for_delivery
from vestry.runtime.skills.context import skill_invocation_scope
from vestry.runtime.skills.skill_tool import skill_tool_handler


@pytest.fixture
async def guides():
    state = ToolRuntimeState()
    token = set_active_tool_runtime_state(state)
    try:
        with skill_invocation_scope(actor="citation-test"):
            entry = await skill_tool_handler({"skill": "citation"})
            resource = await skill_tool_handler(
                {"skill": "citation", "resource": "examples.md"}
            )
    finally:
        reset_active_tool_runtime_state(token)
    assert entry["available_resources"] == ("examples.md",)
    assert [r["skill_id"] for r in state.invoked_skills] == ["citation"]
    assert state.invoked_skills[0]["version"] == entry["version"]
    assert resource["protocol_markdown"] not in entry["protocol_markdown"]
    return entry["protocol_markdown"], resource["protocol_markdown"]


def example(guide, language):
    (block,) = re.findall(rf"^```{language}\n(.*?)\n```$", guide, re.M | re.S)
    return block


def test_local_citation_edit_keeps_markdown_balanced_and_other_claims_intact():
    from vestry.runtime.loop_state import CitationRevision

    draft = "原有说明。\n\n**支出**为 123 HKD。下一句。"
    run = AttributionRun.open(run_id="edit", session_id="session")
    review = check_citation_draft(draft, run.freeze())
    scope = CitationRevision(draft=draft, ranges=review["edit_ranges"])
    assert scope.claims == {"claim_1": "**支出**为 123 HKD。"}
    assert scope.apply({"claim_1": "支出待核对。"}) == "原有说明。\n\n支出待核对。下一句。"


def quantity(field, amount, display, unit):
    return EvidenceDraft(
        source="ledger",
        kind="fact",
        label=field,
        locator=field,
        source_revision="synthetic",
        display_value=display,
        quantity=CanonicalQuantity(
            decimal_value=Decimal(amount),
            dimension="count" if unit == "count" else "currency",
            canonical_unit=unit,
            currency=None if unit == "count" else unit,
        ),
    )


def bind_inputs(run, drafts, example_refs):
    handles = run.ingest_tool_result(
        call_id="source", tool_name="fixture", drafts=drafts
    )
    index = run.reference_index()
    return {
        example_ref: index.reference_for_evidence_id(handle.evidence_id)
        for example_ref, handle in zip(example_refs, handles, strict=True)
    }


def publish(run, markdown):
    return _compile_answer_for_delivery(
        draft=markdown, snapshot=run.freeze(), visibility="user"
    )


async def test_example_publishes_each_visible_field_and_the_passage(guides):
    _, examples = guides
    entry = examples.split("## Quote figures and a preference", 1)[1]
    run = AttributionRun.open(run_id="citation-example", session_id="example")
    refs = bind_inputs(
        run,
        [
            quantity("total", "860.50", "860.50 HKD", "HKD"),
            quantity("count", "4", "4", "count"),
            EvidenceDraft(
                source="user",
                kind="quote",
                label="Budget preference",
                locator="preference",
                source_revision="synthetic",
                display_value="我习惯单列住宿费。",
            ),
        ],
        ["v41", "v42", "v43"],
    )
    fields = rebind_model_references(json.loads(example(entry, "json")), refs)
    markdown = rebind_model_references(example(entry, "markdown"), refs)
    for field in fields.values():
        (marker,) = field.values()
        assert markdown.count(marker) == 1
    answer = publish(run, markdown)
    report = GuardianAgent().validate(answer)
    assert not report.issues
    assert report.checked_mention_count == 2
    assert report.checked_citation_group_count == 1
    assert answer.document.plain_text.count("860.50") == 1
    assert "cite:" not in answer.document.plain_text


async def test_nightly_recipe_executes_and_cites_the_division(guides):
    _, examples = guides
    recipe = examples.split("## Build a table", 1)[0]
    run = AttributionRun.open(run_id="citation-nightly", session_id="example")
    refs = bind_inputs(
        run,
        [
            quantity("lodging", "1350.00", "1,350.00 HKD", "HKD"),
            quantity("nights", "3", "3", "count"),
        ],
        ["v71", "v72"],
    )
    program = rebind_model_references(json.loads(example(recipe, "json")), refs)
    native = NativeRuntime(engine()[0], run=run)
    result = await native.query(program["program"])
    cell = result.result["items"]["nightly"]["rows"][0]["value"]
    refs["v83"] = cell["ref"]
    markdown = rebind_model_references(example(recipe, "markdown"), refs)
    assert cell["answer_token"] in markdown
    answer = publish(run, markdown)
    report = GuardianAgent().validate(answer)
    assert not report.issues
    assert report.checked_mention_count == 3
    assert report.checked_formula_count >= 1
    assert answer.document.plain_text.count("450.00") == 1
    wrong_basis = markdown.replace(f"(value:{cell['ref']})", f"(value:{refs['v71']})")
    bad_report = GuardianAgent().validate(publish(run, wrong_basis))
    assert "VALUE_LABEL_MISMATCH" in {issue.code for issue in bad_report.issues}


async def test_comparison_recipe_keeps_the_unexplained_residual(guides):
    _, recipe = guides
    recipe = recipe.split("## Explain a difference", 1)[1]
    recipe = recipe.split("## Quote figures", 1)[0]
    run = AttributionRun.open(run_id="citation-residual", session_id="example")
    refs = bind_inputs(
        run,
        [
            quantity("cash", "800.12", "800.12 HKD", "HKD"),
            quantity("contract", "700.00", "700.00 HKD", "HKD"),
            quantity("candidate", "100.10", "100.10 HKD", "HKD"),
        ],
        ["v101", "v102", "v103"],
    )
    program = rebind_model_references(json.loads(example(recipe, "json")), refs)
    native = NativeRuntime(engine()[0], run=run)
    result = (await native.query(program["program"])).result["items"]
    gap = result["gap"]["rows"][0]["value"]
    residual = result["residual"]["rows"][0]["value"]
    assert Decimal(gap["value"]) == Decimal("100.12")
    assert Decimal(residual["value"]) == Decimal("0.02")
    assert len({gap["ref"], residual["ref"], *refs.values()}) == 5


def test_draft_check_returns_the_flagged_claim_and_accepts_its_repair():
    run = AttributionRun.open(run_id="citation-check", session_id="example")
    (handle,) = run.ingest_tool_result(
        call_id="source",
        tool_name="ledger",
        drafts=[quantity("total", "24.00", "24.00 HKD", "HKD")],
    )
    ref = run.reference_index().reference_for_evidence_id(handle.evidence_id)
    before = run.freeze()

    def check(draft):
        return check_citation_draft(draft, run.freeze())

    good = f"本月支出 [24.00 HKD](value:{ref})。"
    flagged = check(good + "\n\n本月支出 24.00 HKD。")
    assert flagged["status"] == "needs_revision"
    assert flagged["checked_values"] == 1
    assert flagged["issue_counts"]["BARE_QUANTITY"] == 1
    assert any("24.00 HKD" in issue["claim"] for issue in flagged["issues"])
    wrong = check(f"每晚 [8.00 HKD](value:{ref})。")
    assert wrong["issue_counts"]["VALUE_LABEL_MISMATCH"] == 1
    repaired = check(good)
    assert repaired["status"] == "passed"
    assert repaired["checked_values"] == 1
    assert repaired["issues"] == []
    assert run.freeze() == before


@pytest.mark.parametrize(
    "unbound",
    [
        "【cite:v1】",
        "[v1](citation:v1)",
        "【v1】",
        "【v1†L22-L26】",
        "［cite：v1］",  # noqa: RUF001 - exercise the original delimiters
        "【24.00 HKD](value:v1)",
        "【24.00 HKD】(value:v1)",
    ],
)
def test_visible_unbound_markers_are_reported_even_beside_a_valid_amount(unbound):
    run = AttributionRun.open(run_id="citation-delimiters", session_id="example")
    ref = bind_inputs(run, [quantity("total", "24.00", "24.00 HKD", "HKD")], ["x"])["x"]
    token = f"[24.00 HKD](value:{ref})"
    mistaken = unbound.replace("v1", ref)
    document = publish(run, f"本月【住宿】合计 {token} {mistaken}。")
    report = GuardianAgent().validate(document)
    (malformed,) = [
        item for item in report.issues if item.code == "MALFORMED_ATTRIBUTION_MARKER"
    ]
    assert malformed.claim_id
    assert mistaken not in document.document.plain_text
    assert report.checked_mention_count == 1
    assert report.checked_citation_group_count == 0

    literal = publish(run, f"本月【住宿】合计 {token}。示例语法是 `{mistaken}`。")
    assert mistaken in literal.document.plain_text
    assert "MALFORMED_ATTRIBUTION_MARKER" not in {
        item.code for item in GuardianAgent().validate(literal).issues
    }
