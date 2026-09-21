from __future__ import annotations

from decimal import Decimal

from vestry.attribution.run import AttributionRun
from vestry.attribution.authoring import EvidenceAuthoringResolver
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.runtime.loop.evidence_catalog import format_evidence_catalog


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
    assert "identical_display_group" not in catalog
    assert "source_pointer=" not in catalog
