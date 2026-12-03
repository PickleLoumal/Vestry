"""Exercise real tool scheduling through the real Sentry SDK, without network."""

import asyncio
import json
import logging

import pytest
import sentry_sdk
import structlog
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.transport import Transport

from tests.orchestrator.test_tool_scheduler import _buffered_call
from vestry.desktop.sentry import enrich_sentry_event
from vestry.domain.fx import MissingFxRatesError
from vestry.logging import _wrap_for_formatter
from vestry.orchestrator.runtime_context import set_runtime_identity
from vestry.orchestrator.tool_contract import ExecutionMode
from vestry.orchestrator.tool_outcome import ToolDependencyUnavailableError, ToolOutcome
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.orchestrator.tool_scheduler import SchedulerToolResult, ToolSchedulerV2

BULK_CANARY = "BULK_" + "CONTENT_CANARY"
SECRET_CANARY = "DIAGNOSTIC_" + "SECRET"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario",
    [
        "exception",
        "timeout",
        "dependency",
        "reported",
        "input",
        "repair",
        "gmail_not_connected",
        "reauth_required",
        "attachment_not_found",
        "missing_fx",
        "uncertain_write",
        "serialization",
        "success",
        "denied",
    ],
)
async def test_tool_diagnostics_report_failures_and_keep_input_repairs_local(
    monkeypatch, scenario
):
    envelopes = []

    class MemoryTransport(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled", lambda: True
    )
    log = logging.getLogger("vestry.tool-diagnostics-test")
    log.setLevel(logging.INFO)
    monkeypatch.setattr(
        "vestry.orchestrator.tool_scheduler.logger",
        structlog.wrap_logger(log, processors=[_wrap_for_formatter]),
    )

    mode = (
        ExecutionMode.EXTERNAL_WRITE
        if scenario == "uncertain_write"
        else ExecutionMode.READ
    )
    expected_reads = {
        "repair",
        "gmail_not_connected",
        "reauth_required",
        "attachment_not_found",
        "missing_fx",
    }

    async def handler(_arguments, *, call_id):
        assert call_id == "call-test"
        if scenario == "exception":
            raise ValueError(f"Invalid category; api_key={SECRET_CANARY}")
        if scenario == "timeout":
            await asyncio.sleep(10)
        if scenario == "dependency":
            raise ToolDependencyUnavailableError(
                "Search service offline", error_code="search_offline"
            )
        if scenario == "reported":
            return {
                "error": True,
                "error_code": "analysis_failed",
                "summary": "Analysis exited with code 1",
                "error_message": "KeyError: missing column",
                "exit_code": 1,
                "execution_id": "exec-test",
                "stderr": "Traceback: missing column",
                "body": BULK_CANARY,
            }
        if scenario == "repair":
            return ToolOutcome.repairable_handler_failure(
                tool_name="diagnostic_tool",
                error_type="InputError",
                error_code="repair",
                summary="Correct the input.",
                details={},
            )
        if scenario == "missing_fx":
            raise MissingFxRatesError([{"from": "AUD", "to": "EUR"}])
        if scenario in expected_reads or scenario == "uncertain_write":
            return ToolOutcome.handler_failed(
                tool_name="diagnostic_tool",
                error_type="ConnectionState",
                error_code="reauth_required"
                if scenario == "uncertain_write"
                else scenario,
                execution_mode=mode,
            )
        if scenario == "input":
            return ToolOutcome.input_rejected(
                tool_name="diagnostic_tool",
                summary="Missing required field query",
                details={"validation_path": "$.query"},
            )
        if scenario == "serialization":
            return {"not_json": object()}
        return {"summary": "ok"}

    with (
        sentry_sdk.init(
            dsn="https://public@example.com/1",
            transport=MemoryTransport,
            default_integrations=False,
            integrations=[LoggingIntegration()],
            before_send=enrich_sentry_event,
            include_local_variables=False,
            send_client_reports=False,
        ),
        set_runtime_identity(
            user_id="00000000-0000-0000-0000-000000000001",
            session_id="session-test",
            run_id="run-test",
            provider="qwen",
            provider_model="test-model",
        ),
    ):
        result = await ToolSchedulerV2(
            tool_runtime_state=ToolRuntimeState()
        ).execute_turn(
            (
                _buffered_call(
                    index=0,
                    call_id="call-test",
                    tool_name="diagnostic_tool",
                    handler=handler,
                    execution_mode=mode,
                    arguments={"prompt": BULK_CANARY},
                    deadline_seconds=0.001 if scenario == "timeout" else None,
                    permission=PermissionDecision.deny(reason="User declined")
                    if scenario == "denied"
                    else PermissionDecision.allow(),
                ),
            ),
            session_id="session-test",
        )
        sentry_sdk.flush()
    events = [e.get_event() for e in envelopes if e.get_event()]
    outcomes = [e for e in result.events if isinstance(e, SchedulerToolResult)]
    assert len(outcomes) == 1
    if scenario in {"success", "denied", "input"} | expected_reads:
        assert not events
        if scenario in expected_reads:
            assert outcomes[0].outcome.kind.value == "handler_failed"
        if scenario == "input":
            assert outcomes[0].outcome.details == {"validation_path": "$.query"}
        return
    assert len(events) == 1
    event = events[0]
    assert event["tags"]["call_id"] == "call-test"
    assert event["tags"]["tool_name"] == "diagnostic_tool"
    assert event["tags"]["run_id"] == "run-test"
    assert event["contexts"]["log"]["kind"] == outcomes[0].outcome.kind.value
    assert event["contexts"]["log"]["error_code"] == outcomes[0].outcome.error_code
    assert BULK_CANARY not in json.dumps(event)
    assert SECRET_CANARY not in json.dumps(event)
    if scenario in {"exception", "timeout", "dependency", "serialization"}:
        assert event["exception"]["values"][-1]["stacktrace"]["frames"]

    assert "failure_details" not in event["contexts"]["log"]
