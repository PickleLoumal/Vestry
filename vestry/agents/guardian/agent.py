"""Guardian: deterministic validation of the attributed answer contract."""

from __future__ import annotations

from collections.abc import Callable

from vestry.agents.guardian.rules import verify_expense_summary
from vestry.attribution.contracts import AttributedAnswer
from vestry.attribution.validation import (
    AttributionValidationReport,
    validate_attribution,
)
from vestry.logging import get_logger

logger = get_logger(__name__)


class GuardianAgent:
    """Validate graph closure, provenance, quantities, and formula derivations.

    Guardian never infers an evidence relationship from a value.  Attribution
    must already be explicit in the typed document and graph.
    """

    def verify_expense_summary(self, summary_rows: list[tuple[str, str]]) -> list[str]:
        issues = verify_expense_summary(summary_rows)
        return [issue.message for issue in issues]

    def validate(
        self,
        answer: AttributedAnswer,
        *,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> AttributionValidationReport:
        report = validate_attribution(
            document=answer.document,
            attribution=answer.attribution,
            on_progress=on_progress,
        )
        logger.info(
            "guardian_attribution_validation_complete",
            is_valid=report.is_valid,
            claim_count=report.checked_claim_count,
            mention_count=report.checked_mention_count,
            formula_count=report.checked_formula_count,
            issue_count=len(report.issues),
        )
        return report


__all__ = ["GuardianAgent"]
