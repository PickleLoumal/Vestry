from __future__ import annotations

from vestry.attribution.contracts import (
    AnswerDocument,
    HeadingBlock,
    ParagraphBlock,
    TextInline,
)
from vestry.automation.output import build_automation_run_result


def _document(text: str) -> AnswerDocument:
    return AnswerDocument.create(
        document_id="automation-document-1",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text=text,
    )


def test_result_projects_title_summary_and_full_text_from_verified_document() -> None:
    document = _document(
        "# Weekly cash-flow outlook\n\n"
        "Cash flow remains healthy, with one upcoming payment to monitor.\n\n"
        "## Full analysis\n\nDetailed evidence follows."
    )

    result = build_automation_run_result(document)

    assert result.title == "Weekly cash-flow outlook"
    assert result.summary == (
        "Cash flow remains healthy, with one upcoming payment to monitor."
    )
    assert result.full_text == document.plain_text
    assert result.document_id == document.document_id
    assert result.document_digest == document.digest
    assert result.source == "answer_document_extract"
    assert result.verified is True


def test_result_uses_one_plain_list_item_when_document_has_no_prose_paragraph() -> None:
    result = build_automation_run_result(
        _document(
            "# Items to monitor\n\n"
            "- Reserve the upcoming card payment.\n"
            "- Review the subscription renewal."
        )
    )

    assert result.title == "Items to monitor"
    assert result.summary == "Reserve the upcoming card payment."
    assert "\n" not in result.summary
    assert not result.summary.startswith(("-", "*", "+"))


def test_result_uses_first_verified_sentence_when_document_has_no_heading() -> None:
    result = build_automation_run_result(
        _document(
            "Cash flow remains healthy. The upcoming payment is the main item "
            "to monitor."
        )
    )

    assert result.title == "Cash flow remains healthy."
    assert result.summary == (
        "Cash flow remains healthy. The upcoming payment is the main item to monitor."
    )


def test_result_uses_structured_heading_and_following_paragraph() -> None:
    document = AnswerDocument.create(
        document_id="automation-document-structured",
        revision=1,
        visibility="user",
        blocks=(
            HeadingBlock(
                block_id="headline",
                level=1,
                inlines=(
                    TextInline(
                        node_id="headline-text",
                        text="Budget closes below cap",
                    ),
                ),
            ),
            ParagraphBlock(
                block_id="standfirst",
                inlines=(
                    TextInline(
                        node_id="standfirst-text",
                        text=(
                            "Spending stayed below the monthly limit despite "
                            "three categories overrunning."
                        ),
                    ),
                ),
            ),
            ParagraphBlock(
                block_id="body",
                inlines=(
                    TextInline(
                        node_id="body-text",
                        text="Full analysis follows.",
                    ),
                ),
            ),
        ),
        plain_text=(
            "Budget closes below cap\n\n"
            "Spending stayed below the monthly limit despite three categories "
            "overrunning.\n\n"
            "Full analysis follows."
        ),
    )

    result = build_automation_run_result(document)

    assert result.title == "Budget closes below cap"
    assert result.summary == (
        "Spending stayed below the monthly limit despite three categories overrunning."
    )
