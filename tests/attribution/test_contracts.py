from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from vestry.attribution import AttributionRun
from vestry.attribution.contracts import (
    CanonicalQuantity,
    EvidenceDraft,
    EvidenceIdentity,
)
from vestry.attribution.run import EvidenceIdentityConflict


def test_evidence_identity_is_run_scoped_and_quantity_is_decimal_on_the_wire() -> None:
    first = EvidenceIdentity.from_parts(
        run_id="run-a",
        call_id="call-1",
        ordinal=0,
    )
    second = EvidenceIdentity.from_parts(
        run_id="run-b",
        call_id="call-1",
        ordinal=0,
    )

    assert first.evidence_id != second.evidence_id
    assert first.evidence_id.startswith("ev_run-a_")
    assert second.evidence_id.startswith("ev_run-b_")

    quantity = CanonicalQuantity(
        decimal_value=Decimal("0.30"),
        dimension="currency",
        canonical_unit="HKD",
        currency="HKD",
    )
    assert quantity.model_dump(mode="json")["decimal_value"] == "0.30"

    with pytest.raises(ValidationError):
        CanonicalQuantity(
            decimal_value=0.1 + 0.2,
            dimension="currency",
            canonical_unit="HKD",
            currency="HKD",
        )


def test_attribution_run_does_not_dedupe_equal_values_from_different_sources() -> None:
    run = AttributionRun.open(run_id="run-a", session_id="session-a")
    quantity = CanonicalQuantity(
        decimal_value=Decimal("10000.00"),
        dimension="currency",
        canonical_unit="HKD",
        currency="HKD",
        temporal_scope="2026-06",
    )
    balance = EvidenceDraft(
        source="quant",
        kind="fact",
        label="Balance",
        display_value="HKD 10,000.00",
        quantity=quantity,
        source_revision="ledger-v7",
        locator="accounts/asset-1/balance",
    )
    spending = balance.model_copy(
        update={
            "label": "Spending",
            "locator": "transactions/2026-06/expense-total",
        }
    )

    first = run.ingest_tool_result(
        call_id="call-1", tool_name="ledger", drafts=[balance]
    )
    second = run.ingest_tool_result(
        call_id="call-2", tool_name="ledger", drafts=[spending]
    )
    retry = run.ingest_tool_result(
        call_id="call-1", tool_name="ledger", drafts=[balance]
    )

    assert first[0].evidence_id != second[0].evidence_id
    assert retry[0].evidence_id == first[0].evidence_id
    assert len(run.freeze().evidence) == 2

    changed_retry = balance.model_copy(
        update={"source_revision": "ledger-v8", "display_value": "HKD 9,999.00"}
    )
    with pytest.raises(EvidenceIdentityConflict, match="changed across retries"):
        run.ingest_tool_result(
            call_id="call-1",
            tool_name="ledger",
            drafts=[changed_retry],
        )


def test_ingested_evidence_has_a_revisioned_source_span() -> None:
    run = AttributionRun.open(run_id="run-a", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10.00",
                source_revision="ledger-v7",
                locator="accounts/asset-1/balance",
            )
        ],
    )[0]

    snapshot = run.freeze()
    item = snapshot.evidence[0]
    span = snapshot.evidence_spans[0]
    source = snapshot.sources[0]

    assert item.evidence_id == handle.evidence_id
    assert item.source_span_ids == (span.span_id,)
    assert span.source_id == source.source_id
    assert span.source_revision == source.source_revision == "ledger-v7"
    assert span.locator == "accounts/asset-1/balance"


def test_cross_turn_evidence_keeps_global_identity_and_gets_a_new_local_alias() -> None:
    previous = AttributionRun.open(run_id="run-previous", session_id="session-a")
    previous_handle = previous.ingest_tool_result(
        call_id="call-previous",
        tool_name="ledger",
        drafts=[_cash_balance_draft(locator="accounts.cash.balance")],
    )[0]

    current = AttributionRun.open(run_id="run-current", session_id="session-a")
    imported = current.import_snapshot(
        previous.freeze(), evidence_ids=(previous_handle.evidence_id,)
    )

    assert imported[0].alias.startswith("e_")
    assert imported[0].evidence_id == previous_handle.evidence_id
    snapshot = current.freeze()
    assert snapshot.run_id == "run-current"
    assert snapshot.evidence[0].origin_run_id == "run-previous"


def _cash_balance_draft(*, locator: str) -> EvidenceDraft:
    return EvidenceDraft(
        source="ledger",
        kind="fact",
        label="Cash balance",
        display_value="HKD 10,000.00",
        quantity=CanonicalQuantity(
            decimal_value=Decimal("10000.00"),
            dimension="currency",
            canonical_unit="HKD",
            currency="HKD",
        ),
        source_revision="ledger:42",
        locator=locator,
    )
