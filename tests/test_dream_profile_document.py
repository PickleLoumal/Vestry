import pytest

from vestry.application.services.dream_profile_document import (
    DreamDocumentOperationError,
    DreamProfileDocument,
)


def test_structured_change_preserves_markdown_and_rejects_stale_hash() -> None:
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
                "expected_content_hash": goal.content_hash,
                "markdown": "## Goal\nNew target.",
            }
        ]
    )

    assert change.changed is True
    assert change.content_markdown == "## Position\nStable.\n\n## Goal\nNew target."
    assert position.markdown in change.content_markdown

    with pytest.raises(DreamDocumentOperationError, match="content hash"):
        document.apply(
            [
                {
                    "op": "remove_block",
                    "block_id": goal.block_id,
                    "expected_content_hash": "stale",
                }
            ]
        )
