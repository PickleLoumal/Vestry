from copy import deepcopy
from dataclasses import replace

import pytest

from tests.support.vql_database import relational_session
from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine, materialize
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.query_session import QuerySession, query_session_scope
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.results import result_observations


def grouped_join():
    return {
        "queries": [{"name": "tx", "domain": "transaction"}],
        "joins": [
            {
                "name": "compared",
                "left": "all_counts",
                "right": "small_counts",
                "on": {"account_id": "account_id"},
                "cardinality": "one_to_one",
            }
        ],
        "views": [
            {
                "name": "report",
                "source": "compared",
                "columns": [
                    "left.account_id",
                    "left.count",
                    "right.count",
                ],
            },
            {
                "name": "small_counts",
                "source": "small",
                "group_by": ["account_id"],
                "aggregates": [{"name": "count", "op": "count"}],
            },
            {
                "name": "all_counts",
                "source": "tx",
                "group_by": ["account_id"],
                "aggregates": [{"name": "count", "op": "count"}],
            },
            {
                "name": "small",
                "source": "tx",
                "where": [
                    {"field": "amount", "op": "lte", "value": 2},
                ],
            },
        ],
        "outputs": ["report"],
    }


@pytest.mark.parametrize("expression", ["sum(tx.amount)", "sum(tx.amount * 2)"])
@pytest.mark.parametrize("name", ["__reduce_total_0", "__project_total_0"])
def test_internal_symbols_never_shadow_public_relations(expression, name):
    service, _ = engine()
    plan = service.prepare(
        Program.model_validate(
            {
                "queries": [
                    {"name": "tx", "domain": "transaction"},
                    {"name": name, "domain": "transaction"},
                ],
                "metrics": [{"name": "total", "expression": expression}],
                "outputs": [name, "total"],
            }
        )
    ).plan
    assert {read.query.name for read in plan.reads} == {"tx", name}
    assert "transaction_id" in plan.schemas[name]
    assert all(operator.name != name for operator in plan.operators)


@pytest.mark.asyncio
async def test_aggregate_then_join_runs_once_and_preserves_source_proof():
    service, calls = engine()
    program = grouped_join()
    bundle = await service.execute(program)
    assert len(calls) == 1
    assert bundle["outputs"] == ["report"]
    assert scalar_datasets(bundle)["report"]["rows"] == [
        {
            "left.account_id": "a1",
            "left.count": "4",
            "right.count": "2",
        }
    ]
    snapshot, projected = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(projected["items"]["report"]["ref"],),
        evidence=snapshot,
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments=program,
        payload=materialize_tool_evidence(
            "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
        ).payload,
    )
    report = verify_answer_snapshot(
        answer,
        interaction_id="vql-test",
        source_snapshots=(proof,),
    )
    assert report.status == "passed", report.model_dump(mode="json")


@pytest.mark.asyncio
async def test_declaration_order_does_not_change_values_or_membership():
    service, _ = engine()
    program = grouped_join()
    reversed_program = deepcopy(program)
    reversed_program["views"].reverse()
    with query_session_scope(QuerySession(), "ledger"):
        a = await service.execute(program)
        b = await service.execute(reversed_program)
    import json

    def comparable(bundle):
        table = scalar_datasets(bundle)["report"]
        # Independent derived results have distinct identities. Compare their
        # data/metadata and the same field coordinates, not their fresh URI.
        return json.dumps(table, sort_keys=True).replace(table["result_id"], "result")

    assert comparable(a) == comparable(b)

    def scopes(bundle):
        return {
            s["parameters"]["name"]: s["data"].get("derived_scopes")
            for s in bundle["sources"]
            if s["producer"] == "vql.expression"
        }

    assert scopes(a) == scopes(b)


@pytest.mark.asyncio
@pytest.mark.parametrize("defect", ["self_cycle", "mixed_cycle", "unknown_field"])
async def test_invalid_dependency_graph_never_reads_a_source(defect):
    service, calls = engine()
    program = grouped_join()
    if defect == "self_cycle":
        program["views"][-1]["source"] = "small"
    elif defect == "mixed_cycle":
        program["views"][-1]["source"] = "compared"
    else:
        program["views"][0]["columns"] = ["missing"]
    with pytest.raises(ValueError, match=r"cycle|Unknown VQL field"):
        await service.execute(program)
    assert calls == []


@pytest.mark.asyncio
async def test_unconsumed_read_and_operator_do_not_execute():
    service, calls = engine()

    async def unused(_parameters):
        raise AssertionError("Unconsumed source was executed")

    transaction = service.catalog.resolve("transaction")
    service = DomainQueryEngine(
        Catalog(
            [
                transaction,
                replace(
                    transaction, domain="account", producer="unused", execute=unused
                ),
            ]
        ),
        session_scope=relational_session,
    )
    bundle = await service.execute(
        {
            "queries": [
                {"name": "tx", "domain": "transaction"},
                {"name": "unused", "domain": "account"},
            ],
            "views": [
                {
                    "name": "unused_sum",
                    "source": "unused",
                    "aggregates": [
                        {"name": "total", "op": "sum", "field": "amount"},
                    ],
                }
            ],
            "outputs": ["tx"],
        }
    )
    assert len(calls) == 1
    assert set(bundle["items"]) == {"tx"}
    assert len(bundle["sources"]) == 1
    assert bundle["reads"] == {"executed": 1, "reused": 0}


@pytest.mark.asyncio
async def test_explicit_outputs_retain_their_transitive_inputs():
    service, calls = engine()
    program = grouped_join()
    program["outputs"] = ["report"]
    bundle = await service.execute(program)
    assert len(calls) == 1
    assert bundle["outputs"] == ["report"]
    assert scalar_datasets(bundle)["report"]["rows"][0]["left.count"] == "4"


@pytest.mark.asyncio
async def test_unconsumed_invalid_branch_is_bound_before_io():
    service, calls = engine()
    with pytest.raises(ValueError, match="Unknown VQL field"):
        await service.execute(
            {
                "queries": [{"name": "tx", "domain": "transaction"}],
                "views": [{"name": "invalid", "source": "tx", "columns": ["absent"]}],
                "outputs": ["tx"],
            }
        )
    assert calls == []
