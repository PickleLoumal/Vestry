from __future__ import annotations

from decimal import Decimal

import pytest

from vestry.attribution.authoring import EvidenceAuthoringResolver
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.run import AttributionRun
from vestry.runtime.loop.evidence_catalog import format_evidence_catalog


@pytest.mark.parametrize(
    ("marker", "code"),
    [
        ("[value:v999999]", "UNKNOWN_EVIDENCE_ALIAS"),
        ("[cite:v999999]", "UNKNOWN_EVIDENCE_ALIAS"),
        ("[cite:v1,v999999]", "UNKNOWN_EVIDENCE_ALIAS"),
        ("[value:v1,v999999]", "INVALID_VALUE_MARKER"),
    ],
)
def test_unresolved_marker_flags_its_own_claim_without_losing_other_claims(
    marker: str, code: str
) -> None:
    run = AttributionRun.open(run_id="run-marker-locality", session_id="session-a")
    run.ingest_tool_result(
        call_id="call-source",
        tool_name="ledger",
        drafts=[
            _currency_draft(
                label="Expense",
                display_value="HKD 10.00",
                amount="10",
                locator="expense",
            )
        ],
    )
    snapshot = run.freeze()
    raw = (
        f"Expense: [value:v1].\n\nUnresolved claim: {marker}"
        "\n\nExpense again: [value:v1]."
    )
    normalized = EvidenceAuthoringResolver.from_snapshot(snapshot).normalize_draft(raw)
    answer = AnswerAttributor.compile(
        raw_markdown=normalized.markdown, evidence=snapshot
    )
    claims = {claim.claim_id: claim.claim_text for claim in answer.attribution.claims}
    issues = [issue for issue in answer.attribution.issues if issue.code == code]

    assert len(issues) == 1
    assert claims[issues[0].claim_id].startswith("Unresolved claim:")
    assert "Expense: HKD 10.00." in answer.document.plain_text
    assert "Expense again: HKD 10.00." in answer.document.plain_text
    assert "v999999" not in answer.document.plain_text
    assert (
        sum(
            len(edge.bindings[0].value_mention_ids)
            for edge in answer.attribution.edges
            if edge.bindings
        )
        == 2
    )
    assert not normalized.issues


def _currency_draft(
    *,
    label: str,
    display_value: str,
    amount: str,
    locator: str,
    currency: str = "HKD",
) -> EvidenceDraft:
    return EvidenceDraft(
        source="ledger",
        kind="fact",
        label=label,
        display_value=display_value,
        quantity=CanonicalQuantity(
            decimal_value=Decimal(amount),
            dimension="currency",
            canonical_unit=currency,
            currency=currency,
        ),
        source_revision="ledger-v1",
        locator=locator,
    )


def test_display_copy_in_a_separate_table_cell_is_left_alone() -> None:
    run = AttributionRun.open(run_id="run-dedupe-cell", session_id="session-a")
    run.ingest_tool_result(
        call_id="call-dedupe-cell",
        tool_name="ledger",
        drafts=[
            _currency_draft(
                label="Trip total",
                display_value="HKD 4,603.31",
                amount="4603.31",
                locator="travel/total",
            )
        ],
    )
    resolver = EvidenceAuthoringResolver.from_snapshot(run.freeze())

    authored = resolver.normalize_draft("| 4,603.31 | [value:v1] |")

    assert authored.markdown.startswith("| 4,603.31 | [value:")


def test_link_selection_uses_same_evidence_and_history_identity() -> None:
    from vestry.attribution.references import (
        model_references_in,
        rebind_model_references,
    )

    run = AttributionRun.open(run_id="short-values", session_id="session-a")
    run.ingest_tool_result(
        call_id="source",
        tool_name="ledger",
        drafts=[
            _currency_draft(
                label="Expense",
                display_value="HKD 10.00",
                amount="10",
                locator="expense",
            )
        ],
    )
    snapshot = run.freeze()
    raw = "Expense: [HKD 10.00](value:v1). Version v123 is plain text."
    normalized = EvidenceAuthoringResolver.from_snapshot(snapshot).normalize_draft(raw)
    answer = AnswerAttributor.compile(
        raw_markdown=normalized.markdown, evidence=snapshot
    )
    assert "Expense: HKD 10.00." in answer.document.plain_text
    assert "Version v123 is plain text." in answer.document.plain_text
    assert not answer.attribution.issues
    assert model_references_in(raw) == {"v1"}
    assert rebind_model_references(raw, {"v1": "v2", "v2": "v3"}) == (
        "Expense: [HKD 10.00](value:v2). Version v123 is plain text."
    )
    assert len(answer.attribution.evidence) == 1
    assert answer.attribution.metrics[0].denominator > 0


def test_answer_without_verifiable_claims_does_not_report_perfect_coverage() -> None:
    run = AttributionRun.open(run_id="empty-coverage", session_id="session-a")
    answer = AnswerAttributor.compile(raw_markdown="Hello.", evidence=run.freeze())
    assert not answer.attribution.metrics


@pytest.mark.parametrize(
    "field",
    [
        "account_type",
        "liquidity_class",
        "call_option_delta",
        "tool_call_cost",
        "e_01234567890123456789",
        "v99",
        "v98+v99",
    ],
)
def test_financial_field_names_are_not_guessed_to_be_private_tools(field: str) -> None:
    run = AttributionRun.open(run_id="run-fields", session_id="session-fields")
    resolver = EvidenceAuthoringResolver.from_snapshot(
        run.freeze(),
        internal_tool_names=("quant_get_balance",),
        internal_call_ids=("call_actual_1",),
    )
    draft = f"计算使用账本返回的 `{field}` 字段。"
    result = resolver.normalize_draft(draft)
    assert result.markdown == draft
    assert not result.issues
    private = resolver.normalize_draft("余额已返回（通过 `quant_get_balance` 读取）。")  # noqa: RUF001
    assert "quant_get_balance" not in private.markdown
    assert "INTERNAL_TOOL_NAME_REMOVED" in {issue.code for issue in private.issues}
    assert (
        "call_actual_1"
        not in resolver.normalize_draft(
            "读取已完成（调用 call_actual_1）。"  # noqa: RUF001
        ).markdown
    )
    mixed = resolver.normalize_draft(f"Using `quant_get_balance` with `{field}`.")
    assert field in mixed.markdown


def test_evidence_catalog_keeps_equal_values_as_independent_evidence() -> None:
    run = AttributionRun.open(run_id="run-catalog-identical", session_id="session-a")
    run.ingest_tool_result(
        call_id="call-catalog-identical",
        tool_name="ledger",
        drafts=[
            _currency_draft(
                label="Installment Apr",
                display_value="HKD 1,184.57",
                amount="1184.57",
                locator="installment/apr",
            ),
            _currency_draft(
                label="Installment May",
                display_value="HKD 1,184.57",
                amount="1184.57",
                locator="installment/may",
            ),
            _currency_draft(
                label="Trip total",
                display_value="HKD 34,308.56",
                amount="34308.56",
                locator="travel/total",
            ),
        ],
    )

    catalog = format_evidence_catalog(run.freeze())

    assert "[HKD 1,184.57](value:v1)" in catalog
    assert "[HKD 1,184.57](value:v2)" in catalog
    assert "[HKD 34,308.56](value:v3)" in catalog
    assert catalog.count("HKD 1,184.57") == 2
    assert "HKD 34,308.56" in catalog
    assert "identical_display_group" not in catalog
    assert "source_pointer=" not in catalog


@pytest.mark.parametrize("reference,known", [("v1", True), ("v999999", False)])
def test_citation_markdown_url_binds_without_a_navigable_authoring_link(
    reference, known
):
    run = AttributionRun.open(run_id="citation-link", session_id="session-a")
    (handle,) = run.ingest_tool_result(
        call_id="source",
        tool_name="ledger",
        drafts=[
            _currency_draft(
                label="Expense",
                display_value="HKD 10.00",
                amount="10",
                locator="expense",
            )
        ],
    )
    snapshot = run.freeze()
    raw = (
        "| Fact | Source |\n| --- | --- |\n"
        f"| Recorded expense | [Ledger record](cite:{reference}) |"
    )
    normalized = EvidenceAuthoringResolver.from_snapshot(snapshot).normalize_draft(raw)
    answer = AnswerAttributor.compile(
        raw_markdown=normalized.markdown, evidence=snapshot
    )
    assert "Ledger record" in answer.document.plain_text
    assert "cite:" not in answer.document.model_dump_json()
    bindings = [
        b.evidence_id for edge in answer.attribution.edges for b in edge.bindings
    ]
    if known:
        assert handle.evidence_id in bindings
    else:
        assert not bindings
        assert any(
            issue.code == "UNKNOWN_EVIDENCE_ALIAS"
            for issue in answer.attribution.issues
        )


@pytest.mark.parametrize("reference", ["v1", "v999999"])
def test_long_citation_spelling_uses_canonical_claim_local_resolution(reference):
    from vestry.attribution.references import (
        model_references_in,
        rebind_model_references,
    )

    run = AttributionRun.open(run_id="citation-spelling", session_id="session-a")
    run.ingest_tool_result(
        call_id="source",
        tool_name="ledger",
        drafts=[
            _currency_draft(
                label="Expense",
                display_value="100 HKD",
                amount="100",
                locator="expense",
            )
        ],
    )
    raw = f"Expense is user reported [citation:{reference}]."
    normalized = EvidenceAuthoringResolver.from_snapshot(run.freeze()).normalize_draft(
        raw
    )
    answer = AnswerAttributor.compile(
        raw_markdown=normalized.markdown, evidence=run.freeze()
    )
    assert "citation:" not in answer.document.plain_text
    assert "v999999" not in answer.document.plain_text
    if reference == "v1":
        assert answer.attribution.citation_groups
        assert not any(
            i.code == "UNKNOWN_EVIDENCE_ALIAS" for i in answer.attribution.issues
        )
    else:
        assert any(
            i.code == "UNKNOWN_EVIDENCE_ALIAS" for i in answer.attribution.issues
        )
    assert model_references_in(raw) == {reference}
    assert (
        rebind_model_references(raw, {reference: "v2"})
        == "Expense is user reported [citation:v2]."
    )


def test_scope_metadata_removal_preserves_estimate_semantics_and_other_text():
    run = AttributionRun.open(run_id="private-scope", session_id="session-a")
    draft = _currency_draft(
        label="Monthly expense estimate",
        display_value="100 HKD",
        amount="100",
        locator="expense",
    )
    draft = draft.model_copy(
        update={
            "source": "user",
            "quantity": draft.quantity.model_copy(
                update={"entity_scope": "onboarding_monthly_estimate"}
            ),
        }
    )
    run.ingest_tool_result(call_id="source", tool_name="ledger", drafts=[draft])
    raw = (
        "这是引导月度估算(entity_scope=onboarding_monthly_estimate)\uff0c"
        "不是账本事实 [citation:v1]。\n\n"
        "文档里的 entity_scope=example 是示例。"
    )
    normalized = EvidenceAuthoringResolver.from_snapshot(run.freeze()).normalize_draft(
        raw
    )
    answer = AnswerAttributor.compile(
        raw_markdown=normalized.markdown, evidence=run.freeze()
    )
    assert "这是引导月度估算\uff0c不是账本事实" in answer.document.plain_text
    assert "onboarding_monthly_estimate" not in answer.document.plain_text
    assert "entity_scope=example" in answer.document.plain_text
    assert answer.attribution.evidence[0].source == "user"
    assert (
        answer.attribution.evidence[0].quantity.entity_scope
        == "onboarding_monthly_estimate"
    )
