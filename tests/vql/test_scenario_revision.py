"""A calculation graph is never a revisable financial projection."""

import pytest

from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import engine
from vestry.orchestrator.tool_contract import ToolInputRepairError
from vestry.orchestrator.tools.vql import make_vql_read_tools


def scenario():
    return {
        "inputs": [
            {
                "name": name,
                "kind": "assumption",
                "value": value,
                "unit": unit,
                "label": name,
                "scenario_id": "base",
            }
            for name, value, unit in (
                ("home", 14, "day"),
                ("away", 5, "day"),
                ("daily", 200, "HKD/day"),
                ("travel", 800, "HKD/day"),
                ("principal", 0, "HKD"),
                ("income", 13000, "HKD"),
                ("balance", 11000, "HKD"),
            )
        ],
        "metrics": [
            {"name": "spend", "expression": "home * daily + away * travel"},
            {"name": "surplus", "expression": "income - spend"},
            {"name": "cash", "expression": "balance - spend - principal"},
        ],
        "publish": {"surplus": "月末结余", "cash": "月末现金"},
    }


async def revise(runtime, rid, *changes):
    tool, _ = make_vql_read_tools(runtime.engine, None)
    arguments = {
        "revise": {
            "result_id": rid,
            "changes": [
                {"name": name, "value": value, "unit": unit}
                for name, value, unit in changes
            ],
        }
    }
    prepared = tool.runtime.prepare_arguments(arguments, runtime.context)
    return await tool.handler(prepared.handler_arguments)


async def test_rejects_foreign_results_unknown_inputs_and_unit_changes_atomically():
    service, reads = engine()
    runtime = NativeRuntime(service)
    first = await runtime.query(scenario())
    rid = first.result["items"]["cash"]["result_id"]
    original = runtime.run.freeze()
    valid = ("travel", 600, "HKD/day")
    with pytest.raises(ToolInputRepairError, match="financial projection"):
        await revise(runtime, rid, valid)
    for invalid in (("principal", 100, "USD"), ("cash", 1, "HKD"), valid):
        with pytest.raises(ToolInputRepairError):
            await revise(runtime, rid, valid, invalid)
    with pytest.raises(ToolInputRepairError, match="Unknown owned"):
        await revise(
            NativeRuntime(service, run_id="other", session_id="other"), rid, valid
        )
    assert runtime.run.freeze() == original and len(runtime.proofs) == 1 and not reads
    mixed = scenario()
    mixed["queries"] = [{"name": "entries", "domain": "transaction"}]
    mixed["metrics"][1]["expression"] = "income - spend + sum(entries.amount)"
    result = await runtime.query(mixed)
    prior_reads = len(reads)
    with pytest.raises(ToolInputRepairError, match="financial projection"):
        await revise(runtime, result.result["items"]["cash"]["result_id"], valid)
    assert len(reads) == prior_reads
