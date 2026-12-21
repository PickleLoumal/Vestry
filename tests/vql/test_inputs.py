"""Native source facts and explicit scenario quantities share one operation graph."""

from decimal import Decimal

import pytest

from tests.support.vql_projection import inspect_publication
from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from vestry.attribution.anchors import fact_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.vql import VqlQueryError
from vestry.vql.coordinates import field_reference


@pytest.mark.asyncio
@pytest.mark.parametrize("transport", ["reuse", "reference"])
async def test_same_named_scenario_inputs_keep_distinct_captured_sources(transport):
    service, calls = engine()
    native = NativeRuntime(service)
    results = []
    for value, label in (
        ("3161.10", "All subscriptions removed"),
        ("1661.10", "Subscriptions reduced to 1500"),
    ):
        result = await native.query(
            {
                "inputs": [
                    {
                        "name": "cut_subs",
                        "kind": "assumption",
                        "value": value,
                        "unit": "HKD/month",
                        "label": label,
                        "scenario_id": "reset",
                    }
                ],
                "metrics": [{"name": "savings", "expression": "cut_subs * 2"}],
            }
        )
        results.append(returned_item(result, "savings"))
    sources = [
        ("first", results[0]),
        ("second", results[1]),
        ("same_first", results[0]),
    ]
    request = (
        {
            "reuse": [
                {"name": name, "result_id": item["result_id"]} for name, item in sources
            ]
        }
        if transport == "reuse"
        else {
            "inputs": [
                {
                    "name": name,
                    "kind": "reference",
                    "ref": item["rows"][0]["value"]["ref"],
                }
                for name, item in sources
            ]
        }
    )
    request["metrics"] = [
        {"name": "delta", "expression": "first - second"},
        {"name": "repeat", "expression": "first - same_first"},
    ]
    result = await native.query(request)
    delta, repeat = (returned_item(result, name) for name in ("delta", "repeat"))
    assert Decimal(delta["rows"][0]["value"]["value"]) == Decimal("3000")
    assert Decimal(repeat["rows"][0]["value"]["value"]) == 0
    assert len(delta["scope"]["inputs"]) == 2
    assert {source["meaning"] for source in delta["scope"]["inputs"].values()} == {
        "All subscriptions removed",
        "Subscriptions reduced to 1500",
    }
    assert len(repeat["scope"]["inputs"]) == 1
    assert calls == []
    answer = AnswerAttributor.compile(
        raw_markdown=" ".join(
            item["rows"][0]["value"]["answer_token"] for item in (delta, repeat)
        ),
        evidence=native.run.freeze(),
    )
    checked = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert checked.status == "passed", checked.model_dump_json()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name, kind, scenario",
    [
        ("proposed", "simulation", "allocation"),
        ("alternative", "simulation", "allocation"),
        ("observed", "derived", None),
    ],
)
async def test_referenced_value_retains_financial_kind_scope_and_source(
    name, kind, scenario
):
    service, calls = engine()
    native = NativeRuntime(service)
    original = await native.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "inputs": [
                {
                    "name": "proposed",
                    "kind": "assumption",
                    "value": "100",
                    "unit": "HKD",
                    "label": "Proposed allocation",
                    "scenario_id": "allocation",
                }
            ],
            "metrics": [
                {"name": "alternative", "expression": "proposed * 2"},
                {"name": "observed", "expression": "sum(tx.amount)"},
            ],
            "outputs": ["proposed", "alternative", "observed"],
        }
    )
    source = returned_item(original, name)
    cell = source["rows"][0]["value"]
    source_context = source["cell_evidence"][0]["value"]
    source_scope = source_context.get("scope", source["scope"])
    evidence = native.run.reference_index().evidence_for_reference(cell["ref"])
    for _ in range(2):
        referenced = await native.query(
            {"inputs": [{"name": "linked", "kind": "reference", "ref": cell["ref"]}]}
        )
        linked = returned_item(referenced, "linked")
        assert linked["rows"][0]["value"] == cell
        assert linked["scope"] == source_scope
        context = linked["cell_evidence"][0]["value"]
        assert context["kind"] == kind
        assert context.get("scenario_id") == scenario
        assert "value_kind" not in context
        linked_evidence = native.run.reference_index().evidence_for_reference(
            cell["ref"]
        )
        assert linked_evidence == evidence
    assert len(calls) == 1
    continued = await native.query(
        {
            "inputs": [{"name": "linked", "kind": "reference", "ref": cell["ref"]}],
            "metrics": [{"name": "twice", "expression": "linked * 2"}],
            "outputs": ["twice"],
        }
    )
    final = returned_item(continued, "twice")["rows"][0]["value"]
    output_evidence = native.run.reference_index().evidence_for_reference(final["ref"])
    quantity = output_evidence.quantity
    assert quantity.decimal_value == evidence.quantity.decimal_value * 2
    assert quantity.scenario_id == scenario
    answer = AnswerAttributor.compile(
        raw_markdown=cell["answer_token"] + " " + final["answer_token"],
        evidence=native.run.freeze(),
    )
    checked = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert checked.status == "passed", checked.model_dump_json()


@pytest.mark.asyncio
@pytest.mark.parametrize("expression", ["observed", "observed - observed / 2"])
async def test_conditional_metric_retains_recorded_inputs_and_basis_on_reuse(
    expression,
):
    service, calls = engine()
    native = NativeRuntime(service)
    result = await native.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "metrics": [
                {"name": "observed", "expression": "sum(tx.amount)"},
                {
                    "name": "alternative",
                    "expression": expression,
                    "scenario_id": "alternative_allocation",
                },
            ],
            "outputs": ["observed", "alternative"],
        }
    )
    items = inspect_publication(result)["items"]
    index = native.run.reference_index()
    observed = index.evidence_for_reference(
        items["observed"]["rows"][0]["value"]["ref"]
    )
    alternative = index.evidence_for_reference(
        items["alternative"]["rows"][0]["value"]["ref"]
    )
    assert observed.quantity.scenario_id is None
    assert alternative.evidence_id != observed.evidence_id
    assert alternative.quantity.scenario_id == "alternative_allocation"
    assert alternative.metadata["value_kind"] == "simulation"
    assert (
        alternative.metadata["scope_payload"]["scenario_id"] == "alternative_allocation"
    )
    assert alternative.quantity.decimal_value == observed.quantity.decimal_value / (
        1 if expression == "observed" else 2
    )
    continued = await native.query(
        {
            "reuse": [
                {"name": "prior", "result_id": items["alternative"]["result_id"]}
            ],
            "metrics": [{"name": "continued", "expression": "prior.value * 2"}],
        }
    )
    cell = returned_item(continued, "continued")["rows"][0]["value"]
    inherited = native.run.reference_index().evidence_for_reference(cell["ref"])
    assert inherited.quantity.scenario_id == "alternative_allocation"
    assert len(calls) == 1
    answer = AnswerAttributor.compile(
        raw_markdown=cell["answer_token"], evidence=native.run.freeze()
    )
    checked = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert checked.status == "passed", checked.model_dump_json()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("unit", "value", "input_display", "metric_display"),
    [
        ("1/month", "46.97", "46.97/month", "93.94/month"),
        ("percent/month", "2.5", "2.50%/month", "5.00%/month"),
        ("month/year", "2.5", "2.5 month/year", "5 month/year"),
        ("HKD/month", "2.5", "2.50 HKD/month", "5.00 HKD/month"),
    ],
)
async def test_native_quantities_keep_denominators_through_answer_publication(
    unit, value, input_display, metric_display
):
    service, calls = engine()
    native = NativeRuntime(service)
    result = await native.query(
        {
            "inputs": [
                {
                    "name": "source",
                    "kind": "assumption",
                    "value": value,
                    "unit": unit,
                    "label": "Typed scenario",
                    "scenario_id": "units",
                }
            ],
            "metrics": [{"name": "twice", "expression": "source.value * 2"}],
            "outputs": ["source", "twice"],
        }
    )
    for name, expected in (("source", input_display), ("twice", metric_display)):
        item = returned_item(result, name)
        cell = item["rows"][0]["value"]
        evidence = native.run.reference_index().evidence_for_reference(cell["ref"])
        assert evidence.display_value == expected
        assert evidence.quantity.per_unit == unit.split("/")[1]
        assert evidence.quantity.decimal_value == Decimal(value) * (
            2 if name == "twice" else 1
        )
    ref = returned_item(result, "twice")["rows"][0]["value"]["ref"]
    answer = AnswerAttributor.compile(
        raw_markdown=f"[value:{ref}]", evidence=native.run.freeze()
    )
    assert answer.document.plain_text == metric_display
    checked = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert checked.status == "passed", checked.model_dump_json()
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "expression", ["amount / months", "amount.value / months.value"]
)
async def test_source_reference_and_typed_duration_without_a_second_read(
    monkeypatch, expression
):
    service, calls = engine()
    native = NativeRuntime(service)
    source = await native.query({"queries": [{"name": "tx", "domain": "transaction"}]})
    row = inspect_publication(source)["items"]["tx"]["rows"][0]
    fact = row["amount"]["ref"]
    with monkeypatch.context() as m:
        m.setattr(
            native.run,
            "freeze",
            lambda: pytest.fail("Input resolution froze the entire proof graph"),
        )
        result = await native.query(
            {
                "inputs": [
                    {"name": "amount", "kind": "reference", "ref": fact},
                    {
                        "name": "months",
                        "kind": "assumption",
                        "value": "2",
                        "unit": "month",
                        "label": "Scenario duration",
                        "scenario_id": "two-months",
                    },
                ],
                "metrics": [{"name": "rate", "expression": expression}],
            }
        )
    assert len(calls) == 1
    dataset = inspect_publication(result)["items"]["rate"]
    cell = dataset["rows"][0]["value"]
    assert Decimal(cell["value"]) == Decimal("0.5")
    evidence = native.run.reference_index().evidence_for_reference(cell["ref"])
    assert evidence.quantity.currency == "HKD"
    assert evidence.quantity.per_unit == "month"
    assert evidence.quantity.scenario_id == "two-months"
    assert evidence.label == "rate"
    assert any(
        source["meaning"] == "Scenario duration"
        and source["scope"] == {"scenario_id": "two-months"}
        for source in evidence.metadata["scope_payload"]["inputs"].values()
    )
    snapshot = native.run.freeze()
    answer = AnswerAttributor.compile(
        raw_markdown=fact_anchor(cell["ref"]), evidence=snapshot
    )
    replay = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert replay.status == "passed", replay.model_dump_json()


@pytest.mark.asyncio
async def test_input_coordinate_reuses_existing_evidence_and_scalar_type():
    service, calls = engine()
    native = NativeRuntime(service)
    source = await native.query({"queries": [{"name": "tx", "domain": "transaction"}]})
    item = returned_item(source, "tx")
    coordinate = field_reference(item["result_id"], 0, "amount")
    original = native.run.reference_index().evidence_for_reference(coordinate)
    result = await native.query(
        {"inputs": [{"name": "original", "kind": "reference", "ref": coordinate}]}
    )
    cell = inspect_publication(result)["items"]["original"]["rows"][0]["value"]
    assert native.run.reference_index().evidence_for_reference(cell["ref"]) == original
    assert len(calls) == 1
    assert len(result.proof_refs) == 1


@pytest.mark.asyncio
async def test_scenario_without_ledger_read_and_no_output_driven_cadence():
    service, calls = engine()
    native = NativeRuntime(service)
    inputs = [
        {
            "name": "money",
            "kind": "assumption",
            "value": "100",
            "unit": "HKD",
            "label": "Assumed contribution",
            "scenario_id": "saving",
        },
        {
            "name": "duration",
            "kind": "assumption",
            "value": "2",
            "unit": "month",
            "label": "Scenario duration",
            "scenario_id": "saving",
        },
    ]
    result = await native.query(
        {
            "inputs": inputs,
            "metrics": [
                {"name": "monthly", "expression": "money.value / duration.value"}
            ],
        }
    )
    assert calls == []
    assert (
        Decimal(
            inspect_publication(result)["items"]["monthly"]["rows"][0]["value"]["value"]
        )
        == 50
    )
    with pytest.raises(ValueError, match=r"unit.*Extra inputs"):
        await native.query(
            {
                "inputs": inputs,
                "metrics": [
                    {
                        "name": "not_monthly",
                        "expression": "money.value / 2",
                        "unit": "HKD/month",
                    }
                ],
            }
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["web", "market", "user"])
@pytest.mark.parametrize("kind", ["metric", "observation"])
async def test_external_quantity_uses_original_evidence_and_exact_decimal(source, kind):
    from vestry.attribution.tool_evidence import EvidenceObservation
    from vestry.orchestrator.tool_contract import ToolEvidenceSpec

    service, calls = engine()
    native = NativeRuntime(service)
    exact = Decimal("9007199254740993.123456789")
    publication = await native.context.publish_result(
        tool_name="external_observation",
        call_id="external",
        arguments={},
        payload={"amount": str(exact)},
        evidence=ToolEvidenceSpec(
            extractors=(
                lambda data: (
                    EvidenceObservation(
                        source=source,
                        source_authority="current_run_live",
                        kind=kind,
                        label="Observed amount",
                        locator="amount",
                        numeric_value=Decimal(data["amount"]),
                        currency="HKD",
                        unit="HKD",
                        display_value=data["amount"] + " HKD",
                    ),
                ),
            ),
            requires_evidence=True,
            is_empty_result=lambda _: False,
        ),
    )
    original = publication.handles["amount"]
    result = await native.query(
        {
            "inputs": [
                {
                    "name": "external",
                    "kind": "reference",
                    "ref": original.model_reference,
                }
            ],
            "metrics": [{"name": "double", "expression": "external.value * 2"}],
        }
    )
    cell = inspect_publication(result)["items"]["double"]["rows"][0]["value"]
    assert Decimal(cell["value"]) == exact * 2
    assert calls == []
    evidence = native.run.reference_index().evidence_for_reference(
        original.model_reference
    )
    assert evidence.source == source
    assert any(
        binding == evidence.evidence_id
        for binding in result.bundle["evidence_bindings"].values()
    )
    answer = AnswerAttributor.compile(
        raw_markdown=fact_anchor(cell["ref"]), evidence=native.run.freeze()
    )
    checked = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    if kind == "metric":
        assert checked.status == "passed", checked.model_dump_json()
    else:
        assert checked.status == "failed"
        assert "OPAQUE_DERIVATION" in checked.evidence[0].reason_codes


@pytest.mark.asyncio
async def test_malformed_assumption_unit_is_rejected():
    service, calls = engine()
    with pytest.raises(VqlQueryError, match="Invalid unit for assumption .*Unknown quantity unit"):
        await NativeRuntime(service).query(
            {
                "inputs": [
                    {
                        "name": "duration",
                        "kind": "assumption",
                        "value": "2",
                        "unit": "two units",
                        "label": "Duration",
                        "scenario_id": "example",
                    }
                ]
            }
        )
    assert calls == []


@pytest.mark.asyncio
async def test_repeated_input_plan_reuses_result_and_proof_identity():
    from vestry.query_session import QuerySession, query_session_scope

    service, calls = engine()
    native = NativeRuntime(service)
    plan = {
        "inputs": [
            {
                "name": "cash",
                "kind": "assumption",
                "value": "100",
                "unit": "HKD",
                "label": "Assumed contribution",
                "scenario_id": "saving",
            }
        ],
        "metrics": [{"name": "double", "expression": "cash.value * 2"}],
    }
    with query_session_scope(QuerySession(), "ledger"):
        first = await native.query(plan)
        count = native.run.evidence_count
        second = await native.query(plan)
    assert first is second
    assert native.run.evidence_count == count
    assert len(native.proofs) == 1
    assert calls == []


async def test_reference_inputs_publish_their_declared_scalar_data_types():
    from dataclasses import replace

    from vestry.vql.catalog import Catalog

    service, _ = engine(n=1)
    relation = service.catalog.resolve("transaction")
    scalars = {
        "flag": (True, {"type": "boolean"}),
        "day": ("2026-11-10", {"type": "string", "format": "date"}),
        "instant": (
            "2026-11-10T12:30:00+00:00",
            {"type": "string", "format": "date-time"},
        ),
        "missing": (None, {"type": "null"}),
    }

    async def read(parameters):
        data = await relation.execute(parameters)
        data["items"][0].update({name: value for name, (value, _) in scalars.items()})
        return data

    service.catalog = Catalog(
        [
            replace(
                relation,
                execute=read,
                columns={
                    **relation.columns,
                    **{name: shape for name, (_, shape) in scalars.items()},
                },
            )
        ]
    )
    native = NativeRuntime(service)
    source = returned_item(
        await native.query({"queries": [{"name": "t", "domain": "transaction"}]}), "t"
    )
    result = await native.query(
        {
            "inputs": [
                {
                    "name": name,
                    "kind": "reference",
                    "ref": field_reference(source["result_id"], 0, name),
                }
                for name in scalars
            ]
        }
    )
    for name, (_, expected) in scalars.items():
        column = returned_item(result, name)["columns"]["value"]
        assert {key: column[key] for key in expected} == expected


async def test_stored_schema_is_preserved_and_checked_when_composed():
    from vestry.vql.contracts import Program

    service, _ = engine(n=1)
    bundle = await service.execute(
        {"queries": [{"name": "source", "domain": "transaction"}]}
    )
    item = bundle["items"]["source"]
    item["columns"]["description"]["type"] = "unrecognized"
    inputs = {"reuse": [{"name": "r", "result_id": item["result_id"]}]}
    restored = {"r": (bundle, "source")}
    read = await service.execute_prepared(
        service.prepare(Program.model_validate(inputs), reused=restored)
    )
    assert read["items"]["r"]["columns"]["description"]["type"] == "unrecognized"
    program = Program.model_validate(
        {
            **inputs,
            "views": [{"name": "selected", "source": "r", "columns": ["description"]}],
            "outputs": ["selected"],
        }
    )
    with pytest.raises(
        ValueError, match="Unsupported VQL column data type 'unrecognized'"
    ):
        await service.execute_prepared(service.prepare(program, reused=restored))


@pytest.mark.asyncio
@pytest.mark.parametrize("basis", ["night", "seat", "invoice"])
async def test_prices_per_named_count_preserve_scenario_proofs(basis):
    service, _ = engine()
    native = NativeRuntime(service)
    prices = {"economy": "100", "standard": "150", "premium": "230"}
    inputs = [{"name": "stay", "kind": "assumption", "value": "3", "unit": basis,
               "label": "住宿晚数", "scenario_id": "paris"}]
    inputs.extend({"name": tier, "kind": "assumption", "value": price, "unit": f"EUR/{basis}",
                   "label": tier, "scenario_id": "paris"} for tier, price in prices.items())
    result = await native.query({
        "inputs": inputs,
        "metrics": [{"name": tier + "_total", "expression": tier + " * stay"} for tier in prices],
    })
    tokens = []
    for tier, price in prices.items():
        cell = returned_item(result, tier + "_total")["rows"][0]["value"]
        assert Decimal(cell["value"]) == 3 * Decimal(price)
        quantity = native.run.reference_index().evidence_for_reference(cell["ref"]).quantity
        assert (quantity.currency, quantity.per_unit) == ("EUR", None)
        tokens.append(cell["answer_token"])
    answer = AnswerAttributor.compile(raw_markdown=" ".join(tokens), evidence=native.run.freeze())
    checked = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert checked.status == "passed", checked.model_dump_json()


def test_distinct_pricing_bases_do_not_cancel_or_convert_to_time():
    from vestry.quantities.formula_semantics import (
        declared_quantity_signature,
        infer_formula_quantity_signature,
        period_conversion_expression,
    )

    def infer(expr, *units):
        return infer_formula_quantity_signature(expr, tuple(declared_quantity_signature(unit=u) for u in units))

    assert infer("x0 / x1", "EUR", "EUR/seat")[:2] == ("count", "count:seat")
    assert infer("x0 / x1", "EUR", "count:seat")[3] == "seat"
    with pytest.raises(ValueError, match="Unresolved product"):
        infer("x0 * x1", "EUR/seat", "ticket")
    with pytest.raises(ValueError, match="Unresolved product"):
        infer("x0 * x1", "EUR/month", "mounth")
    with pytest.raises(ValueError, match="typed recurring rate"):
        period_conversion_expression("night", "day")
