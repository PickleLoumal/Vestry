"""Draft checks, authoring recovery and final publication agree on financial cells."""

from unittest.mock import AsyncMock

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.attribution.compiler import AnswerAttributor, AttributionContractError
from vestry.attribution.run import AttributionRun
from vestry.attribution.verification import check_citation_draft
from vestry.runtime.loop.execution import _verify_compiled_answer
from vestry.runtime.loop.source_evidence import TurnEvidenceReview
from vestry.runtime.loop_state import CitationRevision


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("header", "cell"),
    [("金额 (HKD)", ""), ("占比", "说明文字"), ("笔数", "资料不足"), ("Balance", "—")],
)
async def test_missing_financial_cells_return_to_research_before_publication(
    header, cell
):
    run = AttributionRun.open(run_id="monthly-report", session_id="ledger")
    draft = f"| 分类 | {header} |\n| --- | --- |\n| 餐饮 | {cell} |"
    snapshot = run.freeze()
    check = check_citation_draft(draft, snapshot)
    assert check["status"] == "needs_revision"
    review = await TurnEvidenceReview(run, None, None, AsyncMock()).review(
        draft,
        {},
        allow_revision=True,
    )
    assert review.action == "select_result" and review.revision is None
    answer = AnswerAttributor.compile(raw_markdown=draft, evidence=snapshot)
    with pytest.raises(AttributionContractError, match="selected ledger table"):
        _verify_compiled_answer(
            guardian_agent=GuardianAgent(),
            answer=answer,
            authoring_issues=(),
            run_id=run.run_id,
        )


def test_explanatory_table_can_publish():
    snapshot = AttributionRun.open(run_id="notes", session_id="ledger").freeze()
    draft = "| 分类 | 备注 |\n| --- | --- |\n| 餐饮 | 包含外卖 |"
    answer = AnswerAttributor.compile(raw_markdown=draft, evidence=snapshot)
    assert not answer.attribution.issues


@pytest.mark.parametrize(
    "replacement",
    ["解释\n\n| 分类 | 金额 |", "[Result](result:v2)", "餐饮 | 请见下文"],
)
def test_citation_editor_cannot_insert_another_table_into_a_claim(replacement):
    draft = "分类汇总。 [Result](result:v1)\n\n待核对。其余内容。"
    start = draft.index("待核对")
    revision = CitationRevision(draft=draft, ranges=((start, start + 3),))
    assert revision.apply({"claim_1": replacement}) == draft
    assert revision.apply({"claim_1": "[12.00 HKD](value:v2)"}) == draft.replace(
        "待核对", "[12.00 HKD](value:v2)"
    )
