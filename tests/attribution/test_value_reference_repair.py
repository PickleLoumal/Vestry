from __future__ import annotations

from decimal import Decimal

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.run import AttributionRun


def _snapshot_with_amounts(
    *entries: tuple[str, str, str, str],
):
    run = AttributionRun.open(
        run_id="run-value-reference-repair",
        session_id="session-value-reference-repair",
    )
    handles = run.ingest_tool_result(
        call_id="call-ledger",
        tool_name="ledger_transactions_query",
        drafts=tuple(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label=label,
                display_value=display_value,
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(decimal_value),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    entity_scope=entity_scope,
                ),
                source_revision="ledger-v1",
                locator=f"items.{index}.amount",
                metadata={"transaction_description": entity_scope},
            )
            for index, (label, display_value, decimal_value, entity_scope) in enumerate(
                entries
            )
        ),
    )
    return run.freeze(), handles


def test_unknown_annotation_reference_preserves_visible_text_without_guessing() -> None:
    snapshot, (handle,) = _snapshot_with_amounts(
        ("Balance", "HKD 10,000.00", "10000.00", "Primary account"),
    )
    replacement = "0" if handle.alias[-1] != "0" else "1"
    mistyped_alias = f"{handle.alias[:-1]}{replacement}"

    compiled = AnswerAttributor.compile(
        raw_markdown=f"Balance: [{handle.display_value}](value:{mistyped_alias}).",
        evidence=snapshot,
    )

    assert compiled.document.plain_text == "Balance: HKD 10,000.00."
    assert compiled.attribution.evidence == ()
    assert {issue.code for issue in compiled.attribution.issues} == {
        "UNKNOWN_EVIDENCE_ALIAS",
    }
    assert "BARE_QUANTITY" in {
        i.code for i in GuardianAgent().validate(compiled).issues
    }


@pytest.mark.parametrize(
    "draft",
    [
        "Dining budget: HKD 4,500.00.",
        "Dining budget: HKD ….",
        "Dining budget: ….",
        "Dining … may continue rising.",
    ],
)
def test_unique_evidence_context_does_not_recover_unauthored_values(draft: str) -> None:
    # A unique source, matching number or ellipsis is not an authored binding.
    snapshot, _handles = _snapshot_with_amounts(
        ("Dining budget", "HKD 4,500.00", "4500.00", "Dining"),
    )

    compiled = AnswerAttributor.compile(raw_markdown=draft, evidence=snapshot)

    assert compiled.document.plain_text == draft
    assert compiled.attribution.evidence == ()
    assert compiled.attribution.formulas == ()


def test_visible_annotations_preserve_independent_equal_amount_mentions() -> None:
    snapshot, handles = _snapshot_with_amounts(
        ("April installment", "HKD 1,184.57", "1184.57", "April"),
        ("May installment", "HKD 1,184.57", "1184.57", "May"),
        ("June installment", "HKD 1,184.57", "1184.57", "June"),
    )
    first, second, third = (
        value_anchor(handle.alias, handle.display_value) for handle in handles
    )

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"April installment is {first}.\n\nMay and June are {second}, {third}."
        ),
        evidence=snapshot,
    )

    mentions = [
        inline
        for block in compiled.document.blocks
        for inline in block.inlines
        if inline.type == "evidence_value"
    ]
    assert compiled.document.plain_text.count("HKD 1,184.57") == 3
    assert [mention.evidence_id for mention in mentions] == [
        handle.evidence_id for handle in handles
    ]
    assert len({mention.mention_id for mention in mentions}) == 3
    assert not compiled.attribution.issues


def test_mismatched_annotation_does_not_switch_to_equal_value_evidence() -> None:
    snapshot, (dining, social) = _snapshot_with_amounts(
        ("Dining spend", "HKD 1,000.00", "1000.00", "Dining"),
        ("Social spend", "HKD 2,000.00", "2000.00", "Social"),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown=f"Dining: [{social.display_value}](value:{dining.alias}).",
        evidence=snapshot,
    )

    assert compiled.document.plain_text == "Dining: HKD 2,000.00."
    assert compiled.attribution.evidence == ()
    assert {issue.code for issue in compiled.attribution.issues} == {
        "VALUE_LABEL_MISMATCH",
    }
    assert "BARE_QUANTITY" in {
        i.code for i in GuardianAgent().validate(compiled).issues
    }


def test_selection_does_not_silently_bind_a_separate_bare_amount() -> None:
    snapshot, (handle,) = _snapshot_with_amounts(
        ("Monthly income", "HKD 29,513.65/月", "29513.65", "Income"),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown=f"收入为 29,513.65 HKD/月。已记录 [value:{handle.alias}]。",
        evidence=snapshot,
    )

    assert compiled.document.plain_text.count("29,513.65") == 2
    assert "HKD/月" in compiled.document.plain_text
    assert "BARE_QUANTITY" in {
        issue.code for issue in GuardianAgent().validate(compiled).issues
    }
