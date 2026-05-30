from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

from vestry.agents.guardian.ground_truth import build_registry
from vestry.agents.guardian.normalizer import extract_numbers, strip_markdown
from vestry.agents.guardian.rules import verify_expense_summary
from vestry.agents.guardian.verification import (
    ExtractedNumber,
    GroundTruthEntry,
    VerificationMap,
)
from vestry.logging import get_logger
from vestry.runtime import VerificationIssue, VerifiedClaim

logger = get_logger(__name__)

_EXACT_TOL = 0.001
_FUZZY_TOL = 0.05
_FACT_TOKEN_RE = re.compile(r"\{\{FACT:([^}]+)\}\}")


class GuardianAgent:
    def __init__(self, **_unused: Any) -> None:
        """Guardian is now deterministic; legacy injected dependencies are ignored."""

    def verify_expense_summary(self, summary_rows: list[tuple[str, str]]) -> list[str]:
        issues = verify_expense_summary(summary_rows)
        return [issue.message for issue in issues]

    def guard(self, payload: dict[str, Any]) -> dict[str, Any]:
        legacy_issues = payload.get("issues", [])
        payload["issues"] = legacy_issues
        return payload

    async def verify_facts(
        self,
        answer_text: str,
        facts: Sequence[Mapping[str, Any] | Any],
    ) -> VerificationMap:
        registry = build_registry(facts)
        registry_by_id = {entry.fact_id: entry for entry in registry}
        claims: list[VerifiedClaim] = []
        issues: list[VerificationIssue] = []
        claimed_fact_ids: set[str] = set()

        cursor = 0
        for match in _FACT_TOKEN_RE.finditer(answer_text):
            prefix = answer_text[cursor : match.start()]
            _extend_bare_number_matches(
                prefix,
                registry,
                claims=claims,
                issues=issues,
                claimed_fact_ids=claimed_fact_ids,
            )

            fact_id = (match.group(1) or "").strip()
            if not fact_id:
                issues.append(
                    VerificationIssue(
                        severity="warning",
                        message="Encountered an empty fact token.",
                    )
                )
            else:
                entry = registry_by_id.get(fact_id)
                if entry is None:
                    issues.append(
                        VerificationIssue(
                            severity="error",
                            message=f"Fact token references missing fact row: {fact_id}",
                        )
                    )
                elif fact_id not in claimed_fact_ids:
                    claims.append(_claim_from_entry(entry, match_type="exact", confidence=1.0))
                    claimed_fact_ids.add(fact_id)

            cursor = match.end()

        _extend_bare_number_matches(
            answer_text[cursor:],
            registry,
            claims=claims,
            issues=issues,
            claimed_fact_ids=claimed_fact_ids,
        )

        logger.info(
            "guardian_verify_facts_complete",
            claim_count=len(claims),
            issue_count=len(issues),
        )
        return VerificationMap(claims=claims, issues=issues)


def _extend_bare_number_matches(
    raw_text: str,
    registry: Sequence[GroundTruthEntry],
    *,
    claims: list[VerifiedClaim],
    issues: list[VerificationIssue],
    claimed_fact_ids: set[str],
) -> None:
    normalized_text = strip_markdown(raw_text)
    if not normalized_text:
        return

    for number in extract_numbers(normalized_text):
        match = _match_number(number, registry, claimed_fact_ids)
        if match is None:
            if _matches_already_claimed_fact(number, registry, claimed_fact_ids):
                continue
            issues.append(
                VerificationIssue(
                    severity="warning",
                    message=f"No fact row matched bare number: {number.text}",
                )
            )
            continue

        entry, match_type, confidence = match
        claims.append(_claim_from_entry(entry, match_type=match_type, confidence=confidence))
        claimed_fact_ids.add(entry.fact_id)
        issues.append(
            VerificationIssue(
                severity="warning",
                message=(
                    f"Fact-backed number written without citation: {number.text} "
                    f"matches {entry.label} ({entry.fact_id})"
                ),
            )
        )


def _match_number(
    number: ExtractedNumber,
    registry: Sequence[GroundTruthEntry],
    claimed_fact_ids: set[str],
) -> tuple[GroundTruthEntry, str, float] | None:
    best_match: tuple[GroundTruthEntry, str, float] | None = None

    for entry in registry:
        if entry.fact_id in claimed_fact_ids:
            continue
        if entry.numeric_value is None or not math.isfinite(entry.numeric_value):
            continue
        if not _units_compatible(number.unit, entry.unit):
            continue

        if entry.numeric_value == 0:
            if number.value != 0:
                continue
            match_type = "exact"
            confidence = 1.0
        else:
            rel_err = abs(number.value - entry.numeric_value) / abs(entry.numeric_value)
            if rel_err <= _EXACT_TOL:
                match_type = "exact"
                confidence = 1.0
            elif rel_err <= _FUZZY_TOL:
                match_type = "fuzzy"
                confidence = round(max(0.0, 1.0 - (rel_err / _FUZZY_TOL)), 2)
            else:
                continue

        if best_match is None:
            best_match = (entry, match_type, confidence)
            continue

        previous_entry, previous_type, previous_confidence = best_match
        if previous_type != "exact" and match_type == "exact":
            best_match = (entry, match_type, confidence)
            continue
        if match_type == previous_type and confidence > previous_confidence:
            best_match = (entry, match_type, confidence)

    return best_match


def _matches_already_claimed_fact(
    number: ExtractedNumber,
    registry: Sequence[GroundTruthEntry],
    claimed_fact_ids: set[str],
) -> bool:
    for entry in registry:
        if entry.fact_id not in claimed_fact_ids:
            continue
        if entry.numeric_value is None or not math.isfinite(entry.numeric_value):
            continue
        if not _units_compatible(number.unit, entry.unit):
            continue
        if entry.numeric_value == 0:
            if number.value == 0:
                return True
            continue
        rel_err = abs(number.value - entry.numeric_value) / abs(entry.numeric_value)
        if rel_err <= _FUZZY_TOL:
            return True
    return False


def _claim_from_entry(
    entry: GroundTruthEntry,
    *,
    match_type: str,
    confidence: float,
) -> VerifiedClaim:
    source_title = entry.source.title()
    return VerifiedClaim(
        fact_id=entry.fact_id,
        label=entry.label,
        source=entry.source,
        display_value=entry.display_value,
        numeric_value=entry.numeric_value,
        unit=entry.unit,
        match_type=match_type,
        confidence=confidence,
        tooltip=f"Source: {source_title} | {entry.display_value}",
    )


def _units_compatible(extracted_unit: str | None, truth_unit: str | None) -> bool:
    if extracted_unit is None or truth_unit is None:
        return True

    extracted = extracted_unit.upper()
    truth = truth_unit.upper()
    if extracted == truth:
        return True
    if extracted == "%" or truth == "%":
        return extracted == truth

    time_units = {"MONTHS", "YEARS", "DAYS", "WEEKS"}
    if extracted in time_units or truth in time_units:
        return extracted in time_units and truth in time_units

    return True
