"""Payment projections retain typed schedule leaves without a duplicate map."""

import asyncio
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.support.vql_database import relational_session
from tests.support.vql_publication import NativeRuntime, returned_item
from tests.test_ledger_read_service import _service
from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
from vestry.application.services.vql import build_catalog
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.sdk.ledger_client import query


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "domain,view", [("payment", "default"), ("subscription", "occurrences")]
)
@pytest.mark.parametrize("amount", [Decimal("28.19"), Decimal("900719925474099.91")])
async def test_payment_schedule_preserves_all_fields_dates_and_sources(
    monkeypatch, domain, view, amount
):
    schedule = {
        "revision_id": "revision-1",
        "frequency": "monthly",
        "subscription_date": "2026-01-12",
        "effective_from": "2026-06-01",
        "effective_until": None,
        "timezone": "Asia/Hong_Kong",
    }
    reader = _service(
        subscriptions=[
            {
                "id": "sub-1",
                "name": "Cloud",
                "amount": amount,
                "currency": "HKD",
                "schedule": schedule,
                "account_id": "card-1",
                "active": True,
            }
        ],
        accounts=[
            {
                "id": "card-1",
                "name": "Visa",
                "type": "credit_card",
                "currency_code": "HKD",
                "card_network": "visa",
                "credit_card": {"statement_day": 18, "payment_due_day": 25},
            }
        ],
    )

    async def read(_):
        from vestry.application.services.ledger_read_contract import (
            LedgerUpcomingPaymentsReadResponse,
        )

        payload = await reader.upcoming_payments(
            as_of=date(2026, 6, 10), horizon_days=40
        )
        typed = LedgerUpcomingPaymentsReadResponse.model_validate(payload)
        assert all(item.amount == amount for item in typed.obligations)
        assert typed.source_currency_totals[0].amount == amount * 2
        # The live ledger HTTP contract serializes exact Decimal as JSON text.
        wire = typed.model_dump(mode="json")
        assert wire["obligations"][0]["amount"] == str(amount)
        assert (
            LedgerUpcomingPaymentsReadResponse.model_validate_json(
                typed.model_dump_json()
            )
            .obligations[0]
            .amount
            == amount
        )
        return payload

    relation = replace(build_catalog(None).resolve(domain, view), execute=read)
    prefix = "detail_snapshot.schedule."
    assert "detail_snapshot.schedule" not in relation.columns
    assert {
        key.removeprefix(prefix) for key in relation.columns if key.startswith(prefix)
    } == set(schedule)
    for name in ("subscription_date", "effective_from", "effective_until"):
        assert relation.columns[prefix + name]["format"] == "date"

    native = NativeRuntime(
        DomainQueryEngine(Catalog([relation]), session_scope=relational_session)
    )
    bridge = LedgerExecutionBridge(domain_query=native.query)
    monkeypatch.setenv("VESTRY_LEDGER_SOCKET", await bridge.start())
    try:
        result = await asyncio.to_thread(
            query,
            {
                "queries": [{"name": "payments", "domain": domain, "view": view}],
            },
        )
    finally:
        await bridge.close()
    table = result["items"]["payments"]
    assert table["row_count"] == 2
    references = native.run.reference_index()
    for row in table["rows"]:
        assert "detail_snapshot.schedule" not in row
        assert row["amount"]["value"] == amount
        assert (
            references.evidence_for_reference(
                row["amount"]["ref"]
            ).quantity.decimal_value
            == amount
        )
        for name, expected in schedule.items():
            cell = row[prefix + name]
            if name in {"subscription_date", "effective_from"}:
                assert cell["value"] == date.fromisoformat(expected)
            else:
                assert cell["value"] == expected
            assert references.evidence_for_reference(cell["ref"]) is not None
    assert (
        native.proofs[0].canonical_payload["sources"][0]["data"]["obligations"][0][
            "detail_snapshot"
        ]["schedule"]
        == schedule
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"[Result](result:{table['ref']})", evidence=native.run.freeze()
    )
    verified = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert verified.status == "passed", verified.model_dump_json()


@pytest.mark.asyncio
@pytest.mark.parametrize("source_type", ["installment", "card_statement"])
async def test_obligation_details_keep_exact_money_through_http_and_vql(source_type):
    from vestry.presentation.schemas.ledger_reads import (
        LedgerUpcomingPaymentsReadResponse,
    )

    amount = Decimal("900719925474099.91")
    account = {
        "id": "card-1",
        "name": "Visa",
        "type": "credit_card",
        "currency_code": "HKD",
        "credit_card": {"statement_day": 18, "payment_due_day": 25},
    }
    reader = _service(
        accounts=[account],
        installments=[
            {
                "id": "ins-1",
                "name": "Plan",
                "installment_amount": amount,
                "currency": "HKD",
                "frequency": "monthly",
                "installments_total": 12,
                "installments_paid": 4,
                "total_amount": amount * 12,
                "original_amount": amount * 12,
                "fee_per_period": Decimal("0.01"),
                "start_date": "2026-02-09",
                "next_due_date": "2026-06-09",
                "account_id": "card-1",
                "status": "active",
            }
        ]
        if source_type == "installment"
        else [],
        statements_by_account={
            "card-1": [
                {
                    "id": "closed-1",
                    "closing_date": "2026-05-18",
                    "due_date": "2026-06-08",
                    "statement_balance": amount,
                    "minimum_payment_due": Decimal("28.19"),
                    "paid_amount": Decimal("0"),
                    "remaining_due": amount,
                    "source": "derived",
                    "is_confirmed": False,
                    "cycle_state": "naturally_closed",
                    "obligation_state": "unpaid",
                    "payment_attribution_basis": "posting_date",
                    "reminder_state": "overdue",
                    "reminder_reason": "positive_remaining_after_due_date",
                    "recommendation_allowed": True,
                }
            ]
        }
        if source_type == "card_statement"
        else {},
    )
    payload = await reader.upcoming_payments(
        as_of=date(2026, 6, 10), horizon_days=7, include_overdue=True
    )
    typed = LedgerUpcomingPaymentsReadResponse.model_validate(payload)
    assert typed.count == 1
    assert typed.obligations[0].amount == amount
    assert typed.source_currency_totals[0].amount == amount
    detail = typed.obligations[0].detail_snapshot
    if source_type == "installment":
        expected = {"total_amount": amount * 12, "fee_per_period": Decimal("0.01")}
    else:
        expected = {
            "statement_balance": amount,
            "minimum_payment_due": Decimal("28.19"),
        }
        assert detail.closing_date == "2026-05-18"
    assert all(getattr(detail, key) == value for key, value in expected.items())

    app = FastAPI()

    @app.get("/payments", response_model=LedgerUpcomingPaymentsReadResponse)
    def payments():
        return payload

    with TestClient(app) as client:
        response = client.get("/payments")
        assert response.status_code == 200
        assert response.json()["obligations"][0]["amount"] == str(amount)
        roundtrip = LedgerUpcomingPaymentsReadResponse.model_validate_json(
            response.content
        )
        assert roundtrip == typed

    async def read(_):
        return payload

    relation = replace(build_catalog(None).resolve("payment", "default"), execute=read)
    native = NativeRuntime(
        DomainQueryEngine(Catalog([relation]), session_scope=relational_session)
    )
    result = await native.query(
        {"queries": [{"name": "payments", "domain": "payment"}]}
    )
    table = returned_item(result, "payments")
    answer = AnswerAttributor.compile(
        raw_markdown=f"[Result](result:{table['ref']})", evidence=native.run.freeze()
    )
    verified = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert verified.status == "passed", verified.model_dump_json()
    index = native.run.reference_index()
    for field, value in {
        "amount": amount,
        **{f"detail_snapshot.{key}": value for key, value in expected.items()},
    }.items():
        assert (
            index.evidence_for_reference(
                table["rows"][0][field]["ref"]
            ).quantity.decimal_value
            == value
        )
