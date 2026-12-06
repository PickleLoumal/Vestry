"""Reconciliation uses the canonical set writer and preserves dated balances."""

import os
import time
from collections import Counter
from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import event, func, select, text

from tests.test_credit_card_lifecycle_postgres import PROVIDER, TODAY
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_domain_protocol import materialize
from vestry.application.services.ledger_commands.context import command_request_scope
from vestry.application.services.reconciliation import (
    AccountReconciliationService,
    ReconciliationIdempotencyConflictError,
)
from vestry.application.services.vql_commands import build_command_executor
from vestry.attribution.anchors import result_anchor
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import AccountReconciliationModel, TransactionAggregateModel
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.runtime.loop.execution import _compile_answer_for_delivery
from vestry.vql.results import result_observations

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


def service(case):
    return AccountReconciliationService(
        ledger_id=str(case["ledger"]),
        owner_user_id=case["owner"],
        market_data_provider=PROVIDER,
    )


async def test_two_thousand_targets_use_set_io_without_generated_replay_hashes(
    card_case,
):
    case = card_case
    engine = await initialize_ledger_engine()
    statements = []

    def observed(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement.split()[0].upper())

    requests = [
        {
            "account_id": case["cash"],
            "target_balance": str(5001 + i),
            "transaction_date": TODAY,
        }
        for i in range(2000)
    ]
    event.listen(engine.sync_engine, "before_cursor_execute", observed)
    started = time.perf_counter()
    try:
        async with session_scope() as session:
            await session.execute(text("SET LOCAL track_functions = 'all'"))
            result = await service(case).apply_target_balances(
                requests, session=session
            )
            calls = dict(
                (
                    await session.execute(
                        text("SELECT funcname,calls FROM pg_stat_xact_user_functions")
                    )
                ).all()
            )
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", observed)
    print(
        {
            "rows": len(result),
            "commit_ms": round((time.perf_counter() - started) * 1000),
            "sql": dict(Counter(statements)),
            "functions": calls,
        }
    )
    assert len(result) == 2000
    assert all(row["reconciliation"]["difference_amount"] == 1 for row in result)
    assert [row["reconciliation"]["balance_after"] for row in result] == list(
        range(5001, 7001)
    )
    assert (
        len({row["reconciliation"]["correction_transaction_id"] for row in result})
        == 2000
    )
    counts = Counter(statements)
    assert counts["SELECT"] < 20, counts
    assert counts["INSERT"] < 25, counts
    assert counts["UPDATE"] == 1, counts
    assert counts["SAVEPOINT"] == 0, counts
    assert calls["vestry_record_financial_mutation"] < 25, calls
    assert calls.get("capture_vestry_category_snapshot", 0) == 0
    assert calls.get("vestry_category_snapshot", 0) == 0
    snapshot = await service(case).get_target_balance_snapshot(
        account_id=case["cash"], as_of=TODAY
    )
    assert Decimal(snapshot.current_balance) == 7000
    async with session_scope() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(AccountReconciliationModel)
                .where(
                    AccountReconciliationModel.ledger_id == case["ledger"],
                    AccountReconciliationModel.idempotency_key.is_not(None),
                )
            )
            == 0
        )
        assert (
            await session.scalar(
                select(func.count())
                .select_from(TransactionAggregateModel)
                .where(
                    TransactionAggregateModel.ledger_id == case["ledger"],
                    TransactionAggregateModel.request_payload.is_not(None),
                )
            )
            == 0
        )


async def test_dated_targets_preserve_order_and_do_not_mix_account_balances(card_case):
    case = card_case
    result = await service(case).apply_target_balances(
        [
            {
                "account_id": case["cash"],
                "target_balance": "6000",
                "transaction_date": date(2026, 10, 2),
            },
            {
                "account_id": case["card"],
                "target_balance": "-1200",
                "transaction_date": date(2026, 10, 1),
            },
            {
                "account_id": case["cash"],
                "target_balance": "5500",
                "transaction_date": date(2026, 10, 1),
            },
            {
                "account_id": case["cash"],
                "target_balance": "6200",
                "transaction_date": date(2026, 10, 2),
            },
        ]
    )
    assert [r["reconciliation"]["difference_amount"] for r in result] == [
        1000,
        -200,
        500,
        -300,
    ]
    for account, day, target in [
        (case["cash"], 1, 5500),
        (case["cash"], 2, 6200),
        (case["card"], 2, -1200),
    ]:
        snapshot = await service(case).get_target_balance_snapshot(
            account_id=account, as_of=date(2026, 10, day)
        )
        assert Decimal(snapshot.current_balance) == target


async def test_batch_replay_and_conflict_are_atomic(card_case):
    case = card_case
    request = {
        "account_id": case["cash"],
        "target_balance": "5500",
        "transaction_date": TODAY,
        "idempotency_key": "caller-request-1",
    }
    first, duplicate = await service(case).apply_target_balances([request, request])
    assert first["idempotent_retry"] is False
    assert duplicate["idempotent_retry"] is True
    assert first["reconciliation"]["id"] == duplicate["reconciliation"]["id"]
    replay = (await service(case).apply_target_balances([request]))[0]
    assert replay["idempotent_retry"] is True
    with pytest.raises(ReconciliationIdempotencyConflictError):
        await service(case).apply_target_balances(
            [
                {
                    **request,
                    "target_balance": "5600",
                    "idempotency_key": "new-request-2",
                },
                {**request, "target_balance": "9000"},
            ]
        )
    snapshot = await service(case).get_target_balance_snapshot(
        account_id=case["cash"], as_of=TODAY
    )
    assert Decimal(snapshot.current_balance) == 5500


async def test_native_reconciliation_receipt_retains_evidence(card_case):
    case = card_case
    with command_request_scope(session_id="native-reconciliation", actor=case["owner"]):
        result = await build_command_executor(PROVIDER).execute(
            {
                "commands": [
                    {
                        "domain": "account",
                        "action": "reconcile",
                        "parameters": {
                            "items": [
                                {
                                    "account_id": case["cash"],
                                    "target_balance": "4321.50",
                                    "date": TODAY.isoformat(),
                                },
                                {
                                    "account_id": case["card"],
                                    "target_balance": "-2345.67",
                                    "date": TODAY.isoformat(),
                                },
                            ]
                        },
                    }
                ]
            }
        )
    snapshot, model = materialize(result, tool_name="vql_write", call_id="reconcile")
    answer = _compile_answer_for_delivery(
        draft=result_anchor(model["items"]["written"]["ref"]),
        snapshot=snapshot,
        visibility="user",
    )
    assert len(answer.document.blocks[0].rows) == 2
    assert result["items"]["written"]["grain"] == ["id"]
    rows = result["sources"][0]["data"]["items"]
    for field in (
        "balance_before",
        "target_balance",
        "difference_amount",
        "balance_after",
    ):
        column = result["items"]["written"]["columns"][field]
        assert column["type"] == "quantity"
        assert column["unit"] == "currency"
        assert column["currency"] == "HKD"
    async with session_scope() as session:
        for row in rows:
            stored = await session.get(
                AccountReconciliationModel, UUID(row["reconciliation"]["id"])
            )
            assert (
                str(stored.correction_transaction_id)
                == row["reconciliation"]["correction_transaction_id"]
            )
            assert stored.idempotency_key is None
    assert all(edge.bindings for edge in answer.attribution.edges if edge.claim_id)

    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.source_snapshot import ToolResultSnapshot
    from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence

    proof = ToolResultSnapshot.capture(
        interaction_id=snapshot.run_id,
        user_id=case["owner"],
        session_id=snapshot.session_id,
        run_id=snapshot.run_id,
        call_id="reconcile",
        tool_name="vql_write",
        arguments={},
        payload=materialize_tool_evidence(
            "vql_write", result, ToolEvidenceSpec(extractors=(result_observations,))
        ).payload,
    )
    audit = verify_answer_snapshot(
        answer, interaction_id=snapshot.run_id, source_snapshots=(proof,)
    )
    assert audit.status == "passed", [
        (item.evidence_id, item.reason_codes)
        for item in audit.evidence
        if item.status != "passed"
    ]


async def test_native_reconciliation_preserves_decimal_precision(card_case):
    amount = Decimal("90071992547409.91")
    with command_request_scope(
        session_id="decimal-reconciliation", actor=card_case["owner"]
    ):
        result = await build_command_executor(PROVIDER).execute(
            {
                "commands": [
                    {
                        "domain": "account",
                        "action": "reconcile",
                        "parameters": {
                            "items": [
                                {
                                    "account_id": card_case["cash"],
                                    "target_balance": str(amount),
                                    "date": TODAY.isoformat(),
                                }
                            ]
                        },
                    }
                ]
            }
        )
    row = result["sources"][0]["data"]["items"][0]["reconciliation"]
    assert Decimal(row["balance_after"]) == amount
    snapshot, _ = materialize(
        result, tool_name="vql_write", call_id="precise-reconcile"
    )
    observation = next(
        e
        for e in snapshot.evidence
        if e.locator.endswith("reconciliation.balance_after")
    )
    assert observation.quantity.decimal_value == amount
    async with session_scope() as session:
        stored = await session.get(AccountReconciliationModel, UUID(row["id"]))
        assert stored.balance_after == amount
