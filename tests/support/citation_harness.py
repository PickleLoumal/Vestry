from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import pytest

# Number extraction and markdown stripping are shared with the Guardian
# verification path (`vestry.agents.guardian.normalizer` re-exports these).
# `vestry.utils.number_extraction` is import-light (stdlib only), so there is a
# single source of truth and no drift between the harness and production.
from vestry.utils.number_extraction import (
    ExtractedNumber,
    extract_numbers,
    strip_markdown,
)

_FACT_TOKEN_RE = re.compile(r"\{\{FACT:[^}]+\}\}")
_UNIT_VALUES = {"MONTHS", "YEARS", "DAYS", "WEEKS", "%"}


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
    from vestry.orchestrator.tool_contract import ToolDef, ToolDisplaySpec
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
            tool_defs=(
                ToolDef(
                    name=scenario.tool_name,
                    input_schema={
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                    handler=_scenario_tool_handler,
                    description_builder="Emit citation harness facts.",
                    display=ToolDisplaySpec(
                        user_facing_name="Citation Harness",
                        capability_kind="analysis",
                    ),
                ),
            ),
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
    numbers = extract_numbers(strip_markdown(uncited_text))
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
    number: ExtractedNumber,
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
