"""VQL validates source-bound parameters once at the domain input boundary."""

from copy import deepcopy
from unittest.mock import Mock

import pytest
from pydantic import BaseModel, ConfigDict

from tests.support.vql_publication import NativeRuntime
from vestry.application.services.vql_commands import build_command_executor
from vestry.orchestrator.tool_contract import (
    ToolInputContractError,
    ToolInputRepairError,
)
from vestry.orchestrator.tool_invocation import validate_tool_arguments
from vestry.orchestrator.tool_outcome import ToolOutcomeKind
from vestry.orchestrator.tool_runtime_handlers import _tool_failure_outcome
from vestry.orchestrator.tools.vql import make_vql_proposal_tool
from vestry.vql.contracts import CommandInputError, Write


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[dict[str, str]]


@pytest.mark.parametrize(
    "pointer",
    [
        "",
        "rows/0/value",
        "/rows/../value",
        "/rows/NNN/value",
        "/rows/-1/value",
        "/rows/01/value",
        "/rows/0/value~2",
        "/rows/2/value",
        "/missing/field",
        "/rows/0/existing/field",
        "/rows/" + "9" * 5000 + "/value",
    ],
    ids=[
        "root",
        "missing-slash",
        "dot-index",
        "text-index",
        "negative-index",
        "leading-zero",
        "escape",
        "out-of-range",
        "missing-parent",
        "scalar-parent",
        "oversized-index",
    ],
)
def test_bad_binding_is_an_input_error_and_leaves_authored_parameters_unchanged(
    pointer,
):
    parameters = {"rows": [{"existing": "private ledger value"}]}
    original = deepcopy(parameters)
    request = Write(
        domain="transaction",
        action="insert",
        parameters=parameters,
        bindings={pointer: "owned-source"},
    )
    with pytest.raises(CommandInputError) as error:
        request.decode_parameters(Parameters, lambda _: "replacement")
    assert "private ledger value" not in str(error.value)
    assert request.parameters == parameters == original


def test_binding_supports_json_pointer_escaping_and_missing_final_field():
    request = Write(
        domain="test",
        action="test",
        parameters={"rows": [{}]},
        bindings={"/rows/0/price~1unit~0label": "owned-source"},
    )
    result = request.decode_parameters(Parameters, lambda _: "value")
    assert result.rows == [{"price/unit~label": "value"}]
    assert request.parameters == {"rows": [{}]}


def test_plain_parameters_do_not_copy_the_entire_payload(monkeypatch):
    copy = Mock(side_effect=AssertionError("unexpected full payload copy"))
    monkeypatch.setattr("copy.deepcopy", copy)
    request = Write(domain="test", action="test", parameters={"rows": [{}]})
    assert request.decode_parameters(Parameters).rows == [{}]
    copy.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments,error_type,prefix",
    [
        (
            {"domain": "transaction", "action": "insert", "parameters": {}, "old": 1},
            ToolInputContractError,
            (),
        ),
        (
            {"domain": "transaction", "action": "insert", "parameters": {}},
            ToolInputContractError,
            ("parameters",),
        ),
        (
            {"domain": "transaction", "action": "retired", "parameters": {}},
            ToolInputRepairError,
            None,
        ),
    ],
)
async def test_tool_uses_typed_owner_and_returns_repairable_input_diagnostics(
    monkeypatch, arguments, error_type, prefix
):
    monkeypatch.setattr(
        "vestry.orchestrator.tool_invocation._normalize_schema_encoded_structures",
        Mock(side_effect=AssertionError("unexpected generic schema traversal")),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.tool_invocation.Draft202012Validator",
        Mock(side_effect=AssertionError("unexpected second validator")),
    )
    tool = make_vql_proposal_tool(None, None)
    with pytest.raises(error_type) as error:
        await tool.runtime.prepare_arguments(
            validate_tool_arguments(tool, arguments), NativeRuntime().context
        )
    if prefix is not None:
        assert error.value.path_prefix == prefix
    outcome = _tool_failure_outcome(
        tool.name,
        error.value,
        execution_mode=tool.runtime.execution_mode,
        arguments=arguments,
    )
    assert outcome.kind is ToolOutcomeKind.INPUT_REJECTED


@pytest.mark.asyncio
async def test_unknown_native_command_is_rejected_before_transaction(monkeypatch):
    executor = build_command_executor(None)
    transaction = Mock(side_effect=AssertionError("transaction must not start"))
    monkeypatch.setattr(executor, "transaction_scope", transaction)
    with pytest.raises(CommandInputError, match="Unknown VQL command"):
        await executor.execute(
            {"commands": [{"domain": "installment", "action": "retired", "parameters": {}}]}
        )
    transaction.assert_not_called()
