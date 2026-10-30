from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import TODAY
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_set_analysis_postgres import assert_proof
from tests.vql.test_transaction_batch_postgres import payload, write
from vestry.application.services.ledger_commands.context import command_request_scope
from vestry.application.services.vql import build_domain_engine
from vestry.query_session import QuerySession, query_session_scope

card_case = _card_case


@pytest.mark.asyncio
async def test_recorded_opening_balance_remains_a_native_currency_quantity(card_case):
    with command_request_scope(session_id="history-types", actor=card_case["owner"]):
        result = await build_domain_engine(
            card_case["transactions"]._market_data_provider
        ).execute(
            {
                "queries": [
                    {
                        "name": "accounts",
                        "domain": "ledger",
                        "view": "history_accounts",
                        "parameters": {"as_of": TODAY.isoformat()},
                    }
                ],
                "metrics": [
                    {"name": "opening", "expression": "sum(accounts.opening_balance)"}
                ],
                "outputs": ["opening"],
            }
        )
    row = scalar_datasets(result)["opening"]["rows"][0]
    assert Decimal(row["value"]) == Decimal("4000")
    assert_proof(result, "opening")


@pytest.mark.asyncio
async def test_history_reads_reuse_composed_values_and_sources(card_case, monkeypatch):
    engine = build_domain_engine(card_case["transactions"]._market_data_provider)
    capture = AsyncMock(wraps=engine._capture)
    monkeypatch.setattr(engine, "_capture", capture)
    program = {
        "queries": [
            {
                "name": "accounts",
                "domain": "ledger",
                "view": "history_accounts",
                "parameters": {"as_of": TODAY.isoformat()},
            },
            {
                "name": "months",
                "domain": "ledger",
                "view": "history_months",
                "parameters": {"as_of": TODAY.isoformat()},
            },
        ],
        "metrics": [{"name": "opening", "expression": "sum(accounts.opening_balance)"}],
        "outputs": ["accounts", "months", "opening"],
    }
    with (
        command_request_scope(session_id="history-reuse", actor=card_case["owner"]),
        query_session_scope(QuerySession(), (card_case["owner"], card_case["ledger"])),
    ):
        first = await engine.execute(program)
        second = await engine.execute(program)

    assert capture.await_count == 2
    assert second["reads"]["executed"] == 0
    assert second["items"] == first["items"]
    assert second["sources"] == first["sources"]
    assert Decimal(scalar_datasets(second)["opening"]["rows"][0]["value"]) == 4000
    assert_proof(second, "opening")


@pytest.mark.asyncio
async def test_history_rehearsals_keep_their_effects(card_case, monkeypatch):
    engine = build_domain_engine(card_case["transactions"]._market_data_provider)
    capture = AsyncMock(wraps=engine._capture)
    monkeypatch.setattr(engine, "_capture", capture)
    program = {
        "queries": [
            {
                "name": "history",
                "domain": "ledger",
                "view": "history_after",
                "parameters": {
                    "as_of": TODAY.isoformat(),
                    "coverage_start": "2026-09-01",
                },
            }
        ],
    }
    with (
        command_request_scope(session_id="history-rehearsal", actor=card_case["owner"]),
        query_session_scope(QuerySession(), (card_case["owner"], card_case["ledger"])),
    ):
        first = await engine.execute(program)
        second = await engine.execute(program)

    assert capture.await_count == 2
    assert second["reads"]["executed"] == 1
    first_row = scalar_datasets(first)["history"]["rows"][0]
    second_row = scalar_datasets(second)["history"]["rows"][0]
    assert first_row["preview_ref"] != second_row["preview_ref"]


@pytest.mark.asyncio
async def test_history_counts_are_dated_sql_reads_with_exact_source_members(
    card_case, monkeypatch
):
    await write(
        card_case,
        [
            payload(card_case, 0, date="2026-09-21", sources=[]),
            payload(
                card_case,
                1,
                date="2026-09-22",
                sources=[{"provider": "statement", "external_id": "imported"}],
            ),
            payload(
                card_case,
                2,
                date="2026-09-23",
                sources=[],
                source_type="subscription",
                source_id="scheduled",
            ),
            payload(card_case, 3, date="2026-10-03"),
        ],
    )

    def no_reconstruction(*_args, **_kwargs):
        raise AssertionError("Ordinary history reads cannot construct repair snapshots")

    monkeypatch.setattr(
        "vestry.application.services.ledger_diagnostics.LedgerDiagnosticsService.snapshot",
        no_reconstruction,
    )
    monkeypatch.setattr(
        "vestry.postgres_relations.PostgresRelations.bind_values", no_reconstruction
    )
    engine = build_domain_engine(card_case["transactions"]._market_data_provider)
    result = await engine.execute(
        {
            "queries": [
                {
                    "name": view,
                    "domain": "ledger",
                    "view": view,
                    "parameters": {"as_of": "2026-09-30"},
                }
                for view in ("history", "history_months", "history_accounts")
            ],
        }
    )
    tables = scalar_datasets(result)
    summary = tables["history"]["rows"][0]
    assert Decimal(summary["summary.posted_transaction_count"]) == 3
    assert Decimal(summary["summary.account_count"]) == 2
    assert summary["summary.first_transaction_date"] == "2026-09-21"
    assert summary["summary.last_transaction_date"] == "2026-09-23"
    months = tables["history_months"]["rows"]
    assert len(months) == 1
    assert months[0] == {
        "period": "2026-09",
        "transaction_count": "3",
        "imported_transaction_count": "1",
        "internal_source_transaction_count": "1",
        "unattributed_transaction_count": "1",
    }
    source = next(
        s for s in result["sources"] if s["producer"] == "ledger.history_months"
    )
    members = source["data"]["rows"][0]["source_records"]
    assert len(members) == len({r["journal_id"] for r in members}) == 3
    assert {r["provider"] for r in members} == {None, "statement", "subscription"}
    assert max(r["occurred_at"] for r in members) == "2026-09-23"
    assert "source_records" not in result["items"]["history_months"]["columns"]
    assert (
        "coverage_start"
        not in engine.catalog.resolve("ledger", "history").parameters.model_fields
    )
    for name in ("history", "history_months", "history_accounts"):
        assert_proof(result, name)

    selected = await engine.execute(
        {
            "queries": [
                {
                    "name": "months",
                    "domain": "ledger",
                    "view": "history_months",
                    "parameters": {"as_of": TODAY.isoformat()},
                }
            ],
            "views": [
                {
                    "name": "september",
                    "source": "months",
                    "where": [{"field": "period", "op": "eq", "value": "2026-09"}],
                    "columns": ["transaction_count"],
                }
            ],
        }
    )
    assert (
        Decimal(scalar_datasets(selected)["september"]["rows"][0]["transaction_count"])
        == 3
    )
    selected_rows = selected["sources"][0]["data"]["rows"]
    assert len(selected_rows) == 1
    assert len(selected_rows[0]["source_records"]) == 3
    assert_proof(selected, "september")


@pytest.mark.asyncio
async def test_empty_history_has_zero_counts_and_unknown_activity_dates(card_case):
    result = await build_domain_engine(
        card_case["transactions"]._market_data_provider
    ).execute(
        {
            "queries": [
                {
                    "name": "history",
                    "domain": "ledger",
                    "view": "history",
                    "parameters": {"as_of": TODAY.isoformat()},
                }
            ]
        }
    )
    row = scalar_datasets(result)["history"]["rows"][0]
    assert Decimal(row["summary.posted_transaction_count"]) == 0
    assert row["summary.first_transaction_date"] is None
    assert row["summary.last_transaction_date"] is None
    assert_proof(result, "history")
