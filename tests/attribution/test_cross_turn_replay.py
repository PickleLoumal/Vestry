from __future__ import annotations

import json
from dataclasses import replace
from decimal import Decimal

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.run import AttributionRun
from vestry.attribution.anchors import value_anchor
from vestry.attribution.contracts import (
    CanonicalQuantity,
    DecimalExpressionDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
)
from vestry.runtime.chat_run_events import (
    ITEM_KIND_ATTRIBUTION_FRONTIER,
    ITEM_KIND_EMITTED_EVENT,
    ITEM_KIND_RESPONSE_ITEM,
    ChatRunEventRecord,
)
from vestry.runtime.loop.context_assembly import CanonicalChatTranscriptStore
from vestry.runtime.transcript_items import (
    response_item_from_function_call,
    response_item_from_function_call_output,
    response_item_from_message,
)


def _hkd(value: str) -> CanonicalQuantity:
    return CanonicalQuantity(
        decimal_value=Decimal(value),
        dimension="currency",
        canonical_unit="HKD",
        currency="HKD",
    )


def test_model_visible_tool_aliases_and_cross_turn_frontier_stay_identical() -> None:
    origin = AttributionRun.open(run_id="run-origin", session_id="session-a")
    handles = origin.ingest_tool_result(
        call_id="call-1",
        tool_name="quant",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Assets",
                display_value="HKD 40.00",
                quantity=_hkd("40.00"),
                source_revision="ledger-v1",
                locator="balance.assets",
            ),
            EvidenceDraft(
                source="calc",
                kind="calculation",
                label="Double assets",
                display_value="HKD 80.00",
                quantity=_hkd("80.00"),
                source_revision="calc-v1",
                locator="balance.double_assets",
                derivation=DecimalExpressionDerivationDraft(
                    expression="x0 * 2",
                    inputs=(EvidenceDerivationInput(locator="balance.assets"),),
                ),
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Unused balance",
                display_value="HKD 5.00",
                quantity=_hkd("5.00"),
                source_revision="ledger-v1",
                locator="balance.unused",
            ),
        ],
    )
    annotation = value_anchor(handles[1].alias, handles[1].display_value)
    completed = AnswerAttributor.compile(
        raw_markdown=f"Double assets are {annotation}.",
        evidence=origin.freeze(),
    )
    rollout_items = (
        response_item_from_message(
            role="user",
            content="Show the calculation.",
            run_id="run-origin",
        ),
        response_item_from_function_call(
            call_id="call-1",
            wire_tool_name="quant",
            effective_tool_name="quant",
            tool_ref="fn:quant",
            arguments="{}",
            run_id="run-origin",
        ),
        response_item_from_function_call_output(
            call_id="call-1",
            output=json.dumps(
                {
                    "evidence": [
                        {
                            "alias": handle.alias,
                            "display_value": handle.display_value,
                        }
                        for handle in handles
                    ]
                }
            ),
            run_id="run-origin",
        ),
        response_item_from_message(
            role="assistant",
            content=completed.document.plain_text,
            phase="final_answer",
            run_id="run-origin",
        ),
    )
    response_records = tuple(
        ChatRunEventRecord(
            global_seq=index + 1,
            run_id="run-origin",
            session_id="session-a",
            user_id="user-a",
            seq=index,
            item_kind=ITEM_KIND_RESPONSE_ITEM,
            event=item.model_dump(mode="json", exclude_none=True),
        )
        for index, item in enumerate(rollout_items)
    )
    records = (
        *response_records,
        ChatRunEventRecord(
            global_seq=5,
            run_id="run-origin",
            session_id="session-a",
            user_id="user-a",
            seq=0,
            item_kind=ITEM_KIND_ATTRIBUTION_FRONTIER,
            event={
                "type": "attribution_frontier",
                "run_id": "run-origin",
                "snapshot": origin.freeze().model_dump(mode="json"),
            },
        ),
        ChatRunEventRecord(
            global_seq=6,
            run_id="run-origin",
            session_id="session-a",
            user_id="user-a",
            seq=0,
            item_kind=ITEM_KIND_EMITTED_EVENT,
            event={
                "event": "run_completed",
                "output": {
                    "document": completed.document.model_dump(mode="json"),
                    "attribution": completed.attribution.model_dump(mode="json"),
                },
            },
        ),
    )

    store = CanonicalChatTranscriptStore(records=records)
    history_json = json.dumps(store.history_messages())
    (replayed,) = store.attribution_snapshots_for_replay()
    completion_only_store = CanonicalChatTranscriptStore(
        records=tuple(
            record
            for record in records
            if record.item_kind != ITEM_KIND_ATTRIBUTION_FRONTIER
        )
    )
    completion_only_history_json = json.dumps(completion_only_store.history_messages())
    (completion_only_replayed,) = (
        completion_only_store.attribution_snapshots_for_replay()
    )
    target = AttributionRun.open(run_id="run-target", session_id="session-a")
    imported = target.import_snapshot(
        replayed,
        evidence_ids=tuple(item.evidence_id for item in replayed.evidence),
    )
    annotation_2 = value_anchor(imported[1].alias, imported[1].display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"Still {annotation_2}.",
        evidence=target.freeze(),
    )

    assert all(handle.alias in history_json for handle in handles)
    assert all(handle.alias not in completion_only_history_json for handle in handles)
    assert {item.label for item in completion_only_replayed.evidence} == {
        "Assets",
        "Double assets",
    }
    assert {item.label for item in completed.attribution.evidence} == {
        "Assets",
        "Double assets",
    }
    assert {item.label for item in replayed.evidence} == {
        "Assets",
        "Double assets",
        "Unused balance",
    }
    assert len(replayed.handles) == 3
    assert len(replayed.formulas) == 1
    assert len(target.freeze().evidence) == 3
    assert GuardianAgent().validate(answer).is_valid is True

    forked_store = CanonicalChatTranscriptStore(
        records=tuple(replace(record, session_id="session-fork") for record in records)
    )
    (forked_replay,) = forked_store.attribution_snapshots_for_replay()
    forked_target = AttributionRun.open(
        run_id="run-fork-target",
        session_id="session-fork",
    )
    forked_target.import_snapshot(
        forked_replay,
        evidence_ids=tuple(item.evidence_id for item in forked_replay.evidence),
    )
    assert forked_replay.session_id == "session-fork"
    assert len(forked_target.freeze().evidence) == 3

    mismatched_frontier = ChatRunEventRecord(
        global_seq=5,
        run_id="run-origin",
        session_id="session-a",
        user_id="user-a",
        seq=0,
        item_kind=ITEM_KIND_ATTRIBUTION_FRONTIER,
        event={
            "type": "attribution_frontier",
            "run_id": "different-run",
            "snapshot": origin.freeze().model_dump(mode="json"),
        },
    )
    mismatched_store = CanonicalChatTranscriptStore(
        records=(
            *response_records,
            mismatched_frontier,
            records[-1],
        )
    )
    with pytest.raises(ValueError, match="frontier run identity mismatch"):
        mismatched_store.attribution_snapshots_for_replay()
