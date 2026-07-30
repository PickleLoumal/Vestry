from __future__ import annotations

from decimal import Decimal

from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft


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


def test_repairs_unique_single_character_alias_copy_error() -> None:
    snapshot, (handle,) = _snapshot_with_amounts(
        ("Balance", "HKD 10,000.00", "10000.00", "Primary account"),
    )
    replacement = "0" if handle.alias[-1] != "0" else "1"
    mistyped_alias = f"{handle.alias[:-1]}{replacement}"

    compiled = AnswerAttributor.compile(
        raw_markdown=f"Balance: [value:{mistyped_alias}].",
        evidence=snapshot,
    )

    assert compiled.document.plain_text == "Balance: HKD 10,000.00."
    assert compiled.attribution.evidence[0].evidence_id == handle.evidence_id


def test_repairs_unique_alias_deletion_without_lexical_scope() -> None:
    snapshot, handles = _snapshot_with_amounts(
        ("First opaque metric", "HKD 10,000.00", "10000.00", "First"),
        ("Second opaque metric", "HKD 20,000.00", "20000.00", "Second"),
    )
    handle = handles[0]
    mistyped_alias = f"{handle.alias[:6]}{handle.alias[7:]}"
    raw_markdown = f"| 未命名维度 | [value:{mistyped_alias}] |"

    repaired = AnswerAttributor.repair_value_references(
        raw_markdown=raw_markdown,
        evidence=snapshot,
    )
    compiled = AnswerAttributor.compile(
        raw_markdown=raw_markdown,
        evidence=snapshot,
    )

    assert repaired == f"| 未命名维度 | [value:{handle.alias}] |"
    assert compiled.document.plain_text == "| 未命名维度 | HKD 10,000.00 |"
    assert compiled.attribution.evidence[0].evidence_id == handle.evidence_id


def test_repairs_placeholder_from_unique_transaction_context() -> None:
    snapshot, handles = _snapshot_with_amounts(
        (
            "Kiona Birdie dinner amount",
            "HKD 1,000.00",
            "1000.00",
            "Kiona Birdie",
        ),
        ("Rent payment amount", "HKD 8,000.00", "8000.00", "Landlord"),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown="Kiona Birdie 晚餐金额：…。",  # noqa: RUF001
        evidence=snapshot,
    )

    assert compiled.document.plain_text == "Kiona Birdie 晚餐金额：HKD 1,000.00。"  # noqa: RUF001
    assert {item.evidence_id for item in compiled.attribution.evidence} == {
        handles[0].evidence_id
    }


def test_repairs_currency_prefixed_placeholder_without_repeating_unit() -> None:
    snapshot, _handles = _snapshot_with_amounts(
        ("Primary balance", "HKD 10,000.00", "10000.00", "Primary account"),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown="Primary balance: HKD ….",
        evidence=snapshot,
    )

    assert compiled.document.plain_text == "Primary balance: HKD 10,000.00."


def test_repairs_placeholder_alias_from_unique_context() -> None:
    snapshot, (handle,) = _snapshot_with_amounts(
        ("Dining budget", "HKD 4,500.00", "4500.00", "Dining"),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown="Dining budget: [value:e_…].",
        evidence=snapshot,
    )

    assert compiled.document.plain_text == "Dining budget: HKD 4,500.00."
    assert compiled.attribution.evidence[0].evidence_id == handle.evidence_id


def test_preserves_exact_handles_on_one_multi_metric_line() -> None:
    snapshot, handles = _snapshot_with_amounts(
        ("Dining spend", "HKD 1,000.00", "1000.00", "Dining"),
        ("Social spend", "HKD 2,000.00", "2000.00", "Social"),
    )
    raw_markdown = (
        f"Dining [value:{handles[0].alias}], "
        f"Social [value:{handles[1].alias}]."
    )

    repaired = AnswerAttributor.repair_value_references(
        raw_markdown=raw_markdown,
        evidence=snapshot,
    )
    compiled = AnswerAttributor.compile(
        raw_markdown=raw_markdown,
        evidence=snapshot,
    )

    assert repaired == raw_markdown
    assert len(compiled.attribution.edges) == 1
    assert {
        inline.evidence_id
        for block in compiled.document.blocks
        for inline in block.inlines
        if inline.type == "evidence_value"
    } == {handle.evidence_id for handle in handles}


def test_leaves_ambiguous_placeholder_unbound() -> None:
    snapshot, _handles = _snapshot_with_amounts(
        ("Dining spend", "HKD 1,000.00", "1000.00", "Dining"),
        ("Dining budget", "HKD 2,000.00", "2000.00", "Dining"),
    )

    compiled = AnswerAttributor.compile(
        raw_markdown="Dining: ….",
        evidence=snapshot,
    )

    assert compiled.document.plain_text == "Dining: …."
    assert compiled.attribution.evidence == ()


def test_does_not_treat_narrative_ellipsis_as_a_value_slot() -> None:
    snapshot, _handles = _snapshot_with_amounts(
        ("Dining spend", "HKD 1,000.00", "1000.00", "Dining"),
    )

    repaired = AnswerAttributor.repair_value_references(
        raw_markdown="Dining … may continue rising.",
        evidence=snapshot,
    )

    assert repaired == "Dining … may continue rising."


def test_leaves_alias_typo_unrepaired_when_two_handles_are_equally_near() -> None:
    snapshot, handles = _snapshot_with_amounts(
        ("First metric", "HKD 1,000.00", "1000.00", "First"),
        ("Second metric", "HKD 2,000.00", "2000.00", "Second"),
    )
    ambiguous_alias = f"e_{'0' * 20}"
    snapshot = snapshot.model_copy(
        update={
            "handles": (
                handles[0].model_copy(update={"alias": f"e_1{'0' * 19}"}),
                handles[1].model_copy(update={"alias": f"e_01{'0' * 18}"}),
            )
        }
    )
    raw_markdown = f"Metric: [value:{ambiguous_alias}]."

    repaired = AnswerAttributor.repair_value_references(
        raw_markdown=raw_markdown,
        evidence=snapshot,
    )

    assert repaired == raw_markdown
