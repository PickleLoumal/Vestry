import pytest

from vestry.vql.field_context import ScopeProjector, factor_context


def test_self_origin_is_owned_by_schema_but_other_field_bases_remain_complete():
    from copy import deepcopy

    from vestry.vql.field_context import field_origin, observation_context

    relation = {
        "relation": {"domain": "account", "view": "default"},
        "meaning": "Posted balances and unposted installment commitments",
    }
    column = {"description": "Posted journal balance", "unit": "currency"}
    own = field_origin(relation, "posted_balance", column)
    other = {**own, "field": "current_balance", "definition": "After commitments"}
    observation = {
        "kind": "derived",
        "numeric_value": "100",
        "semantic_role": "balance",
        "currency": "USD",
        "per_unit": "month",
        "scenario_id": "planned",
        "metadata": {
            "field_origins": [own, other],
            "scope_payload": {"account_id": "a", "period": "2026-10"},
        },
    }
    original = deepcopy(observation)
    context = observation_context(observation, column, ScopeProjector({}), origin=own)
    assert context["field_origins"] == [other]
    assert context["scope"] == observation["metadata"]["scope_payload"]
    assert context["currency"] == "USD"
    assert context["per_unit"] == "month"
    assert context["scenario_id"] == "planned"
    assert observation == original


@pytest.mark.asyncio
async def test_projection_preserves_host_origins_and_derived_input_definitions():
    from copy import deepcopy

    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine
    from vestry.vql.sdk.ledger_client import _decode_result

    service, _ = engine(n=4, currencies=["HKD", "USD"])
    native = NativeRuntime(service)
    publication = await native.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "summary",
                    "source": "tx",
                    "group_by": ["currency"],
                    "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                }
            ],
            "outputs": ["tx", "summary"],
        }
    )
    before = deepcopy(publication.bundle)
    result = publication.result
    assert publication.bundle == before
    source_schema = result["items"]["tx"]["columns"]
    assert all(
        "field_origins" not in schema.get("evidence", {})
        for schema in source_schema.values()
    )
    decoded = _decode_result(deepcopy(result))
    index = native.run.reference_index()
    for table in decoded["items"].values():
        for row in table["rows"]:
            for cell in row.values():
                source = index.evidence_for_reference(cell.ref)
                assert source is not None
                if cell.datatype == "decimal":
                    assert source.quantity.decimal_value == cell.value
                    assert source.quantity.currency == cell.currency
    for row in result["items"]["tx"]["rows"]:
        source = index.evidence_for_reference(row["amount"]["ref"])
        assert source.metadata["field_origins"][0]["field"] == "amount"
    # A derived total is a different field: its complete contributing definition
    # remains in the runtime context as well as the canonical proof.
    summary = result["items"]["summary"]
    assert (
        summary["columns"]["total"]["evidence"]["field_origins"][0]["field"] == "amount"
    )


def test_financial_basis_dimensions_survive_selection_and_mixed_aggregation():
    from types import SimpleNamespace

    from vestry.attribution.semantic_context import aggregate_context, quantity_context

    bases = [
        {
            "funding_mode": "existing",
            "include_account_balance": include,
            "cycle_state": "closed",
            "is_confirmed": False,
            "payment_attribution_basis": "posting_date",
            "carry_forward_disabled": False,
        }
        for include in (False, True)
    ]
    assert quantity_context({**bases[0], "source_revision": "owned"}) == bases[0]
    combined = aggregate_context(
        [SimpleNamespace(metadata=b, scenario_id=None) for b in bases]
    )
    assert combined["member_dimensions"]["include_account_balance"] == [False, True]
    assert combined["member_dimensions"]["is_confirmed"] == [False]
    columns = {"amount": {}}
    context = factor_context(columns, [{"amount": b} for b in bases])
    assert columns["amount"]["evidence"]["carry_forward_disabled"] is False
    assert context["cell_evidence"] == [
        {"amount": {"include_account_balance": False}},
        {"amount": {"include_account_balance": True}},
    ]


def test_field_scope_does_not_inherit_other_observation_dates_or_filters():
    relation = {
        "as_of": "2026-10-16",
        "goal_ids": ["goal"],
        "window": {"start": "2026-07-01", "end": "2026-09-30", "months": 3},
    }
    factor = {
        "goal_id": "goal",
        "window": {"start": "2026-08-01", "end": "2026-10-16"},
        "reporting_currency": None,
    }
    projected = ScopeProjector(relation)({"scope_payload": factor})
    assert projected == {"scope": factor}
    assert "months" not in projected["scope"]["window"]
    assert "as_of" not in projected["scope"]
    assert projected["scope"]["reporting_currency"] is None
    assert ScopeProjector(relation)({"scope_payload": {}}) == {"scope": {}}


def test_2000_equal_scopes_are_projected_once_and_factored_without_new_hashes():
    scope = {"period": "2026-09", "currency": "HKD"}
    projector = ScopeProjector({"period": "2026-10"})
    rows = [
        {
            "amount": projector(
                {"scope_payload": scope, "scope_fingerprint": "owned-source-scope"}
            )
        }
        for _ in range(2000)
    ]
    assert len(projector.scopes) == 1
    assert all(r["amount"]["scope"] is rows[0]["amount"]["scope"] for r in rows)
    columns = {"amount": {"type": "quantity"}}
    assert factor_context(columns, rows) == {}
    assert columns["amount"]["evidence"] == {"scope": scope}


def test_nested_context_factors_without_inheriting_absent_or_null_scope():
    import json
    from copy import deepcopy

    from tests.vql.test_domain_protocol import restored_rows

    columns = {field: {} for field in ("id", "amount", "optional")}
    rows = [
        {
            "id": {
                "scope": {
                    "ledger_id": "ledger",
                    "window": {"start": "2026-01-01"},
                    "entity": str(n),
                },
                "nullable": None,
            },
            "amount": {
                "scope": {
                    "ledger_id": "ledger",
                    "window": {"start": "2026-01-01"},
                    "entity": str(n),
                },
                "unit": "HKD",
                "nullable": None,
            },
            "optional": {"state": "unavailable"}
            if n % 2
            else {"scope": {}, "nullable": None},
        }
        for n in range(2000)
    ]
    original = deepcopy(rows)
    factored = factor_context(columns, rows)
    item = {
        "result_id": "a" * 32,
        "columns": columns,
        **factored,
        "rows": [
            {
                field: "value"
                for field, cell in row.items()
                if cell.get("state") != "unavailable"
            }
            for row in original
        ],
    }
    restored = restored_rows({"items": {"test": item}}, "test")
    for before, after in zip(original, restored, strict=True):
        for field, cell in after.items():
            cell.pop("ref", None)
            cell.pop("value", None)
            assert cell == before[field]
    assert rows == original  # No mutation of source-owned scope dictionaries.
    assert len(json.dumps(factored)) < len(json.dumps(original)) * 0.65


def test_null_metadata_is_not_factored_into_cells_where_it_is_absent():
    columns = {"value": {}}
    rows = [{"value": {"scope": None}}, {"value": {}}]
    result = factor_context(columns, rows)
    assert "evidence" not in columns["value"]
    assert result["cell_evidence"] == [{"value": {"scope": None}}, {}]


@pytest.mark.asyncio
async def test_runtime_scope_excludes_proof_transport_but_preserves_host_members():
    from copy import deepcopy

    from tests.support.vql_projection import runtime_datasets
    from tests.vql.test_domain_protocol import engine

    service, _ = engine(n=2000)
    bundle = await service.execute(
        {"queries": [{"name": "tx", "domain": "transaction"}]}
    )
    scope = bundle["items"]["tx"]["scope"]
    scope.update(
        scope_fingerprint="already-owned-identity",
        selection={
            "where": [{"field": "currency", "value": "HKD"}],
            "member_keys": [row["key"] for row in bundle["items"]["tx"]["rows"]],
        },
    )
    before = deepcopy(bundle)
    table = runtime_datasets(bundle)["tx"]
    assert table["scope"] == {
        "ledger_id": "L1",
        "as_of": "2026-10-14",
        "selection": {"where": [{"field": "currency", "value": "HKD"}]},
    }
    assert len(table["rows"]) == 2000
    assert bundle == before
