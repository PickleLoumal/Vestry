"""Native metadata is addressable independently of executing financial programs."""

from inspect import signature
from typing import get_type_hints

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from tests.support.vql_database import relational_session
from vestry.application.services.vql import build_catalog
from vestry.application.services.vql_commands import build_command_executor
from vestry.vql.catalog import (
    SCHEMA_BASE,
    _schema_without_titles,
    command_schema,
    describe_catalog,
)
from vestry.vql.contracts import Program
from vestry.vql.sdk import ledger_client


@pytest.fixture
def catalog():
    relations = build_catalog(None)
    commands = tuple(build_command_executor(None).commands.values())
    return relations, commands


def references(node):
    if isinstance(node, dict):
        if "$ref" in node:
            yield node["$ref"]
        for value in node.values():
            yield from references(value)
    elif isinstance(node, list):
        for value in node:
            yield from references(value)


def test_all_native_contract_components_are_resolvable(catalog):
    relations, commands = catalog
    operations = [
        *({"domain": r.domain, "view": r.view} for r in relations),
        *({"domain": c.domain, "action": c.action} for c in commands),
    ]
    for operation in operations:
        kind = "relations" if "view" in operation else "commands"
        name = operation.get("view", operation.get("action"))
        document = describe_catalog(*catalog, **operation)[kind][
            f"{operation['domain']}.{name}"
        ]["parameters"]
        assert document["$id"].startswith(SCHEMA_BASE)
        Draft202012Validator.check_schema(document)
        for reference in references(document):
            assert reference.startswith("#/$defs/")
            assert reference.removeprefix("#/$defs/") in document["$defs"]


def test_proposal_schema_resolves_write_and_parameter_definitions_at_root(catalog):
    _, commands = catalog
    document = command_schema(commands)
    Draft202012Validator.check_schema(document)
    for reference in references(document):
        target = document
        for component in reference.removeprefix("#/").split("/"):
            target = target[component.replace("~1", "/").replace("~0", "~")]
    assert "Identifier" in document["$defs"]
    assert "SourceAddress" in document["$defs"]


def test_shared_proposal_envelope_keeps_command_specific_validation():
    from vestry.application.services.ledger_commands.approval_catalog import (
        PROPOSAL_COMMANDS,
    )

    validator = Draft202012Validator(command_schema(PROPOSAL_COMMANDS))
    row = {
        "type": "expense",
        "amount": "10.00",
        "description": "Fixture",
        "date": "2026-11-17",
        "source_account_id": "fixture-account",
    }
    command = {
        "domain": "transaction",
        "action": "insert",
        "parameters": {"rows": [row]},
        "bindings": {"/rows/0/amount": "fixture-field-reference"},
    }
    validator.validate(command)
    for invalid in (
        {**command, "domain": "subscription"},
        {**command, "unknown": True},
        {key: value for key, value in command.items() if key != "parameters"},
        {**command, "bindings": {"/rows/0/amount": 10}},
        {**command, "parameters": {"rows": [{**row, "idempotency_key": "external"}]}},
    ):
        assert not validator.is_valid(invalid), invalid


def test_standard_json_schema_decodes_query_without_external_discovery():
    validator = Draft202012Validator(Program.model_json_schema())
    request = {
        "queries": [{"name": "plans", "domain": "installment"}],
        "views": [
            {
                "name": "active",
                "source": "plans",
                "where": [{"field": "status", "op": "eq", "value": "active"}],
                "order_by": [{"field": "name", "descending": False}],
            }
        ],
        "outputs": ["active"],
    }
    validator.validate(request)
    Program.model_validate(request)


def test_generated_python_program_has_canonical_fields_and_requiredness():
    from vestry.vql import contracts
    from vestry.vql.sdk.ledger_client import program

    for name, generated in vars(program).items():
        if not isinstance(generated, type) or not hasattr(
            generated, "__required_keys__"
        ):
            continue
        native = getattr(contracts, name)
        assert set(get_type_hints(generated)) == set(native.model_fields)
        assert generated.__required_keys__ == {
            name for name, field in native.model_fields.items() if field.is_required()
        }
        if description := native.model_json_schema().get("description"):
            from inspect import cleandoc

            assert cleandoc(generated.__doc__) == description
    request = ledger_client.Program(
        queries=[ledger_client.Query(name="rows", domain="transaction")],
        views=[
            ledger_client.View(
                name="sorted",
                source="rows",
                order_by=[ledger_client.Order(field="amount", descending=True)],
            )
        ],
        unions=[ledger_client.SetUnion(name="combined", sources=["rows", "sorted"])],
    )
    assert type(request) is dict
    assert Program.model_validate(request).views[0].order_by[0].descending
    assert Program.model_validate(request).unions[0].sources == ["rows", "sorted"]


def test_regenerated_contracts_import_the_public_source_reference(tmp_path):
    from scripts.generate_vql_client import generate

    generate(tmp_path)
    for filename in ("program.py", "write.py"):
        source = tmp_path / filename
        namespace = {"__package__": ledger_client.__name__}
        exec(compile(source.read_text(), str(source), "exec"), namespace)
        assert namespace["SourceReference"] is ledger_client.SourceReference


def test_generated_api_retains_shared_identifier_and_unit_vocabulary():
    from vestry.attribution.formula_semantics import declared_quantity_signature
    from vestry.vql.runtime_contract import python_api_reference

    schema = Program.model_json_schema()
    defs = schema["$defs"]
    assert defs["Metric"]["properties"]["name"] == {"$ref": "#/$defs/Identifier"}
    assert defs["AssumptionInput"]["properties"]["unit"] == {
        "$ref": "#/$defs/QuantityUnit"
    }
    api = python_api_reference(writable=True)
    for compiled_type in ("CurrencyConversion", "PeriodEquivalent"):
        assert compiled_type not in defs
        assert not hasattr(ledger_client, compiled_type)
        assert compiled_type not in api
    for operation in ("convert_currency", "period_equivalent"):
        assert operation in defs["Expression"]["description"]
    assert defs["Identifier"]["description"] in api
    assert defs["QuantityUnit"]["description"] in api
    for definition in defs.values():
        if definition.get("type") == "object" and "description" in definition:
            # Generated Python indents multiline docstrings; semantic text is exact.
            assert " ".join(definition["description"].split()) in " ".join(api.split())
    assert "name: Identifier" in api and "unit: QuantityUnit" in api
    assert declared_quantity_signature(unit="1")[:2] == ("scalar", "1")
    assert declared_quantity_signature(unit="multiple")[:2] == ("ratio", "multiple")
    with pytest.raises(ValueError, match="Unknown quantity unit"):
        declared_quantity_signature(unit="factor")


def test_derive_discriminators_are_required_in_discovery_and_executable_types():
    """The M1 failure used an omitted tag allowed by the generated client."""
    from typing import get_args

    from vestry.vql import contracts
    from vestry.vql.sdk.ledger_client import program

    for native in get_args(get_args(contracts.Derivation)[0]):
        generated = getattr(program, native.__name__)
        assert "op" in generated.__required_keys__
        assert "op" in native.model_json_schema()["required"]

    request = {
        "queries": [{"name": "t", "domain": "transaction"}],
        "views": [
            {
                "name": "months",
                "source": "t",
                "derive": [
                    {"name": "ym", "field": "transaction_date", "unit": "month"}
                ],
            }
        ],
    }
    validator = Draft202012Validator(Program.model_json_schema())
    assert not validator.is_valid(request)
    with pytest.raises(ValidationError, match="union_tag_not_found"):
        Program.model_validate(request)
    request["views"][0]["derive"][0]["op"] = "date_bucket"
    validator.validate(request)
    assert Program.model_validate(request).views[0].derive[0].op == "date_bucket"


def test_metadata_has_one_entry_and_no_financial_program_branch():
    with pytest.raises(ValidationError) as exc:
        Program.model_validate({"catalog": {}})
    assert any(error["loc"] == ("catalog",) for error in exc.value.errors())
    assert "catalog" not in Program.model_json_schema()["properties"]


def test_catalog_discovery_does_not_accept_execution_permission(catalog):
    assert "account.insert" in describe_catalog(*catalog)["commands"]
    with pytest.raises(TypeError, match="writable"):
        describe_catalog(*catalog, writable=False)


def test_temporal_contract_is_owned_by_parameter_semantics(catalog):
    from vestry.vql import parameters as p

    relations, _ = catalog
    assert relations.resolve("goal", "health").temporal_basis == "historical_period_end"
    assert relations.resolve("goal").temporal_basis == "current_state"
    assert relations.resolve("subscription").temporal_basis == (
        "current_contract_with_dated_projection"
    )
    assert relations.resolve("installment").temporal_basis == (
        "current_contract_with_dated_projection"
    )
    assert (
        relations.resolve("budget", "history").temporal_basis == "historical_month_ends"
    )
    assert "Historical assessments" in relations.resolve("goal", "health").meaning
    for parameters in (p.GoalHistory, p.Window, p.BudgetHistory, p.Subscriptions):
        assert "temporal_basis" not in parameters.model_fields
        assert "temporal_basis" not in parameters.model_json_schema()["properties"]


def test_index_is_complete_and_selection_retains_the_same_operation_path(catalog):
    index = describe_catalog(*catalog)
    assert "transaction.classification_unresolved" in index["relations"]
    assert "subscription.default" in index["relations"]
    assert set(index) == {"protocol", "relations", "commands"}
    # Discovery can enumerate every operation without constructing a field schema.
    for relation in catalog[0]:
        assert index["relations"][f"{relation.domain}.{relation.view}"] == {
            "domain": relation.domain,
            "view": relation.view,
            "meaning": relation.meaning,
        }
    for command in catalog[1]:
        assert index["commands"][f"{command.domain}.{command.action}"] == {
            "domain": command.domain,
            "action": command.action,
            "meaning": command.meaning,
        }
    selected = describe_catalog(*catalog, domain="transaction")
    assert set(selected) == set(index)
    assert {entry["domain"] for entry in selected["relations"].values()} == {
        "transaction"
    }
    entry = selected["relations"]["transaction.classification_unresolved"]
    assert entry == index["relations"]["transaction.classification_unresolved"]
    assert (
        entry["meaning"]
        == catalog[0].resolve("transaction", "classification_unresolved").meaning
    )
    parameters = describe_catalog(
        *catalog, domain="transaction", view="classification_unresolved"
    )["relations"]["transaction.classification_unresolved"]["parameters"]
    assert parameters["required"] == ["items_artifact"]
    assert "$defs" not in index


def test_union_commands_describe_wire_parameters_not_pydantic_root(catalog):
    domain = describe_catalog(*catalog, domain="goal")
    for action in ("define", "funding", "transfer"):
        operation = domain["commands"][f"goal.{action}"]
        assert "parameters" not in operation
        schema = describe_catalog(*catalog, domain="goal", action=action)["commands"][
            f"goal.{action}"
        ]["parameters"]
        assert schema["oneOf"]
        assert "root" not in schema.get("properties", {})
        assert all(
            branch["$ref"].split("/")[-1] in schema["$defs"]
            for branch in schema["oneOf"]
        )


def test_every_discovered_operation_resolves_one_complete_local_contract(catalog):
    domains = {
        entry["domain"] for entry in describe_catalog(*catalog)["relations"].values()
    }
    for domain in domains:
        document = describe_catalog(*catalog, domain=domain)
        for kind, selector in (("relations", "view"), ("commands", "action")):
            for name, entry in document[kind].items():
                selected = describe_catalog(
                    *catalog, domain=domain, **{selector: entry[selector]}
                )
                assert set(selected) == set(document)
                assert set(selected[kind]) == {name}
                operation = selected[kind][name]
                assert {key: operation[key] for key in entry} == entry
                assert operation["columns"]
                schema = operation["parameters"]
                # Nested models/enums resolve without fetching another resource.
                validator = Draft202012Validator(schema)
                list(validator.iter_errors({}))


def test_discovery_has_no_separate_static_grammar_fetch():
    assert "schema" not in signature(ledger_client.describe).parameters
    assert "schema" not in signature(describe_catalog).parameters


@pytest.mark.asyncio
async def test_transaction_relation_declares_two_time_axes_and_no_page_protocol(
    catalog,
):
    from unittest.mock import patch

    from vestry.ledger.repositories.transaction import LedgerTransactionRepository
    from vestry.vql.engine import DomainQueryEngine
    from vestry.vql.parameters import PostedTransactions

    relations, _ = catalog
    relation = relations.resolve("transaction")
    assert relation.parameters is PostedTransactions
    assert set(relation.parameter_schema()["properties"]) == {"as_of", "known_at"}
    assert relation.temporal_basis == "journal_revision_by_business_and_recorded_time"
    assert relation.columns["amount"]["currency_field"] == "currency"
    assert relation.columns["recorded_at"]["temporal_basis"] == "journal_recorded_time"
    assert (
        relation.columns["account_name"]["temporal_basis"] == "current_entity_registry"
    )
    service = DomainQueryEngine(relations, session_scope=relational_session)
    with patch.object(LedgerTransactionRepository, "resolved_ledger_id") as read:
        with pytest.raises(ValidationError) as exc:
            await service.execute(
                {
                    "queries": [
                        {
                            "name": "invalid",
                            "domain": "transaction",
                            "parameters": {"as_of": "not-a-date"},
                        },
                        {
                            "name": "page",
                            "domain": "transaction",
                            "parameters": {"cursor": "x"},
                        },
                    ]
                }
            )
        assert [e["loc"][:3] for e in exc.value.errors()] == [
            ("queries", 0, "parameters"),
            ("queries", 1, "parameters"),
        ]
        read.assert_not_called()


def test_compact_schema_preserves_business_title_values_and_validation():
    schema = {
        "title": "Generated",
        "type": "object",
        "properties": {
            "title": {"title": "Title", "type": "string", "enum": ["Hello"]}
        },
        "default": {"title": "Hello"},
    }
    compact = _schema_without_titles(schema)
    assert compact["properties"]["title"] == {"type": "string", "enum": ["Hello"]}
    assert compact["default"] == {"title": "Hello"}
    for value in ({"title": "Hello"}, {"title": "Other"}, {"title": 1}, []):
        assert Draft202012Validator(schema).is_valid(value) == Draft202012Validator(
            compact
        ).is_valid(value)


def test_code_tool_exposes_the_installed_types_without_an_extra_schema_call():
    from tests.support.analysis_runtime import CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR
    from vestry.orchestrator.tool_pool import ToolPoolRequest
    from vestry.orchestrator.tools.analysis_workspace import make_analysis_tool_defs
    from vestry.vql.runtime_contract import python_api_reference

    definition = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)[0]
    reference = python_api_reference(writable=True)
    assert (
        definition.render_description(ToolPoolRequest(unlimited=True)).count(reference)
        == 1
    )
    assert "class Order(TypedDict)" in reference
    assert "descending: NotRequired[bool]" in reference
    assert "class RuntimeValueCell:" in reference
    assert "@dataclass(frozen=True, slots=True)" in reference
    assert "def materialize" not in reference
    assert "class RuntimeCatalog(TypedDict)" in reference
    assert "class RuntimeOperation(TypedDict)" in reference
    assert "columns: dict[str, dict[str, Any]]" in reference
    assert "def query(program: Program) -> RuntimeResult" in reference
    assert "schema=" not in reference
    assert "def write(" not in python_api_reference(writable=False)
    assert (
        signature(ledger_client.query).return_annotation is ledger_client.RuntimeResult
    )
    assert (
        signature(ledger_client.query).parameters["program"].annotation
        is ledger_client.Program
    )


def test_describe_python_selectors_share_the_discovered_signature(monkeypatch):
    from vestry.vql.sdk import ledger_client

    requests = []
    monkeypatch.setattr(ledger_client, "_request", requests.append)
    ledger_client.describe("account", "default")
    ledger_client.describe(domain="account", view="default")
    assert (
        requests[0]
        == requests[1]
        == {
            "operation": "vql_catalog",
            "domain": "account",
            "view": "default",
            "action": None,
        }
    )
    contract = str(signature(ledger_client.describe))
    assert contract.startswith("(domain:")
    assert ", *, action:" in contract


def test_budget_default_period_is_owned_by_observation_date():
    from vestry.vql.parameters import Budget

    assert Budget.model_validate({"as_of": "2024-02-29"}).month == "2024-02"
    assert Budget.model_validate({"as_of": "2026-01-01"}).month == "2026-01"
    assert (
        Budget.model_validate({"as_of": "2026-01-01", "month": "2025-12"}).month
        == "2025-12"
    )


def test_native_sdk_reference_resolves_exported_types_without_module_aliases():
    from vestry.vql.runtime_contract import python_api_reference

    text = python_api_reference(writable=True)
    assert "answer.AnswerNode" not in text
    assert "program.Program" not in text
    assert "write.Write" not in text
    assert "def paragraph(" not in text
    assert not hasattr(ledger_client, "answer")
    assert not hasattr(ledger_client, "paragraph")
    assert "Jinja" not in text
    assert "data.name.rows" not in text
    assert "RuntimeField" not in text
    assert "_payload" not in text
    assert "named native-source replacement" not in text
    compile(text, "native_sdk_contract", "exec")


def test_every_advertised_native_type_is_importable_from_the_client():
    """The advertised type namespace is the installed package's public API."""
    import ast

    from vestry.vql.runtime_contract import python_api_reference

    declarations = ast.parse(python_api_reference(writable=True)).body
    declared_names = [
        node.name if isinstance(node, ast.ClassDef) else node.name.id
        for node in declarations
        if isinstance(node, (ast.ClassDef, ast.TypeAlias))
    ]
    names = set(declared_names)
    assert len(declared_names) == len(names)
    # Compact rendering retains every installed input field and its docs.
    from importlib import import_module
    from inspect import getsource

    for module_name in (
        ledger_client.Program.__module__,
        ledger_client.Write.__module__,
    ):
        original = ast.parse(getsource(import_module(module_name))).body
        for index, node in enumerate(original):
            if not isinstance(node, (ast.ClassDef, ast.TypeAlias)):
                continue
            rendered = next(
                position
                for position, candidate in enumerate(declarations)
                if ast.dump(candidate) == ast.dump(node)
            )
            if index + 1 < len(original) and isinstance(original[index + 1], ast.Expr):
                assert ast.dump(declarations[rendered + 1]) == ast.dump(
                    original[index + 1]
                )
    namespace = {}
    exec(
        f"from {ledger_client.__name__} import {', '.join(sorted(names))}",
        namespace,
    )
    assert names <= namespace.keys()
    assert namespace["Derive"] is ledger_client.program.Derive
    assert namespace["Inputs"] is ledger_client.program.Inputs


@pytest.mark.parametrize("view", ["statements", "payment_options", "funding"])
def test_account_observation_contract_is_shared(view):
    from vestry.application.services.vql import build_catalog
    from vestry.vql.parameters import Account

    relation = build_catalog(None).resolve("account", view)
    assert relation.parameters is Account
    schema = relation.parameter_schema()
    assert "as_of" in schema["properties"]
    assert relation.temporal_basis == "observation_date"
    assert (
        Account.model_validate({"as_of": "2026-10-03"}).as_of.isoformat()
        == "2026-10-03"
    )


@pytest.mark.parametrize(
    "domain,view,field,expected,invalid",
    [
        ("financial", "income_categories", "group_by", "category", ["day", "month"]),
        ("financial", "expense_categories", "group_by", "category", ["week", "root"]),
        ("financial", "expense_comparison", "group_by", "category", ["month"]),
        ("financial", "positions", "include_breakdown", True, [False]),
        (
            "subscription",
            "occurrences",
            "source_types",
            ["subscription"],
            [None, [], ["installment"], ["subscription", "card_statement"]],
        ),
        (
            "installment",
            "payments",
            "source_types",
            ["installment"],
            [None, [], ["subscription"], ["installment", "installment"]],
        ),
    ],
)
def test_fixed_view_parameters_have_one_public_and_execution_contract(
    domain,
    view,
    field,
    expected,
    invalid,
):
    from vestry.vql.engine import DomainQueryEngine

    catalog = build_catalog(None)
    relation = catalog.resolve(domain, view)
    validator = Draft202012Validator(relation.parameter_schema())
    engine = DomainQueryEngine(catalog, session_scope=relational_session)

    base = {"compare_to": "prev_period"} if view == "expense_comparison" else {}
    for parameters in (base, {**base, field: expected}):
        validator.validate(parameters)
        plan = engine.prepare(
            Program(
                queries=[
                    {
                        "name": "selected",
                        "domain": domain,
                        "view": view,
                        "parameters": parameters,
                    }
                ]
            )
        ).plan
        assert plan.reads[0].parameters.model_dump(mode="json")[field] == expected

    for value in invalid:
        parameters = {**base, field: value}
        assert not validator.is_valid(parameters)
        with pytest.raises(ValidationError) as error:
            engine.prepare(
                Program(
                    queries=[
                        {
                            "name": "selected",
                            "domain": domain,
                            "view": view,
                            "parameters": parameters,
                        }
                    ]
                )
            )
        assert error.value.errors()[0]["loc"][:4] == (
            "queries",
            0,
            "parameters",
            field,
        )


@pytest.mark.parametrize(
    "view,total", [("income", "total_income"), ("expenses", "total_expense")]
)
def test_flow_totals_expose_only_total_parameters_and_fields(view, total):
    relation = build_catalog(None).resolve("financial", view)
    properties = relation.parameter_schema()["properties"]
    assert set(properties) == {
        "as_of",
        "period",
        "start_date",
        "end_date",
        "categories",
        "exclude_categories",
        "min_amount",
        "max_amount",
        "category_match",
    }
    assert set(relation.columns) == {
        "period",
        "start_date",
        "end_date",
        total,
        "source_transaction_count",
        "matched_transaction_count",
        "currency",
    }
    assert relation.grain == []
