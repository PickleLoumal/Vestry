from __future__ import annotations

import pytest
from pydantic import TypeAdapter


def _turn_context():
    from vestry.runtime.loop.event_stream import RunEventEmitter
    from vestry.runtime.loop.models import TurnExecutionContext, TurnRequest
    from vestry.runtime.providers.contracts import (
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )

    provider = ResolvedProvider(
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
    return TurnExecutionContext(
        request=TurnRequest(
            run_id="run-preview",
            query="Say hello",
            provider=ProviderName.XAI,
        ),
        provider=provider,
        emitter=RunEventEmitter(run_id="run-preview"),
    )


def test_answer_preview_delta_is_a_typed_runtime_event() -> None:
    from vestry.runtime import AnswerPreviewDeltaEvent, RuntimeStreamEvent

    event = TypeAdapter(RuntimeStreamEvent).validate_python(
        {
            "event": "answer_preview_delta",
            "run_id": "run-preview",
            "sequence": 3,
            "node": "synthesis",
            "delta": "Hello",
        }
    )

    assert event == AnswerPreviewDeltaEvent(
        run_id="run-preview",
        sequence=3,
        node="synthesis",
        delta="Hello",
    )


def test_authoring_resolver_projects_fenced_value_as_normal_markdown() -> None:
    from decimal import Decimal

    from vestry.attribution.authoring import EvidenceAuthoringResolver
    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.run import AttributionRun

    run = AttributionRun.open(
        run_id="run-fenced-preview",
        session_id="session-fenced-preview",
    )
    run.ingest_tool_result(
        call_id="call-fenced-preview",
        tool_name="quant_get_expenses",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Dining expense",
                display_value="HKD 28,479.19",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("28479.19"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="expense-v1",
                locator="expense_breakdown.categories.dining.amount",
            ),
        ),
    )
    resolver = EvidenceAuthoringResolver.from_snapshot(run.freeze())

    projected = resolver.render_preview(
        "```text\n"
        "| 类别 | 金额 |\n"
        "| --- | --- |\n"
        "| 餐饮 | [value:v1] |"
    )

    assert projected == (
        "| 类别 | 金额 |\n"
        "| --- | --- |\n"
        "| 餐饮 | HKD 28,479.19 |\n"
    )
    assert "```" not in projected
    assert "v1" not in projected
    assert resolver.render_preview("餐饮金额为 `[value:v1]`。") == (
        "餐饮金额为 HKD 28,479.19。"
    )
    unknown = resolver.render_preview("餐饮金额为 [value:v99]。")
    assert unknown == "餐饮金额为 value unavailable。"
    assert "…" not in unknown
    sanitized = resolver.render_preview(
        "餐饮金额为 [value:v1]"
        "（通过 `quant_get_expenses` 读取 v1）。"  # noqa: RUF001
    )
    assert sanitized == "餐饮金额为 HKD 28,479.19。"
    assert "quant_get_expenses" not in sanitized
    assert "v1" not in sanitized
    method_suffix = resolver.render_preview(
        "餐饮金额为 [value:v1]，"  # noqa: RUF001
        "通过 `quant_get_expenses` 读取 v1。"
    )
    assert method_suffix == "餐饮金额为 HKD 28,479.19。"


def test_authoring_resolver_preserves_user_facing_version_names() -> None:
    from decimal import Decimal

    from vestry.attribution.authoring import EvidenceAuthoringResolver
    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.run import AttributionRun

    run = AttributionRun.open(
        run_id="run-version-reference-collision",
        session_id="session-version-reference-collision",
    )
    run.ingest_tool_result(
        call_id="call-version-reference-collision",
        tool_name="quant_get_expenses",
        drafts=tuple(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label=f"Expense {position}",
                display_value=f"HKD {position}.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(position),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="expense-v1",
                locator=f"expenses.{position}",
            )
            for position in (1, 2)
        ),
    )
    resolver = EvidenceAuthoringResolver.from_snapshot(
        run.freeze(),
        internal_tool_names=("Skill", "quant_get_expenses", "quant_eval_formula"),
    )

    business_copy = (
        "Skill development remains valuable. "
        "The GPT v2, SDK v2, and API v2 migrations remain supported."
    )
    authored = resolver.normalize_draft(business_copy)

    assert authored.markdown == business_copy
    assert authored.issues == ()
    assert resolver.render_preview(authored.markdown) == authored.markdown

    arithmetic = "The inputs v1+v2 support the conclusion."
    arithmetic_result = resolver.normalize_draft(arithmetic)
    assert "+" not in arithmetic_result.markdown
    assert resolver.render_preview(arithmetic) == "The inputs support the conclusion."

    alias = run.freeze().handles[0].alias
    private_metadata = (
        "The conclusion remains supported "
        "(using `quant_get_expenses@1`, "
        f"call-version-reference-collision, and {alias})."
    )
    assert resolver.render_preview(private_metadata) == (
        "The conclusion remains supported."
    )
    assert resolver.render_preview(
        "The conclusion remains supported (using `future_tool@2` with v999)."
    ) == "The conclusion remains supported."
    assert resolver.render_preview(
        "The conclusion remains supported (e_00000000000000000000)."
    ) == "The conclusion remains supported."

    for partial in (
        "结果（通过 `quant",  # noqa: RUF001
        "结果（通过 `quant_eval_for",  # noqa: RUF001
    ):
        preview = resolver.render_preview(partial)
        assert "quant" not in preview


def test_answer_preview_is_excluded_from_interaction_snapshots() -> None:
    from vestry.runtime import AnswerPreviewDeltaEvent, RunStartedEvent
    from vestry.runtime.turn_coordinator import _public_runtime_events

    started = RunStartedEvent(
        run_id="run-preview",
        sequence=0,
        input="Say hello",
    )
    preview = AnswerPreviewDeltaEvent(
        run_id="run-preview",
        sequence=1,
        node="synthesis",
        delta="Hello",
    )

    assert _public_runtime_events((started, preview)) == (started,)


def test_answer_preview_lifecycle_controls_are_typed_runtime_events() -> None:
    from vestry.runtime import (
        AnswerPreviewResetEvent,
        AnswerPreviewRetractEvent,
        RuntimeStreamEvent,
    )

    adapter = TypeAdapter(RuntimeStreamEvent)

    retract = adapter.validate_python(
        {
            "event": "answer_preview_retract",
            "run_id": "run-preview",
            "sequence": 4,
            "node": "synthesis",
            "chars": 5,
        }
    )
    reset = adapter.validate_python(
        {
            "event": "answer_preview_reset",
            "run_id": "run-preview",
            "sequence": 5,
            "node": "synthesis",
        }
    )

    assert retract == AnswerPreviewRetractEvent(
        run_id="run-preview",
        sequence=4,
        node="synthesis",
        chars=5,
    )
    assert reset == AnswerPreviewResetEvent(
        run_id="run-preview",
        sequence=5,
        node="synthesis",
    )


@pytest.mark.asyncio
async def test_agent_turn_publishes_each_model_text_delta_as_answer_preview(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime import AnswerPreviewDeltaEvent
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.loop.model_loop import RuntimeCompleted, RuntimeTextDelta
    from vestry.runtime.loop.models import AgentOutcome

    class _FakeModelToolLoop:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def run(self, **_kwargs: object):
            yield RuntimeTextDelta(text="Hel")
            yield RuntimeTextDelta(text="lo")
            yield RuntimeCompleted(response_id="resp-preview", usage={})

    monkeypatch.setattr(
        "vestry.runtime.loop.execution.ModelToolLoop",
        _FakeModelToolLoop,
    )

    context = _turn_context()
    result = await AgentTurnExecutor(
        tool_registry=ResponseToolRegistry(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "You are helpful.",
    )(context)

    preview_events = [
        event
        for event in context.emitter.events
        if isinstance(event, AnswerPreviewDeltaEvent)
    ]
    assert isinstance(result, AgentOutcome)
    assert [event.delta for event in preview_events] == ["Hel", "lo"]
    assert preview_events[1].sequence == preview_events[0].sequence + 1
    assert result.draft_markdown == "Hello"


@pytest.mark.asyncio
async def test_agent_turn_retracts_preview_when_candidate_text_becomes_commentary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime import (
        AnswerPreviewDeltaEvent,
        AnswerPreviewRetractEvent,
    )
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.loop.model_loop import (
        RuntimeAnswerDraftRetract,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    class _FakeModelToolLoop:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def run(self, **_kwargs: object):
            yield RuntimeTextDelta(text="Checking", visibility="transient")
            yield RuntimeAnswerDraftRetract(chars=8)
            yield RuntimeTextDelta(text="Final answer.")
            yield RuntimeCompleted(response_id="resp-preview", usage={})

    monkeypatch.setattr(
        "vestry.runtime.loop.execution.ModelToolLoop",
        _FakeModelToolLoop,
    )

    context = _turn_context()
    result = await AgentTurnExecutor(
        tool_registry=ResponseToolRegistry(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "You are helpful.",
    )(context)

    preview_events = [
        event
        for event in context.emitter.events
        if isinstance(event, AnswerPreviewDeltaEvent | AnswerPreviewRetractEvent)
    ]
    assert [event.event for event in preview_events] == [
        "answer_preview_delta",
        "answer_preview_retract",
        "answer_preview_delta",
    ]
    assert isinstance(preview_events[1], AnswerPreviewRetractEvent)
    assert preview_events[1].chars == 8
    assert result.draft_markdown == "Final answer."


@pytest.mark.asyncio
async def test_agent_turn_projects_attribution_markers_without_leaking_aliases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decimal import Decimal

    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime import AnswerPreviewDeltaEvent, AnswerPreviewRetractEvent
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.loop.model_loop import RuntimeCompleted, RuntimeTextDelta

    attribution_run = AttributionRun.open(
        run_id="run-preview",
        session_id="run-preview",
    )
    attribution_run.ingest_tool_result(
        call_id="call-preview",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="本月支出",
                display_value="HKD 500.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("500.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-preview-v1",
                locator="transactions/current-month/total",
            )
        ],
    )[0]

    class _FakeModelToolLoop:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def run(self, **_kwargs: object):
            yield RuntimeTextDelta(text="## Spotify — HKD **[val")
            yield RuntimeTextDelta(
                text=(
                    "ue:v1]**\n\n"
                    "交通 — **[value:v1]** HKD。 [ci"
                )
            )
            yield RuntimeTextDelta(text="te:v1]")
            yield RuntimeCompleted(response_id="resp-preview", usage={})

    monkeypatch.setattr(
        "vestry.runtime.loop.execution.ModelToolLoop",
        _FakeModelToolLoop,
    )
    monkeypatch.setattr(
        "vestry.runtime.loop.execution.AttributionRun.open",
        lambda **_kwargs: attribution_run,
    )

    context = _turn_context()
    result = await AgentTurnExecutor(
        tool_registry=ResponseToolRegistry(tools=[], custom_tool_handlers={}),
        system_prompt_builder=lambda **_: "You are helpful.",
    )(context)

    preview_events = [
        event
        for event in context.emitter.events
        if isinstance(event, AnswerPreviewDeltaEvent | AnswerPreviewRetractEvent)
    ]
    projected = ""
    for event in preview_events:
        if isinstance(event, AnswerPreviewDeltaEvent):
            projected += event.delta
        else:
            projected = projected[: -event.chars]
    assert projected == ("## Spotify — **HKD 500.00**\n\n交通 — **HKD 500.00**。 ")
    assert "[value:" not in projected
    assert "[cite:" not in projected
    assert "v1" not in projected
    assert result.draft_markdown == (
        "## Spotify — HKD **[value:v1]**\n\n"
        "交通 — **[value:v1]** HKD。 [cite:v1]"
    )
