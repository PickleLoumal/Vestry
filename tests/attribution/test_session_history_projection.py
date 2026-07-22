from __future__ import annotations

import pytest

from vestry.application.services.analysis import _normalize_session_history_item
from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot


def _answer_payloads() -> tuple[dict[str, object], dict[str, object]]:
    document = AnswerDocument.create(
        document_id="doc-history",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text="A typed answer.",
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id="graph-history",
        run_id="run-history",
        session_id="session-history",
        document_id=document.document_id,
        revision=document.revision,
        sources=(),
        evidence=(),
        evidence_spans=(),
        claims=(),
        answer_spans=(),
        edges=(),
        assessments=(),
        formulas=(),
        issues=(),
        metrics=(),
    )
    return (
        document.model_dump(mode="json"),
        attribution.model_dump(mode="json"),
    )


def test_history_projects_only_canonical_attributed_answer() -> None:
    document, attribution = _answer_payloads()

    row = _normalize_session_history_item(
        {
            "id": "interaction-history",
            "query": "Question",
            "response_summary": "A typed answer.",
            "document": document,
            "attribution": attribution,
            "success": True,
            "created_at": "2026-07-20T00:00:00+00:00",
        }
    )

    assert row["document"] == document
    assert row["attribution"] == attribution
    assert not {
        "facts",
        "formula_fact_ids",
        "formulas",
        "markdown",
        "markdown_compat",
        "parts",
        "references",
        "source_urls",
        "stream_version",
        "verified_claims",
    }.intersection(row)


def test_history_preserves_hydrated_posthoc_verification() -> None:
    document, attribution = _answer_payloads()
    verification = {
        "result": {
            "verification_id": "verification-history",
            "interaction_id": "interaction-history",
            "graph_hash": attribution["graph_hash"],
        },
        "verified_at": "2026-07-20T00:01:00+00:00",
    }

    row = _normalize_session_history_item(
        {
            "id": "interaction-history",
            "query": "Question",
            "document": document,
            "attribution": attribution,
            "posthoc_verification": verification,
            "success": True,
        }
    )

    assert row["posthoc_verification"] == verification


@pytest.mark.parametrize("missing", ["document", "attribution"])
def test_history_rejects_partial_attributed_answer(missing: str) -> None:
    document, attribution = _answer_payloads()
    payload = {
        "id": "interaction-history",
        "query": "Question",
        "document": document,
        "attribution": attribution,
        "success": True,
    }
    payload.pop(missing)

    with pytest.raises(ValueError, match="must be present together"):
        _normalize_session_history_item(payload)


def test_successful_chat_history_requires_attributed_answer() -> None:
    with pytest.raises(ValueError, match="requires document and attribution"):
        _normalize_session_history_item(
            {
                "id": "interaction-history",
                "query": "Question",
                "success": True,
            }
        )


@pytest.mark.parametrize(
    "removed_field",
    [
        "facts",
        "formula_fact_ids",
        "formulas",
        "markdown",
        "markdown_compat",
        "parts",
        "references",
        "source_urls",
        "stream_version",
        "verified_claims",
    ],
)
def test_history_rejects_removed_answer_fields(removed_field: str) -> None:
    document, attribution = _answer_payloads()

    with pytest.raises(ValueError, match="removed answer fields"):
        _normalize_session_history_item(
            {
                "id": "interaction-history",
                "query": "Question",
                "document": document,
                "attribution": attribution,
                removed_field: None,
            }
        )


def test_non_answer_history_rows_may_omit_attributed_answer() -> None:
    permission = _normalize_session_history_item(
        {
            "id": "interaction-permission",
            "query": "Approved tool permission.",
            "interaction_kind": "tool_permission_decision",
            "success": True,
        }
    )
    failure = _normalize_session_history_item(
        {
            "id": "interaction-failure",
            "query": "Question",
            "response_summary": "Provider failed.",
            "success": False,
        }
    )

    assert permission["document"] is None
    assert permission["attribution"] is None
    assert failure["document"] is None
    assert failure["attribution"] is None
