"""Native facts and unrestricted prose share one immutable source graph."""

import pytest

from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.validation import validate_attribution


@pytest.mark.parametrize(
    "text",
    [
        "2030目标值得保留。",
        "假设明年多存1000元,仍需核实收入稳定性。",
        "十四万、八万五都只是分析文字,不得硬拦。",
    ],
)
def test_analysis_is_not_rejected_shortened_or_given_invented_sources(text):
    answer = AnswerAttributor.compile(
        raw_markdown=text, evidence=NativeRuntime().run.freeze()
    )
    assert answer.document.plain_text == text
    assert not answer.attribution.evidence
    assert validate_attribution(
        document=answer.document, attribution=answer.attribution
    ).is_valid


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [12, 2000])
async def test_complete_native_table_and_prose_reuse_same_fact_identity(count):
    service, reads = engine(n=count)
    native = NativeRuntime(service)
    item = returned_item(
        await native.query(
            {
                "queries": [{"name": "tx", "domain": "transaction"}],
                "views": [
                    {
                        "name": "selected",
                        "source": "tx",
                        "columns": ["description", "amount"],
                    }
                ],
                "outputs": ["selected"],
            }
        ),
        "selected",
    )
    ref = item["rows"][0]["amount"]["ref"]
    text = (
        f"[Result](result:{item['ref']})\n\n第一笔[value:{ref}]。不能仅凭这笔支出推断整体习惯。"
    )
    answer = AnswerAttributor.compile(raw_markdown=text, evidence=native.run.freeze())
    table, paragraph = answer.document.blocks
    assert len(table.rows) == count
    assert len(reads) == len(native.proofs) == 1
    native_ids = {
        node.evidence_id
        for row in table.rows
        for cell in row
        for node in cell.inlines
        if node.type == "evidence_value"
    }
    prose_ids = {
        node.evidence_id for node in paragraph.inlines if node.type == "evidence_value"
    }
    assert prose_ids <= native_ids
    assert len(native_ids) == count
    assert "不能仅凭这笔支出推断整体习惯。" in answer.document.plain_text
    assert validate_attribution(
        document=answer.document, attribution=answer.attribution
    ).is_valid
