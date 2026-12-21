"""Native catalog discriminants select the actual authored relation/command."""

import json

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from tests.support.vql_database import relational_session
from vestry.application.services.vql import build_catalog
from vestry.application.services.vql_commands import build_command_executor
from vestry.orchestrator.tool_invocation import _schema_issues
from vestry.vql.contracts import Program, Query
from vestry.vql.engine import DomainQueryEngine


def test_batch_reports_every_parameter_error_without_reading_sources():
    service = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    program = Program.model_validate(
        {
            "queries": [
                {
                    "name": "budget",
                    "domain": "budget",
                    "parameters": {"month": "2026-13"},
                },
                {"name": "history", "domain": "goal", "view": "health"},
                {
                    "name": "flow",
                    "domain": "financial",
                    "view": "cashflow",
                    "parameters": {"months": 0},
                },
            ]
        }
    )
    with pytest.raises(ValidationError) as raised:
        service.prepare(program)
    locations = {error["loc"] for error in raised.value.errors()}
    assert ("queries", 0, "parameters", "month") in locations
    assert ("queries", 1, "parameters", "goal_ids") in locations
    assert ("queries", 1, "parameters", "start_date") in locations
    assert ("queries", 1, "parameters", "end_date") in locations
    assert ("queries", 2, "parameters", "months") in locations


def test_dependency_compiler_reports_missing_names_at_all_authored_locations():
    from unittest.mock import Mock

    catalog = build_catalog(None)
    read = Mock(side_effect=AssertionError("Invalid plans must not read data"))
    engine = DomainQueryEngine(catalog, session_scope=read)
    program = Program.model_validate(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {"name": "bad_view", "source": "missing_source"},
                {
                    "name": "converted",
                    "source": "tx",
                    "derive": [
                        {
                            "name": "hkd",
                            "op": "expression",
                            "expression": (
                                "convert_currency(amount, 'HKD', missing_rates)"
                            ),
                        }
                    ],
                },
            ],
            "joins": [
                {
                    "name": "bad_join",
                    "left": "tx",
                    "right": "missing_right",
                    "on": {"account_id": "id"},
                    "cardinality": "many_to_one",
                }
            ],
            "unions": [{"name": "bad_union", "sources": ["tx", "missing_union"]}],
            "metrics": [{"name": "runway", "expression": "cash.value / burn.value"}],
            "outputs": ["tx", "missing_output"],
        }
    )
    with pytest.raises(ValidationError) as raised:
        engine.prepare(program)
    errors = {e["loc"]: e for e in raised.value.errors()}
    expected = {
        ("views", 0, "source"): {"missing_source"},
        ("views", 1, "derive", 0, "expression"): {"missing_rates"},
        ("joins", 0, "right"): {"missing_right"},
        ("unions", 0, "sources", 1): {"missing_union"},
        ("metrics", 0, "expression"): {"cash", "burn"},
        ("outputs", 1): {"missing_output"},
    }
    assert set(errors) == set(expected)
    for path, names in expected.items():
        assert errors[path]["type"] == "unknown_relation"
        assert set(errors[path]["input"]) == names
        assert all(name in errors[path]["msg"] for name in names)
        assert "available" not in errors[path]["ctx"]
    read.assert_not_called()


def test_missing_relation_diagnostics_do_not_expand_with_unrelated_nodes():
    service = DomainQueryEngine(build_catalog(None), session_scope=relational_session)

    def diagnostics(unrelated_count):
        program = Program.model_validate(
            {
                "queries": [
                    {"name": f"unrelated_{i}", "domain": "transaction"}
                    for i in range(unrelated_count)
                ],
                "views": [
                    {"name": f"view_{i}", "source": f"missing_{i}"} for i in range(25)
                ],
            }
        )
        with pytest.raises(ValidationError) as raised:
            service.prepare(program)
        return raised.value.errors()

    small = diagnostics(1)
    large = diagnostics(200)
    assert len(small) == 25
    assert large == small


@pytest.mark.asyncio
async def test_unused_missing_metric_still_fails_before_source_execution():
    from tests.vql.test_domain_protocol import engine

    service, reads = engine()
    program = {
        "queries": [{"name": "tx", "domain": "transaction"}],
        "metrics": [{"name": "unselected", "expression": "missing.value * 2"}],
        "outputs": ["tx"],
    }
    with pytest.raises(ValidationError) as raised:
        service.prepare(Program.model_validate(program))
    assert raised.value.errors()[0]["loc"] == ("metrics", 0, "expression")
    assert reads == []


def test_current_observations_share_pinned_business_date_and_keep_historical_dates():
    from datetime import date

    from vestry.ledger.business_date import business_date_scope

    service = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    with business_date_scope(date(2026, 10, 16)):
        prepared = service.prepare(
            Program.model_validate(
                {
                    "queries": [
                        {"name": "subscriptions", "domain": "subscription"},
                        {"name": "transactions", "domain": "transaction"},
                        {"name": "cashflow", "domain": "financial", "view": "cashflow"},
                        {
                            "name": "past",
                            "domain": "financial",
                            "view": "balance",
                            "parameters": {"as_of": "2026-07-31"},
                        },
                    ]
                }
            )
        )
    by_name = {read.query.name: read.parameters.as_of for read in prepared.plan.reads}
    assert by_name == {
        "subscriptions": date(2026, 10, 16),
        "transactions": date(2026, 10, 16),
        "cashflow": date(2026, 10, 16),
        "past": date(2026, 7, 31),
    }


@pytest.mark.parametrize("view", ["health", "health_factors"])
def test_goal_history_reports_missing_window_in_authored_branch(view):
    engine = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    # Use the catalog's history views, including optional default view branches.
    names = {r.view for r in engine.catalog if r.domain == "goal"}
    assert view in names
    query = {
        "name": "health",
        "domain": "goal",
        "view": view,
        "parameters": {"goal_ids": []},
    }
    with pytest.raises(ValidationError) as raised:
        engine.prepare(Program.model_validate({"queries": [query]}))
    assert any(
        e["loc"] == ("queries", 0, "parameters", "start_date")
        for e in raised.value.errors()
    )
    query["parameters"].update(start_date="2026-10-01", end_date="2026-10-15")
    with pytest.raises(ValidationError) as raised:
        engine.prepare(Program.model_validate({"queries": [query]}))
    assert any(
        e["loc"] == ("queries", 0, "parameters", "goal_ids")
        and e["type"] == "too_short"
        for e in raised.value.errors()
    )


def test_each_native_relation_reports_its_own_unknown_parameter():
    catalog = build_catalog(None)
    engine = DomainQueryEngine(catalog, session_scope=relational_session)
    for relation in catalog:
        query = {
            "name": "r",
            "domain": relation.domain,
            "view": relation.view,
            "parameters": {"undeclared_parameter": True},
        }
        # The provider receives one protocol shape, not every domain schema.
        assert not list(
            Draft202012Validator(Program.model_json_schema()).iter_errors(
                {"queries": [query]}
            )
        )
        with pytest.raises(ValidationError) as raised:
            engine.prepare(Program.model_validate({"queries": [query]}))
        assert any(
            e["loc"] == ("queries", 0, "parameters", "undeclared_parameter")
            and e["type"] == "extra_forbidden"
            for e in raised.value.errors()
        ), relation


def test_each_native_command_reports_its_own_parameter_contract():
    commands = build_command_executor(None).commands.values()
    for command in commands:
        validator = Draft202012Validator(command.describe()["parameters"])
        issues = _schema_issues(validator.iter_errors({"undeclared_parameter": True}))
        assert any(
            issue["path"] == "$.undeclared_parameter"
            and issue["code"] == "additionalProperties"
            for issue in issues
        ), command


def test_unknown_wrapper_reports_its_owner_and_actual_allowed_fields():
    from vestry.orchestrator.tool_invocation import ToolInvocationResolutionError

    error = next(
        Draft202012Validator(Program.model_json_schema()).iter_errors(
            {"program": {"queries": []}}
        )
    )
    message = str(
        ToolInvocationResolutionError.invalid_schema("vql@1", _schema_issues([error]))
    )
    assert "$.program: field is not declared" in message
    assert (
        f"allowed fields on $ are {json.dumps(list(Program.model_fields))}" in message
    )
    assert '"catalog"' not in message
    assert "contains undeclared fields" not in message


@pytest.mark.asyncio
async def test_coding_query_parses_the_program_once():
    from unittest.mock import patch

    from tests.vql.test_domain_protocol import engine
    from vestry.orchestrator.vql_runtime import prepare_vql

    service, _ = engine()
    program = {"queries": [{"name": "tx", "domain": "transaction"}]}
    with patch.object(Program, "model_validate", wraps=Program.model_validate) as parse:
        await prepare_vql(program, None, engine=service)
    assert parse.call_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "program,location",
    [
        (
            {
                "views": [
                    {
                        "name": "sorted",
                        "source": "tx",
                        "order_by": [{"field": "amount", "direction": "asc"}],
                    }
                ]
            },
            "views.0.order_by.0.direction",
        ),
        (
            {
                "queries": [
                    {
                        "name": "tx",
                        "domain": "transaction",
                        "parameters": {"undeclared_parameter": True},
                    }
                ]
            },
            "queries.0.parameters.undeclared_parameter",
        ),
    ],
)
async def test_coding_errors_preserve_the_exact_authored_location(program, location):
    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.orchestrator.vql_runtime import prepare_vql

    service = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    with pytest.raises(ToolInputRepairError) as raised:
        await prepare_vql(program, None, engine=service)
    assert location in str(raised.value)
    if location.endswith("direction"):
        assert "accepted fields: field, descending" in str(raised.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operator,expected",
    [
        (
            {"order_by": [{"field": "amount", "dir": "desc"}]},
            "views.0.order_by.0.dir: Extra inputs are not permitted",
        ),
        (
            {"aggregates": [{"name": "total", "expr": "sum(amount)"}]},
            "views.0.aggregates.0.op: Field required",
        ),
        (
            {
                "derive": [
                    {
                        "name": "month",
                        "op": "date_bucket",
                        "field": "date",
                        "unit": "month",
                        "extra": True,
                    }
                ]
            },
            "views.0.derive.0.date_bucket.extra: Extra inputs are not permitted",
        ),
        (
            {"where": [{"field": "amount", "op": "not_in_transfers"}]},
            "Input should be 'eq', 'ne', 'lt', 'lte', 'gt', 'gte', 'in', "
            "'contains' or 'is_null'",
        ),
        (
            {
                "where": [
                    {
                        "op": "and",
                        "predicates": [{"field": "amount", "op": "unknown"}],
                    }
                ]
            },
            "views.0.where.0.predicates.0.op",
        ),
    ],
)
async def test_coding_error_preserves_native_diagnostics_without_revalidating(
    operator, expected
):
    from unittest.mock import patch

    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.orchestrator.vql_runtime import prepare_vql

    service = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    program = {
        "queries": [{"name": "tx", "domain": "transaction"}],
        "views": [{"name": "result", "source": "tx", **operator}],
    }
    with (
        patch.object(Program, "model_validate", wraps=Program.model_validate) as parse,
        pytest.raises(ToolInputRepairError) as raised,
    ):
        await prepare_vql(program, None, engine=service)
    assert parse.call_count == 1
    assert expected in str(raised.value)
    assert raised.value.details["errors"]
    assert "schemas" not in raised.value.details


def test_transaction_relation_rejects_duplicate_page_filter_parameters():
    service = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    with pytest.raises(ValidationError) as raised:
        service.prepare(
            Program.model_validate(
                {
                    "queries": [
                        {
                            "name": "ids",
                            "domain": "transaction",
                            "parameters": {"account_ids_any": [1]},
                        },
                        {
                            "name": "codes",
                            "domain": "transaction",
                            "parameters": {"currencies_any": "HKD"},
                        },
                    ]
                }
            )
        )
    assert {(e["loc"], e["type"]) for e in raised.value.errors()} == {
        (("queries", 0, "parameters", "account_ids_any"), "extra_forbidden"),
        (("queries", 1, "parameters", "currencies_any"), "extra_forbidden"),
    }


@pytest.mark.parametrize(
    ("domain", "view", "parameters", "accepted", "missing"),
    [
        ("financial", "expense_trend", {"months": 12}, "period", "months"),
        (
            "transaction",
            "default",
            {"date_from": "2024-01-01", "date_to": "2026-11-01"},
            "as_of",
            "date_from",
        ),
    ],
)
async def test_parameter_error_returns_locations_and_accepted_names_without_schema(
    domain, view, parameters, accepted, missing
):
    from tests.analysis_runtime.test_ledger_bridge import exchange
    from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
    from vestry.orchestrator.vql_runtime import prepare_vql

    service = DomainQueryEngine(build_catalog(None), session_scope=relational_session)

    async def query(program):
        prepared = await prepare_vql(program, None, engine=service)
        return await service.execute_prepared(prepared.handler_arguments["query"])

    response = await exchange(
        LedgerExecutionBridge(domain_query=query),
        {
            "operation": "vql",
            "program": {
                "queries": [
                    {
                        "name": name,
                        "domain": domain,
                        "view": view,
                        "parameters": parameters,
                    }
                    for name in ("first", "second")
                ]
            },
        },
    )
    error = response["error"]
    assert error["type"] == "ToolInputRepairError"
    details = error["details"]
    assert [e["loc"] for e in details["errors"]] == [
        ["queries", index, "parameters", parameter]
        for index in (0, 1)
        for parameter in parameters
    ]
    assert "schemas" not in details
    assert all(
        e["operation"] == {"domain": domain, "view": view} for e in details["errors"]
    )
    from vestry.vql.catalog import describe_catalog

    contract = describe_catalog(
        service.catalog, (), **details["errors"][0]["operation"]
    )["relations"][f"{domain}.{view}"]["parameters"]
    assert accepted in contract["properties"]
    assert missing not in contract["properties"]
    names = ", ".join(service.catalog.resolve(domain, view).parameters.model_fields)
    from vestry.vql.sdk.ledger_client import VQLError

    assert error["message"] == "Invalid VQL plan"
    assert f"accepted parameters: {names}" in str(VQLError(error))
    assert all(f"accepted parameters: {names}" in e["msg"] for e in details["errors"])


def test_native_discovery_exposes_complete_parameters_and_valid_view_choices():
    from vestry.vql.catalog import describe_catalog

    catalog = build_catalog(None)
    index = describe_catalog(catalog, (), domain="financial")["relations"]
    for view in (
        "expense_trend",
        "health",
        "health_cashflow",
        "cashflow",
        "cashflow_summary",
        "expenses",
        "income",
    ):
        name = f"financial.{view}"
        assert name in index and "parameters" not in index[name]
        params = describe_catalog(catalog, (), domain="financial", view=view)[
            "relations"
        ][name]["parameters"]
        assert {"period", "start_date", "end_date", "as_of"} <= params[
            "properties"
        ].keys()
        assert not {"months", "mode", "cash_flow_months"} & params["properties"].keys()
        Draft202012Validator(params).validate({"period": "ytd"})
        assert not params.get("required")
    with pytest.raises(ValueError, match=r"views for financial:.*expense_trend"):
        catalog.resolve("financial", "expense")


@pytest.mark.parametrize(
    ("domain", "operator", "scope"),
    [
        ("account", {}, "source (account.default)"),
        ("category", {"aggregates": [{"name": "n", "op": "count"}]}, "result"),
    ],
)
async def test_category_id_diagnostics_identify_the_exact_output_scope(
    domain, operator, scope
):
    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.orchestrator.vql_runtime import prepare_vql

    program = {
        "queries": [{"name": "source", "domain": domain}],
        "views": [
            {
                "name": "result",
                "source": "source",
                **operator,
                "columns": ["category_id"],
            }
        ],
    }
    service = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    with pytest.raises(ToolInputRepairError) as raised:
        await prepare_vql(program, None, engine=service)
    (error,) = raised.value.details["errors"]
    assert error["type"] == "unknown_field"
    assert tuple(error["loc"]) == ("views", 0, "columns", 0)
    assert f"Unknown VQL field 'category_id' in {scope}; available:" in error["msg"]
    if operator:
        assert error["msg"].endswith("available: n")


@pytest.mark.parametrize(
    ("program", "hint"),
    [
        (
            {
                "queries": [
                    {
                        "id": "accounts",
                        "source": "account.default",
                        "view": {"name": "a"},
                    }
                ]
            },
            f"accepted fields: {', '.join(Query.model_fields)}",
        ),
        (
            {
                "queries": [{"name": "recent", "domain": "transaction"}],
                "views": [{"name": "recent", "source": "recent"}],
            },
            "repeated: recent",
        ),
    ],
)
async def test_invalid_envelope_or_reused_name_is_repairable_from_the_error(
    program, hint
):
    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.orchestrator.vql_runtime import prepare_vql

    with pytest.raises(ToolInputRepairError, match=hint):
        await prepare_vql(program, None, engine=None)


@pytest.mark.parametrize(
    ("field", "candidates"),
    [
        ("transaction_date", "left.transaction_date"),
        ("transaction_id", "left.transaction_id, right.transaction_id"),
    ],
)
async def test_join_repair_lists_only_matching_qualified_fields(field, candidates):
    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.orchestrator.vql_runtime import prepare_vql

    service = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    program = {
        "queries": [
            {"name": "tx", "domain": "transaction"},
            {"name": "tags", "domain": "transaction", "view": "tags"},
        ],
        "joins": [
            {
                "name": "joined",
                "left": "tx",
                "right": "tags",
                "on": {"transaction_id": "transaction_id"},
                "how": "left",
                "cardinality": "one_to_many",
            }
        ],
        "views": [
            {
                "name": "selected",
                "source": "joined",
                "where": [{"field": field, "op": "eq", "value": "example"}],
            }
        ],
        "outputs": ["selected"],
    }
    with pytest.raises(ToolInputRepairError) as raised:
        await prepare_vql(program, None, engine=service)
    (error,) = raised.value.details["errors"]
    assert tuple(error["loc"]) == ("views", 0, "where", 0, "field")
    assert (
        error["msg"]
        == f"Unknown VQL field {field!r} in joined; qualify the field: {candidates}"
    )


@pytest.mark.asyncio
async def test_source_projection_points_to_view_and_unknown_columns_report_together():
    from unittest.mock import Mock

    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.orchestrator.vql_runtime import prepare_vql

    read = Mock(side_effect=AssertionError("Planning must not open the ledger"))
    engine = DomainQueryEngine(build_catalog(None), session_scope=read)
    source = {"name": "tx", "domain": "transaction"}
    with pytest.raises(
        ToolInputRepairError, match=r"pass columns on the single relation.*views\[\]"
    ):
        await prepare_vql(
            {
                "queries": [
                    {
                        "name": "c",
                        "domain": "category",
                        "view": "default",
                        "columns": [
                            "id",
                            "name",
                            "full_path",
                            "type",
                            "is_leaf",
                            "transaction_count",
                        ],
                    }
                ],
                "outputs": ["c"],
            },
            None,
            engine=engine,
        )

    view = {
        "name": "income",
        "source": "tx",
        "where": [{"field": "type", "value": "income"}],
        "order_by": [{"field": "date", "descending": True}],
        "columns": [
            "date",
            "description",
            "amount",
            "currency",
            "category_path",
            "account_id",
            "counter_account_id",
            "entry_kind",
        ],
        "limit": 15,
    }
    with pytest.raises(ToolInputRepairError) as raised:
        await prepare_vql({"queries": [source], "views": [view]}, None, engine=engine)
    assert [tuple(e["loc"]) for e in raised.value.details["errors"]] == [
        ("views", 0, "where", 0, "field"),
        ("views", 0, "order_by", 0, "field"),
        ("views", 0, "columns", 0),
        ("views", 0, "columns", 4),
        ("views", 0, "columns", 5),
        ("views", 0, "columns", 6),
    ]
    assert str(raised.value).count("available:") == 1
    read.assert_not_called()


def test_account_projection_reports_only_the_currency_outside_the_relation():
    from vestry.orchestrator.vql_runtime import relation_program

    engine = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    columns = ["name", "account_type", "default_currency"]

    def prepare():
        program = relation_program({"domain": "account", "columns": columns}, engine.catalog)
        return engine.prepare(Program.model_validate(program))

    with pytest.raises(ValidationError) as raised:
        prepare()
    (error,) = raised.value.errors()
    assert error["loc"] == ("views", 0, "columns", 2)
    assert error["input"] == "default_currency"
    assert "account.default" in error["msg"] and "currency_code" in error["msg"]
    columns[2] = "currency_code"
    prepare()


def test_invalid_reduction_reports_independent_input_fields():
    engine = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    query = {"name": "tx", "domain": "transaction"}
    view = {
        "name": "total",
        "source": "tx",
        "group_by": ["old_category"],
        "aggregates": [{"name": "total", "op": "sum", "field": "old_amount"}],
    }
    with pytest.raises(ValidationError) as raised:
        engine.prepare(Program.model_validate({"queries": [query], "views": [view]}))
    assert [item["loc"] for item in raised.value.errors()] == [
        ("views", 0, "group_by", 0),
        ("views", 0, "aggregates", 0, "field"),
    ]


def test_invalid_predicate_operator_has_one_authored_diagnostic():
    from vestry.orchestrator.vql_runtime import _validation_error

    with pytest.raises(ValidationError) as caught:
        Program.model_validate(
            {
                "queries": [{"name": "t", "domain": "transaction"}],
                "views": [
                    {
                        "name": "v",
                        "source": "t",
                        "where": [
                            {
                                "op": "and",
                                "predicates": [
                                    {"field": "transaction_date", "op": "unknown"}
                                ],
                            }
                        ],
                    }
                ],
            }
        )
    items = _validation_error(caught.value).details["errors"]
    assert [tuple(item["loc"]) for item in items] == [
        ("views", 0, "where", 0, "predicates", 0, "op")
    ]
    assert "'gte'" in items[0]["msg"]


@pytest.mark.asyncio
async def test_renaming_and_projecting_detail_cannot_publish_an_implicit_full_export():
    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.orchestrator.vql_runtime import prepare_vql

    service = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    program = {
        "queries": [{"name": "tx", "domain": "transaction"}],
        "views": [
            {"name": "first", "source": "tx", "columns": ["description"]},
            {"name": "copy", "source": "first"},
        ],
        "outputs": ["copy"],
    }
    with pytest.raises(ToolInputRepairError, match="aggregates for totals"):
        await prepare_vql(program, None, engine=service)
    program["views"][0]["limit"] = 2
    await prepare_vql(program, None, engine=service)
    del program["views"][0]["limit"]
    program["queries"][0]["all_rows"] = True
    await prepare_vql(program, None, engine=service)


@pytest.mark.asyncio
async def test_full_export_diagnostic_identifies_each_underlying_source_of_a_union():
    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.orchestrator.vql_runtime import prepare_vql

    service = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    queries = [{"name": name, "domain": "transaction"} for name in ("earlier", "later")]
    program = {
        "queries": queries,
        "unions": [{"name": "combined", "sources": ["earlier", "later"]}],
        "outputs": ["combined"],
    }
    with pytest.raises(ToolInputRepairError) as caught:
        await prepare_vql(program, None, engine=service)
    for name in ("combined", "earlier", "later"):
        assert repr(name) in str(caught.value)
    for q in queries:
        q["all_rows"] = True
    await prepare_vql(program, None, engine=service)


def test_duplicate_names_identify_both_authored_declarations():
    with pytest.raises(ValidationError) as exc:
        Program.model_validate(
            {
                "queries": [{"name": "accounts", "domain": "account"}],
                "views": [{"name": "accounts", "source": "accounts"}],
            }
        )
    assert [item["loc"] for item in exc.value.errors()] == [
        ("queries", 0, "name"),
        ("views", 0, "name"),
    ]


def test_field_binding_reports_independent_siblings_without_dependent_noise():
    service = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    plan = Program.model_validate(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {"name": "a", "source": "tx", "columns": ["date"]},
                {"name": "b", "source": "tx", "columns": ["type"]},
                {"name": "c", "source": "a", "columns": ["extra"]},
            ],
        }
    )
    with pytest.raises(ValidationError) as exc:
        service.prepare(plan)
    assert [item["loc"] for item in exc.value.errors()] == [
        ("views", 0, "columns", 0),
        ("views", 1, "columns", 0),
    ]


@pytest.mark.parametrize(
    "clause,condition",
    [
        ("where", {"field": "transaction_date", "op": "contains", "value": "2026"}),
        ("where", {"field": "transaction_date", "op": "gte", "value": "2026-02-30"}),
        ("where", {"field": "amount", "op": "in", "value": ["91", "HKD 598"]}),
        ("having", {"field": "total", "op": "gte", "value": "NaN"}),
    ],
)
async def test_invalid_typed_predicate_rejected_before_external_read(clause, condition):
    from dataclasses import replace
    from unittest.mock import AsyncMock

    from vestry.vql.catalog import Catalog

    tx = build_catalog(None).resolve("transaction")
    read = AsyncMock(side_effect=AssertionError("must not read an invalid query"))
    engine = DomainQueryEngine(
        Catalog([replace(tx, effect="external", execute=read)]),
        session_scope=relational_session,
    )
    view = {
        "name": "selected",
        "source": "tx",
        clause: [{"op": "or", "predicates": [condition]}],
    }
    if clause == "having":
        view["aggregates"] = [{"name": "total", "op": "sum", "field": "amount"}]
    with pytest.raises(ValidationError) as error:
        await engine.execute(
            {"queries": [{"name": "tx", "domain": "transaction"}], "views": [view]}
        )
    assert [e["loc"] for e in error.value.errors()] == [
        ("views", 0, clause, 0, "predicates", 0, "value")
    ]
    read.assert_not_called()


@pytest.mark.parametrize(
    "op,value,valid",
    [
        ("in", "HKD", False),
        ("in", [], True),
        ("in", ["HKD", None], True),
        ("contains", 1, False),
        ("gte", None, False),
        ("gte", "2026-11-01", True),
        ("lte", "2026-11-30", True),
        ("ge", "2026-11-01", False),
        ("le", "2026-11-30", False),
        ("is_null", None, True),
        ("is_null", False, False),
    ],
)
def test_published_predicate_grammar_agrees_with_the_parser(op, value, valid):
    from vestry.vql.contracts import Predicate

    predicate = {"field": "field", "op": op, "value": value}
    assert (
        Draft202012Validator(Predicate.model_json_schema()).is_valid(predicate) is valid
    )
    if valid:
        Predicate.model_validate(predicate)
    else:
        with pytest.raises(ValidationError):
            Predicate.model_validate(predicate)


@pytest.mark.parametrize(
    ("node", "owner"),
    [
        (
            {"name": "nov", "domain": "transaction", "view": "default",
             "parameters": {"as_of": "2026-11-27"}},
            "Program.queries[]",
        ),
        ({"name": "recent", "source": "tx", "where": []}, "Program.views[]"),
    ],
)
async def test_single_plan_node_has_one_actionable_root_location(node, owner):
    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.orchestrator.vql_runtime import prepare_vql

    with pytest.raises(ToolInputRepairError) as raised:
        await prepare_vql(node, None, engine=None)
    (issue,) = raised.value.details["errors"]
    assert issue["loc"] == () and issue["type"] == "misplaced_plan_node"
    assert owner in issue["msg"]
    assert str(raised.value).count(owner) == 1
    with pytest.raises(ToolInputRepairError) as mixed:
        await prepare_vql({"queries": [], **node}, None, engine=None)
    assert {e["loc"] for e in mixed.value.details["errors"]} == {(k,) for k in node}
