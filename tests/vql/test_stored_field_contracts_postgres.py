"""Every advertised stored field executes without expanding domain assessments."""

import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import event

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.application.services.goal_assessment import GoalAssessmentService
from vestry.application.services.ledger_commands.context import command_request_scope
from vestry.application.services.vql import build_domain_engine
from vestry.application.services.vql_commands import build_command_executor
from vestry.ledger.db import initialize_ledger_engine
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.postgres_relations import PostgresRelations
from vestry.query_session import QuerySession, query_session_scope

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.parametrize(
    "domain", ["account", "category", "subscription", "installment", "goal"]
)
async def test_all_stored_fields_keep_one_source_and_exact_values(
    card_case, monkeypatch, domain
):
    provider = card_case["transactions"]._market_data_provider
    writer = build_command_executor(provider)
    monkeypatch.setattr(
        "vestry.application.services.ledger_commands.execution.resolve_subscription_icon",
        AsyncMock(
            return_value=SimpleNamespace(icon_source=None, icon_key=None, icon_url=None)
        ),
    )
    arguments = {
        "category": ("insert", {"rows": [{"name": "Stored field category"}]}),
        "subscription": (
            "change",
            {
                "as_of": "2026-10-03",
                "changes": [
                    {
                        "action": "create",
                        "name": "Stored field subscription",
                        "amount": "10.25",
                        "currency": "HKD",
                        "account_id": card_case["cash"],
                        "category_id": None,
                        "tags": [],
                        "auto_post": False,
                        "schedule": {
                            "frequency": "monthly",
                            "subscription_date": "2026-10-03",
                            "timezone": "Asia/Hong_Kong",
                        },
                    }
                ],
            },
        ),
        "installment": (
            "create",
            {
                "name": "Stored field installment",
                "amount_basis": "principal_total",
                "amount": "120",
                "fee_basis": "none",
                "currency": "HKD",
                "frequency": "monthly",
                "installments_total": 12,
                "start_date": "2026-10-21",
                "account_id": card_case["card"],
            },
        ),
        "goal": (
            "define",
            {
                "action": "create",
                "definition": {
                    "title": "Stored field goal",
                    "effective_from": "2026-07-01",
                    "factors": [],
                    "funding_plan": {"currency": "HKD", "target_amount": "1000"},
                },
            },
        ),
    }
    if domain in arguments:
        action, parameters = arguments[domain]
        with command_request_scope(
            session_id="stored-field-contracts", actor=card_case["owner"]
        ):
            await writer.execute(
                {"commands": [{"domain": domain, "action": action, "parameters": parameters}]}
            )

    service = build_domain_engine(provider)
    if domain == "installment":
        for columns in (["id"], ["id", "remaining_amount"]):
            for amount, count in (("120", 1), ("125", 0)):
                result = await service.execute(
                    {
                        "queries": [{"name": "plans", "domain": domain}],
                        "views": [
                            {
                                "name": "selected",
                                "source": "plans",
                                "columns": columns,
                                "where": [{"field": "amount", "value": amount}],
                            }
                        ],
                        "outputs": ["selected"],
                    }
                )
                assert len(scalar_datasets(result)["selected"]["rows"]) == count

    def forbidden(*_args, **_kwargs):
        raise AssertionError(
            "Stored fields must not materialize domain functions or stage ledger rows"
        )

    monkeypatch.setattr(PostgresRelations, "bind_values", forbidden)
    monkeypatch.setattr(GoalAssessmentService, "portfolio", forbidden)
    monkeypatch.setattr(LedgerGoalRepository, "list", forbidden)
    monkeypatch.setattr(LedgerInstallmentRepository, "list", forbidden)
    monkeypatch.setattr(LedgerSubscriptionRepository, "list", forbidden)
    monkeypatch.setattr(LedgerAccountRepository, "list_accounts", forbidden)
    monkeypatch.setattr(LedgerCategoryRepository, "category_relation", forbidden)
    relation = service.catalog.resolve(domain)
    assert relation.execute.native_fields <= relation.columns.keys()
    fields = sorted(relation.execute.native_fields)
    assert fields
    intrinsic = {
        "account": {
            "id",
            "name",
            "type",
            "currency_code",
            "card_network",
            "card_last4",
        },
        "category": {"id", "name", "type"},
        "subscription": {"id", "name", "currency", "account_id", "schedule.frequency"},
        "installment": {
            "id",
            "name",
            "account_id",
            "status",
            "frequency",
            "currency",
            "progress_basis",
            "amount_basis",
            "fee_basis",
        },
        "goal": {"id", "definition.id", "definition.title"},
    }[domain]
    root = {
        "account": "accounts",
        "category": "items",
        "subscription": "subscriptions",
        "installment": "items",
        "goal": "goals",
    }[domain]

    def leaf_fields(record, prefix=""):
        return {
            name
            for key, value in record.items()
            for name in (
                leaf_fields(value, prefix + key + ".")
                if isinstance(value, dict)
                else {prefix + key}
            )
        }

    db = await initialize_ledger_engine()
    statements = []

    def observed(_conn, _cursor, sql, *_args):
        statements.append(sql)

    event.listen(db.sync_engine, "before_cursor_execute", observed)
    try:
        with query_session_scope(QuerySession(), str(card_case["ledger"])):
            for field in fields:
                result = await service.execute(
                    {
                        "queries": [{"name": "source", "domain": domain}],
                        "views": [
                            {"name": "chosen", "source": "source", "columns": [field]}
                        ],
                        "outputs": ["chosen"],
                    }
                )
                rows = scalar_datasets(result)["chosen"]["rows"]
                assert rows and all(field in row for row in rows), (domain, field, rows)
                assert len(result["sources"]) == 1, (domain, field)
                coordinates = {
                    shape[key]
                    for key in ("currency_field", "per_unit_field", "unit_field")
                    for shape in [relation.columns[field]]
                    if key in shape
                }
                category_identity = domain == "category" and field == "category_id"
                stored_field = relation.column_paths.get(field, field)
                expected = intrinsic | {stored_field} | {
                    relation.column_paths.get(key, key) for key in coordinates
                }
                captured = result["sources"][0]["data"][root]
                for record in captured:
                    assert leaf_fields(record) == expected, (domain, field, record)
                if category_identity:
                    assert {row["category_id"] for row in rows} == {
                        record["id"] for record in captured
                    }
                assert_proof(result, "chosen")
            captured = result["sources"][0]["data"][root]
            selected_id = captured[0]["id"]
            identity = "category_id" if domain == "category" else "id"
            aliases = await service.execute(
                {
                    "queries": [
                        {"name": name, "domain": domain} for name in ("a", "b")
                    ],
                    "views": [
                        {
                            "name": "chosen_" + name,
                            "source": name,
                            "where": [{"field": identity, "op": op, "value": selected_id}],
                            "columns": [field],
                        }
                        for name, op, field in (
                            ("a", "eq", fields[0]),
                            ("b", "ne", fields[-1]),
                        )
                    ],
                    "outputs": ["chosen_a", "chosen_b"],
                }
            )
            assert len(aliases["sources"]) == 1
            assert aliases["reads"]["executed"] == 1
            assert aliases["items"]["chosen_a"]["row_count"] == 1
            assert aliases["items"]["chosen_b"]["row_count"] == len(captured) - 1
            assert_proof(aliases, "chosen_a")
            if len(captured) > 1:
                assert_proof(aliases, "chosen_b")
            else:
                assert scalar_datasets(aliases)["chosen_b"]["rows"] == []
    finally:
        event.remove(db.sync_engine, "before_cursor_execute", observed)
    if domain == "category":
        assert all(
            "current_transactions" not in sql and "WITH RECURSIVE" not in sql
            for sql in statements
        )
    print({"domain": domain, "stored_fields": fields, "queries": len(fields)})
