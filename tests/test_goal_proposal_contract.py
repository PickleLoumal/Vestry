from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.agents.ledger import tools as ledger_tools
from vestry.application.services.goal_funding_actions import (
    GoalArchiveActionability,
    GoalArchivePreview,
    GoalArchiveWriteCommand,
    GoalFundingBindingActionability,
    GoalTransferPreview,
    GoalTransferQuote,
    GoalTransferWriteCommand,
)
from vestry.application.services.goal_tool_contract import (
    goal_proposal_input_schema,
)
from vestry.application.services.proposals import ProposalService
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_invocation import (
    ToolInvocationResolutionError,
    validate_tool_arguments,
)


def _receipt(*, key: str, kind: str) -> dict[str, Any]:
    return {
        "idempotency_key": key,
        "command_kind": kind,
        "payload_fingerprint": "a" * 64,
        "replayed": False,
        "completed_at": datetime(2026, 8, 7, 1, 2, 3, tzinfo=UTC),
    }


def _goal_row(
    *,
    lifecycle_state: str = "draft",
    receipt_key: str | None = None,
    receipt_kind: str = "create",
) -> dict[str, Any]:
    allowed_targets = {
        "draft": ["active", "archived"],
        "active": ["paused", "archived"],
        "paused": ["active", "archived"],
        "archived": [],
    }[lifecycle_state]
    row = {
        "id": "goal-1",
        "lifecycle_state": lifecycle_state,
        "allowed_lifecycle_targets": allowed_targets,
        "definition": {
            "id": "revision-1",
            "revision_number": 1,
            "title": "Emergency fund",
            "purpose": "Keep liquid reserves available.",
            "priority": "high",
            "effective_from": "2026-08-07",
            "factors": [],
            "funding_plan": {"currency": "HKD", "target_amount": "10000"},
            "metadata": {},
            "recorded_at": "2026-08-07T00:00:00Z",
        },
        "assessment": None,
        "funding": None,
        "created_at": "2026-08-07T00:00:00Z",
        "updated_at": "2026-08-07T00:00:00Z",
    }
    if receipt_key is not None:
        row["_command_receipt"] = _receipt(
            key=receipt_key,
            kind=receipt_kind,
        )
    return row


def _transfer_quote() -> GoalTransferQuote:
    return GoalTransferQuote(
        preview=GoalTransferPreview(
            goal_id="goal-1",
            goal_title="Emergency fund",
            definition_revision_id="revision-1",
            lifecycle_state="paused",
            binding_revision=3,
            funding_account_id="goal-account",
            funding_amount=Decimal("2000.00"),
            direction="contribution",
            source_account_id="source-account",
            source_account_name="Current account",
            source_currency="HKD",
            source_available_balance=Decimal("5000.00"),
            destination_account_id="goal-account",
            destination_account_name="Emergency fund Goal",
            destination_currency="HKD",
            source_amount=Decimal("1000.00"),
            system_fx_rate=Decimal("1"),
            estimated_settled_amount=Decimal("1000.00"),
            executed_fx_rate=Decimal("1"),
            settled_amount=Decimal("1000.00"),
            is_cross_currency=False,
            requires_settlement_confirmation=False,
            rate_source="identity",
            settlement_source="identity",
            quote_date=date(2026, 8, 7),
        ),
        write_payload=GoalTransferWriteCommand(
            goal_id="goal-1",
            direction="contribution",
            counterparty_account_id="source-account",
            amount=Decimal("1000.00"),
            expected_definition_revision_id="revision-1",
            expected_lifecycle_state="paused",
            expected_funding_account_id="goal-account",
            expected_binding_revision=3,
            expected_funding_amount=Decimal("2000.00"),
            expected_source_available_balance=Decimal("5000.00"),
            expected_source_currency="HKD",
            expected_destination_currency="HKD",
            expected_quote_date=date(2026, 8, 7),
            expected_system_fx_rate=Decimal("1"),
        ),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("action", "funding_mode", "binding_revision"),
    [
        ("bind", "existing", None),
        ("rebind", "existing", 3),
        ("unbind", None, 3),
    ],
)
async def test_goal_binding_proposal_uses_shared_typed_actionability(
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    funding_mode: str | None,
    binding_revision: int | None,
) -> None:
    calls: list[dict[str, Any]] = []

    class Actions:
        async def preview_binding(
            self,
            **kwargs: Any,
        ) -> GoalFundingBindingActionability:
            calls.append(kwargs)
            return GoalFundingBindingActionability(
                goal_id="goal-1",
                goal_title="Emergency fund",
                action=action,
                funding_mode=("existing" if action == "unbind" else funding_mode),
                plan_currency="HKD",
                selected_account_id=("account-new" if action != "unbind" else None),
                selected_account_name=(
                    "Reserve account" if action != "unbind" else None
                ),
                selected_account_currency=("HKD" if action != "unbind" else None),
                current_binding_revision=binding_revision,
                current_funding_amount=Decimal("0.00"),
                current_attributed_amount=Decimal("0.00"),
                current_funding_source_revision="source-revision-1",
                expected_state={
                    "definition_revision_id": "revision-1",
                    "lifecycle_state": "paused",
                    "funding_binding_revision": binding_revision,
                },
                can_execute=True,
                blockers=[],
            )

    monkeypatch.setattr(
        ledger_tools,
        "GoalFundingActionService",
        lambda **_kwargs: Actions(),
    )
    proposal_service = ProposalService(
        store=InMemoryProposalStore(),
        executors={},
    )
    _schemas, handlers = ledger_tools.create_ledger_proposal_tools(
        proposal_service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    arguments: dict[str, Any] = {
        "action": action,
        "goal_id": "goal-1",
    }
    if funding_mode is not None:
        arguments.update(
            funding_mode=funding_mode,
            existing_account_id="account-new",
        )
    if action != "bind":
        arguments["reason"] = "Move the funding relationship."
    if action == "rebind":
        arguments["funds_disposition"] = "transfer"

    result = await handlers["propose_goal_funding_binding_change"](
        arguments,
        session_id=f"session-{action}",
        actor="actor-1",
    )

    revision = result["proposal_group"]["items"][0]["current_revision"]
    payload = revision["payload"]
    details = revision["details"]
    assert payload["expected_state"] == {
        "definition_revision_id": "revision-1",
        "lifecycle_state": "paused",
        "funding_binding_revision": binding_revision,
    }
    assert details["goal_title"] == "Emergency fund"
    assert details["plan_currency"] == "HKD"
    assert details["current_funding_amount"] == "0.00"
    assert ("reason" in payload) is (action != "bind")
    assert "before_binding" not in details
    assert "after_binding" not in details
    assert calls == [
        {
            "goal_id": "goal-1",
            "action": action,
            "funding_mode": funding_mode,
            "existing_account_id": ("account-new" if action != "unbind" else None),
            "include_account_balance": None,
            "funds_disposition": ("transfer" if action == "rebind" else None),
        }
    ]


@pytest.mark.asyncio
async def test_bind_reason_is_rejected_with_the_exact_runtime_field_path() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    proposal_service = ProposalService(
        store=InMemoryProposalStore(),
        executors={},
    )
    _schemas, handlers = ledger_tools.create_ledger_proposal_tools(
        proposal_service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    raw_handler = handlers["propose_goal_funding_binding_change"]
    runtime_handler = build_runtime_tool_handlers(
        custom_tool_handlers={
            "propose_goal_funding_binding_change": raw_handler,
        },
        tool_defs=(
            ToolDef(
                name="propose_goal_funding_binding_change",
                input_schema={"type": "object", "properties": {}},
                handler=raw_handler,
            ),
        ),
        attribution_run=AttributionRun.open(
            run_id="run-bind-reason-contract",
            session_id="session-bind-reason-contract",
        ),
    )["propose_goal_funding_binding_change"]

    output = (
        await runtime_handler(
            {
                "action": "bind",
                "goal_id": "goal-1",
                "funding_mode": "virtual",
                "reason": "This field belongs only to rebind or unbind.",
            },
            call_id="call-bind-reason-contract",
        )
    ).public_payload()

    assert output["error_type"] == "tool_contract_validation"
    assert output["validation_path"] == "$.reason"
    assert output["validation_keyword"] == "extra_forbidden"
    assert output["validation_issues"] == [
        {
            "path": "$.reason",
            "code": "extra_forbidden",
        }
    ]


def test_bind_reason_is_rejected_by_the_public_tool_schema_at_reason() -> None:
    tool_def = ToolDef(
        name="propose_goal_funding_binding_change",
        input_schema=goal_proposal_input_schema("propose_goal_funding_binding_change"),
        handler=None,
    )

    with pytest.raises(ToolInvocationResolutionError) as raised:
        validate_tool_arguments(
            tool_def,
            {
                "action": "bind",
                "goal_id": "goal-1",
                "funding_mode": "virtual",
                "reason": "Only rebind and unbind accept this field.",
            },
        )

    assert raised.value.code == "schema_validation_failed"
    assert raised.value.details == {
        "tool_ref": "propose_goal_funding_binding_change@1",
        "validation_path": "$.reason",
        "validation_keyword": "additionalProperties",
    }


@pytest.mark.parametrize(
    ("arguments", "path", "keyword"),
    (
        (
            {"action": "bind", "goal_id": "goal-1"},
            "$.funding_mode",
            "required",
        ),
        (
            {
                "action": "bind",
                "goal_id": "goal-1",
                "funding_mode": "existing",
            },
            "$.existing_account_id",
            "required",
        ),
        (
            {
                "action": "bind",
                "goal_id": "goal-1",
                "funding_mode": "cash",
            },
            "$.funding_mode",
            "enum",
        ),
    ),
)
def test_goal_funding_public_union_reports_the_owned_field(
    arguments: dict[str, Any],
    path: str,
    keyword: str,
) -> None:
    tool_def = ToolDef(
        name="propose_goal_funding_binding_change",
        input_schema=goal_proposal_input_schema("propose_goal_funding_binding_change"),
        handler=None,
    )

    with pytest.raises(ToolInvocationResolutionError) as raised:
        validate_tool_arguments(tool_def, arguments)

    assert raised.value.details["validation_path"] == path
    assert raised.value.details["validation_keyword"] == keyword


def test_goal_transfer_public_union_reports_the_missing_fee_pair_field() -> None:
    tool_def = ToolDef(
        name="propose_goal_funds_transfer",
        input_schema=goal_proposal_input_schema("propose_goal_funds_transfer"),
        handler=None,
    )

    with pytest.raises(ToolInvocationResolutionError) as raised:
        validate_tool_arguments(
            tool_def,
            {
                "action": "contribute",
                "goal_id": "goal-1",
                "source_account_id": "source-account",
                "amount": "1000.00",
                "fx_fee_amount": "10.00",
            },
        )

    assert raised.value.details["validation_path"] == "$.fx_fee_currency"
    assert raised.value.details["validation_keyword"] == "required"


@pytest.mark.asyncio
async def test_goal_funds_proposal_uses_one_typed_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    quote = _transfer_quote()
    calls: list[dict[str, Any]] = []

    class Actions:
        async def quote_transfer(self, **kwargs: Any) -> GoalTransferQuote:
            calls.append(kwargs)
            return quote

    monkeypatch.setattr(
        ledger_tools,
        "GoalFundingActionService",
        lambda **_kwargs: Actions(),
    )
    proposal_service = ProposalService(
        store=InMemoryProposalStore(),
        executors={},
    )
    _schemas, handlers = ledger_tools.create_ledger_proposal_tools(
        proposal_service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    result = await handlers["propose_goal_funds_transfer"](
        {
            "action": "contribute",
            "goal_id": "goal-1",
            "source_account_id": "source-account",
            "amount": "1000.00",
        },
        session_id="session-1",
        actor="actor-1",
    )

    revision = result["proposal_group"]["items"][0]["current_revision"]
    payload = revision["payload"]
    details = revision["details"]
    assert set(payload) == {"idempotency_key", "write_payload"}
    assert payload["idempotency_key"].startswith("goal:goal-1:contribute:")
    assert payload["write_payload"]["amount"] == "1000.00"
    assert payload["write_payload"]["expected_binding_revision"] == 3
    assert details["source_amount"] == "1000.00"
    assert details["quote_date"] == "2026-08-07"
    assert "fx_quote_date" not in details
    assert calls[0]["amount"] == Decimal("1000.00")


@pytest.mark.asyncio
async def test_goal_funds_approval_reuses_frozen_binding_identity_and_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    quote = _transfer_quote()
    quote_calls: list[dict[str, Any]] = []
    execute_calls: list[tuple[GoalTransferWriteCommand, str]] = []

    class Actions:
        async def quote_transfer(self, **kwargs: Any) -> GoalTransferQuote:
            quote_calls.append(kwargs)
            return quote

        async def execute_transfer(
            self,
            command: GoalTransferWriteCommand,
            *,
            idempotency_key: str,
        ) -> dict[str, Any]:
            execute_calls.append((command, idempotency_key))
            return {
                "goal": _goal_row(lifecycle_state="paused"),
                "transaction": {"id": "transaction-1"},
            }

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    monkeypatch.setattr(
        ledger_tools,
        "GoalFundingActionService",
        lambda **_kwargs: Actions(),
    )
    service = ledger_tools.create_default_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    _schemas, handlers = ledger_tools.create_ledger_proposal_tools(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    result = await handlers["propose_goal_funds_transfer"](
        {
            "action": "contribute",
            "goal_id": "goal-1",
            "source_account_id": "source-account",
            "amount": "1000.00",
        },
        session_id="session-funds-approval",
        actor="actor-1",
    )
    group = result["proposal_group"]
    payload = group["items"][0]["current_revision"]["payload"]

    approved = await service.approve_all(group["group_id"], actor="actor-1")
    replay = await service.approve_all(group["group_id"], actor="actor-1")

    assert approved.status == replay.status == "approved"
    assert len(quote_calls) == 1
    assert len(execute_calls) == 1
    command, key = execute_calls[0]
    assert command == quote.write_payload
    assert command.expected_funding_account_id == "goal-account"
    assert command.expected_binding_revision == 3
    assert command.expected_source_available_balance == Decimal("5000.00")
    assert key == payload["idempotency_key"]


@pytest.mark.asyncio
async def test_goal_create_revision_rotates_key_once_and_retry_reuses_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created_payloads: list[dict[str, Any]] = []

    class Goals:
        async def create(self, payload: dict[str, Any]) -> dict[str, Any]:
            created_payloads.append(payload)
            row = _goal_row(
                receipt_key=str(payload["idempotency_key"]),
                receipt_kind="create",
            )
            row["ledger_id"] = "ledger-1"
            return row

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    monkeypatch.setattr(
        ledger_tools,
        "LedgerGoalRepository",
        lambda **_kwargs: Goals(),
    )
    service = ledger_tools.create_default_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    _schemas, handlers = ledger_tools.create_ledger_proposal_tools(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    definition = {
        "title": "Emergency fund",
        "purpose": "Keep liquid reserves available.",
        "priority": "high",
        "effective_from": "2026-08-07",
        "factors": [],
        "funding_plan": {"currency": "HKD", "target_amount": "10000"},
    }
    result = await handlers["propose_goal_definition_change"](
        {"action": "create", "definition": definition},
        session_id="session-create",
        actor="actor-1",
    )
    group_id = result["proposal_group"]["group_id"]
    original = await service.get_group_document(group_id, actor="actor-1")
    assert original is not None
    original_key = original.require_revision(
        original.items[0].current_revision_id
    ).payload["idempotency_key"]

    edited = await service.edit_item(
        group_id,
        original.items[0].item_id,
        actor="actor-1",
        patch={
            "definition": {
                **definition,
                "funding_plan": {
                    "currency": "HKD",
                    "target_amount": "12000",
                },
            }
        },
    )
    edited_key = edited.require_revision(edited.items[0].current_revision_id).payload[
        "idempotency_key"
    ]
    assert edited_key != original_key

    approved = await service.approve_all(group_id, actor="actor-1")
    replay = await service.approve_all(group_id, actor="actor-1")
    assert approved.status == replay.status == "approved"
    assert len(created_payloads) == 1
    assert created_payloads[0]["idempotency_key"] == edited_key
    assert set(created_payloads[0]) == {"idempotency_key", "definition"}
    execution = approved.items[0].execution_result
    assert execution is not None
    assert execution["command_receipt"]["idempotency_key"] == edited_key


@pytest.mark.asyncio
async def test_lifecycle_proposal_forwards_locked_expected_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []

    class Goals:
        async def get_by_id(self, goal_id: str) -> dict[str, Any]:
            assert goal_id == "goal-1"
            return _goal_row()

        async def transition_lifecycle(
            self,
            goal_id: str,
            **kwargs: Any,
        ) -> dict[str, Any]:
            calls.append({"goal_id": goal_id, **kwargs})
            return _goal_row(
                lifecycle_state="active",
                receipt_key=str(kwargs["idempotency_key"]),
                receipt_kind="lifecycle_transition",
            )

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    monkeypatch.setattr(
        ledger_tools,
        "LedgerGoalRepository",
        lambda **_kwargs: Goals(),
    )
    service = ledger_tools.create_default_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    _schemas, handlers = ledger_tools.create_ledger_proposal_tools(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    result = await handlers["propose_goal_lifecycle_transition"](
        {"goal_id": "goal-1", "to_state": "active"},
        session_id="session-lifecycle",
        actor="actor-1",
    )
    group = result["proposal_group"]
    payload = group["items"][0]["current_revision"]["payload"]
    assert payload["expected_state"] == {
        "definition_revision_id": "revision-1",
        "lifecycle_state": "draft",
        "funding_binding_revision": None,
    }

    approved = await service.approve_all(group["group_id"], actor="actor-1")
    assert approved.status == "approved"
    assert calls[0]["expected_state"] == payload["expected_state"]
    assert calls[0]["idempotency_key"] == payload["idempotency_key"]


@pytest.mark.asyncio
async def test_goal_archive_reuses_shared_preview_and_frozen_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    preview_calls: list[dict[str, Any]] = []
    execute_calls: list[tuple[GoalArchiveWriteCommand, str]] = []
    command = GoalArchiveWriteCommand(
        goal_id="goal-1",
        replacement_account_ids={},
        fx_overrides={},
        expected_definition_revision_id="revision-1",
        expected_lifecycle_state="paused",
        expected_funding_account_id="goal-account",
        expected_binding_revision=3,
        expected_funding_amount=Decimal("0.00"),
        expected_source_outstanding_amounts={},
        expected_replacement_currencies={},
        expected_quote_date=date(2026, 8, 7),
        expected_system_fx_rates={},
    )

    class Actions:
        async def preview_archive(self, **kwargs: Any) -> GoalArchiveActionability:
            preview_calls.append(kwargs)
            return GoalArchiveActionability(
                preview=GoalArchivePreview(
                    goal_id="goal-1",
                    goal_title="Emergency fund",
                    definition_revision_id="revision-1",
                    lifecycle_state="paused",
                    binding_revision=3,
                    funding_account_id="goal-account",
                    funding_mode="existing",
                    current_amount=Decimal("0.00"),
                    currency="HKD",
                    quote_date=date(2026, 8, 7),
                    can_archive=True,
                    return_legs=[],
                    blockers=[],
                ),
                write_payload=command,
            )

        async def execute_archive(
            self,
            frozen: GoalArchiveWriteCommand,
            *,
            idempotency_key: str,
        ) -> dict[str, Any]:
            execute_calls.append((frozen, idempotency_key))
            return _goal_row(
                lifecycle_state="archived",
                receipt_key=idempotency_key,
                receipt_kind="funded_archive",
            )

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    monkeypatch.setattr(
        ledger_tools,
        "GoalFundingActionService",
        lambda **_kwargs: Actions(),
    )
    service = ledger_tools.create_default_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    _schemas, handlers = ledger_tools.create_ledger_proposal_tools(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    result = await handlers["propose_goal_archive"](
        {"goal_id": "goal-1", "replacement_account_ids": {}},
        session_id="session-archive",
        actor="actor-1",
    )
    group = result["proposal_group"]
    payload = group["items"][0]["current_revision"]["payload"]
    assert set(payload) == {"idempotency_key", "write_payload"}
    assert payload["write_payload"]["expected_binding_revision"] == 3

    approved = await service.approve_all(group["group_id"], actor="actor-1")
    replay = await service.approve_all(group["group_id"], actor="actor-1")
    assert approved.status == replay.status == "approved"
    assert len(preview_calls) == 1
    assert len(execute_calls) == 1
    assert execute_calls[0][0] == command
    assert execute_calls[0][1] == payload["idempotency_key"]


@pytest.mark.asyncio
async def test_definition_proposal_rejects_same_band_observation_drift(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.domain.goals import GOAL_FACTOR_CATALOG_VERSION

    baseline = {
        "health": "healthy",
        "completeness": "complete",
        "availability": "available",
        "data_as_of": "2026-08-07",
        "evaluator_version": "goal-assessment@2",
        "scope_payload": {"goal_id": "preview"},
        "scope_fingerprint": "a" * 64,
        "factors": [
            {
                "factor_rule_id": "factor-1",
                "metric_key": "monthly_income",
                "health": "healthy",
                "signed_gap": "1000",
                "normalized_margin": "0.2",
                "observation": {
                    "source_record_key": "income-2026-08",
                    "source_revision": "income@1",
                    "scope_fingerprint": "b" * 64,
                    "availability": "available",
                    "canonical_value": "11000",
                    "special_state": None,
                    "value_kind": "current_period_run_rate",
                    "period_state": "current_partial",
                    "window_start": "2026-08-01",
                    "window_end": "2026-08-07",
                    "evaluator_version": "goal-assessment@2",
                },
            }
        ],
    }
    changed = {
        **baseline,
        "factors": [
            {
                **baseline["factors"][0],
                "signed_gap": "2000",
                "observation": {
                    **baseline["factors"][0]["observation"],
                    "source_revision": "income@2",
                    "canonical_value": "12000",
                },
            }
        ],
    }
    monkeypatch.setattr(
        ledger_tools,
        "_goal_metric_snapshot",
        lambda _payload, **_kwargs: _async_value(changed),
    )
    payload = {
        "definition": {"factors": [{"metric_key": "monthly_income"}]},
        "_base_factor_catalog_version": GOAL_FACTOR_CATALOG_VERSION,
        "_base_factor_actionability_fingerprint": (
            ledger_tools._goal_factor_actionability_fingerprint(baseline)
        ),
    }

    with pytest.raises(ValueError, match="factor observations changed"):
        await ledger_tools._assert_goal_definition_proposal_fresh(
            payload,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )


async def _async_value(value: Any) -> Any:
    return value
