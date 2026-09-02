from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from vestry.imports.review_actions import (
    ClassifyRowAction,
    DecideDuplicateAction,
)
from vestry.imports.review_capabilities import ReviewToolFamily
from vestry.imports.review_resolution_agent import (
    CSV_RESOLUTION_AGENT_TOOL_CONTRACT_VERSION,
    ConfiguredCsvResolutionRuntime,
    CsvResolutionActionOutcome,
    CsvResolutionCoordinator,
    CsvResolutionTerminal,
    CsvResolutionValidationResult,
    csv_resolution_output_token_budget,
)
from vestry.orchestrator.tool_pool import ToolRegistry, compile_tool_execution_snapshot
from vestry.runtime.loop.model_loop import RuntimeCompleted

Script = Callable[[Any], Awaitable[None]]


class CapturingRuntime:
    provider = "qwen"
    model = "Qwen3.6-27B"
    mode = "qwen3.6-27b"

    def __init__(self, script: Script | None = None) -> None:
        self.script = script
        self.tool_registry: Any | None = None
        self.max_tool_calls: int | None = None
        self.requests = 0

    async def stream(self, **kwargs: Any):
        self.requests += 1
        self.tool_registry = kwargs["tool_registry"]
        self.max_tool_calls = kwargs["max_tool_calls"]
        if self.script is not None:
            await self.script(self.tool_registry)
        yield RuntimeCompleted(response_id="response-1", usage={})


def _assert_provider_flat(value: Any) -> None:
    if isinstance(value, Mapping):
        assert "$defs" not in value
        assert "$ref" not in value
        assert "oneOf" not in value
        assert "anyOf" not in value
        raw_type = value.get("type")
        assert not isinstance(raw_type, list)
        for nested in value.values():
            _assert_provider_flat(nested)
    elif isinstance(value, list):
        for nested in value:
            _assert_provider_flat(nested)


def _coordinator(
    *,
    runtime: CapturingRuntime,
    rows: tuple[str, ...] = ("r1",),
    families: tuple[ReviewToolFamily, ...],
    validate_proposals,
    on_terminal=None,
) -> CsvResolutionCoordinator:
    return CsvResolutionCoordinator(
        runtime=runtime,
        row_requests={alias: {"description": f"row {alias}"} for alias in rows},
        catalogs={
            "accounts": (
                {"alias": "a1", "name": "Cash", "currency": "CNY"},
                {"alias": "a2", "name": "Card", "currency": "CNY"},
            ),
            "categories": (
                {
                    "alias": "c1",
                    "path": ("Food", "Dining"),
                    "transaction_type": "expense",
                },
            ),
        },
        transfer_groups={
            "g1": (
                {"row": "r1", "account": "a1"},
                {"row": "r2", "account": "a2"},
            )
        },
        tool_families=families,
        validate_proposals=validate_proposals,
        on_terminal=on_terminal,
    )


async def test_frontier_exposes_only_flat_typed_tools() -> None:
    runtime = CapturingRuntime()
    coordinator = _coordinator(
        runtime=runtime,
        families=(
            ReviewToolFamily.TRANSACTION_RESOLUTION,
            ReviewToolFamily.DISPOSITION,
            ReviewToolFamily.NEEDS_USER_OUTCOME,
        ),
        validate_proposals=lambda _family, _proposals: (
            CsvResolutionValidationResult()
        ),
    )

    await coordinator.resolve(aliases=("r1",), metadata={"run_id": "run-1"})

    assert runtime.requests == 1
    registry = runtime.tool_registry
    assert registry is not None
    assert {tool["name"] for tool in registry.provider_tools()} == {
        "propose_csv_expense",
        "propose_csv_income",
        "propose_csv_transfer",
        "propose_csv_disposition",
        "propose_csv_needs_user",
    }
    for tool, tool_def in zip(
        registry.provider_tools(), registry.tool_defs, strict=True
    ):
        _assert_provider_flat(tool["parameters"])
        assert tool_def.results.output_schema is not None
        _assert_provider_flat(tool_def.results.output_schema)
        assert tool_def.results.validate_output is not None
        assert tool_def.results.model_projector is not None
        tool_error = {
            "error": True,
            "kind": "tool_error",
            "error_code": "tool_contract_validation",
            "tool_name": tool_def.name,
            "summary": "Revise the arguments using the declared schema.",
        }
        assert tool_def.results.model_projector(tool_error) == tool_error
        assert tool_def.catalog.namespace == "csv_review"
        assert (
            tool_def.catalog.contract_version
            == CSV_RESOLUTION_AGENT_TOOL_CONTRACT_VERSION
        )
        assert tool_def.catalog.permission_class == "write"
        assert tool_def.catalog.exposure == "direct"

    # ModelToolLoop rebuilds the provider schemas from ToolDef metadata. The
    # CSV frontier must survive that exact second-stage admission pass.
    rebuilt = compile_tool_execution_snapshot(
        ToolRegistry(tool_defs=registry.tool_defs),
        registry.request,
    )
    assert {tool["name"] for tool in rebuilt.rendered_tools} == {
        tool["name"] for tool in registry.provider_tools()
    }

    expense = next(
        tool
        for tool in registry.provider_tools()
        if tool["name"] == "propose_csv_expense"
    )
    properties = expense["parameters"]["properties"]
    assert "transaction_type" not in properties
    assert {"source_account", "category", "destination_account"} <= set(properties)
    assert not (
        {"source_account", "category", "destination_account"}
        & set(expense["parameters"]["required"])
    )


async def test_every_provider_adapter_has_one_flat_input_and_result_contract() -> None:
    runtime = CapturingRuntime()
    coordinator = _coordinator(
        runtime=runtime,
        rows=("r1", "r2"),
        families=tuple(ReviewToolFamily),
        validate_proposals=lambda _family, _proposals: (
            CsvResolutionValidationResult()
        ),
    )

    await coordinator.resolve(aliases=("r1", "r2"))

    registry = runtime.tool_registry
    assert registry is not None
    assert {tool["name"] for tool in registry.provider_tools()} == {
        "propose_csv_expense",
        "propose_csv_income",
        "propose_csv_transfer",
        "propose_csv_transfer_group",
        "propose_csv_disposition",
        "propose_csv_duplicate_decision",
        "propose_csv_mapping_resolution",
        "propose_csv_entity_confirmation",
        "propose_csv_recurring_review",
        "propose_csv_needs_user",
    }
    for tool, tool_def in zip(
        registry.provider_tools(), registry.tool_defs, strict=True
    ):
        _assert_provider_flat(tool["parameters"])
        _assert_provider_flat(tool_def.results.output_schema)

    recurring = next(
        tool
        for tool in registry.provider_tools()
        if tool["name"] == "propose_csv_recurring_review"
    )
    details = recurring["parameters"]["properties"]["details"]
    assert details["additionalProperties"] is False
    assert details["properties"]["schedule"]["additionalProperties"] is False
    assert recurring["parameters"]["properties"]["confirmed_fields"]["items"][
        "enum"
    ] == [
        "recurring_type",
        "schedule",
        "frequency",
        "amount_basis",
        "amount",
        "fee_basis",
        "fee_amount",
        "installments_total",
        "installments_paid",
    ]


async def test_recurring_adapter_rejects_legacy_fields_and_numeric_money() -> None:
    captured: list[dict[str, Any]] = []

    def validate_proposals(
        _family: ReviewToolFamily,
        proposals: tuple[dict[str, Any], ...],
    ) -> CsvResolutionValidationResult:
        captured.extend(proposals)
        return CsvResolutionValidationResult()

    runtime = CapturingRuntime()
    coordinator = _coordinator(
        runtime=runtime,
        families=(ReviewToolFamily.RECURRING_REVIEW,),
        validate_proposals=validate_proposals,
    )
    await coordinator.resolve(aliases=("r1",))
    registry = runtime.tool_registry
    assert registry is not None
    handler = registry.handlers["propose_csv_recurring_review"]

    await handler(
        {
            "row": "r1",
            "candidate": "rec0",
            "classification": "installment",
            "details": {
                "amount_basis": "repayment_per_period",
                "amount": "432.310",
            },
            "confirmed_fields": ["recurring_type", "amount_basis", "amount"],
            "confidence": 0.98,
            "evidence": "The occurrence series contains the exact payment amount.",
        },
        call_id="recurring-valid",
    )
    assert captured[0]["details"]["amount"] == "432.310"

    invalid_details = (
        {"amount_basis": "repayment_per_period", "amount": 432.31},
        {"installment_amount": "432.31"},
    )
    for index, details_payload in enumerate(invalid_details):
        with pytest.raises(ValidationError):
            await handler(
                {
                    "row": "r1",
                    "candidate": "rec0",
                    "classification": "installment",
                    "details": details_payload,
                    "confirmed_fields": ["recurring_type", "amount"],
                    "confidence": 0.98,
                    "evidence": "Invalid legacy proposal.",
                },
                call_id=f"recurring-invalid-{index}",
            )

    with pytest.raises(ValidationError):
        await handler(
            {
                "row": "r1",
                "candidate": "rec0",
                "classification": "subscription",
                "details": {},
                "confirmed_fields": ["recurring_type", "frequency"],
                "confidence": 0.98,
                "evidence": "Wrong branch field.",
            },
            call_id="recurring-invalid-branch",
        )


async def test_dynamic_tool_limit_supports_full_public_selection() -> None:
    rows = tuple(f"r{index}" for index in range(500))
    runtime = CapturingRuntime()
    coordinator = _coordinator(
        runtime=runtime,
        rows=rows,
        families=(ReviewToolFamily.NEEDS_USER_OUTCOME,),
        validate_proposals=lambda _family, _proposals: (
            CsvResolutionValidationResult()
        ),
    )

    result = await coordinator.resolve(aliases=rows)

    assert runtime.max_tool_calls == 1_500
    assert result.incomplete_aliases == rows


def test_output_budget_scales_for_one_500_row_provider_response() -> None:
    assert (
        csv_resolution_output_token_budget(provider="deepseek", max_tool_calls=1_500)
        == 192_000
    )
    assert (
        csv_resolution_output_token_budget(provider="qwen", max_tool_calls=1_500)
        == 81_920
    )
    assert (
        csv_resolution_output_token_budget(provider="deepseek", max_tool_calls=150)
        == 32_768
    )


async def test_row_terminal_sink_receives_all_accumulated_outcomes_once() -> None:
    terminal_results: list[CsvResolutionTerminal] = []
    validation_calls: list[tuple[ReviewToolFamily, tuple[dict[str, Any], ...]]] = []

    async def script(registry) -> None:
        await registry.handlers["propose_csv_expense"](
            {
                "row": "r1",
                "confidence": 0.98,
                "evidence": "Merchant semantics indicate an expense.",
            },
            call_id="call-1",
        )
        await registry.handlers["propose_csv_duplicate_decision"](
            {
                "row": "r1",
                "match": "duplicate-1",
                "decision": "not_duplicate",
                "confidence": 0.99,
                "evidence": "The source reference differs.",
            },
            call_id="call-2",
        )

    runtime = CapturingRuntime(script)

    def validate_proposals(
        family: ReviewToolFamily,
        proposals: tuple[dict[str, Any], ...],
    ) -> CsvResolutionValidationResult:
        validation_calls.append((family, proposals))
        if family is ReviewToolFamily.TRANSACTION_RESOLUTION:
            return CsvResolutionValidationResult(
                accepted_outcomes=(
                    CsvResolutionActionOutcome(
                        outcome_id="classification-r1",
                        row_aliases=("r1",),
                        action=ClassifyRowAction(
                            kind="classify_row", transaction_type="expense"
                        ),
                        confidence=0.98,
                        evidence="Merchant semantics indicate an expense.",
                    ),
                )
            )
        return CsvResolutionValidationResult(
            accepted_outcomes=(
                CsvResolutionActionOutcome(
                    outcome_id="duplicate-r1",
                    row_aliases=("r1",),
                    action=DecideDuplicateAction(
                        kind="decide_duplicate",
                        match_transaction_id="transaction-1",
                        decision="not_duplicate",
                    ),
                    confidence=0.99,
                    evidence="The source reference differs.",
                ),
            ),
            completed_aliases=("r1",),
        )

    async def on_terminal(terminal: CsvResolutionTerminal) -> None:
        terminal_results.append(terminal)

    coordinator = _coordinator(
        runtime=runtime,
        families=(
            ReviewToolFamily.TRANSACTION_RESOLUTION,
            ReviewToolFamily.DUPLICATE_DECISION,
        ),
        validate_proposals=validate_proposals,
        on_terminal=on_terminal,
    )

    result = await coordinator.resolve(aliases=("r1",))

    assert validation_calls[0][0] is ReviewToolFamily.TRANSACTION_RESOLUTION
    assert validation_calls[0][1][0]["transaction_type"] == "expense"
    assert "source_account" not in validation_calls[0][1][0]
    assert len(terminal_results) == 1
    assert terminal_results[0].row_aliases == ("r1",)
    assert [outcome.outcome_id for outcome in terminal_results[0].outcomes] == [
        "classification-r1",
        "duplicate-r1",
    ]
    assert result.incomplete_aliases == ()


async def test_validator_cannot_terminalize_a_row_without_an_outcome() -> None:
    async def script(registry) -> None:
        await registry.handlers["propose_csv_disposition"](
            {
                "row": "r1",
                "decision": "include",
                "confidence": 0.99,
                "evidence": "The source direction is valid.",
            },
            call_id="call-empty-terminal",
        )

    coordinator = _coordinator(
        runtime=CapturingRuntime(script),
        families=(ReviewToolFamily.DISPOSITION,),
        validate_proposals=lambda _family, _proposals: (
            CsvResolutionValidationResult(completed_aliases=("r1",))
        ),
    )

    with pytest.raises(ValueError, match="without an accepted outcome"):
        await coordinator.resolve(aliases=("r1",))


async def test_transfer_group_is_validated_and_sunk_as_one_atomic_terminal() -> None:
    terminal_results: list[CsvResolutionTerminal] = []
    validated: list[tuple[ReviewToolFamily, tuple[dict[str, Any], ...]]] = []

    async def script(registry) -> None:
        await registry.handlers["propose_csv_transfer_group"](
            {
                "group": "g1",
                "members": [
                    {"row": "r1", "destination_account": "a2"},
                    {"row": "r2", "destination_account": "a1"},
                ],
                "confidence": 0.97,
                "evidence": "The two rows are the opposite legs of one transfer.",
            },
            call_id="group-call",
        )

    def validate_proposals(
        family: ReviewToolFamily,
        proposals: tuple[dict[str, Any], ...],
    ) -> CsvResolutionValidationResult:
        validated.append((family, proposals))
        return CsvResolutionValidationResult(
            accepted_outcomes=tuple(
                CsvResolutionActionOutcome(
                    outcome_id=f"transfer-{proposal['row']}",
                    row_aliases=(str(proposal["row"]),),
                    action=ClassifyRowAction(
                        kind="classify_row", transaction_type="transfer"
                    ),
                    confidence=0.97,
                    evidence="The two rows are the opposite legs of one transfer.",
                )
                for proposal in proposals
            ),
            completed_aliases=("r1", "r2"),
        )

    async def on_terminal(terminal: CsvResolutionTerminal) -> None:
        terminal_results.append(terminal)

    coordinator = _coordinator(
        runtime=CapturingRuntime(script),
        rows=("r1", "r2"),
        families=(ReviewToolFamily.TRANSFER_GROUP,),
        validate_proposals=validate_proposals,
        on_terminal=on_terminal,
    )

    result = await coordinator.resolve(aliases=("r1", "r2"))

    assert validated[0][0] is ReviewToolFamily.TRANSFER_GROUP
    assert {proposal["transaction_type"] for proposal in validated[0][1]} == {
        "transfer"
    }
    assert {proposal["transfer_group"] for proposal in validated[0][1]} == {"g1"}
    assert len(terminal_results) == 1
    assert terminal_results[0].row_aliases == ("r1", "r2")
    assert result.incomplete_aliases == ()


async def test_configured_runtime_uses_pinned_binding_and_direct_tool_mode(
    monkeypatch,
) -> None:
    captured_init: dict[str, Any] = {}
    captured_run: dict[str, Any] = {}
    resolve_calls: list[dict[str, Any]] = []

    class Registry:
        def resolve(self, **kwargs: Any) -> Any:
            resolve_calls.append(kwargs)
            return SimpleNamespace(
                client=object(),
                capabilities=SimpleNamespace(
                    requires_tool_free_finalization_for_unphased_text=True
                ),
            )

    class RecordingLoop:
        def __init__(self, **kwargs: Any) -> None:
            captured_init.update(kwargs)

        async def run(self, **kwargs: Any):
            captured_run.update(kwargs)
            yield RuntimeCompleted(response_id="response-1", usage={})

    monkeypatch.setattr(
        "vestry.imports.review_resolution_agent.get_runtime_provider_registry",
        lambda: Registry(),
    )
    monkeypatch.setattr(
        "vestry.runtime.loop.model_loop.ModelToolLoop",
        RecordingLoop,
    )

    runtime = ConfiguredCsvResolutionRuntime(
        provider="deepseek",
        model="deepseek-v4-flash-vision-exp",
        mode="deepseek-v4-flash-vision-exp-effort-high",
    )
    events = [
        event
        async for event in runtime.stream(
            instructions="resolve",
            input_items=[{"role": "user", "content": "{}"}],
            tool_registry=SimpleNamespace(tools=[]),
            metadata={"run_id": "run-1"},
            tool_goal_complete=lambda: False,
            max_tool_calls=51,
        )
    ]

    assert len(events) == 1
    assert resolve_calls == [
        {
            "provider": "deepseek",
            "provider_model": "deepseek-v4-flash-vision-exp",
        }
    ]
    assert captured_init["client"] is not None
    assert (
        captured_init[
            "requires_tool_free_finalization_for_unphased_text"
        ]
        is True
    )
    assert captured_run["model"] == "deepseek-v4-flash-vision-exp"
    assert captured_run["max_tool_calls"] == 51
    assert captured_run["tool_choice"] == "required"
    assert captured_run["extra_body"] == {
        "provider_options": {"thinking": True, "reasoning_effort": "low"}
    }


@pytest.mark.asyncio
async def test_configured_qwen_runtime_delegates_sampling_to_provider_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_run: dict[str, Any] = {}

    class Registry:
        def resolve(self, **_kwargs: Any) -> Any:
            return SimpleNamespace(
                client=object(),
                capabilities=SimpleNamespace(
                    requires_tool_free_finalization_for_unphased_text=False
                ),
            )

    class RecordingLoop:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def run(self, **kwargs: Any):
            captured_run.update(kwargs)
            yield RuntimeCompleted(response_id="response-1", usage={})

    monkeypatch.setattr(
        "vestry.imports.review_resolution_agent.get_runtime_provider_registry",
        lambda: Registry(),
    )
    monkeypatch.setattr(
        "vestry.runtime.loop.model_loop.ModelToolLoop",
        RecordingLoop,
    )

    runtime = ConfiguredCsvResolutionRuntime(
        provider="qwen",
        model="Qwen3.6-27B",
        mode="qwen3.6-27b",
    )
    _ = [
        event
        async for event in runtime.stream(
            instructions="resolve",
            input_items=[{"role": "user", "content": "{}"}],
            tool_registry=SimpleNamespace(tools=[]),
            metadata={"run_id": "run-1"},
            tool_goal_complete=lambda: False,
            max_tool_calls=51,
        )
    ]

    assert captured_run["temperature"] is None
    assert captured_run["tool_choice"] == "required"
    assert captured_run["extra_body"]["provider_options"]["temperature"] == 0.7
