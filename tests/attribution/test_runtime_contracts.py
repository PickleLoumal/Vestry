from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.run import AttributionRun
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    EvidenceFrontierUpdatedEvent,
    RunOutput,
)


def test_frontend_literal_frontier_fixtures_match_python_value_contract():
    fixtures = json.loads(
        (
            Path(__file__).parents[2]
            / "frontend/src/test/fixtures/literalFrontierEvents.json"
        ).read_text()
    )
    for case in fixtures:
        event = EvidenceFrontierUpdatedEvent.model_validate_json(
            json.dumps(case["event"])
        )
        item = event.added[0]
        assert item.handle.display_value == case["source"]
        assert item.item.display_value == case["source"]
        assert item.item.presentation.value == case["source"]
        assert item.item.literal.lexical_value == case["source"]


def _attributed_answer():
    run = AttributionRun(run_id="run-runtime", session_id="session-runtime")
    handle = run.ingest_tool_result(
        call_id="call-runtime",
        tool_name="ledger_balance",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Cash balance",
                display_value="HKD 10,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    entity_scope="cash",
                    temporal_scope="as_of:2026-07-20",
                    aggregation="balance",
                ),
                source_revision="ledger:42",
                locator="accounts.cash.balance",
            ),
        ),
    )[0]
    return AnswerAttributor.compile(
        raw_markdown=f"Cash is {value_anchor(handle.alias, handle.display_value)}.",
        evidence=run.freeze(),
    )


def test_run_output_has_one_typed_answer_truth() -> None:
    answer = _attributed_answer()
    output = RunOutput(
        document=answer.document,
        attribution=answer.attribution,
        provider_model="model-1",
    )

    dumped = output.model_dump(mode="json")

    assert dumped["document"]["plain_text"] == "Cash is HKD 10,000.00."
    assert dumped["attribution"]["claims"][0]["claim_text"] == (
        "Cash is HKD 10,000.00."
    )
    assert "answer" not in dumped
    assert "parts" not in dumped
    assert "evidence" not in dumped


def test_run_output_rejects_legacy_answer_shape() -> None:
    with pytest.raises(ValidationError):
        RunOutput.model_validate(
            {
                "answer": {"format": "markdown", "text": "legacy"},
                "parts": [],
                "evidence": {"records": [], "provenance": []},
            },
            strict=True,
        )


def test_answer_document_event_carries_complete_validated_snapshot() -> None:
    answer = _attributed_answer()

    event = AnswerDocumentEvent(
        run_id="run-runtime",
        sequence=8,
        document=answer.document,
        attribution=answer.attribution,
        final_response_identity={
            "response_id": None,
            "item_id": "message-final",
            "output_index": 0,
            "provider_turn": 0,
            "phase": "final_answer",
        },
    )

    assert event.event == "answer_document"
    assert event.document.document_id == event.attribution.document_id
