from dataclasses import replace
from decimal import Decimal

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.support.vql_publication import returned_item
from tests.vql.test_domain_protocol import engine, materialize
from vestry.application.services.vql_fx import fx_observations
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program
from vestry.vql.observation_storage import observation_records


def quantities_engine(*, amount=None, currency="USD", per_unit="month", rates=True):
    service, calls = engine(n=5)
    relation = service.catalog.resolve("transaction")

    async def read(arguments):
        data = await relation.execute(arguments)
        for i, (row, value) in enumerate(
            zip(data["items"], ["20", "20", "13.49", "186.50", "6.50"], strict=True)
        ):
            row.update(
                amount=value if amount is None else amount,
                currency=currency,
                date="2026-10-20" if i < 3 else "2026-11-20",
            )
        return data

    def extract(data):
        return [
            o.model_copy(
                update={"per_unit": per_unit, "kind": "metric", "unit": "currency"}
            )
            for o in relation.extractors[0](data)
        ]

    async def fx(_):
        return {
            "rates": [
                {
                    "base_currency": "USD",
                    "quote_currency": "HKD",
                    "rate": "7.846",
                    "observed_at": "2026-10-15",
                    "source": "test",
                }
            ]
            if rates
            else [],
            "query_scope": {
                "ledger_id": "L1",
                "as_of": "2026-10-15",
                "reporting_currency": "HKD",
            },
        }

    service.catalog = Catalog(
        [
            replace(
                relation,
                execute=read,
                extractors=(extract,),
                columns={
                    **relation.columns,
                    "date": {"type": "string", "format": "date"},
                },
            ),
            replace(
                relation,
                domain="financial",
                view="fx",
                producer="fx",
                execute=fx,
                extractors=(fx_observations,),
                rows="rates",
                keys=("base_currency", "quote_currency"),
                columns={
                    "rate": {"type": "number"},
                    "base_currency": {"type": "string"},
                    "quote_currency": {"type": "string"},
                },
                default_columns=("base_currency", "quote_currency", "rate"),
            ),
        ]
    )
    return service, calls


@pytest.mark.asyncio
async def test_converted_view_can_keep_column_name_without_changing_source():
    from tests.support.vql_publication import NativeRuntime

    service, calls = quantities_engine()
    runtime = NativeRuntime(service)
    result = await runtime.query(
        {
            "queries": [
                {"name": "records", "domain": "transaction"},
                {"name": "fx", "domain": "financial", "view": "fx"},
            ],
            "views": [
                {
                    "name": "annual",
                    "source": "records",
                    "columns": ["amount"],
                    "derive": [
                        {
                            "name": "amount",
                            "op": "expression",
                            "expression": "period_equivalent(amount, 'year')",
                        }
                    ],
                },
                {
                    "name": "converted",
                    "source": "annual",
                    "columns": ["amount"],
                    "derive": [
                        {
                            "name": "amount",
                            "op": "expression",
                            "expression": "convert_currency(amount, 'HKD', fx)",
                        }
                    ],
                },
            ],
            "outputs": ["records", "annual", "converted"],
        }
    )
    original = returned_item(result, "records")["rows"][0]["amount"]
    annual = returned_item(result, "annual")["rows"][0]["amount"]
    converted = returned_item(result, "converted")["rows"][0]["amount"]
    for cell, value, display in (
        (original, "20", "20 USD"),
        (annual, "240", "240.00 USD/year"),
        (converted, "1883.04", "1,883.04 HKD/year"),
    ):
        assert Decimal(cell["value"]) == Decimal(value)
        assert (
            runtime.run.reference_index()
            .evidence_for_reference(cell["ref"])
            .display_value
            == display
        )
    assert len({original["ref"], annual["ref"], converted["ref"]}) == 3
    assert len(calls) == len(runtime.proofs) == 1
    snapshot = runtime.run.freeze()
    answer = AnswerAttributor.compile_results(
        references=tuple(
            returned_item(result, name)["ref"]
            for name in ("records", "annual", "converted")
        ),
        evidence=snapshot,
    )
    checked = verify_answer_snapshot(
        answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
    )
    assert checked.status == "passed"
    source = next(
        s for s in result.bundle["sources"] if s["producer"] == "transactions"
    )
    assert source["data"]["items"][0]["amount"] == "20"


def plan(*, target="HKD", period="month", where=()):
    return {
        "queries": [
            {"name": "records", "domain": "transaction"},
            {"name": "fx", "domain": "financial", "view": "fx"},
        ],
        "views": [
            {
                "name": "normalized",
                "source": "records",
                "where": list(where),
                "derive": [
                    {
                        "name": "equivalent",
                        "op": "expression",
                        "expression": f"period_equivalent(amount, {period!r})",
                    },
                    {
                        "name": "converted",
                        "op": "expression",
                        "expression": f"convert_currency(equivalent, {target!r}, fx)",
                    },
                ],
            },
            {
                "name": "totals",
                "source": "normalized",
                "aggregates": [
                    {"name": "amount", "op": "sum", "field": "converted"},
                    {"name": "count", "op": "count"},
                ],
            },
        ],
        "outputs": ["totals"],
    }


@pytest.mark.asyncio
async def test_computed_fields_do_not_inherit_charge_per_occurrence_labels():
    service, _ = quantities_engine()
    column = service.catalog.resolve("transaction").columns["amount"]
    column["label"] = "Contract charge per occurrence"
    query = plan(period="year")
    query["outputs"] = ["records", "normalized", "totals"]
    bundle = await service.execute(query)
    assert (
        bundle["items"]["records"]["columns"]["amount"]["label"]
        == "Contract charge per occurrence"
    )
    computed = bundle["items"]["normalized"]["columns"]
    assert computed["equivalent"]["label"] == "Equivalent"
    assert computed["converted"]["label"] == "Converted"
    assert computed["converted"]["per_unit"] == "year"
    assert bundle["items"]["totals"]["columns"]["amount"]["label"] == "Sum of Converted"
    assert column["label"] == "Contract charge per occurrence"


def audit(bundle):
    snapshot, projected = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(projected["items"]["totals"]["ref"],), evidence=snapshot
    )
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
    checked = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert checked.status == "passed", [
        (e.evidence_id, e.reason_codes)
        for e in checked.evidence
        if e.status != "passed"
    ]
    return snapshot, projected


@pytest.mark.asyncio
@pytest.mark.parametrize("factor", ["12", "3*4", "6+6", "max(12,9)"])
async def test_arithmetic_cannot_relabel_a_native_reduction(factor):
    service, _calls = quantities_engine()
    bundle = await service.execute(
        {
            "queries": [{"name": "records", "domain": "transaction"}],
            "metrics": [
                {
                    "name": "totals",
                    "expression": f"sum(records.amount)*({factor})",
                }
            ],
        }
    )
    snapshot, _ = audit(bundle)
    locator = bundle["items"]["totals"]["rows"][0]["cells"]["value"]
    evidence = next(item for item in snapshot.evidence if item.locator == locator)
    assert evidence.quantity.currency == "USD"
    assert evidence.quantity.per_unit == "month"


@pytest.mark.asyncio
async def test_explicit_period_operation_replays_after_native_reduction():
    service, calls = quantities_engine()
    bundle = await service.execute(
        {
            "queries": [{"name": "records", "domain": "transaction"}],
            "views": [
                {
                    "name": "annual",
                    "source": "records",
                    "derive": [
                        {
                            "name": "amount_per_year",
                            "op": "expression",
                            "expression": "period_equivalent(amount, 'year')",
                        }
                    ],
                }
            ],
            "metrics": [
                {
                    "name": "totals",
                    "expression": "sum(annual.amount_per_year)",
                }
            ],
        }
    )
    assert (
        Decimal(scalar_datasets(bundle)["totals"]["rows"][0]["value"])
        == Decimal("246.49") * 12
    )
    assert len(calls) == 1
    snapshot, _ = audit(bundle)
    locator = bundle["items"]["totals"]["rows"][0]["cells"]["value"]
    evidence = next(item for item in snapshot.evidence if item.locator == locator)
    assert evidence.quantity.currency == "USD"
    assert evidence.quantity.per_unit == "year"


@pytest.mark.asyncio
async def test_full_relation_cannot_omit_fifth_contract_and_replays_every_operand():
    service, calls = quantities_engine()
    bundle = await service.execute(plan())
    row = scalar_datasets(bundle)["totals"]["rows"][0]
    assert Decimal(row["amount"]) == Decimal("246.49") * Decimal("7.846")
    assert int(row["count"]) == 5
    assert len(calls) == 1
    scope = next(
        o
        for o in observation_records(bundle)
        if o["locator"] == bundle["items"]["totals"]["rows"][0]["cells"]["amount"]
    )["metadata"]["scope_payload"]
    assert len(scope["selection"]["member_keys"]) == 5
    audit(bundle)


@pytest.mark.asyncio
@pytest.mark.parametrize("period", ["month", "year"])
async def test_converted_row_retains_source_scope_when_used_with_an_aggregate(period):
    from vestry.attribution.scope import formula_evidence_scope_payload

    service, _ = quantities_engine()
    request = plan(period=period)
    request["outputs"] = ["records", "normalized", "totals"]
    bundle = await service.execute(request)
    observations = {o["locator"]: o for o in observation_records(bundle)}
    cells = {
        name: observations[bundle["items"][name]["rows"][0]["cells"][field]]
        for name, field in (
            ("records", "amount"),
            ("normalized", "converted"),
            ("totals", "amount"),
        )
    }
    original = cells["records"]["metadata"]
    converted = cells["normalized"]["metadata"]
    assert converted["scope_payload"] == original["scope_payload"]
    assert converted["scope_fingerprint"] == original["scope_fingerprint"]
    # The original selection survives; the conversion's FX dependencies remain
    # separate formula edges, without a second copy of the source graph.
    composed = formula_evidence_scope_payload(
        [
            cells["totals"]["metadata"],
            converted,
        ]
    )
    assert composed["ledger_id"] == "L1"
    audit(bundle)


@pytest.mark.asyncio
async def test_identity_quantity_views_reuse_original_fact_and_precision(monkeypatch):
    import vestry.attribution.formula_semantics as quantities

    service, _ = quantities_engine(
        amount="1.23456789012345678901234567890123456789", currency="HKD"
    )
    request = plan()
    request["views"] = request["views"][:1]
    request["outputs"] = ["records", "normalized"]

    def unexpected_calculation(*_args, **_kwargs):
        raise AssertionError("Identity conversion must not evaluate arithmetic")

    monkeypatch.setattr(
        quantities, "evaluate_decimal_expression", unexpected_calculation
    )
    bundle = await service.execute(request)
    for original, normalized in zip(
        bundle["items"]["records"]["rows"],
        bundle["items"]["normalized"]["rows"],
        strict=True,
    ):
        assert (
            original["cells"]["amount"]
            == normalized["cells"]["equivalent"]
            == normalized["cells"]["converted"]
        )
    assert not bundle.get("derived")
    assert not any(o.get("derivation") for o in observation_records(bundle))


@pytest.mark.asyncio
async def test_aggregate_composes_identity_and_fx_converted_money():
    service, _ = quantities_engine()
    relation = service.catalog.resolve("transaction")

    async def mixed_currencies(arguments):
        data = await relation.execute(arguments)
        data["items"][0]["currency"] = "HKD"
        return data

    service.catalog = Catalog(
        [
            replace(relation, execute=mixed_currencies),
            service.catalog.resolve("financial", "fx"),
        ]
    )
    request = plan()
    request["outputs"] = ["records", "normalized", "totals"]
    bundle = await service.execute(request)
    items = bundle["items"]
    assert (
        items["normalized"]["rows"][0]["cells"]["converted"]
        == items["records"]["rows"][0]["cells"]["amount"]
    )
    total = scalar_datasets(bundle)["totals"]["rows"][0]
    assert Decimal(total["amount"]) == Decimal(20) + Decimal("226.49") * Decimal(
        "7.846"
    )
    assert int(total["count"]) == 5
    audit(bundle)


@pytest.mark.asyncio
async def test_conversion_and_repeated_aggregation_retain_financial_dimensions():
    from tests.support.vql_projection import runtime_datasets
    from tests.vql.test_domain_protocol import restored_rows
    from vestry.attribution.references import model_evidence_cell

    service, _ = quantities_engine()
    original = service.catalog.resolve("transaction")

    def extract(data):
        return [
            observation.model_copy(
                update={
                    "metadata": {
                        "account_type": "credit_card",
                        "included_in_liquid_assets": False,
                        "transaction_type": "expense" if index % 2 else "transfer",
                        "entry_kind": "transaction" if index % 2 else "transfer",
                        **(
                            {
                                "payment_effect": "cash_payment"
                                if index % 2
                                else "debt_charge"
                            }
                            if index < 4
                            else {}
                        ),
                        "source_record_key": f"t{index}",
                    }
                }
            )
            for index, observation in enumerate(original.extractors[0](data))
        ]

    service.catalog = Catalog(
        [
            replace(original, extractors=(extract,)),
            service.catalog.resolve("financial", "fx"),
        ]
    )
    request = plan(period="year")
    request["views"].append(
        {
            "name": "total_again",
            "source": "totals",
            "aggregates": [{"name": "amount", "op": "sum", "field": "amount"}],
        }
    )
    request["outputs"] = ["normalized", "totals", "total_again"]
    bundle = await service.execute(request)
    snapshot, projected_results = audit(bundle)
    runtime = {"items": runtime_datasets(bundle)}
    row = restored_rows(runtime, "normalized")[0]["converted"]
    assert row["account_type"] == "credit_card"
    assert row["included_in_liquid_assets"] is False
    assert row["payment_effect"] == "debt_charge"
    assert "source_record_key" not in row
    expected = {
        "account_type": ["credit_card"],
        "included_in_liquid_assets": [False],
        "payment_effect": ["debt_charge", "cash_payment", None],
        "transaction_type": ["transfer", "expense"],
        "entry_kind": ["transfer", "transaction"],
        "currency_conversion": [row["currency_conversion"]],
    }
    for name in ("totals", "total_again"):
        cell = restored_rows(runtime, name)[0]["amount"]
        assert cell["member_dimensions"] == expected
        assert "account_type" not in cell
    from vestry.attribution.references import ModelEvidenceReferenceIndex

    total = ModelEvidenceReferenceIndex.from_snapshot(snapshot).evidence_for_reference(
        restored_rows(projected_results, "total_again")[0]["amount"]["ref"]
    )
    projected = model_evidence_cell("v1", total.model_dump(mode="json"))
    assert projected["member_dimensions"] == expected
    assert "period_is_partial" not in projected


@pytest.mark.asyncio
async def test_chained_date_filter_owns_the_actual_aggregate_population():
    service, _ = quantities_engine()
    bundle = await service.execute(
        plan(where=[{"field": "date", "op": "eq", "value": "2026-10-20"}])
    )
    row = scalar_datasets(bundle)["totals"]["rows"][0]
    assert Decimal(row["amount"]) == Decimal("53.49") * Decimal("7.846")
    assert int(row["count"]) == 3
    scope = next(
        o
        for o in observation_records(bundle)
        if o["locator"] == bundle["items"]["totals"]["rows"][0]["cells"]["amount"]
    )["metadata"]["scope_payload"]
    assert scope["operators"][0]["where"][0]["value"] == "2026-10-20"
    assert len(scope["selection"]["member_keys"]) == 3
    audit(bundle)


@pytest.mark.asyncio
@pytest.mark.parametrize("having", [[], [{"field": "count", "op": "gt", "value": 2}]])
async def test_group_order_and_limit_apply_once_after_aggregation(having):
    service, _ = quantities_engine()
    request = plan()
    request["views"][-1].update(
        group_by=["date"],
        having=having,
        order_by=[{"field": "count", "descending": True}],
        limit=1,
    )
    bundle = await service.execute(request)
    rows = scalar_datasets(bundle)["totals"]["rows"]
    assert len(rows) == 1
    assert rows[0]["date"] == "2026-10-20"
    assert int(rows[0]["count"]) == 3
    assert Decimal(rows[0]["amount"]) == Decimal("53.49") * Decimal("7.846")
    operators = bundle["items"]["totals"]["scope"]["operators"]
    assert operators[-1] == {
        "having": [{**predicate, "negate": False} for predicate in having],
        "order_by": [{"field": "count", "descending": True}],
        "limit": 1,
    }
    assert set(operators[-2]) == {"derive", "where"}
    audit(bundle)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "how,expected,count", [("anti", "193", 2), ("semi", "53.49", 3)]
)
async def test_set_join_selects_exact_members_before_aggregation(how, expected, count):
    service, _ = quantities_engine()
    request = plan()
    request["views"].insert(
        1,
        {
            "name": "selected",
            "source": "records",
            "where": [{"field": "date", "value": "2026-10-20"}],
        },
    )
    request["joins"] = [
        {
            "name": "matched",
            "left": "normalized",
            "right": "selected",
            "on": {"transaction_id": "transaction_id"},
            "how": how,
            "cardinality": "one_to_one",
        }
    ]
    request["views"][-1].update(
        source="matched",
        aggregates=[
            {"name": "amount", "op": "sum", "field": "left.converted"},
            {"name": "count", "op": "count"},
        ],
    )
    request["outputs"] = ["matched", "totals"]
    bundle = await service.execute(request)
    row = scalar_datasets(bundle)["totals"]["rows"][0]
    assert Decimal(row["amount"]) == Decimal(expected) * Decimal("7.846")
    assert int(row["count"]) == count
    assert not any(
        f.startswith("right.") for f in bundle["items"]["matched"]["columns"]
    )
    scope = next(
        o
        for o in observation_records(bundle)
        if o["locator"] == bundle["items"]["totals"]["rows"][0]["cells"]["amount"]
    )["metadata"]["scope_payload"]
    assert scope["join"]["how"] == how
    assert len(scope["selection"]["member_keys"]) == count
    audit(bundle)


@pytest.mark.asyncio
async def test_count_of_grouped_entities_is_not_count_of_source_rows():
    service, _ = quantities_engine()
    bundle = await service.execute(
        {
            "queries": [{"name": "records", "domain": "transaction"}],
            "views": [
                {"name": "dates", "source": "records", "group_by": ["date"]},
                {
                    "name": "totals",
                    "source": "dates",
                    "aggregates": [{"name": "count", "op": "count"}],
                },
            ],
            "outputs": ["totals"],
        }
    )
    assert int(scalar_datasets(bundle)["totals"]["rows"][0]["count"]) == 2
    audit(bundle)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source,target,expected",
    [
        ("year", "month", Decimal(7)),
        ("quarter", "month", Decimal(28)),
        ("month", "year", Decimal(1008)),
        ("week", "day", Decimal(12)),
    ],
)
async def test_period_normalization_uses_each_source_rate(source, target, expected):
    service, _ = quantities_engine(amount="84", currency="HKD", per_unit=source)
    bundle = await service.execute(plan(period=target))
    assert (
        Decimal(scalar_datasets(bundle)["totals"]["rows"][0]["amount"]) == expected * 5
    )
    audit(bundle)


@pytest.mark.asyncio
async def test_inverse_fx_and_identity_keep_all_rows_and_sources():
    service, _ = quantities_engine(currency="HKD")
    request = plan(target="USD")
    request["outputs"] = ["normalized", "totals"]
    bundle = await service.execute(request)
    audit(bundle)
    assert len(bundle["items"]["normalized"]["rows"]) == 5
    service, _ = quantities_engine(currency="HKD", rates=False)
    bundle = await service.execute(plan())
    assert Decimal(scalar_datasets(bundle)["totals"]["rows"][0]["amount"]) == Decimal(
        "246.49"
    )
    audit(bundle)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kwargs,message",
    [
        ({"rates": False}, "Missing FX rates"),
        ({"per_unit": None}, "typed recurring rate"),
        ({"per_unit": "week"}, "dated occurrence"),
    ],
)
async def test_unconvertible_member_is_not_silently_excluded(kwargs, message):
    service, _ = quantities_engine(**kwargs)
    with pytest.raises(ValueError, match=message):
        await service.execute(plan())


@pytest.mark.asyncio
async def test_reused_normalized_relation_keeps_all_members_without_reading_again():
    service, calls = quantities_engine()
    request = plan()
    request["outputs"] = ["normalized", "totals"]
    initial = await service.execute(request)
    reused = await service.execute_prepared(
        service.prepare(
            Program.model_validate(
                {
                    "reuse": [{"name": "converted", "result_id": "v1"}],
                    "views": [
                        {
                            "name": "totals",
                            "source": "converted",
                            "where": [
                                {"field": "date", "op": "eq", "value": "2026-10-20"}
                            ],
                            "aggregates": [
                                {"name": "amount", "op": "sum", "field": "converted"}
                            ],
                        }
                    ],
                    "outputs": ["totals"],
                }
            ),
            reused={"converted": (initial, "normalized")},
        )
    )
    assert len(calls) == 1
    assert Decimal(scalar_datasets(reused)["totals"]["rows"][0]["amount"]) == Decimal(
        "53.49"
    ) * Decimal("7.846")
    audit(reused)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "pairs",
    [
        {("USD", "HKD"): "7.846123456789"},
        {("HKD", "USD"): "0.1274514742"},
        {("USD", "CNY"): "7.12", ("HKD", "CNY"): "0.91"},
    ],
)
async def test_currency_conversion_uses_canonical_path_and_replays_every_rate_leg(
    pairs,
):
    from vestry.domain.fx import resolve_rate_from_snapshot

    service, _ = quantities_engine()
    relation = service.catalog.resolve("financial", "fx")

    async def read(args):
        data = await relation.execute(args)
        data["rates"] = [
            {
                "base_currency": base,
                "quote_currency": quote,
                "rate": value,
                "observed_at": "2026-10-15",
                "source": "test",
            }
            for (base, quote), value in pairs.items()
        ]
        return data

    service.catalog = Catalog(
        [replace(r, execute=read) if r is relation else r for r in service.catalog]
    )
    bundle = await service.execute(plan())
    rate = resolve_rate_from_snapshot(
        from_currency="USD",
        to_currency="HKD",
        reporting_currency="HKD",
        rate_snapshot={pair: Decimal(value) for pair, value in pairs.items()},
    )
    assert (
        Decimal(scalar_datasets(bundle)["totals"]["rows"][0]["amount"])
        == Decimal("246.49") * rate
    )
    snapshot, _ = audit(bundle)
    formula_inputs = {i for f in snapshot.formulas for i in f.input_evidence_ids}
    rates = [
        e for e in snapshot.evidence if e.quantity and e.quantity.measure == "fx_rate"
    ]
    assert len(rates) == len(pairs)
    assert all(e.evidence_id in formula_inputs for e in rates)


@pytest.mark.asyncio
async def test_period_then_currency_replays_recurring_decimal_without_tolerance():
    service, _ = quantities_engine(amount="148", per_unit="year")
    bundle = await service.execute(plan())
    # 148/12 is recurring; SQL must use the precision owned by the period
    # proof, then carry that exact value into the FX proof and full aggregate.
    audit(bundle)
    converted = [
        o
        for o in observation_records(bundle)
        if o["label"] == "equivalent" and o.get("derivation")
    ]
    assert converted
    assert all(o["numeric_value"] == "12.33333333333333333333333333" for o in converted)


@pytest.mark.asyncio
async def test_fx_valuation_dates_survive_conversion_aggregation_and_model_projection():
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import restored_rows

    service, _ = quantities_engine(per_unit="year")
    transaction = service.catalog.resolve("transaction")

    def dated_observations(data):
        return [
            observation.model_copy(update={"temporal_scope": "2026-09"})
            for observation in transaction.extractors[0](data)
        ]

    service.catalog = Catalog(
        [
            replace(transaction, extractors=(dated_observations,)),
            service.catalog.resolve("financial", "fx"),
        ]
    )
    request = plan(period="month")
    request["outputs"] = ["records", "normalized", "totals"]
    native = NativeRuntime(service)
    result = await native.query(request)
    observations = {o["locator"]: o for o in observation_records(result.bundle)}
    items = result.bundle["items"]
    original = observations[items["records"]["rows"][0]["cells"]["amount"]]
    converted = observations[items["normalized"]["rows"][0]["cells"]["converted"]]
    aggregate = observations[items["totals"]["rows"][0]["cells"]["amount"]]
    context = converted["metadata"]["currency_conversion"]
    assert context == {
        "basis": "selected_rate_snapshot",
        "from_currency": "USD",
        "to_currency": "HKD",
        "rate_dates": ["2026-10-15"],
        "rate_selection": {"as_of": "2026-10-15"},
    }
    assert converted["temporal_scope"] == original["temporal_scope"]
    assert aggregate["metadata"]["member_dimensions"]["currency_conversion"] == [
        context
    ]
    model = returned_item(result, "totals")
    restored = restored_rows(
        {
            "items": {
                "total": {
                    "result_id": model["result_id"],
                    "columns": model["columns"],
                    **model,
                    "rows": [
                        {field: cell["value"] for field, cell in row.items()}
                        for row in model["rows"]
                    ],
                }
            }
        },
        "total",
    )
    assert restored[0]["amount"]["member_dimensions"]["currency_conversion"] == [
        context
    ]
    audit(result.bundle)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source_identity", "expected_period", "expected_entity"),
    [
        ({}, "2026-10-14", "ledger:L1"),
        (
            {"temporal_scope": "2026-09", "entity_scope": "subscription:a"},
            "2026-09",
            "subscription:a",
        ),
        (
            {"period_id": "2026-08", "entity_id": "subscription:b"},
            "2026-08",
            "subscription:b",
        ),
        (
            {"metadata": {"period": "2026-07", "entity_scope": "subscription:c"}},
            "2026-07",
            "subscription:c",
        ),
    ],
)
async def test_source_identity_precedes_currency_cadence_and_aggregate(
    source_identity, expected_period, expected_entity
):
    from tests.support.vql_publication import NativeRuntime

    service, _ = quantities_engine()
    relation = service.catalog.resolve("transaction")
    extractor = relation.extractors[0]
    service.catalog = Catalog(
        [
            replace(
                relation,
                extractors=(
                    lambda data: [
                        o.model_copy(update=source_identity) for o in extractor(data)
                    ],
                ),
            ),
            service.catalog.resolve("financial", "fx"),
        ]
    )
    runtime = NativeRuntime(service)
    program = plan(period="year")
    program["outputs"] = ["records", "normalized", "totals"]
    publication = await runtime.query(program)
    index = runtime.run.reference_index()
    for name, fields in [
        ("records", ["amount"]),
        ("normalized", ["equivalent", "converted"]),
        ("totals", ["amount"]),
    ]:
        for row in returned_item(publication, name)["rows"]:
            for field in fields:
                source = index.evidence_for_reference(row[field]["ref"])
                assert source.quantity.temporal_scope == expected_period
                assert source.quantity.entity_scope == expected_entity
    # The FX quote has a separate observation date. It is a conversion input,
    # not the date or subject of the subscription/transaction being converted.
    rates = [
        e
        for e in runtime.run.freeze().evidence
        if e.quantity and e.quantity.measure == "fx_rate"
    ]
    assert rates and all(e.quantity.temporal_scope == "2026-10-15" for e in rates)
    answer = AnswerAttributor.compile_results(
        references=(returned_item(publication, "normalized")["ref"],),
        evidence=runtime.run.freeze(),
    )
    checked = verify_answer_snapshot(
        answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
    )
    assert checked.status == "passed"
