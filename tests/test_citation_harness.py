from __future__ import annotations

import pytest

from tests.support.citation_harness import (
    CitationScenario,
    find_bare_fact_number_violations,
    run_citation_scenario,
)


def _runway_fact():
    from vestry.presentation.schemas.streaming import FactRow

    return FactRow(
        id="q_001",
        source="calc",
        kind="simulation",
        label="Runway",
        numeric_value=8.4,
        display_value="8.4 months",
        unit="months",
        query_timestamp="2026-05-29T00:00:00Z",
        fact_scope="derived",
        tool_name="quant_deepscan",
        field_path="metrics.runway_months",
        display_order=1,
    )


def _year_runway_fact():
    from vestry.presentation.schemas.streaming import FactRow

    return FactRow(
        id="q_002",
        source="calc",
        kind="simulation",
        label="Long Runway",
        numeric_value=8.4,
        display_value="8.4 years",
        unit="years",
        query_timestamp="2026-05-29T00:00:00Z",
        fact_scope="derived",
        tool_name="quant_deepscan",
        field_path="metrics.long_runway_years",
        display_order=2,
    )


@pytest.mark.asyncio
async def test_citation_harness_accepts_normalized_fact_reference(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenario = CitationScenario(
        facts=(_runway_fact(),),
        streamed_model_chunks=("Runway is [ref:q_001].",),
        expected_answer_text="Runway is {{FACT:q_001}}.",
    )

    result = await run_citation_scenario(monkeypatch, scenario)

    assert result.final_answer_text == scenario.expected_answer_text
    assert result.answer_deltas == ("Runway is {{FACT:q_001}}.",)
    assert result.collected_facts == scenario.facts
    assert (
        find_bare_fact_number_violations(
            result.final_answer_text,
            result.collected_facts,
        )
        == []
    )


@pytest.mark.asyncio
async def test_citation_harness_flags_bare_matching_tool_number(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenario = CitationScenario(
        facts=(_runway_fact(),),
        streamed_model_chunks=("Runway is 8.4 months.",),
        expected_answer_text="Runway is 8.4 months.",
    )

    result = await run_citation_scenario(monkeypatch, scenario)

    violations = find_bare_fact_number_violations(
        result.final_answer_text,
        result.collected_facts,
    )
    assert [(violation.fact_id, violation.number_text) for violation in violations] == [
        ("q_001", "8.4 months")
    ]


@pytest.mark.asyncio
async def test_citation_harness_flags_raw_number_even_with_fact_reference(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenario = CitationScenario(
        facts=(_runway_fact(),),
        streamed_model_chunks=("Runway is 8.4 months [ref:q_001].",),
        expected_answer_text="Runway is 8.4 months {{FACT:q_001}}.",
    )

    result = await run_citation_scenario(monkeypatch, scenario)

    violations = find_bare_fact_number_violations(
        result.final_answer_text,
        result.collected_facts,
    )
    assert [(violation.fact_id, violation.number_text) for violation in violations] == [
        ("q_001", "8.4 months")
    ]


@pytest.mark.asyncio
async def test_citation_harness_ignores_unrelated_numbers_in_v1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenario = CitationScenario(
        facts=(_runway_fact(),),
        streamed_model_chunks=("Review this in 3 days.",),
        expected_answer_text="Review this in 3 days.",
    )

    result = await run_citation_scenario(monkeypatch, scenario)

    assert (
        find_bare_fact_number_violations(
            result.final_answer_text,
            result.collected_facts,
        )
        == []
    )


def test_citation_harness_requires_exact_numeric_match() -> None:
    assert find_bare_fact_number_violations(
        "Runway is 8.8 months.",
        [_runway_fact()],
    ) == []


def test_citation_harness_requires_matching_time_unit() -> None:
    violations = find_bare_fact_number_violations(
        "Runway is 8.4 years.",
        [_runway_fact(), _year_runway_fact()],
    )

    assert [(violation.fact_id, violation.number_text) for violation in violations] == [
        ("q_002", "8.4 years")
    ]
