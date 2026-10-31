"""Complete source-owned text presentations use the table's original fields."""

import pytest

from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [1, 2000])
async def test_complete_records_keep_all_facts_and_proofs(count):
    service, reads = engine(n=count)
    runtime = NativeRuntime(service)
    published = await runtime.query(
        {"queries": [{"name": "records", "domain": "transaction"}]}
    )
    source = returned_item(published, "records")
    answer = AnswerAttributor.compile_results(
        references=(source["ref"],), evidence=runtime.run.freeze(), layout="records"
    )
    quantities = [
        node
        for block in answer.document.blocks
        for node in block.inlines
        if node.type == "evidence_value"
    ]
    assert len(quantities) == count
    assert len(reads) == len(runtime.proofs) == 1
    assert not any(b.type == "table" for b in answer.document.blocks)
    evidence = {item.evidence_id: item for item in answer.attribution.evidence}
    values = [evidence[node.evidence_id].quantity.decimal_value for node in quantities]
    assert values == [i + 1 for i in range(count)]
    assert "Meal 0" in answer.document.plain_text
    assert f"Meal {count - 1}" in answer.document.plain_text
    verified = verify_answer_snapshot(
        answer,
        interaction_id="native-test",
        source_snapshots=tuple(runtime.proofs),
    )
    assert verified.status == "passed"


@pytest.mark.asyncio
async def test_record_presentation_never_uses_caller_supplied_values():
    runtime = NativeRuntime(engine(n=2)[0])
    result = await runtime.query(
        {"queries": [{"name": "records", "domain": "transaction"}]}
    )
    item = {**returned_item(result, "records"), "rows": []}
    answer = AnswerAttributor.compile_results(
        references=(item["ref"],), evidence=runtime.run.freeze(), layout="records"
    )
    assert "1 HKD" in answer.document.plain_text
    assert "2 HKD" in answer.document.plain_text
