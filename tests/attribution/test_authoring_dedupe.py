from __future__ import annotations

from decimal import Decimal

from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.attribution.authoring import EvidenceAuthoringResolver
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.validation import validate_attribution
from vestry.runtime.loop.evidence_catalog import (
    IDENTICAL_DISPLAY_POINTER_MAX_REFS,
    format_evidence_catalog,
)
from vestry.runtime.loop.execution import (
    _CLAIM_LOCAL_VALIDATION_CODES,
    _PRESENTATION_ONLY_ISSUE_CODES,
)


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


def test_normalize_draft_strips_copied_prefix_and_suffix_display_values() -> None:
    run = AttributionRun.open(run_id="run-dedupe-display", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-dedupe-display",
        tool_name="ledger",
        drafts=[
            _currency_draft(
                label="Trip total",
                display_value="HKD 4,603.31",
                amount="4603.31",
                locator="travel/total",
            )
        ],
    )[0]
    resolver = EvidenceAuthoringResolver.from_snapshot(run.freeze())

    prefixed = resolver.normalize_draft(f"合计 HKD 4,603.31 [value:{handle.alias}]")
    suffixed = resolver.normalize_draft(f"合计 [value:{handle.alias}] 4,603.31 HKD")
    swapped = resolver.normalize_draft("合计 4,603.31 HKD [value:v1]")

    assert prefixed.markdown == f"合计 [value:{handle.alias}]"
    assert suffixed.markdown == f"合计 [value:{handle.alias}]"
    assert swapped.markdown == f"合计 [value:{handle.alias}]"
    preview = resolver.render_preview("合计 HKD 4,603.31 [value:v1]")
    assert preview.count("4,603.31") == 1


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


def test_normalize_draft_collapses_adjacent_value_markers_into_citation() -> None:
    run = AttributionRun.open(run_id="run-collapse-values", session_id="session-a")
    handles = run.ingest_tool_result(
        call_id="call-collapse-values",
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
                label="Installment Jun",
                display_value="HKD 1,184.57",
                amount="1184.57",
                locator="installment/jun",
            ),
            _currency_draft(
                label="Installment Jul",
                display_value="HKD 1,184.57",
                amount="1184.57",
                locator="installment/jul",
            ),
        ],
    )
    resolver = EvidenceAuthoringResolver.from_snapshot(run.freeze())
    stacked = "".join(f"[value:v{index}]" for index in range(1, 5))

    authored = resolver.normalize_draft(
        "| 项目 | 每期 | 引用 |\n"
        "|---|---:|---|\n"
        f"| 分期 | [value:v1] | {stacked} |"
    )
    answer = AnswerAttributor.compile_model_draft(
        raw_markdown=authored.markdown,
        evidence=run.freeze(),
    )

    assert authored.markdown == (
        "| 项目 | 每期 | 引用 |\n"
        "|---|---:|---|\n"
        f"| 分期 | [value:{handles[0].alias}] | "
        f"[cite:{','.join(handle.alias for handle in handles)}] |"
    )
    assert [
        (issue.code, issue.severity) for issue in authored.issues
    ] == [("ADJACENT_VALUE_MARKERS_COLLAPSED", "info")]
    table = answer.document.blocks[0]
    assert table.type == "table"
    evidence_nodes = [
        inline
        for row in table.rows
        for cell in row
        for inline in cell.inlines
        if inline.type == "evidence_value"
    ]
    assert len(evidence_nodes) == 1
    assert evidence_nodes[0].evidence_id == handles[0].evidence_id
    assert answer.document.plain_text.count("1,184.57") == 1


def test_table_pipes_do_not_collapse_distinct_value_cells() -> None:
    run = AttributionRun.open(run_id="run-no-collapse-pipe", session_id="session-a")
    handles = run.ingest_tool_result(
        call_id="call-no-collapse-pipe",
        tool_name="ledger",
        drafts=[
            _currency_draft(
                label="Flights",
                display_value="HKD 7,403.00",
                amount="7403.00",
                locator="travel/flights",
            ),
            _currency_draft(
                label="Hotels",
                display_value="HKD 12,644.23",
                amount="12644.23",
                locator="travel/hotels",
            ),
        ],
    )
    resolver = EvidenceAuthoringResolver.from_snapshot(run.freeze())

    authored = resolver.normalize_draft(
        "| Flights | Hotels |\n"
        "|---:|---:|\n"
        "| [value:v1] | [value:v2] |"
    )

    assert f"[value:{handles[0].alias}]" in authored.markdown
    assert f"[value:{handles[1].alias}]" in authored.markdown
    assert "ADJACENT_VALUE_MARKERS_COLLAPSED" not in {
        issue.code for issue in authored.issues
    }


def test_enumerated_distinct_amounts_are_not_collapsed() -> None:
    run = AttributionRun.open(run_id="run-enumeration", session_id="session-a")
    handles = run.ingest_tool_result(
        call_id="call-enumeration",
        tool_name="ledger",
        drafts=[
            _currency_draft(
                label="Flights",
                display_value="HKD 7,403.00",
                amount="7403.00",
                locator="travel/flights",
            ),
            _currency_draft(
                label="Visa",
                display_value="HKD 830.00",
                amount="830.00",
                locator="travel/visa",
            ),
        ],
    )
    resolver = EvidenceAuthoringResolver.from_snapshot(run.freeze())

    authored = resolver.normalize_draft("两笔分别是 [value:v1]、[value:v2]。")
    answer = AnswerAttributor.compile_model_draft(
        raw_markdown=authored.markdown,
        evidence=run.freeze(),
    )

    assert authored.markdown == (
        f"两笔分别是 [value:{handles[0].alias}]、[value:{handles[1].alias}]。"
    )
    assert authored.issues == ()
    assert "7,403.00" in answer.document.plain_text
    assert "830.00" in answer.document.plain_text


def test_repeated_identical_ref_collapses_to_a_single_value_marker() -> None:
    run = AttributionRun.open(run_id="run-same-ref", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-same-ref",
        tool_name="ledger",
        drafts=[
            _currency_draft(
                label="Trip total",
                display_value="HKD 34,308.56",
                amount="34308.56",
                locator="travel/total",
            )
        ],
    )[0]
    resolver = EvidenceAuthoringResolver.from_snapshot(run.freeze())

    authored = resolver.normalize_draft("欧洲行合计 [value:v1] [value:v1]。")

    assert authored.markdown == f"欧洲行合计 [value:{handle.alias}]。"
    assert [issue.code for issue in authored.issues] == [
        "ADJACENT_VALUE_MARKERS_COLLAPSED"
    ]


def test_unrendered_amount_keeps_one_value_marker_when_collapsing() -> None:
    """A stack that is the answer's only rendering must not lose the amount."""

    run = AttributionRun.open(run_id="run-keep-amount", session_id="session-a")
    handles = run.ingest_tool_result(
        call_id="call-keep-amount",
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
        ],
    )
    resolver = EvidenceAuthoringResolver.from_snapshot(run.freeze())

    authored = resolver.normalize_draft("每期分期 [value:v1][value:v2]。")
    answer = AnswerAttributor.compile_model_draft(
        raw_markdown=authored.markdown,
        evidence=run.freeze(),
    )

    assert authored.markdown == (
        f"每期分期 [value:{handles[0].alias}][cite:{handles[1].alias}]。"
    )
    assert answer.document.plain_text.count("1,184.57") == 1


def test_validation_warns_on_adjacent_identical_value_displays() -> None:
    run = AttributionRun.open(run_id="run-adjacent-warn", session_id="session-a")
    handles = run.ingest_tool_result(
        call_id="call-adjacent-warn",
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
        ],
    )

    # Bypass authoring collapse so validation can observe the compiled stack.
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"分期合计 [value:{handles[0].alias}][value:{handles[1].alias}]"
        ),
        evidence=run.freeze(),
        binding_mode="explicit",
    )
    report = validate_attribution(
        document=answer.document,
        attribution=answer.attribution,
    )

    assert "ADJACENT_IDENTICAL_VALUE_DISPLAY" in {
        issue.code for issue in report.issues
    }
    assert report.is_valid is True


def test_evidence_catalog_annotates_identical_display_groups() -> None:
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

    assert "source_pointer=[cite:v1,v2]" in catalog
    assert "point at the group with [cite:vN,...]" in catalog
    assert "source_pointer=[cite:v3]" not in catalog
    assert "identical_display_count=" not in catalog


def test_evidence_catalog_summarizes_large_identical_display_groups() -> None:
    run = AttributionRun.open(run_id="run-catalog-large", session_id="session-a")
    run.ingest_tool_result(
        call_id="call-catalog-large",
        tool_name="ledger",
        drafts=[
            _currency_draft(
                label=f"Installment {index}",
                display_value="HKD 1,184.57",
                amount="1184.57",
                locator=f"installment/{index}",
            )
            for index in range(IDENTICAL_DISPLAY_POINTER_MAX_REFS + 2)
        ],
    )

    catalog = format_evidence_catalog(run.freeze())

    assert (
        f"identical_display_count={IDENTICAL_DISPLAY_POINTER_MAX_REFS + 2}" in catalog
    )
    assert "source_pointer=" not in catalog


def test_presentation_only_issue_codes_do_not_degrade_claim_confidence() -> None:
    assert _PRESENTATION_ONLY_ISSUE_CODES.isdisjoint(_CLAIM_LOCAL_VALIDATION_CODES)
    assert "ADJACENT_IDENTICAL_VALUE_DISPLAY" in _PRESENTATION_ONLY_ISSUE_CODES
    assert "ADJACENT_VALUE_MARKERS_COLLAPSED" in _PRESENTATION_ONLY_ISSUE_CODES
