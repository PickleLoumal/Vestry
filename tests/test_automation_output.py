from __future__ import annotations

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import AnswerDocument, AttributionRunSnapshot
from vestry.automation.output import build_automation_run_result
from vestry.automation.publication import AutomationPublication


def _document(text: str) -> AnswerDocument:
    return AnswerDocument.create(
        document_id="automation-document-1",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text=text,
    )


def _publication(*, title: str, summary: str) -> AutomationPublication:
    snapshot = AttributionRunSnapshot(
        run_id="automation-publication-1",
        session_id="automation-session-1",
    )
    title_answer = AnswerAttributor.compile_model_draft(
        raw_markdown=title,
        evidence=snapshot,
        document_id="automation-publication-1:title",
    )
    summary_answer = AnswerAttributor.compile_model_draft(
        raw_markdown=summary,
        evidence=snapshot,
        document_id="automation-publication-1:summary",
    )
    return AutomationPublication.from_attributed_fields(
        title=title_answer,
        summary=summary_answer,
        verification_status="passed",
    )


def test_result_uses_verified_publication_instead_of_answer_body_structure() -> None:
    document = _document(
        "Memory update failed, but the report remains available.\n\n"
        "# A different body heading\n\nDetailed evidence follows."
    )
    publication = _publication(
        title="Cash runway improved",
        summary="Lower discretionary spending extended the available runway.",
    )

    result = build_automation_run_result(document, publication=publication)

    assert result.title == "Cash runway improved"
    assert result.summary == (
        "Lower discretionary spending extended the available runway."
    )
    assert result.publication_availability == "available"
    assert result.publication_verification_status == "passed"
    assert result.full_text == document.plain_text
    assert result.document_id == document.document_id
    assert result.document_digest == document.digest
    assert result.source == "verified_answer_output"


def test_result_preserves_report_when_publication_metadata_is_unavailable() -> None:
    document = _document("The complete report was generated without card metadata.")

    result = build_automation_run_result(document, publication=None)

    assert result.title is None
    assert result.summary is None
    assert result.publication_availability == "unavailable"
    assert result.publication_verification_status == "unavailable"
    assert result.full_text == document.plain_text
