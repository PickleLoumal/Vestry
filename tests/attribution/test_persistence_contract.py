from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from vestry.application.services.session_history import _interaction_to_history_row
from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.infrastructure.rag.memory import MemoryService
from vestry.infrastructure.rag.models import Interaction
from vestry.orchestrator.langgraph.retrieval.provenance import (
    interaction_to_retrieved_item,
)


def _attributed_answer():
    run = AttributionRun.open(run_id="run-persist", session_id="session-persist")
    return AnswerAttributor.compile(
        raw_markdown="Cash flow remains stable.",
        evidence=run.freeze(),
    )


def _interaction_kwargs() -> dict[str, object]:
    return {
        "interaction_id": "run-persist",
        "session_id": "session-persist",
        "query": "How is cash flow?",
        "response_summary": "caller supplied text must not become answer truth",
        "created_at": datetime.now(timezone.utc),
    }


def test_interaction_requires_document_and_attribution_as_one_validated_pair() -> None:
    answer = _attributed_answer()

    with pytest.raises(ValidationError, match="must be stored together"):
        Interaction(**_interaction_kwargs(), document=answer.document)

    interaction = Interaction(
        **_interaction_kwargs(),
        document=answer.document,
        attribution=answer.attribution,
    )

    assert interaction.document == answer.document
    assert interaction.attribution == answer.attribution
    assert interaction.response_summary == answer.document.plain_text


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("parts", [{"type": "text", "text": "legacy"}]),
        ("source_urls", ["https://example.com/legacy"]),
        ("stream_version", "ndjson_v1"),
    ],
)
def test_interaction_rejects_removed_answer_mirror_fields(
    field_name: str,
    value: object,
) -> None:
    answer = _attributed_answer()

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        Interaction(
            **_interaction_kwargs(),
            document=answer.document,
            attribution=answer.attribution,
            **{field_name: value},
        )


def test_successful_chat_turn_cannot_persist_without_an_attributed_answer() -> None:
    with pytest.raises(ValidationError, match="requires an attributed answer"):
        Interaction(**_interaction_kwargs())


def test_non_chat_interaction_may_omit_an_answer() -> None:
    interaction = Interaction(
        **_interaction_kwargs(),
        interaction_kind="tool_permission_decision",
    )

    assert interaction.document is None
    assert interaction.attribution is None


def test_persisted_json_wire_round_trips_through_strict_attribution_models() -> None:
    answer = _attributed_answer()

    restored = MemoryService._attributed_answer_from_jsonb(
        document_value=answer.document.model_dump_json(),
        attribution_value=answer.attribution.model_dump_json(),
    )

    assert restored == answer


def test_history_projection_exposes_only_the_typed_answer_contract() -> None:
    answer = _attributed_answer()
    interaction = Interaction(
        **_interaction_kwargs(),
        document=answer.document,
        attribution=answer.attribution,
    )

    row = _interaction_to_history_row(interaction)

    assert row["document"]["plain_text"] == "Cash flow remains stable."
    assert row["attribution"]["document_id"] == row["document"]["document_id"]
    assert "markdown" not in row
    assert "parts" not in row
    assert "facts" not in row
    assert "verified_claims" not in row
    assert "source_urls" not in row
    assert "stream_version" not in row


def test_retrieval_uses_canonical_document_plain_text() -> None:
    answer = _attributed_answer()
    interaction = Interaction(
        **_interaction_kwargs(),
        document=answer.document,
        attribution=answer.attribution,
    )

    retrieved = interaction_to_retrieved_item(
        interaction,
        item_kind="session_interaction",
    )

    assert retrieved.content == "Cash flow remains stable."
    assert retrieved.provenance.locator is not None
    assert retrieved.provenance.locator.path == "document.plain_text"
