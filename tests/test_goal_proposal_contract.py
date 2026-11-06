from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.vql_commands import command_harness, patch_command_dependency
from vestry.application.services.goal_funding_actions import (
    GoalArchiveActionability,
    GoalArchivePreview,
    GoalArchiveWriteCommand,
    GoalFundingBindingActionability,
    GoalTransferPreview,
    GoalTransferQuote,
    GoalTransferWriteCommand,
)
from vestry.application.services.ledger_commands import service as command_service
from vestry.application.services.ledger_commands import support as command_support
from vestry.application.services.ledger_commands.catalog import resolve_command
from vestry.application.services.proposals import ProposalService
from vestry.application.services.proposals_store import InMemoryProposalStore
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
        row["_command_receipt"] = _receipt(key=receipt_key, kind=receipt_kind)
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
    [("bind", "existing", None), ("rebind", "existing", 3), ("unbind", None, 3)],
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
            self, **kwargs: Any
        ) -> GoalFundingBindingActionability:
            calls.append(kwargs)
            return GoalFundingBindingActionability(
                goal_id="goal-1",
                goal_title="Emergency fund",
                action=action,
                funding_mode="existing" if action == "unbind" else funding_mode,
                plan_currency="HKD",
                selected_account_id="account-new" if action != "unbind" else None,
                selected_account_name="Reserve account" if action != "unbind" else None,
                selected_account_currency="HKD" if action != "unbind" else None,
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

    patch_command_dependency(
        monkeypatch, "GoalFundingActionService", lambda **_kwargs: Actions()
    )
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _schemas, handlers = command_harness(
        proposal_service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    arguments: dict[str, Any] = {"action": action, "goal_id": "goal-1"}
    if funding_mode is not None:
        arguments.update(funding_mode=funding_mode, existing_account_id="account-new")
    if action != "bind":
        arguments["reason"] = "Move the funding relationship."
    if action == "rebind":
        arguments["funds_disposition"] = "transfer"
    result = await handlers["goal.funding"](
        arguments, session_id=f"session-{action}", actor="actor-1"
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
            "existing_account_id": "account-new" if action != "unbind" else None,
            "include_account_balance": None,
            "funds_disposition": "transfer" if action == "rebind" else None,
        }
    ]


@pytest.mark.asyncio
async def test_bind_reason_is_repairable_through_native_transport():
    from vestry.application.services.ledger_commands.context import (
        command_request_scope,
    )
    from vestry.orchestrator.tool_contract import ToolInputContractError
    from vestry.orchestrator.tools.vql import make_vql_proposal_tool

    tool = make_vql_proposal_tool(
        None, ProposalService(store=InMemoryProposalStore(), executors={})
    )
    with (
        command_request_scope(actor="actor", session_id="session"),
        pytest.raises(ToolInputContractError) as raised,
    ):
        await tool.runtime.prepare_arguments(
            {
                "domain": "goal",
                "action": "funding",
                "parameters": {
                    "action": "bind",
                    "goal_id": "goal-1",
                    "funding_mode": "virtual",
                    "reason": "Invalid on bind",
                },
            },
            None,
        )
    assert "reason" in str(raised.value.cause)


@pytest.mark.parametrize(
    "action,parameters",
    [
        (
            "funding",
            {
                "action": "bind",
                "goal_id": "goal-1",
                "funding_mode": "virtual",
                "reason": "Invalid on bind",
            },
        ),
        ("funding", {"action": "bind", "goal_id": "goal-1"}),
        (
            "funding",
            {"action": "bind", "goal_id": "goal-1", "funding_mode": "existing"},
        ),
        ("funding", {"action": "bind", "goal_id": "goal-1", "funding_mode": "cash"}),
        (
            "transfer",
            {
                "action": "contribute",
                "goal_id": "goal-1",
                "source_account_id": "source",
                "amount": "1000.00",
                "fx_fee_amount": "10.00",
            },
        ),
    ],
)
def test_goal_native_public_schema_rejects_invalid_intent(action, parameters):
    from pydantic import ValidationError

    from vestry.orchestrator.tools.vql import make_vql_proposal_tool

    tool = make_vql_proposal_tool(None, None)
    with pytest.raises(ToolInvocationResolutionError):
        validate_tool_arguments(
            tool, {"domain": "goal", "action": action, "parameters": parameters}
        )
    with pytest.raises(ValidationError):
        resolve_command("goal", action).parameters.model_validate(parameters)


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

    patch_command_dependency(
        monkeypatch, "GoalFundingActionService", lambda **_kwargs: Actions()
    )
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _schemas, handlers = command_harness(
        proposal_service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    result = await handlers["goal.transfer"](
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
            self, command: GoalTransferWriteCommand, *, idempotency_key: str
        ) -> dict[str, Any]:
            execute_calls.append((command, idempotency_key))
            return {
                "goal": _goal_row(lifecycle_state="paused"),
                "transaction": {"id": "transaction-1"},
            }

    monkeypatch.setattr(command_service.settings, "proposal_store_backend", "memory")
    patch_command_dependency(
        monkeypatch, "GoalFundingActionService", lambda **_kwargs: Actions()
    )
    service = command_service.build_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    _schemas, handlers = command_harness(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    result = await handlers["goal.transfer"](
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
                receipt_key=str(payload["idempotency_key"]), receipt_kind="create"
            )
            row["ledger_id"] = "ledger-1"
            return row

    monkeypatch.setattr(command_service.settings, "proposal_store_backend", "memory")
    patch_command_dependency(
        monkeypatch, "LedgerGoalRepository", lambda **_kwargs: Goals()
    )
    service = command_service.build_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    _schemas, handlers = command_harness(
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
    result = await handlers["goal.define"](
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
                "funding_plan": {"currency": "HKD", "target_amount": "12000"},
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
            self, goal_id: str, **kwargs: Any
        ) -> dict[str, Any]:
            calls.append({"goal_id": goal_id, **kwargs})
            return _goal_row(
                lifecycle_state="active",
                receipt_key=str(kwargs["idempotency_key"]),
                receipt_kind="lifecycle_transition",
            )

    monkeypatch.setattr(command_service.settings, "proposal_store_backend", "memory")
    patch_command_dependency(
        monkeypatch, "LedgerGoalRepository", lambda **_kwargs: Goals()
    )
    service = command_service.build_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    _schemas, handlers = command_harness(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    result = await handlers["goal.transition"](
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
            self, frozen: GoalArchiveWriteCommand, *, idempotency_key: str
        ) -> dict[str, Any]:
            execute_calls.append((frozen, idempotency_key))
            return _goal_row(
                lifecycle_state="archived",
                receipt_key=idempotency_key,
                receipt_kind="funded_archive",
            )

    monkeypatch.setattr(command_service.settings, "proposal_store_backend", "memory")
    patch_command_dependency(
        monkeypatch, "GoalFundingActionService", lambda **_kwargs: Actions()
    )
    service = command_service.build_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    _schemas, handlers = command_harness(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    result = await handlers["goal.archive"](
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
async def test_creation_keeps_review_snapshot_without_hashing_live_observations(
    monkeypatch,
):
    from vestry.domain.goals import GOAL_FACTOR_CATALOG_VERSION

    calls = []

    async def snapshot(payload, **_kwargs):
        calls.append(payload)
        return {"health": "healthy", "factors": [], "captured_at": "2026-10-06"}

    patch_command_dependency(monkeypatch, "_goal_metric_snapshot", snapshot)
    payload = {"definition": {"title": "Savings", "priority": "low", "factors": []}}
    details = await command_support._goal_details_with_snapshot(
        payload, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    assert details["metric_snapshot"]["health"] == "healthy"
    assert "_base_factor_actionability_fingerprint" not in payload
    assert payload["_base_factor_catalog_version"] == GOAL_FACTOR_CATALOG_VERSION
    command_support._validate_goal_definition_catalog(payload)
    assert len(calls) == 1
