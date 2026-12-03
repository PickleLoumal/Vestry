"""Narrow execution retains complete immutable sources and replayable facts."""

from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import Numeric, String, column, select, values

from tests.support.vql_projection import scalar_datasets
from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.application.services.vql import build_catalog
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.postgres_relations import PostgresRelations
from vestry.query_session import QuerySession, query_session_scope
from vestry.vql.catalog import Catalog
from vestry.vql.native_plan import NativeSource
from vestry.vql.results import CapturedSource


def test_narrow_binding_still_rejects_missing_parent_identity():
    relation = replace(
        build_catalog(None).resolve("account", "statements"), extractors=()
    )
    capture = CapturedSource.capture(
        relation,
        {},
        {
            "cards": [
                {
                    "account_id": None,
                    "statements": [{"id": "bill", "closing_date": "2026-04-30"}],
                }
            ],
            "query_scope": {"ledger_id": "ledger"},
        },
    )
    with pytest.raises(ValueError, match="Missing parent coordinate: account_id"):
        capture.bind(
            ("account", "statements"),
            relation,
            0,
            {},
            fields=frozenset({"closing_date"}),
        )


@pytest.mark.asyncio
async def test_narrow_binding_retains_raw_fields_and_can_bind_them_later():
    service, _ = engine()
    original = service.catalog.resolve("transaction")
    entries = values(
        column("transaction_id", String),
        column("description", String),
        column("amount", Numeric),
        column("currency", String),
        column("account_id", String),
        column("notes", String),
        name="narrow_source",
    ).data(
        [(f"t{i}", f"Meal {i}", i + 1, "HKD", "a1", f"原始😀 {i}") for i in range(20)]
    )

    async def read(_):
        return NativeSource(
            select(entries),
            ("transaction_id",),
            lambda rows: {
                "items": rows,
                "query_scope": {"ledger_id": "L1"},
                "original": {"nested": [None, False, "😀"]},
            },
        )

    service.catalog = Catalog(
        [
            replace(
                original,
                execute=read,
                execution="relation",
                columns={
                    **original.columns,
                    "amount": {"type": "quantity", "currency_field": "currency"},
                    "notes": {"type": "string"},
                },
            )
        ]
    )
    session = QuerySession()
    with query_session_scope(session, "L1"):
        bundle = await service.execute(
            {
                "queries": [{"name": "raw", "domain": "transaction"}],
                "views": [
                    {
                        "name": "total",
                        "source": "raw",
                        "aggregates": [
                            {"name": "amount", "op": "sum", "field": "amount"}
                        ],
                    }
                ],
            }
        )
        captures = [
            flight.task.result()
            for flight in session.reads.values()
            if flight.task.done() and isinstance(flight.task.result(), CapturedSource)
        ]
        assert len(captures) == 1
        capture = captures[0]
        assert not any(path.endswith(".notes") for path in capture.observations)
        assert (
            next(
                row
                for row in capture.node["data"]["items"]
                if row["transaction_id"] == "t7"
            )["notes"]
            == "原始😀 7"
        )
        assert capture.node["data"]["original"] == {"nested": [None, False, "😀"]}
        assert Decimal(scalar_datasets(bundle)["total"]["rows"][0]["amount"]) == 210
        assert_proof(bundle, "total")

        later = await service.execute(
            {
                "queries": [{"name": "raw", "domain": "transaction"}],
                "views": [
                    {
                        "name": "notes",
                        "source": "raw",
                        "columns": ["notes"],
                        "order_by": [{"field": "transaction_id"}],
                    }
                ],
            }
        )
        assert len(scalar_datasets(later)["notes"]["rows"]) == 20
        assert {row["notes"] for row in scalar_datasets(later)["notes"]["rows"]} == {
            f"原始😀 {i}" for i in range(20)
        }
        assert any(path.endswith(".notes") for path in capture.observations)
        # A later field binding cannot change the earlier completed proof.
        assert_proof(bundle, "total")


@pytest.mark.asyncio
async def test_new_aggregate_reuses_values_without_transporting_unused_text(
    monkeypatch,
):
    service, calls = engine(n=4)
    runtime = NativeRuntime(service)
    transported = []
    original = PostgresRelations.bind_values

    def observe(self, name, columns):
        transported.extend(value for _, values in columns.values() for value in values)
        return original(self, name, columns)

    with query_session_scope(QuerySession(), "L1"):
        first = returned_item(
            await runtime.query(
                {
                    "queries": [{"name": "entries", "domain": "transaction"}],
                }
            ),
            "entries",
        )
        monkeypatch.setattr(PostgresRelations, "bind_values", observe)
        last = await runtime.query(
            {
                "reuse": [{"name": "saved", "result_id": first["result_id"]}],
                "views": [
                    {
                        "name": "total",
                        "source": "saved",
                        "aggregates": [
                            {"name": "amount", "op": "sum", "field": "amount"},
                            {"name": "count", "op": "count"},
                        ],
                    }
                ],
            }
        )
        row = returned_item(last, "total")["rows"][0]
        assert Decimal(row["amount"]["value"]) == 10
        assert Decimal(row["count"]["value"]) == 4
        assert not any(
            isinstance(v, str) and v.startswith("Meal ") for v in transported
        )
        assert "a1" not in transported
        assert len(calls) == 1
        answer = AnswerAttributor.compile_results(
            references=(returned_item(last, "total")["ref"],),
            evidence=runtime.run.freeze(),
        )
        checked = verify_answer_snapshot(
            answer,
            interaction_id=runtime.run.run_id,
            source_snapshots=tuple(runtime.proofs),
        )
        assert checked.status == "passed", checked


@pytest.mark.asyncio
async def test_edges_are_returned_only_for_consumers_and_keep_aggregate_proof(
    monkeypatch,
):
    from vestry.vql.native_plan import NativePlan

    service, _ = engine(n=4)
    emitted = []
    original = NativePlan.streams

    def streams(self, outputs):
        result = original(self, outputs)
        emitted.append(set(result))
        return result

    monkeypatch.setattr(NativePlan, "streams", streams)
    bundle = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {"name": "rows", "source": "tx", "columns": ["amount", "currency"]},
                {
                    "name": "total",
                    "source": "rows",
                    "aggregates": [{"name": "amount", "op": "sum", "field": "amount"}],
                },
            ],
            "outputs": ["rows", "total"],
        }
    )
    assert "edges_rows_tx" not in emitted[0]
    assert "edges_total_rows" in emitted[0]
    assert Decimal(scalar_datasets(bundle)["total"]["rows"][0]["amount"]) == 10
    assert_proof(bundle, "rows")
    assert_proof(bundle, "total")


@pytest.mark.asyncio
async def test_captured_projection_slices_source_rows_and_keeps_proof_without_sql():
    service, _ = engine(n=12)

    def unexpected_sql():
        pytest.fail("Projection of captured rows opened a SQL session")

    service.session_scope = unexpected_sql
    bundle = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "page",
                    "source": "tx",
                    "columns": ["transaction_id", "amount"],
                    "limit": 11,
                },
                {"name": "shown", "source": "page", "columns": ["amount"], "limit": 2},
                {"name": "empty", "source": "page", "limit": 0},
            ],
            "outputs": ["page", "shown", "empty"],
        }
    )
    page, shown, empty = (bundle["items"][name] for name in bundle["outputs"])
    assert len(page["rows"]) == 11
    assert shown["rows"] == [
        {**row, "cells": {"amount": row["cells"]["amount"]}} for row in page["rows"][:2]
    ]
    assert empty["rows"] == []
    assert [op["limit"] for op in shown["scope"]["operators"]] == [11, 2]
    assert page["result_id"] != shown["result_id"]
    assert empty["scope"]["operators"][-1]["limit"] == 0
    assert_proof(bundle, "page")
    assert_proof(bundle, "shown")
