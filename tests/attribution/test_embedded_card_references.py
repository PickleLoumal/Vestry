import pytest

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    ArtifactRefBlock,
    ParagraphBlock,
    ProposalRefBlock,
)
from vestry.attribution.run import AttributionRun


@pytest.mark.parametrize("spacing", ["", " ", "\n", "\n\n"])
def test_card_reference_placement_preserves_surrounding_text(spacing):
    answer = AnswerAttributor.compile(
        raw_markdown=f"已记录晚餐。{spacing}[proposal:grp_dinner]{spacing}可查看记录。",
        evidence=AttributionRun.open(
            run_id="inline-card", session_id="inline-card"
        ).freeze(),
    )
    blocks = answer.document.blocks
    assert [type(b) for b in blocks] == [
        ParagraphBlock,
        ProposalRefBlock,
        ParagraphBlock,
    ]
    assert blocks[1].group_id == "grp_dinner"
    assert len({b.block_id for b in blocks}) == 3
    assert "已记录晚餐。" in answer.document.plain_text
    assert "可查看记录。" in answer.document.plain_text


def test_adjacent_references_share_the_same_compilation_path():
    answer = AnswerAttributor.compile(
        raw_markdown="[proposal:grp_dinner][artifact:receipt]",
        evidence=AttributionRun.open(run_id="cards", session_id="cards").freeze(),
    )
    blocks = answer.document.blocks
    assert [type(b) for b in blocks] == [ProposalRefBlock, ArtifactRefBlock]
    assert blocks[0].group_id == "grp_dinner"
    assert blocks[1].artifact_id == "receipt"
    assert blocks[0].block_id != blocks[1].block_id
