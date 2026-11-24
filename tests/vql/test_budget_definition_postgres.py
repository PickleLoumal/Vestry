"""Authored budget fields depend on plan state, never spending/forecast work."""

import os
from decimal import Decimal

import pytest
from sqlalchemy import event

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import TODAY
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.application.services.vql import build_domain_engine
from vestry.ledger.db import initialize_ledger_engine
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.query_session import QuerySession, query_session_scope

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_definition_views_share_one_plan_state_without_execution(
    card_case, monkeypatch
):
    provider = card_case["transactions"]._market_data_provider
    await LedgerBudgetRepository(market_data_provider=provider).save_plan(
        scope="this_month",
        month=TODAY.strftime("%Y-%m"),
        currency="HKD",
        total_amount=Decimal("1000"),
    )

    def forbidden(*_args, **_kwargs):
        raise AssertionError(
            "A definition cannot read spending, commitments or forecasts"
        )

    for name in (
        "_plan_expense_flow_rows",
        "_category_commitments",
        "_spending_history",
        "_recent_allocation_stats",
    ):
        monkeypatch.setattr(LedgerBudgetRepository, name, forbidden)
    reads = []
    original = LedgerBudgetRepository._build_definition_state

    async def observed(self, **kwargs):
        reads.append(True)
        return await original(self, **kwargs)

    monkeypatch.setattr(LedgerBudgetRepository, "_build_definition_state", observed)
    db = await initialize_ledger_engine()
    statements = []

    def sql(_conn, _cursor, statement, *_args):
        statements.append(statement)

    event.listen(db.sync_engine, "before_cursor_execute", sql)
    try:
        with query_session_scope(
            QuerySession(), ("budget-definition", str(card_case["ledger"]))
        ):
            result = await build_domain_engine(provider).execute(
                {
                    "queries": [
                        {
                            "name": view,
                            "domain": "budget",
                            "view": view,
                            "parameters": {
                                "month": TODAY.strftime("%Y-%m"),
                                "as_of": TODAY.isoformat(),
                            },
                        }
                        for view in (
                            "definition",
                            "definition_categories",
                            "definition_tags",
                            "definition_leaves",
                        )
                    ]
                }
            )
    finally:
        event.remove(db.sync_engine, "before_cursor_execute", sql)
    assert len(reads) == 1
    assert (
        Decimal(scalar_datasets(result)["definition"]["rows"][0]["total_amount"])
        == 1000
    )
    assert len(statements) < 16
    print(
        {"definition_sql_count": len(statements), "definition_source_reads": len(reads)}
    )
    assert_proof(result, "definition")


async def test_cached_definition_survives_read_snapshot_and_builds_execution(card_case):
    from vestry.ledger.repositories.category import LedgerCategoryRepository

    provider = card_case["transactions"]._market_data_provider
    await LedgerCategoryRepository().create(
        name="Cached budget category", category_type="expense"
    )
    repository = LedgerBudgetRepository(market_data_provider=provider)
    await repository.save_plan(
        scope="this_month",
        month=TODAY.strftime("%Y-%m"),
        currency="HKD",
        total_amount=Decimal("1000"),
    )
    engine = build_domain_engine(provider)
    parameters = {"month": TODAY.strftime("%Y-%m"), "as_of": TODAY.isoformat()}
    with query_session_scope(
        QuerySession(), ("budget-lifetime", str(card_case["ledger"]))
    ):
        definition = await engine.execute(
            {
                "queries": [
                    {
                        "name": "definition",
                        "domain": "budget",
                        "view": "definition",
                        "parameters": parameters,
                    }
                ]
            }
        )
        execution = await engine.execute(
            {
                "queries": [
                    {"name": "execution", "domain": "budget", "parameters": parameters}
                ]
            }
        )
    assert (
        Decimal(scalar_datasets(definition)["definition"]["rows"][0]["total_amount"])
        == 1000
    )
    assert (
        Decimal(scalar_datasets(execution)["execution"]["rows"][0]["total_amount"])
        == 1000
    )
    assert_proof(definition, "definition")
    assert_proof(execution, "execution")


@pytest.mark.parametrize("view", ["default", "definition"])
async def test_budget_period_amount_has_an_owned_duration_for_rate_comparison(
    card_case, view
):
    from vestry.vql.results import result_observations

    provider = card_case["transactions"]._market_data_provider
    await LedgerBudgetRepository(market_data_provider=provider).save_plan(
        scope="this_month",
        month=TODAY.strftime("%Y-%m"),
        currency="HKD",
        total_amount=Decimal("1000"),
    )
    result = await build_domain_engine(provider).execute(
        {
            "queries": [
                {
                    "name": "b",
                    "domain": "budget",
                    "view": view,
                    "parameters": {
                        "month": TODAY.strftime("%Y-%m"),
                        "as_of": TODAY.isoformat(),
                    },
                }
            ],
            "metrics": [
                {"name": "rate", "expression": "b.total_amount / b.period_month_count"}
            ],
            "outputs": ["b", "rate"],
        }
    )
    assert Decimal(scalar_datasets(result)["rate"]["rows"][0]["value"]) == 1000
    observations = result_observations(result)
    rate_path = result["items"]["rate"]["rows"][0]["cells"]["value"]
    rate = next(o for o in observations if o.locator == rate_path)
    assert rate.currency == "HKD"
    assert rate.per_unit == "month"
    assert not rate.scenario_id
    assert_proof(result, "rate")


async def test_committed_budget_uses_definition_receipts_without_execution_metrics(
    card_case,
):
    from tests.support.vql_projection import inspect_publication
    from tests.support.vql_publication import NativeRuntime
    from vestry.application.services.ledger_commands.context import (
        command_request_scope,
    )
    from vestry.application.services.vql_commands import build_command_executor
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot

    provider = card_case["transactions"]._market_data_provider
    with command_request_scope(session_id="budget-receipt", actor=card_case["owner"]):
        result = await build_command_executor(provider).execute(
            {
                "domain": "budget",
                "action": "plan",
                "parameters": {
                    "scope": "this_month",
                    "month": TODAY.strftime("%Y-%m"),
                    "currency": "HKD",
                    "total_amount": "27000",
                },
            }
        )
    assert result["committed"] is True
    assert set(result["items"]) == {
        "written",
        "written_categories",
        "written_tags",
        "written_leaves",
    }
    assert Decimal(
        scalar_datasets(result)["written"]["rows"][0]["total_amount"]
    ) == Decimal("27000")
    assert "fields" not in result["sources"][0]["data"]
    assert result["sources"][0]["data"]["query_scope"]["ledger_id"] == str(
        card_case["ledger"]
    )
    runtime = NativeRuntime()
    publication = await runtime.publish(result)
    snapshot = runtime.run.freeze()
    assert all(
        not any(
            part in item.locator
            for part in (".progress", ".pace", ".forecast", ".allocation_stats")
        )
        for item in snapshot.evidence
    )
    items = inspect_publication(publication)["items"]
    answer = AnswerAttributor.compile_results(
        references=tuple(item["ref"] for item in items.values()),
        evidence=snapshot,
    )
    assert (
        verify_answer_snapshot(
            answer,
            interaction_id=runtime.run.run_id,
            source_snapshots=tuple(runtime.proofs),
        ).status
        == "passed"
    )
    plan = await LedgerBudgetRepository(market_data_provider=provider).get_definition(
        month=TODAY.strftime("%Y-%m"),
        as_of_date=TODAY,
    )
    assert Decimal(plan["total_amount"]) == Decimal("27000")


async def test_budget_receipt_can_be_reused_after_python_report_fails(card_case):
    import asyncio
    import subprocess
    import sys
    from pathlib import Path

    from tests.support.vql_publication import NativeRuntime
    from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
    from vestry.application.services.ledger_commands.context import (
        command_request_scope,
    )
    from vestry.application.services.vql_commands import build_command_executor

    provider = card_case["transactions"]._market_data_provider
    runtime = NativeRuntime(build_domain_engine(provider))
    executor = build_command_executor(provider)
    writes = []

    async def write(program):
        with command_request_scope(
            session_id="budget-report", actor=card_case["owner"]
        ):
            publication = await runtime.publish(
                await executor.execute(program), program
            )
        writes.append(publication)
        return publication

    bridge = LedgerExecutionBridge(domain_query=runtime.query, domain_write=write)
    socket = await bridge.start()
    sdk = Path(__file__).resolve().parents[2] / "vestry/vql/sdk"
    env = {**os.environ, "VESTRY_LEDGER_SOCKET": socket, "PYTHONPATH": str(sdk)}

    async def run_report(script):
        return await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            env=env,
            timeout=25,
        )

    try:
        command = {
            "domain": "budget",
            "action": "plan",
            "parameters": {
                "scope": "this_month",
                "month": TODAY.strftime("%Y-%m"),
                "currency": "HKD",
                "total_amount": "27000",
            },
        }
        failed = await run_report(
            f"from ledger_client import write\nreceipt = write({command!r})\n"
            "print(receipt['items']['written']['result_id'])\n"
            "print(format(None, '+,.2f'))"
        )
        assert failed.returncode != 0
        assert "NoneType.__format__" in failed.stderr
        assert len(writes) == 1
        result_id = writes[0].receipt["result"]["items"]["written"]["result_id"]
        assert failed.stdout.strip() == result_id
        reuse = {
            "reuse": [{"name": "saved", "result_id": result_id}],
            "outputs": ["saved"],
        }
        recovered = await run_report(
            "from ledger_client import query\n"
            f"print(query({reuse!r})['items']['saved']['rows'][0]['total_amount'].value)"
        )
        assert recovered.returncode == 0, recovered.stderr
        assert Decimal(recovered.stdout.strip()) == Decimal("27000")
        assert len(writes) == 1
    finally:
        await bridge.close()
