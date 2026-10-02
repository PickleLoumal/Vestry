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

    assert "copy=[HKD 1,184.57](value:v1)" in catalog
    assert "copy=[HKD 1,184.57](value:v2)" in catalog
    assert "copy=[HKD 34,308.56](value:v3)" in catalog
    assert "identical_display_group" not in catalog
    assert "source_pointer=" not in catalog
