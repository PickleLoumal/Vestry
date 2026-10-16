"""Replays of the command-authoring failures reported on 2026-09-28."""

import asyncio
import json
import shlex
import threading
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from vestry.analysis_runtime import (
    AnalysisDataFile,
    AnalysisExecRequest,
    AnalysisExecutionPolicy,
    AnalysisWorkspaceScope,
    AnalysisWorkspaceService,
    AnalysisWriteRequest,
    ProcessError,
    analysis_request_hash,
    resolve_native_analysis_sandbox,
)
from vestry.attribution.anchors import value_anchor
from vestry.attribution.authoring import EvidenceAuthoringResolver
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.run import AttributionRun
from vestry.attribution.scope import scope_fingerprint
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.orchestrator.tool_contract import ToolRuntimePreparationContext
from vestry.orchestrator.tools.analysis_workspace import _prepare_analysis_exec


def _calculation_context(
    amount="42.10", previous="51.20", *, per_unit=None, periods=None, unlimited=False
):
    payload = {"current": amount, "previous": previous}
    snapshot = ToolResultSnapshot.capture(
        interaction_id="calculation",
        user_id="user",
        session_id="chat",
        run_id="calculation",
        call_id="read",
        tool_name="ledger_read",
        arguments={},
        payload=payload,
    )
    run = AttributionRun.open(run_id="calculation", session_id="chat")
    scope = {"ledger_id": "ledger", "currency": "HKD", "period": "2026-09"}
    run.ingest_tool_result(
        call_id="read",
        tool_name="ledger_read",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label=field,
                display_value=f"{value} HKD",
                source_revision=snapshot.payload_hash,
                source_authority="current_run_live",
                locator=field,
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(value),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    per_unit=per_unit,
                    temporal_scope=(periods or {}).get(field),
                    measure="cash_flow_amount",
                ),
                metadata={
                    "scope_payload": scope,
                    "scope_fingerprint": scope_fingerprint(scope),
                },
            )
            for field, value in payload.items()
        ],
    )

    async def resolve(_refs):
        return (snapshot,)

    return ToolRuntimePreparationContext(
        attribution_run=run,
        evidence_resolver=EvidenceAuthoringResolver.from_snapshot(run.freeze()),
        invocation=SimpleNamespace(
            actor_id="user",
            user_id="user",
            session_id="chat",
            ledger_id="ledger",
            unlimited=unlimited,
        ),
        source_snapshot_resolver=resolve,
    )


async def _execute_calculation(runtime, context, value, *, supply_inputs=True):
    # Deliberately reads all files before publishing. Reading alone must not
    # turn a copied constant into a verified source calculation.
    values = value if isinstance(value, list) else [value]
    program = (
        "import json, os; "
        "paths=json.loads(os.environ['VESTRY_INPUTS_JSON']); "
        "read=[json.load(open(p)) for p in paths.values()]; "
        f"json.dump({{'values': {values!r}}}, "
        "open(os.environ['VESTRY_RESULTS_PATH'],'w'))"
    )
    prepared = await _prepare_analysis_exec(
        {
            "cmd": "python3 -c " + shlex.quote(program),
            "inputs": [
                {"name": "current", "selection": "value", "evidence_ref": "v1"},
                {"name": "previous", "selection": "value", "evidence_ref": "v2"},
            ]
            if supply_inputs
            else [],
        },
        context,
    )
    return await runtime.analysis_exec(prepared.handler_arguments["request"])


def _mean_recipe():
    return {
        "key": "mean",
        "expression": "(x0+x1)/2",
        "inputs": [{"name": "current"}, {"name": "previous"}],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("unlimited", [False, True])
async def test_inline_simulation_constant_and_dependent_result_keep_assumption_identity(
    runtime,
    unlimited,
):
    result = await _execute_calculation(
        runtime,
        _calculation_context(
            amount="47330.06", previous="35360.40", unlimited=unlimited
        ),
        [
            {
                "key": "cut_scenario",
                "kind": "simulation",
                "scenario_id": "spending_cut",
                "expression": "current - 3000 * 3",
            },
            {"key": "remaining", "expression": "cut_scenario - previous"},
        ],
    )
    assert result.status == "succeeded", result.error_message
    assert [item.value for item in result.values] == ["38330.06", "2969.66"]
    assert all(item.kind == "simulation" for item in result.values)
    assert all(item.scenario_id == "spending_cut" for item in result.values)
    assert all(item.currency == "HKD" for item in result.values)
    assert result.receipt is not None
    assert result.receipt.input_paths
    assert result.receipt.data_files


@pytest.mark.asyncio
@pytest.mark.parametrize("unit", ["HKD", "currency"])
async def test_equivalent_currency_declarations_have_one_canonical_result(
    runtime, unit
):
    result = await _execute_calculation(
        runtime,
        _calculation_context(),
        {**_mean_recipe(), "unit": unit, "currency": "HKD"},
    )
    assert result.status == "succeeded", result.error_message
    assert result.values[0].value == "46.65"
    assert result.values[0].currency == "HKD"
    assert result.values[0].unit is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "periods, expected",
    [
        ({"current": "2026-09", "previous": "2026-09"}, "2026-09"),
        ({"current": "2026-09", "previous": "2026-08"}, None),
        ({"current": "2026-09"}, None),
    ],
)
async def test_calculation_period_comes_from_all_used_values_not_query_window(
    runtime, periods, expected
):
    from vestry.attribution.tool_evidence import observations_to_evidence
    from vestry.orchestrator.tools.analysis_workspace import (
        _analysis_evidence,
        _tool_output,
    )

    result = await _execute_calculation(
        runtime, _calculation_context(periods=periods), _mean_recipe()
    )
    assert result.status == "succeeded", result.error_message
    assert result.values[0].temporal_scope == expected
    drafts = observations_to_evidence(
        _analysis_evidence(
            _tool_output(result, chat_session_id="chat", max_output_tokens=2000)
        ),
        source_revision="calculation",
    )
    assert drafts[0].quantity.temporal_scope == expected


@pytest.mark.asyncio
async def test_published_analysis_example_executes_without_parameter_repairs(runtime):
    from vestry.orchestrator.tools.analysis_workspace import make_analysis_tool_defs

    tool, _ = make_analysis_tool_defs(runtime)
    example, _ = json.JSONDecoder().raw_decode(
        tool.render_description().split("actual tool refs): ", 1)[1]
    )
    prepared = await _prepare_analysis_exec(example, _calculation_context())
    result = await runtime.analysis_exec(prepared.handler_arguments["request"])
    assert result.status == "succeeded", result.error_message
    assert len(result.values) == 1
    assert result.values[0].unit == "percent"
    assert Decimal(result.values[0].value) == Decimal("-17.773437500")
    assert {entry.name for entry in result.values[0].derivation.inputs} == {
        "v1",
        "v2",
    }
    assert {
        field["locator"]
        for binding in result.receipt.data_files
        for field in binding.metadata["quantity_evidence"]
    } == {"current", "previous"}


@pytest.mark.asyncio
async def test_recipe_references_respect_local_outputs_and_reject_unknown_evidence(
    runtime,
):
    from vestry.orchestrator.tool_contract import ToolInputRepairError

    context = _calculation_context()
    prepared = await _prepare_analysis_exec(
        {
            "values": [
                {"key": "difference", "expression": "v1-v2"},
                {
                    "key": "v2",
                    "kind": "simulation",
                    "value": "10",
                    "currency": "HKD",
                },
            ]
        },
        context,
    )
    result = await runtime.analysis_exec(prepared.handler_arguments["request"])
    assert result.status == "succeeded", result.error_message
    assert result.values[0].value == "32.10"
    assert result.values[0].kind == "simulation"
    assert set(result.receipt.input_paths) == {"v1"}
    with pytest.raises(ToolInputRepairError):
        await _prepare_analysis_exec(
            {
                "values": [
                    {
                        "key": "unavailable",
                        "expression": "v999 * 2",
                    },
                ]
            },
            context,
        )


@pytest.mark.asyncio
async def test_source_arithmetic_owns_precision_instead_of_output_display_metadata(
    runtime,
):
    result = await _execute_calculation(
        runtime,
        _calculation_context(),
        [
            {
                "key": "exact",
                "rounding": "ROUND_UP",
                "expression": "current / previous",
            },
            {
                "key": "rounded",
                "expression": "round(exact, 2)",
            },
        ],
    )
    assert result.status == "succeeded", result.error_message
    assert result.values[0].value == "0.822265625"
    assert result.values[0].precision is None
    assert result.values[0].rounding is None
    assert result.values[1].value == "0.82"
    assert result.values[0].derivation.precision == 28


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "duplicate_inputs",
    [
        ["v999"],
        [{"name": "unrelated", "evidence_ref": "v999"}],
        [
            {"name": "current", "locator": "value"},
            {"name": "previous", "locator": "value"},
        ],
    ],
)
@pytest.mark.parametrize("direct_results", [False, True])
async def test_named_formula_uses_actual_bound_variables_not_a_duplicate_input_list(
    runtime,
    duplicate_inputs,
    direct_results,
):
    context = _calculation_context()
    value = {
        "key": "difference",
        "expression": "current - previous",
        "inputs": duplicate_inputs,
    }
    if direct_results:
        prepared = await _prepare_analysis_exec(
            {
                "inputs": [
                    {"name": "current", "selection": "value", "evidence_ref": "v1"},
                    {"name": "previous", "selection": "value", "evidence_ref": "v2"},
                ],
                "values": [value],
            },
            context,
        )
        result = await runtime.analysis_exec(prepared.handler_arguments["request"])
    else:
        result = await _execute_calculation(runtime, context, value)
    assert result.status == "succeeded", result.error_message
    assert result.values[0].value == "-9.10"
    assert {ref.name for ref in result.values[0].derivation.inputs} == {
        "current",
        "previous",
    }


@pytest.mark.asyncio
async def test_direct_recipe_ignores_unused_ref_and_points_to_authored_unknown_ref(
    runtime,
):
    from vestry.orchestrator.tool_contract import ToolInputRepairError

    context = _calculation_context()
    prepared = await _prepare_analysis_exec(
        {
            "values": [
                {
                    "key": "difference",
                    "expression": "v1 - v2",
                    "inputs": ["v999"],
                }
            ],
        },
        context,
    )
    result = await runtime.analysis_exec(prepared.handler_arguments["request"])
    assert result.status == "succeeded", result.error_message
    assert result.values[0].value == "-9.10"
    assert set(prepared.handler_arguments["request"].input_paths) == {"v1", "v2"}

    with pytest.raises(ToolInputRepairError) as error:
        await _prepare_analysis_exec(
            {
                "values": [{"key": "difference", "expression": "v1 - v999"}],
            },
            context,
        )
    assert error.value.details["validation_path"] == "$.values[0].expression"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["monthly-expense", "a.b"])
async def test_analysis_names_have_one_expression_grammar(runtime, name):
    from jsonschema import Draft202012Validator

    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.orchestrator.tools.analysis_workspace import make_analysis_tool_defs

    arguments = {
        "inputs": [{"name": name, "selection": "value", "evidence_ref": "v1"}],
        "values": [{"key": "difference", "expression": "x0 * 2", "inputs": [name]}],
    }
    schema = make_analysis_tool_defs(runtime)[0].input_schema
    assert list(Draft202012Validator(schema).iter_errors(arguments))
    with pytest.raises(ToolInputRepairError, match="expression identifiers"):
        await _prepare_analysis_exec(arguments, _calculation_context())
    output_key = {"values": [{"key": name, "expression": "v1 * 2"}]}
    assert list(Draft202012Validator(schema).iter_errors(output_key))
    # A program's result file uses the same grammar even without the tool schema.
    result = await _execute_calculation(
        runtime, _calculation_context(), {"key": name, "expression": "current * 2"}
    )
    assert result.status == "failed"
    assert "expression identifiers" in result.error_message


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["monthly_expense", "class", "增收"])
async def test_named_direct_recipe_accepts_the_formula_lexer_identifiers(runtime, name):
    from jsonschema import Draft202012Validator

    from vestry.orchestrator.tools.analysis_workspace import make_analysis_tool_defs

    arguments = {
        "inputs": [{"name": name, "selection": "value", "evidence_ref": "v1"}],
        "values": [
            {"key": "差额", "expression": f"{name} - v2"},
            {"key": "doubled", "expression": "差额 * 2"},
        ],
    }
    schema = make_analysis_tool_defs(runtime)[0].input_schema
    Draft202012Validator(schema).validate(arguments)
    prepared = await _prepare_analysis_exec(arguments, _calculation_context())
    result = await runtime.analysis_exec(prepared.handler_arguments["request"])
    assert result.status == "succeeded", result.error_message
    assert [value.value for value in result.values] == ["-9.10", "-18.20"]
    assert {ref.name for ref in result.values[0].derivation.inputs} == {name, "v2"}


@pytest.mark.asyncio
async def test_named_formula_keeps_function_names_and_decimal_literals(runtime):
    result = await _execute_calculation(
        runtime,
        _calculation_context(),
        [
            {"key": "round", "expression": "current + previous"},
            {
                "key": "scaled",
                "expression": "round(round * 1.000000000000000000000000001, 25)",
            },
        ],
    )
    assert result.status == "succeeded", result.error_message
    assert result.values[1].value == "93.30"
    assert result.values[1].derivation.expression == (
        "round((round(x0 * 1.000000000000000000000000001, 25)), 2)"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["raise", "class", "增收"])
async def test_formula_names_are_bound_before_host_language_parsing(runtime, name):
    result = await _execute_calculation(
        runtime,
        _calculation_context(),
        [
            {
                "key": "combined",
                "expression": f"round(({name} + previous), 2)",
            },
            {"key": name, "expression": "current * 0.5"},
        ],
    )
    assert result.status == "succeeded", result.error_message
    assert [value.value for value in result.values] == ["72.25", "21.050"]
    assert result.values[0].derivation.inputs[0].name == name


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "literal",
    [
        "1.234567890123456789012345678e-7",
        "123456789012345678901",
        "true",
        "1e999999999",
    ],
)
async def test_numeric_result_ingestion_is_lossless_and_never_coerces_booleans(
    runtime, literal
):
    payload = (
        '{"values":[{"key":"assumption","kind":"simulation",'
        '"scenario_id":"numeric-json","unit":"scalar","value":' + literal + "}]}"
    )
    prepared = await _prepare_analysis_exec(
        {"cmd": "cat > \"$VESTRY_RESULTS_PATH\" <<'JSON'\n" + payload + "\nJSON"},
        _calculation_context(),
    )
    result = await runtime.analysis_exec(prepared.handler_arguments["request"])
    if literal == "true":
        assert result.status == "succeeded" and result.value_errors
        assert not result.values
    elif literal == "1e999999999":
        assert result.error_code == "analysis_resource_limit"
        assert not result.values
    else:
        assert result.status == "succeeded", result.error_message
        assert result.values[0].value == format(Decimal(literal), "f")
        restored = type(result).model_validate_json(result.model_dump_json())
        assert restored.receipt == result.receipt


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name_references",
    [
        False,
        True,
        "expression",
        "expression_with_inputs",
        "expression_empty_inputs",
        "expression_with_scalar_locators",
    ],
)
async def test_calculation_batch_keeps_forward_dependencies_and_scope(
    runtime, name_references
):
    from vestry.attribution.tool_evidence import observations_to_evidence
    from vestry.orchestrator.tools.analysis_workspace import (
        _analysis_evidence,
        _tool_output,
    )

    context = _calculation_context()
    difference = {
        "key": "difference",
        "expression": "x0-x1",
        "inputs": [{"name": "current"}, {"name": "mean"}],
    }
    mean = {**_mean_recipe(), "currency": "HKD", "unit": "HKD"}
    if name_references in {
        "expression",
        "expression_with_inputs",
        "expression_empty_inputs",
        "expression_with_scalar_locators",
    }:
        difference["expression"] = "current - mean"
        mean["expression"] = "(current + previous) / 2"
        if name_references == "expression":
            difference.pop("inputs")
            mean.pop("inputs")
        if name_references == "expression_empty_inputs":
            difference["inputs"] = []
            mean["inputs"] = []
        if name_references == "expression_with_scalar_locators":
            difference["inputs"] = [{"name": "current", "locator": "value"}]
            mean["inputs"] = [
                {"name": "current", "locator": "value"},
                {"name": "previous", "locator": "value"},
            ]
    elif name_references:
        for value in (difference, mean):
            value["inputs"] = [item["name"] for item in value["inputs"]]
    result = await _execute_calculation(runtime, context, [difference, mean])
    assert result.status == "succeeded", result.error_message
    assert [v.value for v in result.values] == ["-4.55", "46.65"]
    assert all(v.currency == "HKD" and v.unit is None for v in result.values)
    observations = _analysis_evidence(
        _tool_output(result, chat_session_id="chat", max_output_tokens=2000)
    )
    handles = context.attribution_run.ingest_tool_result(
        call_id="calculation",
        tool_name="analysis_exec",
        drafts=observations_to_evidence(observations, source_revision="calc"),
    )
    formulas = context.attribution_run.freeze().formulas
    difference_formula = next(
        f for f in formulas if f.output_evidence_id == handles[0].evidence_id
    )
    assert handles[1].evidence_id in difference_formula.input_evidence_ids
    assert all(
        o.metadata["scope_payload"]["ledger_id"] == "ledger" for o in observations
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("cycle", [True, False])
async def test_local_dependency_cannot_use_cycle_or_unproved_observation(
    runtime, cycle
):
    values = [
        {
            "key": "mean",
            "expression": "x0",
            "inputs": [{"name": "other"}],
        }
    ]
    if cycle:
        values.append(
            {
                "key": "other",
                "expression": "x0",
                "inputs": [{"name": "mean"}],
            }
        )
    else:
        values.append(
            {
                "key": "other",
                "kind": "observation",
                "value": "46.65",
                "currency": "HKD",
                "measure": "cash_flow_amount",
            }
        )
    result = await _execute_calculation(runtime, _calculation_context(), values)
    if cycle:
        assert result.status == "succeeded"
        assert "cycle" in "\n".join(result.value_errors)
        assert not result.values
    else:
        assert result.status == "succeeded"
        assert not result.value_errors
        assert [(v.key, v.kind) for v in result.values] == [
            ("mean", "derived"),
            ("other", "observation"),
        ]


@pytest.mark.asyncio
@pytest.mark.parametrize("named_expression", [False, True])
@pytest.mark.parametrize(
    "parameter_metadata",
    [True, False, "currency_unit", "literal_expression", "constant_expression"],
)
async def test_simulation_premise_remains_explicit_through_source_calculations(
    runtime, named_expression, parameter_metadata
):
    from vestry.attribution.tool_evidence import observations_to_evidence
    from vestry.orchestrator.tools.analysis_workspace import (
        _analysis_evidence,
        _tool_output,
    )

    context = _calculation_context()
    values = [
        {
            "key": "gap",
            "expression": "x0-x1",
            "inputs": ["current", "ceiling"],
        },
        {
            "key": "ceiling",
            "expression": "x0*0.85",
            "inputs": ["income"],
        },
        {
            "key": "income",
            "kind": "simulation",
            "value": "40",
            "currency": "HKD",
            "measure": "cash_flow_amount",
            "scenario_id": "future-income",
        },
    ]
    if named_expression:
        values[0].update({"expression": "current - ceiling"})
        values[1].update({"expression": "income * 0.85"})
    if not parameter_metadata:
        values[2]["value"] = 40
        values[2].pop("measure")
    if parameter_metadata == "currency_unit":
        values[2]["unit"] = values[2].pop("currency")
        values[2].pop("measure")
    if parameter_metadata == "literal_expression":
        values[2]["expression"] = values[2].pop("value")
        values[2].pop("kind")
    if parameter_metadata == "constant_expression":
        values[2].pop("value")
        values[2]["expression"] = "100 - 60"
    result = await _execute_calculation(runtime, context, values)
    assert result.status == "succeeded", result.error_message
    assert [v.value for v in result.values] == ["8.10", "34.00", "40"]
    assert all(
        v.kind == "simulation" and v.scenario_id == "future-income"
        for v in result.values
    )
    restored = type(result).model_validate_json(result.model_dump_json())
    assert restored.receipt == result.receipt
    observations = _analysis_evidence(
        _tool_output(restored, chat_session_id="chat", max_output_tokens=2000)
    )
    assert observations[2].semantic_role == "formula_constant"
    assert observations[2].source_authority == "parametric_unattributed"
    handles = context.attribution_run.ingest_tool_result(
        call_id="scenario",
        tool_name="analysis_exec",
        drafts=observations_to_evidence(observations, source_revision="scenario"),
    )
    graph = context.attribution_run.freeze()
    assert len(graph.formulas) == 2
    assert any(handles[2].evidence_id in f.input_evidence_ids for f in graph.formulas)
    assert observations[0].metadata["scope_payload"]["ledger_id"] == "ledger"


@pytest.mark.asyncio
@pytest.mark.parametrize("assumption_period", [None, "month"])
async def test_monthly_scenario_preserves_period_through_tool_projection(
    runtime, assumption_period
):
    from vestry.attribution.references import ModelEvidenceReferenceIndex
    from vestry.attribution.tool_evidence import observations_to_evidence
    from vestry.orchestrator.tools.analysis_workspace import (
        _analysis_evidence,
        _model_projection,
        _tool_output,
    )

    context = _calculation_context(per_unit="month")
    result = await _execute_calculation(
        runtime,
        context,
        [
            {
                "key": "extra",
                "kind": "simulation",
                "scenario_id": "extra-income",
                "value": 20,
                "unit": "HKD",
                "per_unit": assumption_period,
            },
            {"key": "income", "expression": "current + extra"},
        ],
    )
    if assumption_period is None:
        assert result.status == "succeeded"
        assert "month" in "\n".join(result.value_errors)
        assert [v.key for v in result.values] == ["extra", "income"]
        assert result.values[0].kind == "simulation"
        return
    assert result.status == "succeeded", result.error_message
    assert result.values[1].value == "62.10"
    output = _tool_output(result, chat_session_id="chat", max_output_tokens=2000)
    handles = context.attribution_run.ingest_tool_result(
        call_id="monthly-scenario",
        tool_name="analysis_exec",
        drafts=observations_to_evidence(
            _analysis_evidence(output), source_revision="scenario"
        ),
    )
    snapshot = context.attribution_run.freeze()
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    by_id = {item.evidence_id: item for item in snapshot.evidence}
    output["evidence"] = [
        {
            "model_ref": refs.reference_for_evidence_id(handle.evidence_id),
            "item": by_id[handle.evidence_id].model_dump(mode="json"),
        }
        for handle in handles
    ]
    projected = _model_projection(output)
    assert all(value["per_unit"] == "month" for value in projected["values"])
    assert [value["key"] for value in projected["values"]] == ["extra", "income"]
    # The original call owns the recipe; the receipt/graph own provenance.
    # Model output carries the result once, without a second operand catalogue.
    assert all("calculation" not in value for value in projected["values"])
    assert len(snapshot.formulas) == 1
    assert set(snapshot.formulas[0].input_evidence_ids) == {
        snapshot.evidence[0].evidence_id,
        handles[0].evidence_id,
    }
    assert "formula_value" not in json.dumps(projected)
    binding = next(
        file
        for file in result.receipt.data_files
        if file.relative_path == result.receipt.input_paths["current"]
    )
    assert (
        binding.metadata["quantity_evidence"][0]["quantity"]["decimal_value"] == "42.10"
    )


@pytest.mark.asyncio
async def test_authored_output_unit_cannot_relabel_source_arithmetic(runtime):
    result = await _execute_calculation(
        runtime,
        _calculation_context(),
        {
            "key": "rate",
            "unit": "percent",
            "expression": "current * 100",
        },
    )
    assert result.status == "succeeded"
    assert result.values[0].currency == "HKD"
    assert result.values[0].unit is None
    assert Decimal(result.values[0].value) == Decimal("4210")

    corrected = await _execute_calculation(
        runtime,
        _calculation_context(),
        {"key": "amount", "currency": "HKD", "expression": "current * 100"},
    )
    assert corrected.status == "succeeded", corrected.error_message
    assert corrected.values[0].currency == "HKD"
    assert corrected.values[0].unit is None
    assert corrected.values[0].value == "4210.00"
    assert corrected.receipt is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("operand_style", ["refs", "keys", "restored_keys"])
async def test_rounded_model_values_rebind_exact_receipted_operands(
    runtime, operand_style
):
    from vestry.analysis_runtime import AnalysisValue, analysis_published_output_sha256
    from vestry.attribution.source_snapshot import ToolResultProofPersistenceResult
    from vestry.orchestrator.tool_result_store import project_tool_model_output
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.orchestrator.tools.analysis_workspace import make_analysis_tool_defs

    # Historical operands remain precise. Published money is quantized once,
    # and subsequent calculations reuse those receipted monetary amounts.
    required_cut = "5757.906280050194333333333333"
    subscription_cut = "2083.532104988814500"
    expected = Decimal("3674.38")
    context = _calculation_context(required_cut, subscription_cut, per_unit="month")
    snapshots = list(await context.source_snapshot_resolver(()))

    async def persist(snapshot):
        snapshots.append(snapshot)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    async def resolve(refs):
        requested = {(ref.run_id, ref.call_id) for ref in refs}
        return tuple(
            snapshot
            for snapshot in snapshots
            if (snapshot.run_id, snapshot.call_id) in requested
        )

    definitions = make_analysis_tool_defs(runtime)
    run = context.attribution_run
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={tool.name: tool.handler for tool in definitions},
        tool_defs=definitions,
        attribution_run=run,
        intent_user_id="user",
        source_snapshot_sink=persist,
        source_snapshot_resolver=resolve,
        snapshot_user_id="user",
        snapshot_ledger_id="ledger",
    )
    first = await handlers["analysis_exec"](
        {
            "inputs": ["v1", "v2"],
            "values": [
                {"key": "required_cut", "expression": "v1 * 1"},
                {"key": "subscription_cut", "expression": "v2 * 1"},
            ],
        },
        call_id="precise-amounts",
    )
    assert first.succeeded, first.public_payload()
    first_output = first.public_payload()
    projected = project_tool_model_output(first_output, definitions[0])
    model_values = projected["values"]
    refs = [value["evidence_ref"] for value in model_values]
    assert [value["value_marker"] for value in model_values] == [
        value_anchor(refs[0], "5,757.91 HKD/month"),
        value_anchor(refs[1], "2,083.53 HKD/month"),
    ]
    assert all("display_value" not in value for value in model_values)
    assert all("value" not in value for value in model_values)
    assert "formula_value" not in json.dumps(projected)
    assert "decimal_value" not in json.dumps(projected)
    assert [value["value"] for value in first_output["values"]] == [
        "5757.91",
        "2083.53",
    ]
    assert {
        field["quantity"]["decimal_value"]
        for file in first_output["receipt"]["data_files"]
        for field in file["metadata"]["quantity_evidence"]
    } == {
        required_cut,
        subscription_cut,
    }

    if operand_style == "restored_keys":
        run = AttributionRun.from_snapshot(run.freeze())
        handlers = build_runtime_tool_handlers(
            custom_tool_handlers={tool.name: tool.handler for tool in definitions},
            tool_defs=definitions,
            attribution_run=run,
            intent_user_id="user",
            source_snapshot_sink=persist,
            source_snapshot_resolver=resolve,
            snapshot_user_id="user",
            snapshot_ledger_id="ledger",
        )
    expression = (
        f"{refs[0]} - {refs[1]}"
        if operand_style == "refs"
        else "required_cut - subscription_cut"
    )
    second = await handlers["analysis_exec"](
        {
            "values": [
                {"key": "remaining_cut", "expression": expression},
            ],
        },
        call_id="remaining-cut",
    )
    assert second.succeeded, second.public_payload()
    second_output = second.public_payload()
    value = AnalysisValue.model_validate_json(json.dumps(second_output["values"][0]))
    assert Decimal(value.value) == expected
    receipt = second_output["receipt"]
    assert receipt["published_output_sha256"] == analysis_published_output_sha256(
        values=(value,), artifacts=()
    )
    assert {
        field["quantity"]["decimal_value"]
        for file in receipt["data_files"]
        for field in file["metadata"]["quantity_evidence"]
    } == {required_cut, subscription_cut, "5757.91", "2083.53"}
    projected_second = project_tool_model_output(second_output, definitions[0])
    final_value = projected_second["values"][0]
    assert final_value["value_marker"] == value_anchor(
        final_value["evidence_ref"], "3,674.38 HKD/month"
    )
    assert "display_value" not in final_value
    assert Decimal("5757.91") - Decimal("2083.53") == Decimal("3674.38")
    graph = run.freeze()
    assert graph.evidence[-1].quantity.decimal_value == expected
    assert len(graph.formulas) == 3

    if operand_style == "keys":
        reused = await handlers["analysis_exec"](
            {"values": [{"key": "required_cut", "expression": "v1 * 2"}]},
            call_id="other-scenario",
        )
        assert reused.succeeded
        ambiguous = await handlers["analysis_exec"](
            {
                "values": [
                    {"key": "valid", "expression": f"{refs[0]} - {refs[1]}"},
                    {
                        "key": "ambiguous",
                        "expression": "required_cut - subscription_cut",
                    },
                ]
            },
            call_id="ambiguous-name",
        )
        assert ambiguous.succeeded
        assert [v["key"] for v in ambiguous.public_payload()["values"]] == ["valid"]
        assert ambiguous.public_payload()["value_errors"]
        shadowed = await handlers["analysis_exec"](
            {
                "values": [
                    {"key": "required_cut", "expression": "v1 * 1"},
                    {
                        "key": "local_remaining",
                        "expression": "required_cut - subscription_cut",
                    },
                ]
            },
            call_id="local-name",
        )
        assert shadowed.succeeded and not shadowed.public_payload().get("value_errors")
        assert Decimal(shadowed.public_payload()["values"][1]["value"]) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("unit", ["scalar", "1", "ratio"])
async def test_subscription_target_multiple_keeps_canonical_dimensionless_ratio(
    runtime, unit
):
    result = await _execute_calculation(
        runtime,
        _calculation_context(amount="1000", previous="107", per_unit="month"),
        {
            "key": "target_multiple",
            "unit": unit,
            "expression": "current / previous",
        },
    )
    assert result.status == "succeeded", result.error_message
    assert not result.value_errors
    assert Decimal(result.values[0].value) == Decimal("1000") / Decimal("107")
    assert result.values[0].unit == "ratio"
    assert result.values[0].currency is None
    assert result.values[0].per_unit is None
    assert result.receipt is not None


@pytest.mark.asyncio
async def test_source_ratio_clears_redundant_currency_declaration(runtime):
    result = await _execute_calculation(
        runtime,
        _calculation_context(),
        {
            "key": "share",
            "currency": "HKD",
            "unit": "percent",
            "expression": "current / previous * 100",
        },
    )
    assert result.status == "succeeded", result.error_message
    assert result.values[0].currency is None
    assert result.values[0].unit == "percent"
    assert result.values[0].per_unit is None
    assert result.receipt is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("unit", ["HKD/month", "HKD/月"])
async def test_explicit_compound_unit_has_the_same_quantity_contract(runtime, unit):
    result = await _execute_calculation(
        runtime,
        _calculation_context(per_unit="month"),
        {
            "key": "net",
            "unit": unit,
            "expression": "current - previous",
        },
    )
    assert result.status == "succeeded", result.error_message
    assert result.values[0].value == "-9.10"
    assert result.values[0].currency == "HKD"
    assert result.values[0].per_unit == "month"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("declaration", "expected_period"),
    [({"unit": "HKD"}, None), ({"currency": "HKD"}, "month"), ({}, "month")],
)
async def test_declared_total_retains_its_time_contract(
    runtime, declaration, expected_period
):
    result = await _execute_calculation(
        runtime,
        _calculation_context(per_unit="month"),
        {"key": "cash", "expression": "(current - previous) * 12", **declaration},
    )
    assert result.status == "succeeded", result.error_message
    assert not result.value_errors
    assert result.values[0].value == "-109.20"
    assert result.values[0].currency == "HKD"
    assert result.values[0].per_unit == expected_period
    assert result.receipt is not None


@pytest.mark.asyncio
async def test_annual_output_requires_the_actual_calendar_conversion(runtime):
    recipe = {"key": "net", "unit": "HKD/year", "expression": "current - previous"}
    rejected = await _execute_calculation(
        runtime, _calculation_context(per_unit="month"), recipe
    )
    assert rejected.status == "succeeded"
    assert rejected.values[0].currency == "HKD"
    assert rejected.values[0].per_unit == "month"
    assert Decimal(rejected.values[0].value) == Decimal("-9.10")

    recipe["expression"] = "(current - previous) * 12"
    converted = await _execute_calculation(
        runtime, _calculation_context(per_unit="month"), recipe
    )
    assert converted.status == "succeeded", converted.error_message
    assert converted.values[0].value == "-109.20"
    assert converted.values[0].currency == "HKD"
    assert converted.values[0].per_unit == "year"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("amount", "expected"), [("42.10", "46.65"), ("42.11", "46.66")]
)
async def test_source_calculation_survives_native_execution_receipt_and_graph(
    runtime, amount, expected
):
    from vestry.attribution.anchors import value_anchor
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.tool_evidence import observations_to_evidence
    from vestry.attribution.validation import validate_attribution
    from vestry.orchestrator.tools.analysis_workspace import (
        _analysis_evidence,
        _tool_output,
    )

    context = _calculation_context(amount)
    result = await _execute_calculation(runtime, context, _mean_recipe())
    assert result.status == "succeeded", result.error_message
    assert result.values[0].value == expected
    assert result.values[0].currency == "HKD"
    assert result.values[0].measure == "cash_flow_amount"
    restored = type(result).model_validate_json(result.model_dump_json())
    assert restored.receipt == result.receipt
    assert set(restored.receipt.input_paths) == {"current", "previous"}
    output = _tool_output(restored, chat_session_id="chat", max_output_tokens=2000)
    observations = _analysis_evidence(output)
    handles = context.attribution_run.ingest_tool_result(
        call_id="calculation",
        tool_name="analysis_exec",
        drafts=observations_to_evidence(observations, source_revision="calculation"),
    )
    graph = context.attribution_run.freeze()
    formula = graph.formulas[0]
    assert set(formula.input_evidence_ids) == {
        item.evidence_id for item in graph.evidence[:2]
    }
    assert graph.evidence[-1].kind == "calculation"
    assert graph.evidence[-1].metadata["scope_payload"]["ledger_id"] == "ledger"
    answer = AnswerAttributor.compile(
        raw_markdown="| Metric | Amount |\n| --- | --- |\n| Mean | "
        + value_anchor(handles[0].alias, handles[0].display_value)
        + " |",
        evidence=graph,
    )
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    assert report.is_valid, report.issues
    assert report.checked_formula_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("supply_inputs", [True, False])
async def test_reading_or_omitting_inputs_preserves_existing_financial_output(
    runtime, supply_inputs
):
    result = await _execute_calculation(
        runtime,
        _calculation_context(),
        {
            "key": "mean",
            "value": "46.65",
            "currency": "HKD",
            "measure": "cash_flow_amount",
        },
        supply_inputs=supply_inputs,
    )
    assert result.status == "succeeded"
    assert result.values[0].value == "46.65"
    assert result.values[0].derivation is None
    assert result.receipt is not None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("defect", "message"),
    [
        ("constant_expression", "no source references"),
        ("missing_input", "is not bound"),
        ("wrong_locator", "must identify one numeric source field"),
        ("duplicate_input", "repeat a source field"),
        ("zero_divisor", "arithmetic failed"),
    ],
)
async def test_source_calculation_rejects_false_proofs_before_publication(
    runtime, defect, message
):
    value = _mean_recipe()
    if defect == "constant_expression":
        value["expression"] = "46.65"
    elif defect == "missing_input":
        value["inputs"][0]["name"] = "other"
    elif defect == "wrong_locator":
        value["inputs"][0]["locator"] = "previous"
    elif defect == "duplicate_input":
        value["inputs"][1]["name"] = "current"
    else:
        value["expression"] = "x0/(x1-x1)"
    result = await _execute_calculation(runtime, _calculation_context(), value)
    assert result.status == "succeeded", result
    if defect == "constant_expression":
        assert result.values[0].value == "46.65"
        assert result.values[0].kind == "simulation"
        assert result.values[0].derivation is None
    else:
        assert message in "\n".join(result.value_errors)
        assert not result.values
    assert result.receipt is not None


@pytest.mark.asyncio
async def test_formula_result_replaces_a_wrong_handwritten_output(runtime):
    value = _mean_recipe()
    value["value"] = "999999.99"
    value["currency"] = "HKD"
    result = await _execute_calculation(runtime, _calculation_context(), value)
    assert result.status == "succeeded", result.error_message
    assert result.values[0].value == "46.65"
    assert result.values[0].currency == "HKD"
    assert result.values[0].derivation is not None
    restored = runtime.store.terminal_result(result.workspace_id, result.execution_id)
    assert restored.values[0].value == "46.65"
    assert restored.values[0].currency == "HKD"
    assert restored.receipt == result.receipt


@pytest.mark.asyncio
async def test_rejected_values_preserve_independent_outputs_and_forward_proof(runtime):
    context = _calculation_context()
    values = [
        {"key": "valid_forward", "expression": "good - current"},
        {"key": "dependent", "expression": "bad_currency + current"},
        {"key": "foreign", "kind": "simulation", "value": "10", "currency": "USD"},
        {"key": "bad_currency", "expression": "current + foreign"},
        {"key": "divide_zero", "expression": "current / (previous - previous)"},
        {"key": "loop_a", "expression": "loop_b"},
        {"key": "loop_b", "expression": "loop_a"},
        {"key": "good", "expression": "current + previous"},
    ]
    partial = await _execute_calculation(runtime, context, values)
    assert partial.status == "succeeded", partial.error_message
    assert partial.error_code is None
    diagnostics = "\n".join(partial.value_errors)
    for name in ("bad_currency", "divide_zero", "loop_a", "loop_b"):
        assert name in diagnostics
    assert diagnostics.count("additive operands have different identities") == 2
    assert "value 'dependent'" in diagnostics
    assert "arithmetic failed" in diagnostics
    assert "cycle at 'bad_currency'" not in diagnostics
    assert "cycle at 'dependent'" not in diagnostics
    assert [(v.key, Decimal(v.value)) for v in partial.values] == [
        ("valid_forward", Decimal("51.2")),
        ("dependent", Decimal("94.2")),
        ("foreign", Decimal("10")),
        ("bad_currency", Decimal("52.1")),
        ("good", Decimal("93.3")),
    ]
    assert partial.receipt is not None
    restored = runtime.store.terminal_result(partial.workspace_id, partial.execution_id)
    assert restored == partial
    from vestry.attribution.tool_evidence import observations_to_evidence
    from vestry.orchestrator.tools.analysis_workspace import (
        _analysis_evidence,
        _model_projection,
        _tool_output,
    )

    output = _tool_output(restored, chat_session_id="chat", max_output_tokens=2000)
    assert _model_projection(output)["value_errors"] == list(partial.value_errors)
    handles = context.attribution_run.ingest_tool_result(
        call_id="partial",
        tool_name="analysis_exec",
        drafts=observations_to_evidence(
            _analysis_evidence(output), source_revision="partial"
        ),
    )
    formula = next(
        f
        for f in context.attribution_run.freeze().formulas
        if f.output_evidence_id == handles[0].evidence_id
    )
    assert handles[4].evidence_id in formula.input_evidence_ids

    repaired = await _execute_calculation(
        runtime,
        context,
        [
            {"key": "dependent", "expression": "good - current"},
            {"key": "good", "expression": "current + previous"},
        ],
    )
    assert repaired.status == "succeeded", repaired.error_message
    assert [Decimal(v.value) for v in repaired.values] == [
        Decimal("51.2"),
        Decimal("93.3"),
    ]
    assert repaired.receipt is not None


@pytest.mark.asyncio
async def test_large_batch_diagnostics_preserve_computed_results(runtime):
    values = [
        {"key": f"wrong_quantity_{index}", "expression": "current + previous / current"}
        for index in range(180)
    ]
    result = await _execute_calculation(runtime, _calculation_context(), values)
    assert result.status == "succeeded"
    assert result.error_code is None
    diagnostics = "\n".join(result.value_errors)
    assert len(diagnostics) > 32_768
    assert all(f"wrong_quantity_{index}" in diagnostics for index in range(180))
    assert len(result.values) == 180 and result.receipt is not None
    restored = runtime.store.terminal_result(result.workspace_id, result.execution_id)
    assert restored == result


@pytest.fixture
async def runtime(tmp_path):
    service = AnalysisWorkspaceService(
        tmp_path / "runtime",
        execution_policy=AnalysisExecutionPolicy(),
        database_environment=lambda: {},
    )
    await service.initialize(resolve_native_analysis_sandbox())
    try:
        yield service
    finally:
        await service.aclose()


def request(program, **kwargs):
    return AnalysisExecRequest(
        workspace_scope=AnalysisWorkspaceScope.create(
            workspace_id="authoring",
            session_scope_id="session",
            ledger_scope_id="ledger",
        ),
        command="python3 -c " + shlex.quote(program),
        **kwargs,
    )


@pytest.mark.asyncio
async def test_named_inputs_read_exact_data_without_label_matching(runtime):
    files = tuple(
        AnalysisDataFile.from_json(
            source_id=f"source-{index}",
            relative_path=f"source-{index}.json",
            data={"data": value, "anchor": {"label": label}},
        )
        for index, (value, label) in enumerate(
            [("42.10", "Total Expense"), ("51.20", "Previous Total Expense")]
        )
    )
    result = await runtime.analysis_exec(
        request(
            "import json, os; from decimal import Decimal; "
            "paths=json.loads(os.environ['VESTRY_INPUTS_JSON']); "
            "values={k: Decimal(json.load(open(p))['data']) for k,p in paths.items()}; "
            "print(values['current'] - values['previous'])",
            data_files=files,
            input_paths={"current": "source-0.json", "previous": "source-1.json"},
        )
    )
    assert result.status == "succeeded", result.error_message
    assert result.stdout.text.strip() == "-9.10"
    assert len(result.receipt.data_files) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scope_relation", ["mixed_scopes", "scenario", "comparison", None]
)
async def test_unused_scope_declaration_cannot_fail_successful_arithmetic(
    runtime, scope_relation
):
    value = {
        "key": "share",
        "value": "12.24",
        "unit": "percent",
        "measure": "relocation_share",
        "calculation_method": "part / total * 100",
    }
    if scope_relation is not None:
        value["scope_relation"] = scope_relation
    result = await runtime.analysis_exec(
        request(
            "import json, os; "
            "json.dump("
            + repr({"values": [value]})
            + ", open(os.environ['VESTRY_RESULTS_PATH'], 'w'))"
        )
    )
    assert result.exit_code == 0
    assert result.status == "succeeded", result.error_message
    assert result.values[0].value == "12.24"


@pytest.mark.asyncio
async def test_share_unit_normalizes_redundant_currency_without_dropping_value(runtime):
    value = {
        "key": "share",
        "value": "12.24",
        "currency": "HKD",
        "unit": "percent",
        "measure": "relocation_share",
        "calculation_method": "part / total * 100",
        "scope_relation": "mixed_scopes",
    }
    result = await runtime.analysis_exec(
        request(
            "import json, os; "
            "json.dump("
            + repr({"values": [value]})
            + ", open(os.environ['VESTRY_RESULTS_PATH'], 'w'))"
        )
    )
    assert result.exit_code == 0
    assert result.status == "succeeded"
    assert result.values[0].value == "12.24"
    assert result.values[0].unit == "percent"
    assert result.values[0].currency is None


@pytest.mark.asyncio
async def test_noninteractive_command_receives_eof(runtime):
    result = await runtime.analysis_exec(
        request("import sys; print(repr(sys.stdin.read()))", yield_time_ms=1000)
    )
    assert result.status == "succeeded"
    assert result.stdout.text.strip() == "''"


@pytest.mark.asyncio
async def test_pty_has_controlling_terminal(runtime):
    result = await runtime.analysis_exec(
        request("import os; print(os.tcgetpgrp(0) == os.getpgrp())", tty=True)
    )
    assert result.status == "succeeded", result.stdout.text
    assert result.stdout.text.strip() == "True"


@pytest.mark.asyncio
@pytest.mark.parametrize("tty", [False, True])
async def test_ctrl_c_interrupts_both_process_modes(runtime, tty):
    running = await runtime.analysis_exec(
        request("import time; time.sleep(30)", tty=tty, yield_time_ms=250)
    )
    result = await runtime.analysis_write(
        AnalysisWriteRequest(
            session_scope_id="session",
            session_id=running.session_id,
            chars="\x03",
            yield_time_ms=1000,
        )
    )
    while not result.terminal:
        result = await runtime.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session", session_id=result.session_id
            )
        )
    assert result.exit_code == 130


@pytest.mark.asyncio
async def test_polling_does_not_erase_persisted_command_transcript(runtime):
    running = await runtime.analysis_exec(
        request(
            "print('before-yield', flush=True); "
            "input(); print('after-yield', flush=True)",
            tty=True,
            yield_time_ms=250,
        )
    )
    # Wait for the producer's first chunk, not a scheduling assumption that a
    # subprocess always starts within the first 250 ms on a busy desktop.
    async with asyncio.timeout(10):
        while "before-yield" not in running.stdout.text:
            assert running.status == "running"
            running = await runtime.analysis_write(
                AnalysisWriteRequest(
                    session_scope_id="session",
                    session_id=running.session_id,
                    yield_time_ms=5000,
                )
            )
    result = await runtime.analysis_write(
        AnalysisWriteRequest(
            session_scope_id="session",
            session_id=running.session_id,
            chars="\n",
        )
    )
    while not result.terminal:
        result = await runtime.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session", session_id=result.session_id
            )
        )
    stored = runtime.store.terminal_result(result.workspace_id, result.execution_id)
    assert "before-yield" in stored.stdout.text
    assert "after-yield" in stored.stdout.text
    assert "before-yield" not in result.stdout.text


@pytest.mark.asyncio
async def test_cancellation_during_output_validation_cannot_publish_success(
    runtime, monkeypatch
):
    entered, release = threading.Event(), threading.Event()
    original = runtime.store.read_structured_output

    def slow_validation(layout, **kwargs):
        entered.set()
        assert release.wait(3)
        return original(layout, **kwargs)

    monkeypatch.setattr(runtime.store, "read_structured_output", slow_validation)
    running = await runtime.analysis_exec(request("print('done')", yield_time_ms=250))
    assert await asyncio.to_thread(entered.wait, 1)
    stop = asyncio.create_task(
        runtime.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session",
                session_id=running.session_id,
                terminate=True,
            )
        )
    )
    await asyncio.sleep(0.05)
    release.set()
    result = await stop
    # A control call can deliver unread stdout before finalization commits.
    # Neither that snapshot nor the eventual cancellation may expose a receipt.
    while not result.terminal:
        assert result.receipt is None
        assert not result.values
        result = await runtime.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session", session_id=result.session_id
            )
        )
    assert result.status == "cancelled"
    assert result.receipt is None
    assert not result.values
    stored = runtime.store.terminal_result(result.workspace_id, result.execution_id)
    assert stored.status == "cancelled"


@pytest.mark.asyncio
async def test_late_cancellation_preserves_committed_completion(runtime, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    original = runtime.store.persist_terminal

    def slow_persistence(result):
        entered.set()
        assert release.wait(3)
        return original(result)

    monkeypatch.setattr(runtime.store, "persist_terminal", slow_persistence)
    running = await runtime.analysis_exec(request("print('done')", yield_time_ms=250))
    assert running.status == "running"
    assert await asyncio.to_thread(entered.wait, 1)
    stop = asyncio.create_task(
        runtime.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session",
                session_id=running.session_id,
                terminate=True,
            )
        )
    )
    await asyncio.sleep(0.05)
    release.set()
    result = await stop
    assert result.status == "succeeded"
    assert runtime.executions[result.session_id].forced_error is None


@pytest.mark.asyncio
async def test_stdin_requires_explicit_interactive_mode(runtime):
    running = await runtime.analysis_exec(
        request("import time; time.sleep(2)", yield_time_ms=250)
    )
    with pytest.raises(ProcessError, match="tty=true"):
        await runtime.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session",
                session_id=running.session_id,
                chars="hello",
            )
        )


@pytest.mark.asyncio
async def test_output_streams_share_budget_without_truncating_persisted_log(runtime):
    result = await runtime.analysis_exec(
        request(
            "import sys; print('a'*1000); print('b'*1000, file=sys.stderr)",
            max_output_tokens=100,
        )
    )
    retained_bytes = sum(
        s.total_bytes - s.omitted_bytes for s in (result.stdout, result.stderr)
    )
    assert retained_bytes == 400
    stored = runtime.store.terminal_result(result.workspace_id, result.execution_id)
    assert stored.stdout.text == "a" * 1000 + "\n"
    assert stored.stderr.text == "b" * 1000 + "\n"


@pytest.mark.asyncio
async def test_session_id_collision_cannot_overwrite_retained_result(
    runtime, monkeypatch
):
    candidates = iter([42, 42, 43])
    monkeypatch.setattr(
        "vestry.analysis_runtime.service.secrets.randbelow", lambda _: next(candidates)
    )
    first = await runtime.analysis_exec(request("print('first')"))
    second = await runtime.analysis_exec(request("print('second')"))
    assert first.session_id == 1042
    assert second.session_id == 1043
    assert (
        runtime.executions[first.session_id].result.execution_id == first.execution_id
    )


@pytest.mark.asyncio
async def test_finalize_failure_preserves_actual_exit_code_and_cause(
    runtime, monkeypatch
):
    def broken_fingerprint():
        raise RuntimeError("fingerprint failure")

    monkeypatch.setattr(
        "vestry.analysis_runtime.service._dependency_fingerprint", broken_fingerprint
    )
    result = await runtime.analysis_exec(request("print('finished')"))
    assert result.error_code == "analysis_runtime_finalize_failed"
    assert result.exit_code == 0
    assert "fingerprint failure" in result.error_message
    assert result.stdout.text.strip() == "finished"


@pytest.mark.parametrize("path", ["/etc/passwd", "../private.json", "missing.json"])
def test_named_input_cannot_escape_supplied_files(path):
    with pytest.raises(ValidationError, match="supplied data file"):
        request("pass", input_paths={"input": path})


def test_input_name_binding_changes_request_identity():
    data = AnalysisDataFile.from_json(
        source_id="source", relative_path="source.json", data=42
    )
    a = request("pass", data_files=(data,), input_paths={"current": "source.json"})
    b = request("pass", data_files=(data,), input_paths={"previous": "source.json"})
    assert analysis_request_hash(a) != analysis_request_hash(b)


@pytest.mark.asyncio
@pytest.mark.parametrize("selection", ["value", "record", "result"])
@pytest.mark.parametrize("alias_ref", ["v1", "v2"])
async def test_tool_preparation_to_native_execution_preserves_selection(
    runtime, selection, alias_ref
):
    payload = {"items": [{"transaction_id": "txn", "amount": "42.10", "fee": "1.00"}]}
    snapshot = ToolResultSnapshot.capture(
        interaction_id="origin",
        user_id="user",
        session_id="chat",
        run_id="origin",
        call_id="read",
        tool_name="ledger_read",
        arguments={},
        payload=payload,
    )
    run = AttributionRun.open(run_id="origin", session_id="chat")
    run.ingest_tool_result(
        call_id="read",
        tool_name="ledger_read",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label=field,
                display_value=f"HKD {amount}",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(amount),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator=f"items.0.{field}",
                metadata={
                    "calculation_method": "posted amount",
                    "execution_receipt": {"command": "audit-only-" * 10000},
                },
            )
            for field, amount in [("amount", "42.10"), ("fee", "1.00")]
        ],
    )

    async def resolve(_refs):
        return (snapshot,)

    context = ToolRuntimePreparationContext(
        attribution_run=run,
        evidence_resolver=EvidenceAuthoringResolver.from_snapshot(run.freeze()),
        invocation=SimpleNamespace(
            actor_id="user",
            user_id="user",
            session_id="chat",
            ledger_id="ledger",
            unlimited=False,
        ),
        source_snapshot_resolver=resolve,
    )
    command = "python3 -c " + shlex.quote(
        "import json, os; paths=json.loads(os.environ['VESTRY_INPUTS_JSON']); "
        "print(json.dumps(json.load(open(paths['expenses']))['data'], sort_keys=True))"
    )
    prepared = await _prepare_analysis_exec(
        {
            "cmd": command,
            "inputs": [
                {"name": "expenses", "selection": selection, "evidence_ref": "v1"},
                {"name": "alias", "selection": selection, "evidence_ref": alias_ref},
            ],
        },
        context,
    )
    result = await runtime.analysis_exec(prepared.handler_arguments["request"])
    assert result.status == "succeeded", result.error_message
    expected = {"value": "42.10", "record": payload["items"][0], "result": payload}[
        selection
    ]
    assert json.loads(result.stdout.text) == expected
    assert prepared.input_proof_refs == (snapshot.snapshot_id,)
    assert result.receipt.data_files[0].metadata["snapshot_id"] == snapshot.snapshot_id
    assert len(result.data_files) == (1 if alias_ref == "v1" else 2)
    # Full receipts stay in the host evidence graph, not every executable input.
    for data_file in prepared.handler_arguments["request"].data_files:
        assert data_file.byte_length < 2048
        assert data_file.metadata["evidence_ids"]
        assert json.loads(data_file.content())["anchor"]["metadata"] == {
            "calculation_method": "posted amount"
        }
        projected = json.loads(data_file.content())
        if selection != "value":
            assert set(projected["fields"]) == {"items.0.amount", "items.0.fee"}
            assert all(
                field["quantity"]["currency"] == "HKD"
                for field in projected["fields"].values()
            )
            assert all("ref" not in field for field in projected["fields"].values())
    assert (
        run.freeze()
        .evidence[0]
        .metadata["execution_receipt"]["command"]
        .startswith("audit-only-")
    )


@pytest.mark.asyncio
async def test_scenario_parameters_replay_through_the_canonical_source_proof(runtime):
    from vestry.attribution.anchors import value_anchor
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.orchestrator.tool_evidence_runtime import attach_tool_evidence
    from vestry.orchestrator.tools.analysis_workspace import (
        _tool_output,
        make_analysis_tool_defs,
    )

    context = _calculation_context()
    prepared = await _prepare_analysis_exec(
        {
            "values": [
                {
                    "key": "month",
                    "kind": "simulation",
                    "expression": "1",
                    "unit": "month",
                },
                {
                    "key": "income",
                    "kind": "simulation",
                    "expression": "100",
                    "currency": "HKD",
                    "per_unit": "month",
                },
                {"key": "amount", "expression": "income * month"},
                {
                    "key": "days",
                    "kind": "simulation",
                    "expression": "45",
                    "unit": "day",
                },
                {
                    "key": "scenario_months",
                    "kind": "simulation",
                    "expression": "days / 30",
                    "unit": "month",
                },
                {"key": "scenario_amount", "expression": "income * scenario_months"},
                {
                    "key": "inline_amount",
                    "kind": "simulation",
                    "unit": "HKD",
                    "expression": "income * days / 30",
                },
            ]
        },
        context,
    )
    result = await runtime.analysis_exec(prepared.handler_arguments["request"])
    assert result.status == "succeeded"
    by_key = {value.key: value for value in result.values}
    assert by_key["scenario_months"].unit == "month"
    assert Decimal(by_key["scenario_amount"].value) == Decimal("150")
    assert by_key["scenario_amount"].per_unit is None
    assert not result.value_errors
    assert Decimal(by_key["inline_amount"].value) == Decimal(
        by_key["scenario_amount"].value
    )
    assert by_key["inline_amount"].per_unit is None
    restored = runtime.store.terminal_result(result.workspace_id, result.execution_id)
    assert restored == result
    tool, _ = make_analysis_tool_defs(runtime)
    output = attach_tool_evidence(
        "analysis_exec",
        _tool_output(restored, chat_session_id="chat", max_output_tokens=2000),
        tool.evidence,
    )
    run = AttributionRun.open(run_id="calculation", session_id="chat")
    handles = run.ingest_tool_result(
        call_id="scenario",
        tool_name="analysis_exec",
        drafts=tuple(
            EvidenceDraft.model_validate_json(json.dumps(d)) for d in output["evidence"]
        ),
    )
    graph = run.freeze()
    assert all(
        e.metadata["analysis_value_kind"] == "simulation" for e in graph.evidence
    )
    assert all(
        e.source_authority == "parametric_unattributed" and e.confidence is None
        for e in graph.evidence[:2]
    )
    anchor = value_anchor(handles[2].alias, handles[2].display_value)
    scenario_anchor = value_anchor(handles[5].alias, handles[5].display_value)
    inline_anchor = value_anchor(handles[6].alias, handles[6].display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"Conditional income: {anchor}. 45-day scenario: {scenario_anchor}. "
            f"Same calculation inline: {inline_anchor}."
        ),
        evidence=graph,
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id="calculation",
        user_id="user",
        session_id="chat",
        run_id="calculation",
        call_id="scenario",
        tool_name="analysis_exec",
        arguments=prepared.snapshot_arguments,
        payload=output,
    )
    verified = verify_answer_snapshot(
        answer, interaction_id="calculation", source_snapshots=(snapshot,)
    )
    assert verified.status == "passed", verified
    assert verified.evidence[0].verified_confidence == 1.0
    # Matching arithmetic is not a substitute for the original parameter proof.
    corrupted = json.loads(json.dumps(output))
    corrupted["values"][0]["value"] = "12"
    tampered = ToolResultSnapshot.capture(
        interaction_id="calculation",
        user_id="user",
        session_id="chat",
        run_id="calculation",
        call_id="scenario",
        tool_name="analysis_exec",
        arguments=prepared.snapshot_arguments,
        payload=corrupted,
    )
    rejected = verify_answer_snapshot(
        answer, interaction_id="calculation", source_snapshots=(tampered,)
    )
    assert rejected.status == "failed"
    assert "FORMULA_INPUT_PROOF_FAILED" in rejected.evidence[0].reason_codes


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit_unit", [False, True])
async def test_user_target_identity_survives_receipt_and_later_monthly_calculation(
    runtime, explicit_unit
):
    from dataclasses import replace

    from vestry.attribution.anchors import value_anchor
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.source_snapshot import ToolResultProofPersistenceResult
    from vestry.attribution.tool_evidence import observations_to_evidence
    from vestry.attribution.validation import validate_attribution
    from vestry.orchestrator.tools.analysis_workspace import (
        _analysis_evidence,
        _tool_output,
    )
    from vestry.runtime.loop.source_evidence import (
        current_turn_evidence_sources,
        persist_and_ingest_current_turn_evidence,
    )

    context = _calculation_context(amount="1569.24", per_unit="month")
    run = context.attribution_run
    snapshots = list(await context.source_snapshot_resolver(()))

    async def persist(snapshot):
        snapshots.append(snapshot)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    await persist_and_ingest_current_turn_evidence(
        attribution_run=run,
        user_id="user",
        ledger_id="ledger",
        sources=current_turn_evidence_sources(
            query="每月省下 1000 HKD。",
            reporting_currency="HKD",
            ledger_id="ledger",
            automation_trigger_evidence=(),
        ),
        snapshot_sink=persist,
    )

    async def resolve(refs):
        wanted = {(ref.run_id, ref.call_id) for ref in refs}
        return tuple(s for s in snapshots if (s.run_id, s.call_id) in wanted)

    target = {"key": "target", "expression": "v3"}
    if explicit_unit:
        target["unit"] = "HKD/month"
    for call_id, values in (
        ("target", [target]),
        ("difference", [{"key": "above_target", "expression": "v1 - target"}]),
    ):
        context = replace(
            context,
            evidence_resolver=EvidenceAuthoringResolver.from_snapshot(run.freeze()),
            source_snapshot_resolver=resolve,
        )
        prepared = await _prepare_analysis_exec({"values": values}, context)
        result = await runtime.analysis_exec(prepared.handler_arguments["request"])
        assert result.status == "succeeded", result.error_message
        assert not result.value_errors
        restored = runtime.store.terminal_result(
            result.workspace_id, result.execution_id
        )
        output = _tool_output(restored, chat_session_id="chat", max_output_tokens=2000)
        observations = _analysis_evidence(output)
        if call_id == "target":
            assert observations[0].metadata["source_text_locator"]
        handles = run.ingest_tool_result(
            call_id=call_id,
            tool_name="analysis_exec",
            drafts=observations_to_evidence(observations, source_revision=call_id),
        )
        snapshots.append(
            ToolResultSnapshot.capture(
                interaction_id=run.run_id,
                user_id="user",
                session_id="chat",
                run_id=run.run_id,
                call_id=call_id,
                tool_name="analysis_exec",
                arguments=prepared.snapshot_arguments,
                payload=output,
            )
        )
    assert result.values[0].value == "569.24"
    assert result.values[0].per_unit == "month"
    answer = AnswerAttributor.compile(
        raw_markdown="Monthly savings above target: "
        + value_anchor(handles[0].alias, handles[0].display_value),
        evidence=run.freeze(),
    )
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    assert report.is_valid, report.issues
    assert report.checked_formula_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("conflicting", [False, True])
async def test_repeated_result_definition_does_not_discard_independent_calculations(
    runtime, conflicting
):
    value = {"key": "difference", "expression": "current - previous"}
    duplicate = {**value, "expression": "current + previous"} if conflicting else value
    result = await _execute_calculation(
        runtime,
        _calculation_context(),
        [value, duplicate, {"key": "half_difference", "expression": "difference / 2"}],
    )
    if conflicting:
        assert result.status == "failed"
        assert "keys must be unique" in result.error_message
    else:
        assert result.status == "succeeded", result.error_message
        assert not result.value_errors
        assert [(v.key, v.value) for v in result.values] == [
            ("difference", "-9.10"),
            ("half_difference", "-4.55"),
        ]
        from vestry.orchestrator.tools.analysis_workspace import (
            _analysis_evidence,
            _tool_output,
        )

        observations = _analysis_evidence(
            _tool_output(result, chat_session_id="chat", max_output_tokens=2000)
        )
        assert observations[1].derivation.inputs[0].locator == "values.0.value"


@pytest.mark.parametrize(
    "values, expected, unit",
    [
        (
            [
                {"key": "months", "kind": "simulation", "value": "2", "unit": "month"},
                {
                    "key": "convention",
                    "kind": "simulation",
                    "value": "30",
                    "unit": "day",
                    "per_unit": "month",
                },
                {"key": "days", "expression": "months * convention", "unit": "day"},
            ],
            "60",
            "day",
        ),
        (
            [
                {
                    "key": "apr",
                    "kind": "simulation",
                    "value": "6",
                    "unit": "percent",
                    "per_unit": "year",
                },
                {
                    "key": "principal",
                    "kind": "simulation",
                    "value": "30000",
                    "currency": "CNY",
                },
                {"key": "horizon", "kind": "simulation", "value": "1", "unit": "year"},
                {
                    "key": "interest",
                    "expression": "principal * apr / 100 * horizon",
                    "currency": "CNY",
                },
            ],
            "1800",
            "CNY",
        ),
    ],
)
@pytest.mark.asyncio
async def test_compound_rates_survive_publication_and_source_proof(
    runtime, values, expected, unit
):
    from vestry.attribution.anchors import value_anchor
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.orchestrator.tool_evidence_runtime import attach_tool_evidence
    from vestry.orchestrator.tools.analysis_workspace import (
        _tool_output,
        make_analysis_tool_defs,
    )

    context = _calculation_context()
    prepared = await _prepare_analysis_exec(
        {
            "values": [
                {
                    **{k: v for k, v in item.items() if k != "value"},
                    "expression": item.get("expression", item.get("value")),
                }
                for item in values
            ]
        },
        context,
    )
    result = await runtime.analysis_exec(prepared.handler_arguments["request"])
    assert result.status == "succeeded", result.error_message
    restored = runtime.store.terminal_result(result.workspace_id, result.execution_id)
    assert restored == result
    tool, _ = make_analysis_tool_defs(runtime)
    output = attach_tool_evidence(
        "analysis_exec",
        _tool_output(restored, chat_session_id="chat", max_output_tokens=2000),
        tool.evidence,
    )
    run = AttributionRun.open(run_id="calculation", session_id="chat")
    handles = run.ingest_tool_result(
        call_id="scenario",
        tool_name="analysis_exec",
        drafts=tuple(
            EvidenceDraft.model_validate_json(json.dumps(d)) for d in output["evidence"]
        ),
    )
    graph = run.freeze()
    assert all(
        e.metadata["analysis_value_kind"] == "simulation" for e in graph.evidence
    )
    assert all(
        e.source_authority == "parametric_unattributed" and e.confidence is None
        for e in graph.evidence[:2]
    )
    assert restored.values[-1].value == expected
    assert (restored.values[-1].currency or restored.values[-1].unit) == unit
    for value, handle, evidence in zip(values, handles, graph.evidence, strict=True):
        if value.get("per_unit"):
            assert "/" + value["per_unit"] in handle.display_value
            assert evidence.quantity.per_unit == value["per_unit"]
    anchor = value_anchor(handles[-1].alias, handles[-1].display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"Conditional result: {anchor}.",
        evidence=graph,
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id="calculation",
        user_id="user",
        session_id="chat",
        run_id="calculation",
        call_id="scenario",
        tool_name="analysis_exec",
        arguments=prepared.snapshot_arguments,
        payload=output,
    )
    verified = verify_answer_snapshot(
        answer, interaction_id="calculation", source_snapshots=(snapshot,)
    )
    assert verified.status == "passed", verified
    assert verified.evidence[0].verified_confidence == 1.0
    # Matching arithmetic is not a substitute for the original parameter proof.
    corrupted = json.loads(json.dumps(output))
    corrupted["values"][0]["value"] = "123456"
    tampered = ToolResultSnapshot.capture(
        interaction_id="calculation",
        user_id="user",
        session_id="chat",
        run_id="calculation",
        call_id="scenario",
        tool_name="analysis_exec",
        arguments=prepared.snapshot_arguments,
        payload=corrupted,
    )
    rejected = verify_answer_snapshot(
        answer, interaction_id="calculation", source_snapshots=(tampered,)
    )
    assert rejected.status == "failed"
    assert "FORMULA_INPUT_PROOF_FAILED" in rejected.evidence[0].reason_codes


@pytest.mark.parametrize(
    "current,previous,minimum,maximum,spread",
    [
        ("17000", "24000", "17000", "24000", "7000"),
        ("25000", "24000", "24000", "25000", "1000"),
        ("24000", "24000", "24000", "24000", "0"),
    ],
)
@pytest.mark.asyncio
async def test_source_extrema_and_magnitudes_survive_native_receipt_and_graph(
    runtime, current, previous, minimum, maximum, spread
):
    from vestry.attribution.anchors import value_anchor
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.tool_evidence import observations_to_evidence
    from vestry.attribution.validation import validate_attribution
    from vestry.orchestrator.tools.analysis_workspace import (
        _analysis_evidence,
        _tool_output,
    )

    context = _calculation_context(current, previous, per_unit="month")
    recipes = [
        {"key": "minimum", "expression": "min(current, previous)"},
        {"key": "maximum", "expression": "max(current, previous)"},
        {"key": "spread", "expression": "maximum-minimum"},
        {"key": "decrease_magnitude", "expression": "abs(current-previous)"},
    ]
    result = await _execute_calculation(runtime, context, recipes)
    assert result.status == "succeeded", result.error_message
    assert [v.value for v in result.values] == [minimum, maximum, spread, spread]
    assert all(v.currency == "HKD" and v.per_unit == "month" for v in result.values)
    restored = runtime.store.terminal_result(result.workspace_id, result.execution_id)
    assert restored == result
    handles = context.attribution_run.ingest_tool_result(
        call_id="calculation",
        tool_name="analysis_exec",
        drafts=observations_to_evidence(
            _analysis_evidence(
                _tool_output(restored, chat_session_id="chat", max_output_tokens=2000)
            ),
            source_revision="calculation",
        ),
    )
    graph = context.attribution_run.freeze()
    raw = "\n\n".join(
        h.display_value.split()[0] + ": " + value_anchor(h.alias, h.display_value)
        for h in handles
    )
    answer = AnswerAttributor.compile(raw_markdown=raw, evidence=graph)
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    # The standalone labels above must not introduce unauthored numbers.
    assert [i.code for i in report.issues] == ["BARE_QUANTITY"] * 4
    raw = "\n\n".join(
        key + ": " + value_anchor(h.alias, h.display_value)
        for key, h in zip(
            ("Minimum", "Maximum", "Spread", "Magnitude"), handles, strict=True
        )
    )
    answer = AnswerAttributor.compile(raw_markdown=raw, evidence=graph)
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    assert report.is_valid and not report.issues, report.issues
    assert report.checked_formula_count == 4
