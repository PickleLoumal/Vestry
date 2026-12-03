"""Long-range multi-category selection through canonical journal-backed reads."""

import json
import os
import time
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_category_postgres import categories
from tests.vql.test_set_analysis_postgres import assert_proof
from tests.vql.test_transaction_batch_postgres import payload, write
from vestry.application.services.vql import build_domain_engine
from vestry.ledger.db import session_scope
from vestry.vql.native_plan import NativePlan
from vestry.vql.observation_storage import observation_records

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_complex_selection_keeps_exact_journal_proof(card_case, monkeypatch):
    case = card_case
    ids = list((await categories(case)).values())[:3]
    rows = [
        payload(
            case,
            i,
            date=(date(2017, 1, 1) + timedelta(days=i % 3200)).isoformat(),
            category_id=ids[i % 3],
            amount=str(Decimal(i % 997 + 1) / 100),
            description="coffee"
            if i % 7 == 0
            else "travel"
            if i % 11 == 0
            else "other",
            source_account_id=case["card"] if i % 5 == 0 else case["cash"],
        )
        for i in range(3600)
    ]
    await write(case, rows)
    if os.getenv("VQL_LEDGER_BENCHMARK"):
        # Repeated test-ledger creation/deletion leaves estimates for previous
        # owners. Compare both implementations with current fixture statistics.
        async with session_scope() as session:
            await session.execute(
                text(
                    "ANALYZE transactions, journal_entries, postings, "
                    "transaction_source_identities, accounts, categories, "
                    "installments, subscriptions"
                )
            )
    expected = defaultdict(lambda: Decimal(0))
    for row in rows:
        if (
            "2018-01-01" <= row["date"] <= "2025-09-01"
            and row["category_id"] in ids[:2]
            and row["description"] in {"coffee", "travel"}
            and Decimal(row["amount"]) >= Decimal("1.50")
        ):
            expected[row["category_id"]] += Decimal(row["amount"])
    metrics = {}
    original_execute, original_bind = NativePlan.execute, NativePlan.bind

    async def execute(plan, session, outputs):
        # EXPLAIN is an explicit benchmark opt-in; ordinary regression tests
        # execute the production query once and check exact sourced answers.
        if os.getenv("VQL_LEDGER_BENCHMARK"):
            expressions = plan.streams(outputs)
            compiled = plan.postgres.compile_results(expressions)
            statement = plan.postgres._statement(compiled)
            explain = text(
                "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + str(statement)
            ).bindparams(*statement._bindparams.values())
            info = (await session.execute(explain)).scalar_one()[0]
            metrics["sql_execution_ms"] = info["Execution Time"]
            metrics["physical_records"] = info["Plan"]["Actual Rows"]
            Path(os.environ["VQL_LEDGER_BENCHMARK"] + ".plan.json").write_text(
                json.dumps(info, indent=2)
            )
        started = time.perf_counter()
        result = await original_execute(plan, session, outputs)
        metrics["collect_ms"] = (time.perf_counter() - started) * 1000
        return result

    async def bind(plan, **kwargs):
        started = time.perf_counter()
        result = await original_bind(plan, **kwargs)
        metrics["bind_ms"] = (time.perf_counter() - started) * 1000
        metrics["constructed_observations"] = len(kwargs["observations"])
        return result

    monkeypatch.setattr(NativePlan, "execute", execute)
    monkeypatch.setattr(NativePlan, "bind", bind)
    service = build_domain_engine(case["transactions"]._market_data_provider)
    program = {
        "queries": [{"name": "tx", "domain": "transaction"}],
        "views": [
            {
                "name": "filtered",
                "source": "tx",
                "where": [
                    {"field": "transaction_date", "op": "gte", "value": "2018-01-01"},
                    {"field": "transaction_date", "op": "lte", "value": "2025-09-01"},
                    {"field": "category_id", "op": "in", "value": ids[:2]},
                    {"field": "amount", "op": "gte", "value": "1.50"},
                    {
                        "op": "or",
                        "predicates": [
                            {
                                "field": "description",
                                "op": "contains",
                                "value": "coffee",
                            },
                            {
                                "field": "description",
                                "op": "contains",
                                "value": "travel",
                            },
                        ],
                    },
                ],
            },
            {
                "name": "totals",
                "source": "filtered",
                "group_by": ["category_id", "currency"],
                "aggregates": [
                    {"name": "total", "op": "sum", "field": "amount"},
                    {"name": "n", "op": "count"},
                ],
                "having": [{"field": "n", "op": "gte", "value": 1}],
                "order_by": [{"field": "total", "descending": True}],
            },
        ],
        "outputs": ["totals"],
    }
    bundle = await service.execute(program)
    started = time.perf_counter()
    actual = scalar_datasets(bundle)["totals"]["rows"]
    metrics["publication_ms"] = (time.perf_counter() - started) * 1000
    assert {r["category_id"]: Decimal(r["total"]) for r in actual} == dict(expected)
    assert [Decimal(r["total"]) for r in actual] == sorted(
        expected.values(), reverse=True
    )
    # Same persisted proof format used for historical replay; verify from JSON.
    encoded = json.dumps(bundle)
    started = time.perf_counter()
    answer = assert_proof(json.loads(encoded), "totals")
    metrics["history_restore_and_verify_ms"] = (time.perf_counter() - started) * 1000
    metrics.update(
        input_rows=len(rows),
        bundle_bytes=len(encoded.encode()),
        observations=len(observation_records(bundle)),
        output_rows=len(actual),
    )
    if os.getenv("VQL_LEDGER_BENCHMARK"):
        Path(os.environ["VQL_LEDGER_BENCHMARK"]).write_text(
            json.dumps(metrics, indent=2)
        )
    if os.getenv("VQL_FRONTEND_CAPTURE"):
        Path(os.environ["VQL_FRONTEND_CAPTURE"]).write_text(answer.model_dump_json())
