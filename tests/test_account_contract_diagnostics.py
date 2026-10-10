"""Actual tool runtime -> scheduler -> Sentry SDK transport, without network."""

import json

import pytest
from pydantic import BaseModel, ValidationError

from tests.orchestrator.test_tool_scheduler import _buffered_call
from tests.test_sentry_failure_contracts import envelopes, events
from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_contract import ToolDef, ToolInputContractError
from vestry.orchestrator.tool_outcome import ToolOutcome
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.orchestrator.tool_scheduler import ToolSchedulerV2
from vestry.presentation.schemas.accounts import AccountCreateRequest


@pytest.mark.asyncio
@pytest.mark.parametrize("wrapped", [False, True])
async def test_input_repair_does_not_alert_and_internal_failure_keeps_cause(
    monkeypatch, wrapped
):
    class InternalAccountResult(BaseModel):
        account_id: str

    async def handler(arguments, **_kwargs):
        if arguments["action"] == "create":
            try:
                AccountCreateRequest.model_validate(arguments["fields"])
            except ValidationError as exc:
                raise ToolInputContractError(
                    "propose_account_change", cause=exc, path_prefix=("fields",)
                ) from exc
        else:
            InternalAccountResult.model_validate({"account_id": 42})
        return {}

    name = "propose_account_change"
    definition = ToolDef(name=name, input_schema={"type": "object"}, handler=handler)
    bound = (
        build_runtime_tool_handlers(
            custom_tool_handlers={name: handler},
            tool_defs=(definition,),
            attribution_run=AttributionRun.open(
                run_id="diagnostic-run", session_id="diagnostic-session"
            ),
        )[name]
        if wrapped
        else handler
    )
    scheduler = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState())
    with envelopes(
        monkeypatch,
        "vestry.orchestrator.tool_runtime_handlers",
        "vestry.orchestrator.tool_scheduler",
    ) as sent:
        repair = await scheduler.execute_turn(
            (
                _buffered_call(
                    index=0,
                    call_id="missing-date",
                    tool_name=name,
                    handler=bound,
                    arguments={
                        "action": "create",
                        "fields": {
                            "name": "Card",
                            "account_type": "credit_card",
                            "currency_code": "HKD",
                        },
                    },
                ),
            ),
            session_id="diagnostic-session",
        )
        assert not events(sent)
        serialized = json.dumps(repair.pending_tool_outputs)
        assert "$.fields.credit_card.statement_day" in serialized
        assert "$.fields.credit_card.payment_due_day" in serialized
        assert "tool_input_contract_invalid" in serialized
        broken = await scheduler.execute_turn(
            (
                _buffered_call(
                    index=0,
                    call_id="internal-bug",
                    tool_name=name,
                    handler=bound,
                    arguments={"action": "update"},
                ),
            ),
            session_id="diagnostic-session",
        )
    captured = events(sent)
    assert len(captured) == 1
    event = captured[0]
    assert event["tags"]["error_code"] == "tool_internal_contract_invalid"
    assert event["tags"]["action"] == "update"
    assert event["tags"]["call_id"] == "internal-bug"
    assert event["tags"]["stage"] == "tool_execution"
    cause = event["exception"]["values"][-1]
    assert cause["type"] == "ValidationError"
    assert "InternalAccountResult" in cause["value"]
    assert any(f["function"] == "handler" for f in cause["stacktrace"]["frames"])
    assert "InternalAccountResult" in event["logentry"]["formatted"]
    details = event["contexts"]["exception_details"]["exceptions"][-1]
    assert details["validation_issues"][0]["loc"] == ["account_id"]
    assert "InternalAccountResult" not in json.dumps(broken.pending_tool_outputs)


def test_live_exception_is_not_persisted_or_exposed():
    outcome = ToolOutcome.handler_failed(
        tool_name="propose_account_change",
        error_type="RuntimeError",
        diagnostic_exception=RuntimeError("internal diagnostic detail"),
    )
    durable = outcome.to_durable_payload()
    json.dumps(durable)
    assert "internal diagnostic detail" not in json.dumps(outcome.public_payload())
    assert "diagnostic_exception" not in durable
    assert ToolOutcome.from_durable_payload(durable).diagnostic_exception is None
