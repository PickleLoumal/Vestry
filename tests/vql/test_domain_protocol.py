import asyncio
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import pytest

from tests.support.vql_database import relational_session
from tests.support.vql_projection import (
    evidence_projection,
    runtime_datasets,
    scalar_datasets,
)
from vestry.attribution.anchors import result_anchor
from vestry.attribution.contracts import (
    AttributionRunSnapshot,
    TableBlock,
)
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.attribution.run import AttributionRun
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.query_session import QuerySession, query_session_scope
from vestry.runtime.loop.execution import _compile_answer_for_delivery
from vestry.vql.catalog import Catalog, Relation
from vestry.vql.contracts import Program
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.observation_storage import observation_records
from vestry.vql.parameters import Parameters
from vestry.vql.results import result_observations


def inspect_cell(cell):
    return cell["value"]


@pytest.mark.asyncio
async def test_source_row_identity_does_not_hash_each_row(monkeypatch):
    import hashlib

    original = hashlib.sha256
    calls = []

    def measured(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(hashlib, "sha256", measured)
    measurements = []
    for count in (1, 2000):
        calls.clear()
        service, _ = engine(n=count)
        bundle = await service.execute(
            {"queries": [{"name": "tx", "domain": "transaction"}]}
        )
        measurements.append(len(calls))
        keys = [r["key"] for r in bundle["items"]["tx"]["rows"]]
        assert len(set(keys)) == count
        assert keys[-1].endswith(f"items.{count - 1}")
    # Observe actual hashing, including the one owned query-scope identity;
    # adding 1,999 source rows must not add per-row or presentation hashes.
    assert measurements[1] <= measurements[0]
    print({"source_rows": [1, 2000], "sha256_calls": measurements})


def extractor(data):
    return [
        EvidenceObservation(
            source="ledger",
            kind="metric",
            label="Amount",
            display_value=f"{r['amount']} {r['currency']}",
            numeric_value=Decimal(r["amount"]),
            unit=r["currency"],
            currency=r["currency"],
            measure="cash_flow_amount",
            locator=f"items.{i}.amount",
        )
        for i, r in enumerate(data["items"])
    ]


def engine(n=4, currencies=None):
    calls = []

    async def read(arguments):
        calls.append(arguments.model_dump())
        return {
            "items": [
                {
                    "transaction_id": f"t{i}",
                    "description": f"Meal {i}",
                    "amount": str(i + 1),
                    "currency": currencies[i % len(currencies)]
                    if currencies
                    else "HKD",
                    "account_id": "a1",
                }
                for i in range(n)
            ],
            "query_scope": {"ledger_id": "L1", "as_of": "2026-10-14"},
        }

    relation = Relation(
        domain="transaction",
        view="default",
        producer="transactions",
        parameters=Parameters,
        execute=read,
        extractors=(extractor,),
        rows="items",
        keys=("transaction_id",),
        meaning="Posted transactions",
        columns={
            "transaction_id": {"type": "string"},
            "description": {"type": "string"},
            "amount": {"type": "quantity"},
            "currency": {"type": "string"},
            "account_id": {"type": "string"},
        },
        default_columns=("description", "amount"),
    )
    return DomainQueryEngine(
        Catalog([relation]), session_scope=relational_session
    ), calls


@pytest.mark.asyncio
async def test_group_projection_retains_computed_fields_for_evidence():
    service, calls = engine(n=4)
    bundle = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "summary",
                    "source": "tx",
                    "group_by": ["currency"],
                    "aggregates": [
                        {"name": "n", "op": "count", "field": "transaction_id"},
                        {"name": "total", "op": "sum", "field": "amount"},
                        {"name": "average", "op": "mean", "field": "amount"},
                    ],
                    "having": [{"field": "n", "op": "gt", "value": 2}],
                    "order_by": [{"field": "total", "descending": True}],
                    "limit": 1,
                    "columns": ["currency"],
                }
            ],
            "outputs": ["summary"],
        }
    )
    result = bundle["items"]["summary"]
    assert list(result["columns"]) == ["currency"]
    assert list(result["rows"][0]["cells"]) == ["currency"]
    captured = next(
        source["data"]
        for source in bundle["sources"]
        if source["producer"] == "vql.expression"
        and source["parameters"]["name"] == "summary"
    )
    computed = captured["derived"][0]
    assert {name: Decimal(value) for name, value in computed.items()} == {
        "n": Decimal(4),
        "total": Decimal(10),
        "average": Decimal("2.5"),
    }
    scope = captured["derived_scopes"][0]
    assert len(scope["count_members"]["n"]) == 4
    assert len(calls) == 1


def materialize(payload, *, tool_name="vql", call_id="query", run=None):
    from vestry.orchestrator.tool_runtime_handlers import _materialize_attributed_output

    run = run or AttributionRun.open(run_id="vql-test", session_id="vql-session")
    captured = materialize_tool_evidence(
        tool_name,
        payload,
        ToolEvidenceSpec(extractors=(result_observations,)),
        evidence_id_for_source=run.evidence_id_for_source,
    )
    enriched = _materialize_attributed_output(
        attribution_run=run,
        call_id=call_id,
        tool_name=tool_name,
        output=captured.payload,
        drafts=captured.drafts,
    )
    snapshot = run.freeze()
    return snapshot, evidence_projection(enriched)


def restored_rows(model, name):
    """Inspect field coordinates and metadata, not a second production row shape."""
    from copy import deepcopy

    from vestry.attribution.financial_evidence import (
        format_currency,
        format_decimal,
        format_percent,
    )
    from vestry.vql.coordinates import field_reference

    def merge(target, extra):
        for key, value in extra.items():
            if isinstance(value, dict) and isinstance(target.get(key), dict):
                merge(target[key], value)
            else:
                target[key] = deepcopy(value)
        return target

    item = model["items"][name]
    restored = []
    for index, row in enumerate(item["rows"]):
        metadata = {
            field: merge(deepcopy(item.get("evidence", {})), schema.get("evidence", {}))
            for field, schema in item["columns"].items()
        }
        for group in item.get("row_evidence", [[]] * len(item["rows"]))[index]:
            for field in group["columns"]:
                merge(metadata[field], group["metadata"])
        result = {}
        for field in item["columns"]:
            cell = merge(
                metadata[field],
                row[field].get("evidence", {})
                if field in row and isinstance(row[field], dict)
                else item.get("cell_evidence", [{}] * len(item["rows"]))[index].get(
                    field, {}
                ),
            )
            if field not in row:
                result[field] = {"state": "unavailable"}
                continue
            value = row[field]["value"] if isinstance(row[field], dict) else row[field]
            if value is not None and "dimension" in cell:
                value = (
                    format_currency(
                        Decimal(value),
                        cell["unit"],
                        per_unit=cell.get("per_unit"),
                        measure=cell.get("measure"),
                    )
                    if cell["dimension"] == "currency"
                    else format_percent(Decimal(value))
                    if cell["dimension"] == "percentage"
                    else format_decimal(Decimal(value))
                )
            elif isinstance(value, bool):
                value = str(value).lower()
            result[field] = {
                **cell,
                "value": value,
                "ref": field_reference(item["result_id"], index, field),
            }
        restored.append(result)
    return restored


@pytest.mark.asyncio
async def test_catalog_discovery_is_selected_metadata_without_financial_reads():
    from vestry.application.services.vql import build_catalog
    from vestry.vql.catalog import describe_catalog

    catalog = build_catalog(None)
    index = describe_catalog(catalog, ())
    assert {
        (entry["domain"], entry["view"]) for entry in index["relations"].values()
    } == {(relation.domain, relation.view) for relation in catalog}
    detail = describe_catalog(catalog, (), domain="goal", view="funding")
    assert (
        detail["relations"]["goal.funding"]
        == catalog.resolve("goal", "funding").describe()
    )


@pytest.mark.asyncio
async def test_materialized_columns_keep_domain_types_and_definitions():
    service, _ = engine()
    original = service.catalog.resolve("transaction")
    service.catalog = Catalog(
        [
            replace(
                original,
                columns={
                    **original.columns,
                    "amount": {"type": "number", "description": "Posted amount"},
                    "currency": {"type": "string", "enum": ["HKD", "USD"]},
                },
            )
        ]
    )
    bundle = await service.execute(
        {"queries": [{"name": "tx", "domain": "transaction"}]}
    )
    columns = bundle["items"]["tx"]["columns"]
    assert columns["amount"]["description"] == "Posted amount"
    assert columns["currency"]["enum"] == ["HKD", "USD"]
    amounts = [
        item
        for item in result_observations(bundle)
        if getattr(item, "numeric_value", None) is not None
        and item.locator.endswith(".amount")
    ]
    assert len(amounts) == 4
    assert all(
        item.metadata["field_origins"][0]["definition"] == "Posted amount"
        for item in amounts
    )


def test_goal_assessment_rules_and_funding_are_separate_native_relations():
    from vestry.application.services.vql import build_catalog

    catalog = build_catalog(None)
    overview = catalog.resolve("goal")
    assert "lifecycle_state" in overview.default_columns
    assert overview.default_columns == ("definition.title", "lifecycle_state")
    assert "assessment.health" in overview.columns
    assert "definition.funding_plan.target_amount" not in overview.default_columns
    rules = catalog.resolve("goal", "rules")
    factors = catalog.resolve("goal", "factors")
    funding = catalog.resolve("goal", "funding")
    assert {r.producer for r in (overview, factors, funding)} == {"goals"}
    assert rules.producer == "goal.rules"
    assert "healthy_boundary" in rules.default_columns
    assert "observation.canonical_value" in factors.default_columns
    assert "definition.funding_plan.target_amount" in funding.default_columns


def test_account_catalog_exposes_stored_type_and_balance_semantics():
    from vestry.application.services.vql import build_catalog

    columns = build_catalog(None).resolve("account").columns
    assert columns["account_type"]["enum"] == ["asset", "liability", "credit_card"]
    assert (
        "positive balance remains credit_card" in columns["account_type"]["description"]
    )
    assert "unposted installment" in columns["current_balance"]["description"]
    assert (
        "does not establish a specific withdrawal date"
        in columns["is_liquid"]["description"]
    )


@pytest.mark.asyncio
async def test_database_reads_share_one_session_without_concurrent_tasks():
    service, _ = engine()
    relation = service.catalog.resolve("transaction")
    calls, active = [], False

    async def read(args):
        nonlocal active
        assert not active
        active = True
        calls.append(args)
        await asyncio.sleep(0)
        data = await relation.execute(args)
        active = False
        return data

    service.catalog = Catalog(
        [
            replace(relation, execute=read),
            replace(relation, domain="account", producer="accounts", execute=read),
        ]
    )
    await service.execute(
        {
            "queries": [
                {"name": "first", "domain": "transaction"},
                {"name": "second", "domain": "transaction"},
                {"name": "accounts", "domain": "account"},
            ]
        }
    )
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_native_table_does_not_use_model_or_markdown(monkeypatch):
    from vestry.attribution.compiler import AnswerAttributor

    def forbidden(*_args, **_kwargs):
        raise AssertionError("Native result rendering must not parse Markdown")

    monkeypatch.setattr(
        "vestry.attribution.compiler._MarkdownAttributionCompiler.compile_blocks",
        forbidden,
    )
    service, calls = engine(n=2000)
    result = await service.execute(
        {"queries": [{"name": "tx", "domain": "transaction"}]}
    )
    snapshot, model = materialize(result)
    answer = AnswerAttributor.compile_results(
        references=(model["items"]["tx"]["ref"],),
        evidence=snapshot,
    )
    assert len(calls) == 1
    table = answer.document.blocks[0]
    assert len(table.rows) == 2000
    assert (
        len({b.evidence_id for e in answer.attribution.edges for b in e.bindings})
        == 4000
    )
    assert "Meal 1999" in answer.document.plain_text
    from vestry.vql.activity import project_result_activity

    assert (
        "rows"
        not in project_result_activity({"items": runtime_datasets(result)})["items"][
            "tx"
        ]
    )
    datasets = runtime_datasets(result)
    assert len(datasets["tx"]["rows"]) == 2000
    assert datasets["tx"]["rows"][-1]["amount"]["value"] == "2000"


@pytest.mark.asyncio
async def test_explicit_result_projection_keeps_source_and_binds_native_table():
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.vql.results import result_observations

    service, calls = engine(n=2000)
    result = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [{"name": "table", "source": "tx", "columns": ["amount"]}],
            "outputs": ["table"],
        }
    )
    source_observations = list(observation_records(result))
    selected = result_observations(result)
    assert len(selected) == 2002  # Fields, result identity and row count.
    assert observation_records(result) == source_observations
    assert len(source_observations) == len(selected)
    assert set(result["items"]) == {"table"}
    assert len(result["sources"][0]["data"]["items"]) == 2000
    snapshot, _ = materialize(result)
    unselected = AnswerAttributor.compile(
        raw_markdown="Here are your transactions.", evidence=snapshot
    )
    assert not any(b.type == "table" for b in unselected.document.blocks)
    answer = AnswerAttributor.compile(
        raw_markdown="Here are your transactions.\n\n"
        + result_anchor(runtime_datasets(result)["table"]["ref"]),
        evidence=snapshot,
    )
    tables = [block for block in answer.document.blocks if block.type == "table"]
    assert len(tables) == 1
    assert len(tables[0].rows) == 2000
    bound = {b.evidence_id for e in answer.attribution.edges for b in e.bindings}
    assert len(bound) == 2000
    assert len(calls) == 1
    root = next(e for e in snapshot.evidence if e.metadata.get("vql_result"))
    explicit = AnswerAttributor.compile(
        raw_markdown=f"[Result](result:vql://results/{root.metadata['vql_result']['presentation_id']})",
        evidence=snapshot,
    )
    assert len(explicit.document.blocks) == 1


@pytest.mark.asyncio
async def test_default_projection_does_not_restrict_result_evidence():
    from copy import deepcopy

    from vestry.vql.results import result_observations

    service, calls = engine(n=4)
    bundle = await service.execute(
        {"queries": [{"name": "tx", "domain": "transaction"}]}
    )
    before = deepcopy(bundle)
    snapshot, model = materialize(bundle)
    assert len(snapshot.evidence) == 22  # Every returned field, independent of display.
    assert (
        len(observation_records(bundle)) == 22
    )  # Five-column source, identity and count.
    assert any(e.locator.endswith(".account_id") for e in snapshot.evidence)
    assert any(
        o["locator"].endswith(".account_id") for o in observation_records(bundle)
    )
    reused = await service.execute_prepared(
        service.prepare(
            Program.model_validate(
                {
                    "reuse": [
                        {
                            "name": "saved",
                            "result_id": model["items"]["tx"]["result_id"],
                        }
                    ],
                    "views": [
                        {
                            "name": "accounts",
                            "source": "saved",
                            "columns": ["account_id"],
                        }
                    ],
                    "outputs": ["accounts"],
                }
            ),
            reused={"saved": (bundle, "tx")},
        )
    )
    assert bundle == before
    assert len(calls) == 1
    assert len(result_observations(reused)) == 6
    later, projected = materialize(reused)
    assert len(later.evidence) == 6
    assert all(
        inspect_cell(r["account_id"]) == "a1"
        for r in restored_rows(projected, "accounts")
    )


@pytest.mark.asyncio
async def test_native_output_selection_preserves_all_field_evidence():
    service, calls = engine()
    plan = {"queries": [{"name": "tx", "domain": "transaction"}]}
    with query_session_scope(QuerySession(), "ledger"):
        compact = await service.execute(plan)
        detailed = await service.execute({**plan, "outputs": ["tx"]})
    assert observation_records(compact) == observation_records(detailed)
    snapshot, model = materialize(detailed)
    assert len(model["items"]["tx"]["rows"]) == 4
    assert set(model["items"]["tx"]["rows"][0]) == {
        "description",
        "amount",
    }
    # Presentation does not implicitly append identity columns. The coding
    # result and its complete field evidence still support joins and citations.
    from tests.support.vql_projection import runtime_datasets
    from vestry.vql.coordinates import field_reference

    code = runtime_datasets(detailed)["tx"]
    assert code["rows"][0]["transaction_id"]["value"] == "t0"
    reference = field_reference(code["result_id"], 0, "transaction_id")
    identity = ModelEvidenceReferenceIndex.from_snapshot(
        snapshot
    ).evidence_for_reference(reference)
    assert identity.literal.lexical_value == "t0"
    amount = restored_rows(model, "tx")[0]["amount"]
    common = model["items"]["tx"]["columns"]["amount"]["evidence"]
    assert common["unit"] == "HKD"
    assert model["items"]["tx"]["rows"][0]["amount"] == "1"
    assert (
        "value_marker" not in amount
        and "value" in amount
        and "citation_marker" not in amount
    )
    assert amount["ref"].startswith("v")
    from vestry.orchestrator.tool_result_store import project_model_output

    index = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    # Replaying the conversation must not expand each field's ref into markers.
    assert project_model_output(model, "full") == model
    for row in restored_rows(model, "tx"):
        for cell in row.values():
            from vestry.attribution.references import model_evidence_cell

            expected = model_evidence_cell(
                cell["ref"],
                index.evidence_for_reference(cell["ref"]).model_dump(mode="json"),
            )
            expected.pop("citation_marker", None)
            expected.pop("value_marker", None)
            # Model rows now carry raw scalars; the source owns display formatting.
            expected.pop("value", None)
            expected.pop("label", None)
            cell.pop("value")
            assert cell == expected
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_outputs_select_intermediate_relations_once():
    service, calls = engine()
    result = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "totals",
                    "source": "tx",
                    "aggregates": [{"name": "count", "op": "count"}],
                }
            ],
            "outputs": ["totals", "tx"],
        }
    )
    assert result["outputs"] == ["totals", "tx"]
    assert len(calls) == 1
    snapshot, model = materialize(result)
    assert len(model["items"]["tx"]["rows"]) == 4
    assert snapshot.evidence


@pytest.mark.asyncio
async def test_repeated_native_results_share_captured_source_and_rendering():
    from vestry.attribution.compiler import AnswerAttributor

    service, _calls = engine()
    with query_session_scope(QuerySession(), "ledger"):
        first = await service.execute(
            {
                "queries": [{"name": "first", "domain": "transaction"}],
            }
        )
        second = await service.execute(
            {
                "queries": [{"name": "renamed", "domain": "transaction"}],
            }
        )
    run = AttributionRun.open(run_id="vql-test", session_id="vql-session")
    for call_id, bundle in (("first", first), ("second", second)):
        captured = materialize_tool_evidence(
            "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
        )
        run.ingest_tool_result(
            call_id=call_id,
            tool_name="vql",
            drafts=captured.drafts,
        )
    snapshot = run.freeze()
    roots = [e for e in snapshot.evidence if e.metadata.get("vql_result")]
    assert len(roots) == 1
    assert (
        roots[0].metadata["vql_result"]["presentation_id"]
        == (first["items"]["first"]["result_id"])
    )
    answer = AnswerAttributor.compile(
        raw_markdown=result_anchor(runtime_datasets(second)["renamed"]["ref"]),
        evidence=snapshot,
    )
    assert len([b for b in answer.document.blocks if b.type == "table"]) == 1
    assert run.freeze() == snapshot
    assert all(e in snapshot.evidence for e in answer.attribution.evidence)


@pytest.mark.asyncio
async def test_shared_read_views_sort_and_derived_evidence():
    service, calls = engine()
    payload = await service.execute(
        {
            "queries": [
                {"name": "tx", "domain": "transaction"},
                {"name": "same", "domain": "transaction"},
            ],
            "views": [
                {
                    "name": "table",
                    "source": "tx",
                    "columns": ["description", "amount"],
                    "order_by": [{"field": "amount", "descending": True}],
                },
                {
                    "name": "total",
                    "source": "tx",
                    "group_by": ["currency"],
                    "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                },
            ],
        }
    )
    assert len(calls) == 1
    assert len(payload["items"]["total"]["rows"]) == 1
    assert Decimal(scalar_datasets(payload)["total"]["rows"][0]["total"]) == Decimal(
        "10"
    )
    snapshot, model = materialize(payload)
    answer = _compile_answer_for_delivery(
        draft=result_anchor(model["items"]["table"]["ref"]),
        snapshot=snapshot,
        visibility="user",
    )
    table = answer.document.blocks[0]
    assert isinstance(table, TableBlock)
    assert len(table.rows) == 4
    assert "Meal 3" in answer.document.plain_text
    assert answer.document.plain_text.index(
        "Meal 3"
    ) < answer.document.plain_text.index("Meal 0")
    bound = {b.evidence_id for e in answer.attribution.edges for b in e.bindings}
    assert len(bound) == 8
    # Durable snapshot/reconnect uses the exact source IDs and values.
    restored = AttributionRunSnapshot.model_validate_json(snapshot.model_dump_json())
    replay = _compile_answer_for_delivery(
        draft=result_anchor(model["items"]["table"]["ref"]),
        snapshot=restored,
        visibility="user",
    )
    assert replay.document == answer.document
    from vestry.runtime.transcript_items import model_visible_answer_text

    history = model_visible_answer_text(answer.document, answer.attribution)
    assert "|" not in history
    history_answer = _compile_answer_for_delivery(
        draft=history, snapshot=restored, visibility="user"
    )
    assert history_answer.document == answer.document
    assert snapshot.formulas
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.source_snapshot import ToolResultSnapshot

    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="u",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=payload,
    )
    verification = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert verification.status == "passed", verification.model_dump_json()


@pytest.mark.asyncio
async def test_two_thousand_rows_do_not_enter_model_context_or_model_answer():
    service, _ = engine(2000)
    payload = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {"name": "table", "source": "tx", "columns": ["description", "amount"]}
            ],
        }
    )
    snapshot, model = materialize(payload)
    # The real materialized coding receipt is exercised by
    # test_analysis_native_selection; this test owns native document expansion.
    token = result_anchor(model["items"]["table"]["ref"])
    assert len(token) == len("[Result](result:vql://results/)") + 32
    answer = _compile_answer_for_delivery(
        draft=token, snapshot=snapshot, visibility="user"
    )
    assert len(answer.document.blocks[0].rows) == 2000
    assert (
        len({b.evidence_id for e in answer.attribution.edges for b in e.bindings})
        == 4000
    )
    from vestry.runtime.transcript_items import model_visible_answer_text

    assert len(model_visible_answer_text(answer.document, answer.attribution)) < 200


@pytest.mark.asyncio
async def test_currency_and_join_cardinality_are_not_silently_changed():
    service, _ = engine(currencies=["HKD", "USD"])
    with pytest.raises(ValueError, match="compatible typed"):
        await service.execute(
            {
                "queries": [{"name": "tx", "domain": "transaction"}],
                "views": [
                    {
                        "name": "bad",
                        "source": "tx",
                        "aggregates": [{"name": "sum", "op": "sum", "field": "amount"}],
                    }
                ],
            }
        )
    with pytest.raises(ValueError, match="cardinality"):
        await service.execute(
            {
                "queries": [{"name": "tx", "domain": "transaction"}],
                "joins": [
                    {
                        "name": "bad",
                        "left": "tx",
                        "right": "tx",
                        "on": {"account_id": "account_id"},
                        "cardinality": "one_to_one",
                    }
                ],
            }
        )


@pytest.mark.asyncio
async def test_failed_source_is_not_an_empty_success():
    async def fail(_):
        raise RuntimeError("database unavailable")

    service, _ = engine()
    service.catalog = Catalog(
        [replace(service.catalog.resolve("transaction"), execute=fail)]
    )
    with pytest.raises(RuntimeError, match="unavailable"):
        await service.execute({"queries": [{"name": "tx", "domain": "transaction"}]})


@pytest.mark.asyncio
async def test_cancelled_program_joins_its_source_before_returning():
    waiting, cancelled = asyncio.Event(), asyncio.Event()
    service, _ = engine()
    original = service.catalog.resolve("transaction")

    async def wait(_):
        waiting.set()
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            cancelled.set()

    async def not_started(_):
        raise AssertionError("A second database source must not run concurrently")

    service.catalog = Catalog(
        [
            replace(original, execute=wait),
            replace(
                original, domain="account", producer="accounts", execute=not_started
            ),
        ]
    )
    from vestry.query_session import QuerySession, query_session_scope

    with query_session_scope(QuerySession(), "cancelled-program"):
        task = asyncio.create_task(
            service.execute(
                {
                    "queries": [
                        {"name": "tx", "domain": "transaction"},
                        {"name": "accounts", "domain": "account"},
                    ]
                }
            )
        )
        await waiting.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_empty_relation_retains_columns_and_renders_without_fake_evidence():
    service, _ = engine(0)
    payload = await service.execute(
        {"queries": [{"name": "tx", "domain": "transaction"}]}
    )
    snapshot, model = materialize(payload)
    answer = _compile_answer_for_delivery(
        draft=result_anchor(model["items"]["tx"]["ref"]),
        snapshot=snapshot,
        visibility="user",
    )
    assert answer.document.blocks[0].header
    assert not answer.document.blocks[0].rows
    assert not answer.attribution.edges


@pytest.mark.asyncio
async def test_filtered_aggregate_keeps_exact_member_inputs():
    service, _ = engine()
    payload = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "outputs": ["small"],
            "views": [
                {
                    "name": "small",
                    "source": "tx",
                    "where": [{"field": "amount", "op": "lte", "value": 2}],
                    "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                }
            ],
        }
    )
    snapshot, model = materialize(payload)
    assert Decimal(scalar_datasets(payload)["small"]["rows"][0]["total"]) == Decimal(
        "3"
    )
    assert len(snapshot.formulas[0].input_evidence_ids) == 2
    assert Decimal(model["items"]["small"]["rows"][0]["total"]) == Decimal("3")


def test_invalid_plan_dependency_rejected_before_io():
    from vestry.vql.contracts import Program

    service, reads = engine()
    program = Program.model_validate(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [{"name": "bad", "source": "missing"}],
        }
    )
    with pytest.raises(ValueError, match=r"Unknown relation.*missing"):
        service.prepare(program)
    assert reads == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [{"name": "bad", "source": "missing"}],
        },
        {"reuse": [{"name": "previous", "result_id": "unknown"}]},
    ],
)
async def test_model_plan_errors_are_repairable_before_source_io(arguments):
    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.orchestrator.vql_runtime import prepare_vql

    context = SimpleNamespace(
        attribution_run=AttributionRun.open(run_id="invalid-plan", session_id="vql"),
    )
    service, reads = engine()
    with pytest.raises(ToolInputRepairError):
        await prepare_vql(arguments, context, engine=service)
    assert reads == []


@pytest.mark.asyncio
async def test_unknown_join_column_is_rejected_by_compilation_before_source_io():
    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.orchestrator.vql_runtime import prepare_vql

    service, calls = engine()
    with pytest.raises(ToolInputRepairError, match="Unknown VQL field 'amount'"):
        await prepare_vql(
            {
                "queries": [{"name": "tx", "domain": "transaction"}],
                "joins": [
                    {
                        "name": "j",
                        "left": "tx",
                        "right": "tx",
                        "on": {"description": "description"},
                        "cardinality": "one_to_one",
                    }
                ],
                "views": [{"name": "v", "source": "j", "columns": ["amount"]}],
            },
            SimpleNamespace(),
            engine=service,
        )
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["tx", "items", "top_items", "items_row_count"])
async def test_reuse_loads_authenticated_snapshot_without_database_read(name):
    from vestry.attribution.authoring import EvidenceAuthoringResolver
    from vestry.attribution.source_snapshot import ToolResultSnapshot
    from vestry.orchestrator.vql_runtime import prepare_vql

    service, calls = engine()
    payload = await service.execute(
        {"queries": [{"name": name, "domain": "transaction"}]}
    )
    snapshot, model = materialize(payload)
    source = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="u",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=payload,
    )

    async def resolve(refs):
        assert len(refs) == 1 and refs[0].call_id == "query"
        return (ToolResultSnapshot.model_validate_json(source.model_dump_json()),)

    context = SimpleNamespace(
        evidence_resolver=EvidenceAuthoringResolver.from_snapshot(snapshot),
        attribution_run=AttributionRun.from_snapshot(snapshot),
        resolve_source_snapshots=resolve,
    )
    ref = model["items"][name]["result_id"]
    args = {
        "reuse": [
            {"name": "previous", "result_id": ref},
            {"name": "same", "result_id": ref},
        ],
        "views": [
            {
                "name": "filtered",
                "source": "previous",
                "where": [{"field": "amount", "op": "gt", "value": 2}],
                "columns": ["description", "amount"],
            }
        ],
    }
    prepared = await prepare_vql(args, context, engine=service)
    result = await service.execute_prepared(prepared.handler_arguments["query"])
    assert len(calls) == 1
    assert len(result["sources"]) == 1
    assert result["items"]["same"]["rows"] == payload["items"][name]["rows"]
    assert "previous" not in result["items"]
    assert result["items"]["filtered"]["row_count"] == 2
    assert prepared.input_proof_refs == (source.snapshot_id,)
    restored, projection = materialize(
        result, call_id="reuse", run=AttributionRun.from_snapshot(snapshot)
    )
    answer = _compile_answer_for_delivery(
        draft=result_anchor(projection["items"]["filtered"]["ref"]),
        snapshot=restored,
        visibility="user",
    )
    assert len(answer.document.blocks[0].rows) == 2
    assert "Meal 2" in answer.document.plain_text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [
        {
            "queries": [
                {"name": "tx", "domain": "transaction"},
                {"name": "bad", "domain": "transaction", "parameters": {"typo": 1}},
            ]
        },
        {"views": [{"name": "bad", "source": "tx", "columns": ["nonexistent"]}]},
        {
            "views": [
                {
                    "name": "bad",
                    "source": "tx",
                    "where": [{"field": "nonexistent", "value": 1}],
                }
            ]
        },
        {
            "views": [
                {
                    "name": "bad",
                    "source": "tx",
                    "aggregates": [{"name": "s", "op": "sum", "field": "nonexistent"}],
                }
            ]
        },
        {"outputs": ["nonexistent"]},
    ],
)
async def test_entire_plan_is_resolved_before_first_read(change):
    service, calls = engine()
    with pytest.raises(ValueError):
        await service.execute(
            {
                "queries": [{"name": "tx", "domain": "transaction"}],
                **change,
            }
        )
    assert calls == []


@pytest.mark.asyncio
async def test_grouping_without_aggregate_is_distinct_and_outputs_are_explicit():
    service, calls = engine(currencies=["HKD", "USD"])
    payload = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [{"name": "currencies", "source": "tx", "group_by": ["currency"]}],
            "outputs": ["currencies"],
        }
    )
    assert len(calls) == 1
    assert payload["items"]["currencies"]["row_count"] == 2
    snapshot, model = materialize(payload)
    assert set(model["items"]) == {"currencies"}
    answer = _compile_answer_for_delivery(
        draft=result_anchor(model["items"]["currencies"]["ref"]),
        snapshot=snapshot,
        visibility="user",
    )
    assert len(answer.document.blocks[0].rows) == 2
    assert "HKD" in answer.document.plain_text and "USD" in answer.document.plain_text


@pytest.mark.asyncio
async def test_empty_aggregate_preserves_shape_without_fabricating_money():
    service, _ = engine(0)
    payload = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "summary",
                    "source": "tx",
                    "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                    "columns": ["total"],
                }
            ],
        }
    )
    assert set(payload["items"]["summary"]["columns"]) == {"total"}
    assert set(payload["items"]["summary"]["rows"][0]["cells"]) == {"total"}
    assert scalar_datasets(payload)["summary"]["rows"] == [{"total": None}]


def test_native_catalog_fields_and_provider_schema_agree():
    import jsonschema

    from vestry.application.services.vql import build_catalog
    from vestry.vql.contracts import Program

    catalog = build_catalog(None)
    schema = Program.model_json_schema()
    jsonschema.Draft202012Validator.check_schema(schema)
    for relation in catalog:
        assert set(relation.default_columns) <= relation.columns.keys()
        assert set(relation.grain) <= relation.columns.keys()
    jsonschema.validate(
        {
            "queries": [
                {
                    "name": "tx",
                    "domain": "transaction",
                    "parameters": {"as_of": "2026-10-14"},
                }
            ]
        },
        schema,
    )
    with pytest.raises(ValueError, match="typo"):
        DomainQueryEngine(catalog, session_scope=relational_session).prepare(
            Program.model_validate(
                {
                    "queries": [
                        {
                            "name": "tx",
                            "domain": "transaction",
                            "parameters": {"as_of": "2026-10-14", "typo": 1},
                        }
                    ]
                }
            )
        )
    occurrence_schema = catalog.resolve(
        "subscription", "occurrences"
    ).parameter_schema()
    jsonschema.validate({"source_types": ["subscription"]}, occurrence_schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"source_types": ["installment"]}, occurrence_schema)


def test_vql_core_has_no_tool_or_application_dependencies():
    import ast
    from pathlib import Path

    import vestry.vql

    for source in Path(vestry.vql.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(source.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith(
                    (
                        "vestry.orchestrator",
                        "vestry.agents",
                        "vestry.application",
                        "vestry.presentation",
                        "vestry.ledger",
                    )
                ), (source, node.module)


@pytest.mark.asyncio
async def test_mixed_currency_columns_do_not_inherit_the_last_rows_unit():
    service, _ = engine(currencies=["HKD", "USD"])
    bundle = await service.execute(
        {"queries": [{"name": "tx", "domain": "transaction"}], "outputs": ["tx"]}
    )
    assert "currency" not in bundle["items"]["tx"]["columns"]["amount"]
    snapshot, projected = materialize(bundle)
    index = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    for row, currency in zip(
        restored_rows(projected, "tx"), ["HKD", "USD", "HKD", "USD"], strict=True
    ):
        assert (
            index.evidence_for_reference(row["amount"]["ref"]).quantity.currency
            == currency
        )


@pytest.mark.asyncio
async def test_grouping_quantity_keeps_currency_coordinates_and_all_members():
    from vestry.attribution.compiler import AnswerAttributor

    service, calls = engine(currencies=["HKD", "USD"])
    relation = service.catalog.resolve("transaction")
    read = relation.execute

    async def equal_amounts(parameters):
        result = await read(parameters)
        for row in result["items"]:
            row["amount"] = "1"
        return result

    service.catalog = Catalog(
        [
            replace(
                relation,
                execute=equal_amounts,
                columns={
                    **relation.columns,
                    "amount": {
                        "type": "quantity",
                        "unit": "currency",
                        "currency_field": "currency",
                    },
                },
            )
        ]
    )
    payload = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "groups",
                    "source": "tx",
                    "group_by": ["amount"],
                    "aggregates": [
                        {"name": "n", "op": "count", "field": "transaction_id"}
                    ],
                    "columns": ["amount", "n"],
                }
            ],
            "outputs": ["groups"],
        }
    )
    assert len(calls) == 1
    rows = scalar_datasets(payload)["groups"]["rows"]
    assert {
        (row["currency"], Decimal(row["amount"]), Decimal(row["n"])) for row in rows
    } == {("HKD", Decimal(1), Decimal(2)), ("USD", Decimal(1), Decimal(2))}
    snapshot, model = materialize(payload)
    answer = AnswerAttributor.compile(
        raw_markdown=result_anchor(model["items"]["groups"]["ref"]), evidence=snapshot
    )
    assert len(answer.document.blocks[0].rows) == 2
    assert "HKD" in answer.document.plain_text and "USD" in answer.document.plain_text
    # Both aggregate groups retain the complete membership from the source.
    members = [
        o for o in observation_records(payload) if o.get("locator", "").endswith(".n")
    ]
    assert len(members) == 2
    assert all(o["metadata"]["member_count"] == 2 for o in members)
    assert len({key for o in members for key in o["metadata"]["member_keys"]}) == 4


@pytest.mark.asyncio
async def test_unknown_group_field_uses_the_canonical_diagnostic_without_read():
    service, calls = engine()
    with pytest.raises(ValueError, match="Unknown VQL field 'account_type'"):
        await service.execute(
            {
                "queries": [{"name": "tx", "domain": "transaction"}],
                "views": [{"name": "g", "source": "tx", "group_by": ["account_type"]}],
            }
        )
    assert calls == []
