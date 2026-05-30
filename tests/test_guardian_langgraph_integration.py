"""Guardian fact-id verification coverage."""

from __future__ import annotations

import pytest

from vestry.agents.guardian.agent import GuardianAgent


class _DisabledLLM:
    enabled = False

    async def chat(self, **_kwargs):  # pragma: no cover - should never be used
        raise AssertionError("verify_facts must remain deterministic")


def _fact(
    *,
    fact_id: str = "q_001",
    label: str = "Runway",
    numeric_value: float | None = 7.5,
    display_value: str = "7.5 months",
    unit: str | None = "months",
) -> dict[str, object]:
    return {
        "id": fact_id,
        "source": "calc",
        "kind": "metric",
        "label": label,
        "numeric_value": numeric_value,
        "display_value": display_value,
        "unit": unit,
        "currency": None,
        "query_timestamp": "2026-03-30T00:00:00Z",
        "tool_name": "quant_deep_scan",
        "api_endpoint": "quant://deep_scan",
        "field_path": "metrics.survival_runway.months",
        "raw_fields": ["metrics.survival_runway.months"],
        "url": None,
        "calculation_method": "liquid assets / burn rate",
        "confidence": 1.0,
        "fact_scope": "user_financial",
        "group": "summary",
        "display_order": 1,
    }


@pytest.mark.asyncio
async def test_verify_facts_emits_verified_claim_for_fact_token() -> None:
    guardian = GuardianAgent(llm_client=_DisabledLLM())

    result = await guardian.verify_facts(
        "Runway remains {{FACT:q_001}} after the adjustment.",
        [_fact()],
    )

    assert [claim.fact_id for claim in result.claims] == ["q_001"]
    assert result.claims[0].match_type == "exact"
    assert result.claims[0].source == "calc"
    assert list(result.issues) == []


@pytest.mark.asyncio
async def test_verify_facts_reports_orphan_fact_tokens() -> None:
    guardian = GuardianAgent(llm_client=_DisabledLLM())

    result = await guardian.verify_facts(
        "Runway remains {{FACT:q_missing}} after the adjustment.",
        [_fact()],
    )

    assert list(result.claims) == []
    assert len(result.issues) == 1
    assert result.issues[0].message == "Fact token references missing fact row: q_missing"


@pytest.mark.asyncio
async def test_verify_facts_falls_back_to_bare_number_matching() -> None:
    guardian = GuardianAgent(llm_client=_DisabledLLM())

    result = await guardian.verify_facts(
        "Runway remains 7.5 months after the adjustment.",
        [_fact()],
    )

    assert [claim.fact_id for claim in result.claims] == ["q_001"]
    assert result.claims[0].match_type == "exact"
    # Bug 1: a fact-backed number written WITHOUT a citation is now flagged
    # (flag-only warning) even though it still matches a claim.
    assert any(
        issue.severity == "warning" and "without citation" in issue.message.lower()
        for issue in result.issues
    )


@pytest.mark.asyncio
async def test_verify_facts_avoids_double_counting_token_and_bare_number() -> None:
    guardian = GuardianAgent(llm_client=_DisabledLLM())

    result = await guardian.verify_facts(
        "Runway remains {{FACT:q_001}} (7.5 months) after the adjustment.",
        [_fact()],
    )

    assert [claim.fact_id for claim in result.claims] == ["q_001"]
    assert list(result.issues) == []
