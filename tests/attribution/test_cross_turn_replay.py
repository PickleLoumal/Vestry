from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from vestry.agents.guardian import GuardianAgent
from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.attribution.contracts import (
    CanonicalQuantity,
    EvidenceDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
)
from vestry.orchestrator.langgraph.nodes import _attribution_snapshots_from_rollout
from vestry.runtime.chat_run_events import ITEM_KIND_EMITTED_EVENT


def _hkd(value: str) -> CanonicalQuantity:
    return CanonicalQuantity(
        decimal_value=Decimal(value),
        dimension="currency",
        canonical_unit="HKD",
        currency="HKD",
    )


def test_completed_graph_replay_restores_handles_and_formula_dependencies() -> None:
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
                derivation=EvidenceDerivationDraft(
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
    completed = AnswerAttributor.compile(
        raw_markdown=f"Double assets are [value:{handles[1].alias}].",
        evidence=origin.freeze(),
    )
    records = (
        SimpleNamespace(
            item_kind=ITEM_KIND_EMITTED_EVENT,
            event={
                "event": "run_completed",
                "output": {
                    "attribution": completed.attribution.model_dump(mode="json")
                },
            },
        ),
    )

    (replayed,) = _attribution_snapshots_from_rollout(records)
    target = AttributionRun.open(run_id="run-target", session_id="session-a")
    imported = target.import_snapshot(
        replayed,
        evidence_ids=(handles[1].evidence_id,),
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"Still [value:{imported[0].alias}].",
        evidence=target.freeze(),
    )

    assert {item.label for item in completed.attribution.evidence} == {
        "Assets",
        "Double assets",
    }
    assert len(replayed.handles) == 2
    assert len(replayed.formulas) == 1
    assert len(target.freeze().evidence) == 2
    assert GuardianAgent().validate(answer).is_valid is True
