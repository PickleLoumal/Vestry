import pytest

from vestry.application.services.dream_profile_document import (
    DreamDocumentOperationError,
    DreamProfileDocument,
)


def test_structured_change_preserves_markdown_and_rejects_unknown_block() -> None:
    document = DreamProfileDocument.from_markdown(
        title="My Dream",
        content_markdown="## Position\nStable.\n\n## Goal\nOld target.",
    )
    position, goal = document.blocks

    change = document.apply(
        [
            {
                "op": "replace_block",
                "block_id": goal.block_id,
                "markdown": "## Goal\nNew target.",
            }
        ]
    )

    assert change.changed is True
    assert change.content_markdown == "## Position\nStable.\n\n## Goal\nNew target."
    assert position.markdown in change.content_markdown

    with pytest.raises(DreamDocumentOperationError, match="unknown block_id"):
        document.apply(
            [
                {
                    "op": "remove_block",
                    "block_id": "block:unknown:0",
                }
            ]
        )
