"""VQL result transport retains one shape and no duplicate dataset."""

import pytest

from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine


@pytest.mark.asyncio
async def test_program_selected_output_is_not_replaced_by_intermediate_results():
    from vestry.orchestrator.tools.analysis_workspace import _model_projection

    runtime = NativeRuntime(engine(n=1)[0])
    result = await runtime.query({"queries": [{"name": "tx", "domain": "transaction"}]})
    captured = {
        "status": "succeeded",
        "ledger_results": [result.receipt],
        "stdout": {"text": "copied table"},
        "stderr": {"text": "warning"},
    }
    model = _model_projection(captured)
    assert "items" not in model
    assert "ledger_results" not in model
    assert "vql_results" not in model
    assert "resources" not in model
    assert returned_item(result, "tx")["result_id"]
    count = returned_item(result, "tx")["row_count"]
    assert count["ref"] and count["value"] == "1"
    assert captured["ledger_results"] == [result.receipt]
    assert model["diagnostics"]["stdout"] == captured["stdout"]
    assert model["diagnostics"]["stderr"] == {"text": "warning"}
    assert captured["stdout"]["text"] == "copied table"
    assert (
        _model_projection({"stdout": captured["stdout"]})["diagnostics"]["stdout"]
        == captured["stdout"]
    )


@pytest.mark.asyncio
async def test_native_results_keep_each_programs_map_and_program_stdout():
    from vestry.orchestrator.tools.analysis_workspace import _model_projection

    runtime = NativeRuntime(engine(n=1)[0])
    first = await runtime.query(
        {
            "queries": [
                {"name": "same_name", "domain": "transaction"},
                {"name": "other", "domain": "transaction"},
            ],
            "outputs": ["same_name", "other"],
        }
    )
    second = await runtime.query(
        {"queries": [{"name": "same_name", "domain": "transaction"}]}
    )
    receipts = [first.receipt, second.receipt]
    import json

    selected = second.receipt["result"]
    stdout = {"text": json.dumps(selected)}
    model = _model_projection({"ledger_results": receipts, "stdout": stdout})
    assert "items" not in model
    assert "protocol" not in model
    assert "vql_results" not in model
    assert receipts == [first.receipt, second.receipt]
    assert model["diagnostics"]["stdout"] == stdout
    assert json.loads(stdout["text"]) == selected
    assert selected["protocol"] == first.receipt["result"]["protocol"]
    assert set(selected["items"]) == {"same_name"}
    assert set(first.receipt["result"]["items"]) == {"same_name", "other"}
    assert (
        len({item["result_id"] for item in first.receipt["result"]["items"].values()})
        == 1
    )
    assert all("names" not in item for item in selected["items"].values())
    # The published reusable-result contract exposes one compact manifest per
    # program, including earlier results after a later command fails. It must
    # never copy rows or proof observations into the model projection.
    assert model["results"] == [receipt["result"] for receipt in receipts]
    assert len(model["results"]) == 2
    assert all(
        "observations" not in manifest and "sources" not in manifest
        for manifest in model["results"]
    )
    assert all(
        "rows" not in item
        for manifest in model["results"]
        for item in manifest["items"].values()
    )
    assert "return_values" not in model
    assert "resources" not in model


@pytest.mark.parametrize("status", ["succeeded", "failed"])
def test_program_output_keeps_committed_write_state_without_expanding_rows(status):
    from vestry.orchestrator.tools.analysis_workspace import _model_projection

    value = {
        "status": status,
        "ledger_results": [
            {
                "result": {
                    "committed": True,
                    "items": {
                        "native": {
                            "result_id": "a" * 32,
                            "meaning": "Committed transaction rows",
                            "row_count": 2000,
                            "columns": ["amount"],
                            "preview": "large",
                        }
                    },
                }
            }
        ],
        "stdout": {"text": "selected confirmation"},
        "ledger_errors": [{"type": "ValueError", "message": "later code failed"}],
    }
    projected = _model_projection(value)
    assert projected["status"] == status
    assert projected["committed"] is True
    assert projected["diagnostics"]["stdout"] == value["stdout"]
    assert "vql_results" not in projected
    assert value["ledger_results"][0]["result"]["committed"] is True
    assert projected["diagnostics"]["errors"] == value["ledger_errors"]
    assert "items" not in projected and "ledger_results" not in projected
    assert "resources" not in projected
