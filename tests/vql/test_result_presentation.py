"""Model-authored prose and native results share one answer and its evidence."""

import pytest

from tests.support.vql_projection import inspect_publication
from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from vestry.attribution.anchors import result_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot


@pytest.mark.asyncio
async def test_two_thousand_native_rows_need_no_model_copy_or_export():
    service, reads = engine(n=2000)
    runtime = NativeRuntime(service)
    result = await runtime.query({"queries": [{"name": "tx", "domain": "transaction"}]})
    token = result_anchor(returned_item(result, "tx")["ref"])
    answer = AnswerAttributor.compile(
        raw_markdown=f"下面是明细。\n\n{token}\n\n建议先复核支出结构。",
        evidence=runtime.run.freeze(),
    )
    assert len(reads) == len(runtime.proofs) == 1
    assert len(answer.document.blocks[1].rows) == 2000
    assert answer.document.plain_text.startswith("下面是明细。")
    assert answer.document.plain_text.endswith("建议先复核支出结构。")
    replay = verify_answer_snapshot(
        answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
    )
    assert replay.status == "passed", replay.model_dump_json()


@pytest.mark.asyncio
async def test_plain_fact_cannot_borrow_a_nearby_result_binding():
    runtime = NativeRuntime(engine(n=1)[0])
    result = await runtime.query({"queries": [{"name": "tx", "domain": "transaction"}]})
    token = result_anchor(returned_item(result, "tx")["ref"])
    answer = AnswerAttributor.compile(
        raw_markdown=f"{token}\n\nMonthly income is 999999 HKD.",
        evidence=runtime.run.freeze(),
    )
    claim = next(c for c in answer.attribution.claims if "999999" in c.claim_text)
    assert not any(
        e.claim_id == claim.claim_id and e.bindings for e in answer.attribution.edges
    )


@pytest.mark.asyncio
async def test_native_cells_render_owned_values_in_model_authored_prose():
    runtime = NativeRuntime(engine(n=2)[0])
    result = await runtime.query({"queries": [{"name": "tx", "domain": "transaction"}]})
    cells = [
        row["amount"] for row in inspect_publication(result)["items"]["tx"]["rows"]
    ]
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"The first amount is {cells[0]['answer_token']}; "
            f"the second is {cells[1]['answer_token']}."
        ),
        evidence=runtime.run.freeze(),
    )
    assert "1 HKD" in answer.document.plain_text
    assert "2 HKD" in answer.document.plain_text
    assert (
        len({b.evidence_id for e in answer.attribution.edges for b in e.bindings}) == 2
    )
    assert all(e.bindings for e in answer.attribution.edges)
    replay = verify_answer_snapshot(
        answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
    )
    assert replay.status == "passed", replay.model_dump_json()


@pytest.mark.asyncio
async def test_literal_braces_remain_model_authored_text():
    runtime = NativeRuntime(engine(n=1)[0])
    result = await runtime.query({"queries": [{"name": "tx", "domain": "transaction"}]})
    cell = inspect_publication(result)["items"]["tx"]["rows"][0]["amount"]
    answer = AnswerAttributor.compile(
        raw_markdown="{proj} / {p75}: " + cell["answer_token"],
        evidence=runtime.run.freeze(),
    )
    assert answer.document.plain_text == "{proj} / {p75}: 1 HKD"
