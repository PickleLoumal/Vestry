"""Result metadata uses the existing native coordinate and original proof."""

import pytest

from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import engine
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.validation import validate_attribution
from vestry.vql.sdk.ledger_client import RuntimeValueCell, _decode_result


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [0, 1, 2000])
async def test_result_count_needs_no_second_query_or_literal_copy(count):
    service, reads = engine(n=count)
    runtime = NativeRuntime(service)
    result = await runtime.query(
        {"queries": [{"name": "entries", "domain": "transaction"}]}
    )
    selected = _decode_result(result.result)["items"]["entries"]
    cell = selected["row_count"]
    assert isinstance(cell, RuntimeValueCell)
    assert cell.value == count
    assert cell.unit == "count"
    assert "row_count_ref" not in selected
    answer = AnswerAttributor.compile(
        raw_markdown=f"{cell}",
        evidence=runtime.run.freeze(),
    )
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    assert len(reads) == len(runtime.proofs) == 1
    assert report.is_valid
    assert answer.document.plain_text == str(count)
    evidence = {e.evidence_id: e for e in answer.attribution.evidence}
    values = [
        node
        for b in answer.document.blocks
        for node in b.inlines
        if node.type == "evidence_value"
    ]
    assert len(values) == 1
    assert evidence[values[0].evidence_id].quantity.decimal_value == count
    assert (
        verify_answer_snapshot(
            answer,
            interaction_id="native-test",
            source_snapshots=tuple(runtime.proofs),
        ).status
        == "passed"
    )
