from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import pytest

_FACT_TOKEN_RE = re.compile(r"\{\{FACT:[^}]+\}\}")
_CORE_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_UNIT_VALUES = {"MONTHS", "YEARS", "DAYS", "WEEKS", "%"}
# Keep this extractor intentionally narrow. Importing
# `vestry.agents.guardian.normalizer` through the normal package path triggers
# `vestry.agents.__init__`, which eagerly imports Quant/Scout and optional
# runtime packages such as chromadb. The harness still mirrors the Guardian
# number/unit cases needed for citation-contract tests, but avoids making a
# test-only helper depend on the full agent stack.
_NUMBER_EXPR = re.compile(
    r"(?P<number>" + _CORE_NUMBER + r")\s*"
    r"(?P<suffix>%|months?|years?|days?|weeks?|个月|個月|年|天|周|週)?",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class CitationScenario:
    facts: tuple[Any, ...]
    streamed_model_chunks: tuple[str, ...]
    expected_answer_text: str | None = None
    query: str = "How should I cite this answer?"
    tool_name: str = "citation_harness_tool"
    tool_summary: str = "Citation harness facts ready."


@dataclass(frozen=True, slots=True)
class CitationHarnessResult:
    final_answer_text: str
    answer_deltas: tuple[str, ...]
    collected_facts: tuple[Any, ...]
    runtime_events: tuple[object, ...]
    graph_result: object


@dataclass(frozen=True, slots=True)
class BareFactNumberViolation:
    fact_id: str
    number_text: str
    number_value: float
    fact_value: float


@dataclass(frozen=True, slots=True)
class _ExtractedNumber:
    text: str
    value: float
    unit: str | None


async def run_citation_scenario(
    monkeypatch: pytest.MonkeyPatch,
    scenario: CitationScenario,
) -> CitationHarnessResult:
    from vestry.orchestrator.langgraph.nodes import SynthesisNodeService
    from vestry.orchestrator.responses_loop import (
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
    )
    from vestry.orchestrator.tools import ResponseToolRegistry

    written_events: list[object] = []

    async def _scenario_tool_handler(
        _arguments: dict[str, object],
    ) -> dict[str, object]:
        return {
            "summary": scenario.tool_summary,
            "facts": [
                fact.model_dump(
                    mode="json",
                    exclude={"id", "display_order"},
                )
                for fact in scenario.facts
            ],
        }

    class _FakeResponsesAgentLoop:
        def __init__(self, **kwargs: object) -> None:
            self._custom_tool_handlers = kwargs["custom_tool_handlers"]

        async def run(self, **_kwargs: object):
            output = await self._custom_tool_handlers[scenario.tool_name]({})
            facts = output.get("facts")
            yield RuntimeToolEnd(
                call_id="call_citation_harness_1",
                tool_name=scenario.tool_name,
                is_native=False,
                summary=scenario.tool_summary,
                output=output,
                duration_ms=1,
                facts=facts if isinstance(facts, list) else [],
            )
            for chunk in scenario.streamed_model_chunks:
                yield RuntimeTextDelta(text=chunk)
            yield RuntimeCompleted(
                response_id="resp_citation_harness_1",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.get_stream_writer",
        lambda: written_events.append,
    )
    monkeypatch.setattr(
        "vestry.orchestrator.langgraph.nodes.ResponsesAgentLoop",
        _FakeResponsesAgentLoop,
    )

    service = SynthesisNodeService(
        tool_registry=ResponseToolRegistry(
            tools=[],
            custom_tool_handlers={scenario.tool_name: _scenario_tool_handler},
        ),
        system_prompt_builder=lambda **_: "You are a citation harness.",
    )
    graph_result = await service(_graph_context(query=scenario.query))
    final_answer_text = (
        graph_result.final_answer.text if graph_result.final_answer else ""
    )
    answer_deltas = (
        tuple(graph_result.pending_answer_chunks)
        if graph_result.pending_answer_chunks
        else tuple(graph_result.answer_chunks)
    )

    if scenario.expected_answer_text is not None:
        assert final_answer_text == scenario.expected_answer_text

    return CitationHarnessResult(
        final_answer_text=final_answer_text,
        answer_deltas=answer_deltas,
        collected_facts=tuple(graph_result.collected_facts),
        runtime_events=tuple(written_events),
        graph_result=graph_result,
    )


def find_bare_fact_number_violations(
    answer_text: str,
    facts: Sequence[Any],
) -> list[BareFactNumberViolation]:
    uncited_text = _FACT_TOKEN_RE.sub(" ", answer_text)
    numbers = _extract_numbers(_strip_markdown(uncited_text))
    violations: list[BareFactNumberViolation] = []

    for number in numbers:
        fact = _matching_fact(number, facts)
        if fact is None or fact.numeric_value is None:
            continue
        violations.append(
            BareFactNumberViolation(
                fact_id=fact.id,
                number_text=number.text,
                number_value=number.value,
                fact_value=fact.numeric_value,
            )
        )

    return violations


def _graph_context(*, query: str) -> object:
    from vestry.orchestrator.langgraph.types import (
        GraphNodeContext,
        GraphPhase,
        GraphRunRequest,
        GraphRunStatus,
        ProviderName,
    )

    request = GraphRunRequest(
        run_id="run_citation_harness",
        query=query,
        provider=ProviderName.XAI,
    )
    return GraphNodeContext(
        request=request,
        provider=_resolved_provider(),
        phase=GraphPhase.SYNTHESIS,
        status=GraphRunStatus.RUNNING,
        current_phase=GraphPhase.SYNTHESIS,
        phase_history=(GraphPhase.BOOTSTRAP, GraphPhase.PLANNING, GraphPhase.SYNTHESIS),
        events=(),
        context={},
        provenance=(),
        evidence=(),
        artifacts=(),
        answer_chunks=(),
        final_answer=None,
        usage=None,
        output=None,
        error=None,
    )


def _resolved_provider() -> object:
    from vestry.orchestrator.langgraph.types import (
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )

    return ResolvedProvider(
        name=ProviderName.XAI,
        model="grok-test",
        client=object(),
        capabilities=ProviderCapabilities(
            supports_request_metadata=False,
            supports_reasoning_encryption=True,
            supports_non_streaming=True,
            supports_tool_resumption=True,
        ),
    )


def _matching_fact(
    number: _ExtractedNumber,
    facts: Sequence[Any],
) -> Any | None:
    for fact in facts:
        if fact.numeric_value is None or not math.isfinite(fact.numeric_value):
            continue
        if not _units_compatible(number.unit, fact.unit):
            continue
        if _matches_value(number.value, fact.numeric_value):
            return fact
    return None


def _matches_value(number_value: float, fact_value: float) -> bool:
    return number_value == fact_value


def _units_compatible(extracted_unit: str | None, truth_unit: str | None) -> bool:
    if extracted_unit is None or truth_unit is None:
        return True

    extracted = extracted_unit.upper()
    truth = truth_unit.upper()
    if extracted == truth:
        return True
    if extracted == "%" or truth == "%":
        return extracted == truth
    if extracted in _UNIT_VALUES or truth in _UNIT_VALUES:
        return extracted == truth

    return True


def _extract_numbers(text: str) -> list[_ExtractedNumber]:
    numbers: list[_ExtractedNumber] = []
    for match in _NUMBER_EXPR.finditer(text):
        raw_text = match.group(0).strip()
        if not raw_text:
            continue
        try:
            value = float(match.group("number").replace(",", ""))
        except ValueError:
            continue
        numbers.append(
            _ExtractedNumber(
                text=raw_text,
                value=value,
                unit=_normalize_unit(match.group("suffix")),
            )
        )
    return numbers


def _normalize_unit(unit: str | None) -> str | None:
    if unit is None:
        return None
    normalized = unit.lower()
    if normalized in {"month", "months", "个月", "個月"}:
        return "MONTHS"
    if normalized in {"year", "years", "年"}:
        return "YEARS"
    if normalized in {"day", "days", "天"}:
        return "DAYS"
    if normalized in {"week", "weeks", "周", "週"}:
        return "WEEKS"
    if normalized == "%":
        return "%"
    return normalized.upper()


def _strip_markdown(markdown: str) -> str:
    text = re.sub(r"```[\s\S]*?```", " ", markdown)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", text)
    text = re.sub(r"_{1,3}([^_]+)_{1,3}", r"\1", text)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^>\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^[-*_]{3,}\s*$", "", text, flags=re.MULTILINE)
    text = re.sub(r"\|", " ", text)
    text = re.sub(r"^[\s]*[-*+]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^[\s]*\d+\.\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
