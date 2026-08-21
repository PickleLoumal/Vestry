"""Deterministic Automation projection from canonical verified run outputs."""

from __future__ import annotations

from vestry.attribution.contracts import AnswerDocument
from vestry.automation.models import AutomationRunResult
from vestry.automation.publication import AutomationPublication


def build_automation_run_result(
    document: AnswerDocument,
    *,
    publication: AutomationPublication | None = None,
) -> AutomationRunResult:
    """Project verified body and independently verified card metadata."""

    return AutomationRunResult(
        title=publication.title if publication is not None else None,
        summary=publication.summary if publication is not None else None,
        publication_availability=(
            "available" if publication is not None else "unavailable"
        ),
        publication_verification_status=(
            publication.verification_status
            if publication is not None
            else "unavailable"
        ),
        full_text=document.plain_text.strip(),
        document_id=document.document_id,
        document_digest=document.digest,
    )


__all__ = [
    "build_automation_run_result",
]
