"""Scenario identity follows the SQL value through composition and publication."""

from dataclasses import replace
from decimal import Decimal

import pytest

from tests.support.vql_publication import NativeRuntime
from tests.vql.test_native_compounding import assumption
from tests.vql.test_native_sources_postgres import replay
from tests.vql.test_quantity_derivations import plan, quantities_engine
from vestry.vql.catalog import Catalog
from vestry.vql.observation_storage import observation_records


@pytest.mark.parametrize(
    "expression, expected",
    [
        ("period_equivalent(previous, 'month')", "30"),
        ("convert_currency(period_equivalent(previous, 'month'), 'HKD', fx)", "235.38"),
    ],
)
async def test_named_scenario_preserves_distinct_upstream_conditions_across_calls(
    expression, expected
):
    service, _ = quantities_engine()
    runtime = NativeRuntime(service)
    original = await runtime.query(
        {
            "inputs": [
                {
                    **assumption("capital", "120", "USD/year"),
                    "scenario_id": "review; pending",
                },
                {
                    **assumption("saving", "60", "USD/year"),
                    "scenario_id": "lower_spending",
                },
            ],
            "metrics": [
                {
                    "name": "plan",
                    "expression": "capital + saving",
                    "scenario_id": "long_term",
                },
                {"name": "double", "expression": "plan * 2"},
            ],
            "outputs": ["plan", "double"],
        }
    )
    basis = ["review; pending", "lower_spending", "long_term"]
    for name in ("plan", "double"):
        context = original.result["items"][name]["cell_evidence"][0]["value"]
        assert context["scenario_basis"] == basis
        assert context["kind"] == "simulation"
    assert (
        original.result["items"]["plan"]["cell_evidence"][0]["value"]["scenario_id"]
        == "long_term"
    )
    original_cell = original.result["items"]["plan"]["rows"][0]["value"]
    repeated = await runtime.query(
        {
            "queries": [{"name": "fx", "domain": "financial", "view": "fx"}],
            "inputs": [
                {"name": "previous", "kind": "reference", "ref": original_cell["ref"]}
            ],
            "metrics": [
                {"name": "monthly", "expression": expression},
                {
                    "name": "next",
                    "expression": "monthly * 2",
                    "scenario_id": "long_term",
                },
            ],
            "outputs": ["next"],
        }
    )
    item = repeated.result["items"]["next"]
    context = item["cell_evidence"][0]["value"]
    assert context["scenario_basis"] == basis
    assert context["kind"] == "simulation"
    assert Decimal(item["rows"][0]["value"]["value"]) == Decimal(expected)
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot

    answer = AnswerAttributor.compile(
        raw_markdown=item["rows"][0]["value"]["answer_token"],
        evidence=runtime.run.freeze(),
    )
    checked = verify_answer_snapshot(
        answer,
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert checked.status == "passed", checked.model_dump_json()


@pytest.mark.parametrize(
    "expression",
    ["sum(values.value)", "mean(values.value)", "sum(values.value * 2)"],
)
async def test_scenario_survives_reduction_and_downstream_metric(expression):
    service, _ = quantities_engine()
    runtime = NativeRuntime(service)
    published = await runtime.query(
        {
            "inputs": [assumption("a", "10", "USD"), assumption("b", "20", "USD")],
            "unions": [{"name": "values", "sources": ["a", "b"]}],
            "metrics": [
                {"name": "total", "expression": expression},
                {"name": "scaled", "expression": "total.value * 2"},
            ],
            "outputs": ["total", "scaled"],
        }
    )
    bundle = runtime.bundles[-1]
    observations = {o["locator"]: o for o in observation_records(bundle)}
    for item in bundle["items"].values():
        observation = observations[item["rows"][0]["cells"]["value"]]
        assert observation["scenario_id"] == "growth_scenario"
        assert observation["kind"] == "simulation"
    for name in ("total", "scaled"):
        # Inspect the production wire directly. The older test-only projection
        # embeds exceptional metadata inside cells and is not the SDK contract.
        cell = published.result["items"][name]["cell_evidence"][0]["value"]
        assert cell["scenario_id"] == "growth_scenario"
        assert cell["kind"] == "simulation"
    snapshot = runtime.run.freeze()
    evidence = {item.evidence_id: item for item in snapshot.evidence}
    for formula in snapshot.formulas:
        fact = evidence[formula.output_evidence_id]
        assert fact.metadata["value_kind"] == "simulation"
        assert fact.quantity.scenario_id == "growth_scenario"
    replay(bundle)


@pytest.mark.parametrize("role", ["observation", "goal_threshold", "policy_threshold"])
async def test_unit_conversion_retains_the_source_role_without_inventing_a_scenario(
    role,
):
    service, _ = quantities_engine()
    original = service.catalog.resolve("transaction")

    def extract(data):
        return [
            item.model_copy(update={"semantic_role": role})
            for item in original.extractors[0](data)
        ]

    service.catalog = Catalog(
        [
            replace(relation, extractors=(extract,))
            if relation is original
            else relation
            for relation in service.catalog._relations.values()
        ]
    )
    runtime = NativeRuntime(service)
    request = plan(period="year")
    request["outputs"] = ["normalized"]
    await runtime.query(request)
    bundle = runtime.bundles[-1]
    observations = {o["locator"]: o for o in observation_records(bundle)}
    for row in bundle["items"]["normalized"]["rows"]:
        for field in ("amount", "equivalent", "converted"):
            observation = observations[row["cells"][field]]
            assert observation["semantic_role"] == role
            assert observation.get("scenario_id") is None
    replay(bundle)


async def test_scenario_survives_period_fx_and_window_composition():
    service, _ = quantities_engine()
    runtime = NativeRuntime(service)
    await runtime.query(
        {
            "queries": [{"name": "fx", "domain": "financial", "view": "fx"}],
            "inputs": [
                assumption("a", "120", "USD/year"),
                assumption("b", "240", "USD/year"),
            ],
            "unions": [{"name": "values", "sources": ["a", "b"]}],
            "views": [
                {
                    "name": "converted",
                    "source": "values",
                    "derive": [
                        {
                            "name": "monthly",
                            "op": "expression",
                            "expression": "period_equivalent(value, 'month')",
                        },
                        {
                            "name": "hkd",
                            "op": "expression",
                            "expression": "convert_currency(monthly, 'HKD', fx)",
                        },
                    ],
                }
            ],
            "windows": [
                {
                    "name": "running",
                    "source": "converted",
                    "order_by": [{"field": "hkd"}],
                    "functions": [{"name": "total", "op": "sum", "field": "hkd"}],
                }
            ],
            "outputs": ["converted", "running"],
        }
    )
    bundle = runtime.bundles[-1]
    observations = {o["locator"]: o for o in observation_records(bundle)}
    for row in bundle["items"]["converted"]["rows"]:
        for field in ("monthly", "hkd"):
            observation = observations[row["cells"][field]]
            assert observation["scenario_id"] == "growth_scenario"
            assert observation["kind"] == "simulation"
            assert observation["semantic_role"] == "formula_constant"
    for row in bundle["items"]["running"]["rows"]:
        observation = observations[row["cells"]["total"]]
        assert observation["scenario_id"] == "growth_scenario"
        assert observation["kind"] == "simulation"
    replay(bundle)
