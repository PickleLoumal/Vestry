from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.attribution.anchors import value_anchor
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.evaluation import (
    ShadowEvaluationInput,
    aggregate_shadow_evaluation,
)
from vestry.attribution.observability import (
    AttributionEvaluationPage,
    AttributionEvaluationRecord,
    aggregate_evaluation_observability,
)
from vestry.infrastructure.rag.attribution_evaluations import (
    RagAttributionEvaluationStore,
)


class _Memory:
    def __init__(self) -> None:
        self.saved = []

    async def save_attribution_evaluation(self, result) -> None:
        self.saved.append(result)

    async def get_attribution_evaluation_for_run(self, **kwargs):
        self.last_get = kwargs
        return self.record

    async def list_attribution_evaluations(self, **kwargs):
        self.last_list = kwargs
        return AttributionEvaluationPage(
            items=(self.record,),
            total=1,
            limit=kwargs["limit"],
            offset=kwargs["offset"],
        )

    async def aggregate_attribution_evaluations(self, **kwargs):
        self.last_aggregate = kwargs
        return aggregate_evaluation_observability((self.record,))


@pytest.mark.asyncio
async def test_rag_evaluation_store_persists_separate_shadow_result() -> None:
    run = AttributionRun.open(run_id="run-store", session_id="session-store")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="accounts/a/balance",
            )
        ],
    )[0]
    answer = AnswerAttributor.compile(
        raw_markdown=f"Balance is {value_anchor(handle.alias, handle.display_value)}.",
        evidence=run.freeze(),
    )
    result = aggregate_shadow_evaluation(
        ShadowEvaluationInput(graph=answer.attribution)
    )
    memory = _Memory()

    await RagAttributionEvaluationStore(memory_service=memory).save(result)

    assert memory.saved == [result]
    assert memory.saved[0].graph_hash == answer.attribution.graph_hash

    memory.record = AttributionEvaluationRecord.from_result(
        result,
        created_at=datetime(2026, 7, 20, tzinfo=UTC),
    )
    store = RagAttributionEvaluationStore(memory_service=memory)
    stored = await store.get_for_run(run_id="run-store", user_id="user-1")
    page = await store.list(user_id="user-1", limit=25, offset=5)
    aggregate = await store.aggregate(user_id="user-1", session_id="session-store")

    assert page.total == 1
    assert aggregate.result_count == 1
    assert memory.last_get == {"run_id": "run-store", "user_id": "user-1"}
    assert memory.last_list["user_id"] == "user-1"
    assert memory.last_aggregate["session_id"] == "session-store"
    assert stored == memory.record
