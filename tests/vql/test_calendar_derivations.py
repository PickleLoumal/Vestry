from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine, materialize
from vestry.agents.guardian.agent import GuardianAgent
from vestry.application.services.vql import build_catalog
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.attribution.temporal import date_buckets
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program
from vestry.vql.observation_storage import observation_records


@pytest.mark.parametrize(
    "unit,expected",
    [
        ("year", "2024-01-01"),
        ("quarter", "2024-01-01"),
        ("month", "2024-02-01"),
        ("week", "2024-02-26"),
        ("day", "2024-02-29"),
    ],
)
def test_calendar_leap_day_and_explicit_null(unit, expected):
    assert date_buckets([date(2024, 2, 29), None], unit) == [
        date.fromisoformat(expected),
        None,
    ]


def test_iso_week_keeps_its_actual_year_boundary():
    assert date_buckets([date(2026, 1, 1)], "week") == [date(2025, 12, 29)]


def dated_engine():
    service, calls = engine()
    relation = service.catalog.resolve("transaction")

    async def read(arguments):
        data = await relation.execute(arguments)
        for row, day in zip(
            data["items"], ["2025-10-31", "2026-10-01", "2026-10-15", None], strict=True
        ):
            row["date"] = day
        return data

    service.catalog = Catalog(
        [
            replace(
                relation,
                execute=read,
                extractors=(
                    lambda data: [
                        observation.model_copy(update={"kind": "metric"})
                        for observation in relation.extractors[0](data)
                    ],
                ),
                columns={
                    **relation.columns,
                    "date": {"type": "string", "format": "date"},
                },
            )
        ]
    )
    return service, calls


@pytest.mark.asyncio
async def test_date_derived_grouping_retains_year_source_dependencies_and_replay():
    service, calls = dated_engine()
    bundle = await service.execute(
        {
            "queries": [{"name": "records", "domain": "transaction"}],
            "views": [
                {
                    "name": "by_month",
                    "source": "records",
                    "derive": [
                        {
                            "op": "date_bucket",
                            "name": "month",
                            "field": "date",
                            "unit": "month",
                        }
                    ],
                    "group_by": ["month"],
                    "aggregates": [{"name": "amount", "field": "amount", "op": "sum"}],
                }
            ],
            "outputs": ["by_month"],
        }
    )
    rows = scalar_datasets(bundle)["by_month"]["rows"]
    assert [r["month"] for r in rows] == ["2025-10-01", "2026-10-01", None]
    assert [Decimal(r["amount"]) for r in rows] == [
        Decimal("1"),
        Decimal("5"),
        Decimal("4"),
    ]
    original = bundle
    for _ in range(3):
        bundle = await service.execute_prepared(
            service.prepare(
                Program.model_validate(
                    {"reuse": [{"name": "by_month", "result_id": "v1"}]}
                ),
                reused={"by_month": (bundle, "by_month")},
            )
        )
    assert len(calls) == 1
    assert scalar_datasets(bundle)["by_month"]["rows"] == rows
    snapshot, projected = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(projected["items"]["by_month"]["ref"],),
        evidence=snapshot,
    )
    assert len([f for f in answer.attribution.formulas if f.kind == "date_bucket"]) == 3
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=bundle,
    )
    verification = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert verification.status == "passed", [
        (e.evidence_id, e.reason_codes)
        for e in verification.evidence
        if e.status != "passed"
    ]
    assert "records" not in original["items"]
    assert original["sources"][0]["data"]["items"][0]["date"] == "2025-10-31"
    assert any(
        o["locator"] == "sources.0.data.items.0.date"
        for o in observation_records(original)
    )
    formula = next(
        f
        for f in answer.attribution.formulas
        if f.kind == "date_bucket"
        and next(
            e
            for e in answer.attribution.evidence
            if e.evidence_id == f.output_evidence_id
        ).literal.datatype
        == "date"
    )
    corrupted_graph = answer.attribution.model_copy(
        update={
            "evidence": tuple(
                item.model_copy(
                    update={
                        "literal": item.literal.model_copy(
                            update={"lexical_value": "2030-01-01"}
                        )
                    }
                )
                if item.evidence_id == formula.output_evidence_id
                else item
                for item in answer.attribution.evidence
            )
        }
    )
    rejected = GuardianAgent().validate(
        answer.model_copy(update={"attribution": corrupted_graph})
    )
    assert "FORMULA_RESULT_MISMATCH" in {issue.code for issue in rejected.issues}


@pytest.mark.parametrize(
    "domain,view",
    [
        ("transaction", "default"),
        ("subscription", "charges"),
        ("installment", "charges"),
    ],
)
def test_posted_flow_catalog_advertises_calendar_dates(domain, view):
    relation = build_catalog(None).resolve(domain, view)
    assert relation.columns["transaction_date"]["format"] == "date"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,op,expected",
    [
        ("date", "min", "2025-10-31"),
        ("date", "max", "2026-10-15"),
        ("description", "min", "Meal 0"),
        ("description", "max", "Meal 3"),
    ],
)
async def test_literal_extrema_keep_complete_dependencies_and_independent_replay(
    field, op, expected
):
    service, _ = dated_engine()
    bundle = await service.execute(
        {
            "queries": [{"name": "records", "domain": "transaction"}],
            "views": [
                {
                    "name": "extreme",
                    "source": "records",
                    "aggregates": [{"name": "value", "field": field, "op": op}],
                }
            ],
        }
    )
    assert scalar_datasets(bundle)["extreme"]["rows"][0]["value"] == expected
    snapshot, projected = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(projected["items"]["extreme"]["ref"],), evidence=snapshot
    )
    formula = next(
        f for f in answer.attribution.formulas if f.kind == "literal_extremum"
    )
    assert len(formula.input_evidence_ids) == (3 if field == "date" else 4)
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=bundle,
    )
    verification = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert verification.status == "passed", [
        (e.evidence_id, e.reason_codes)
        for e in verification.evidence
        if e.status != "passed"
    ]
    graph = answer.attribution.model_copy(
        update={
            "formulas": tuple(
                f.model_copy(update={"operation": "max" if op == "min" else "min"})
                if f == formula
                else f
                for f in answer.attribution.formulas
            )
        }
    )
    rejected = GuardianAgent().validate(
        answer.model_copy(update={"attribution": graph})
    )
    assert "FORMULA_RESULT_MISMATCH" in {issue.code for issue in rejected.issues}


@pytest.mark.asyncio
async def test_calendar_view_can_replace_name_without_changing_source():
    from tests.support.vql_publication import NativeRuntime, returned_item

    service, calls = dated_engine()
    runtime = NativeRuntime(service)
    result = await runtime.query(
        {
            "queries": [{"name": "records", "domain": "transaction"}],
            "views": [
                {
                    "name": "periods",
                    "source": "records",
                    "derive": [
                        {
                            "op": "date_bucket",
                            "name": "amount",
                            "field": "date",
                            "unit": "month",
                        }
                    ],
                    "columns": ["amount"],
                }
            ],
            "outputs": ["records", "periods"],
        }
    )
    original = returned_item(result, "records")["rows"][0]["amount"]
    period = returned_item(result, "periods")["rows"][0]["amount"]
    assert original["value"] == "1"
    assert period["value"] == "2025-10-01"
    assert period["datatype"] == "date"
    assert original["ref"] != period["ref"]
    assert len(calls) == len(runtime.proofs) == 1
    answer = AnswerAttributor.compile_results(
        references=tuple(
            returned_item(result, name)["ref"] for name in ("records", "periods")
        ),
        evidence=runtime.run.freeze(),
    )
    checked = verify_answer_snapshot(
        answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
    )
    assert checked.status == "passed"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,name,unit,message",
    [
        ("description", "month", "month", "calendar date"),
        ("missing", "month", "month", "Unknown VQL field"),
    ],
)
async def test_invalid_derived_schema_reads_nothing(field, name, unit, message):
    service, calls = dated_engine()
    with pytest.raises(ValueError, match=message):
        await service.execute(
            {
                "queries": [{"name": "records", "domain": "transaction"}],
                "views": [
                    {
                        "name": "periods",
                        "source": "records",
                        "derive": [
                            {
                                "op": "date_bucket",
                                "name": name,
                                "field": field,
                                "unit": unit,
                            }
                        ],
                    }
                ],
            }
        )
    assert calls == []


@pytest.mark.parametrize(
    "domain,view,field",
    [
        ("account", "default", "last_activity_date"),
        ("account", "statements", "due_date"),
        ("account", "payment_options", "closing_date"),
        ("transaction", "matching_history", "transaction_date"),
        ("subscription", "default", "next_due_date"),
        ("subscription", "schedule", "effective_from"),
        ("subscription", "pauses", "resumed_on"),
        ("installment", "default", "last_scheduled_date"),
        ("installment", "schedule", "due_date"),
        ("installment", "payments", "due_date"),
        ("payment", "default", "projected_statement_date"),
        ("budget", "default", "period_start"),
        ("budget", "default", "forecast.exhaustion_date"),
        ("financial", "expenses", "start_date"),
        ("financial", "expense_comparison", "previous_end_date"),
    ],
)
def test_native_calendar_columns_keep_their_type_when_all_values_are_null(
    domain, view, field
):
    from ibis.expr import datatypes as dt

    from vestry.vql.value_bindings import _column

    shape = build_catalog(None).resolve(domain, view).columns[field]
    assert shape["format"] == "date"
    assert _column([None, None], shape) == (dt.date, [None, None])
