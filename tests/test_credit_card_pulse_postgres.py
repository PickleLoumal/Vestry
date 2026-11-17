"""Regression based on the user's Vestry CSV and HSBC PDF (amounts/dates only)."""

import json
import os
import uuid
from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER as PROVIDER,
)
from tests.support.vql_commands import command_harness
from tests.support.vql_reads import attach_relation_evidence, execute_vql
from tests.test_credit_card_payment_postgres_integration import _delete_test_ledger
from vestry.agents.guardian import GuardianAgent
from vestry.application.services.ledger_commands import service as command_service
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.application.services.vql import build_catalog
from vestry.attribution.compiler import AnswerAttributor
from vestry.ledger.business_date import business_date_scope
from vestry.ledger.db import close_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountModel,
    CreditCardProfileModel,
    CreditCardStatementModel,
    CreditCardStatementPaymentModel,
    FxRateModel,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import get_market_data_engine
from vestry.presentation.routers.accounts import router

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)
TODAY = date(2026, 10, 10)
CSV = json.loads(
    (Path(__file__).parent / "fixtures/credit_card_pulse_20261010.json").read_text()
)


@pytest.fixture
async def pulse_case():
    owner = str(uuid.uuid4())
    with ledger_owner_scope(owner), business_date_scope(TODAY):
        ledger = await LedgerRepository(owner_user_id=owner).ensure_primary_ledger()
        try:
            async with session_scope() as db:
                card = AccountModel(
                    ledger_id=ledger,
                    name="CSV validation CNY",
                    type="credit_card",
                    currency="CNY",
                    opening_balance=D(0),
                    created_at=datetime(2026, 10, 10),
                )
                cash = AccountModel(
                    ledger_id=ledger,
                    name="Validation HKD",
                    type="asset",
                    currency="HKD",
                    opening_balance=D(10000),
                    opening_balance_as_of=date(2026, 6, 1),
                    created_at=datetime(2026, 6, 1),
                )
                db.add_all([card, cash])
                await db.flush()
                db.add(
                    CreditCardProfileModel(
                        account_id=card.id,
                        statement_day=14,
                        payment_due_day=3,
                        credit_limit=D(5200),
                    )
                )
                db.add_all(
                    [
                        FxRateModel(
                            ledger_id=ledger,
                            base_currency="CNY",
                            quote_currency="HKD",
                            rate=D("1.17"),
                            as_of=datetime.fromisoformat(day),
                            source="validation_reporting_only",
                        )
                        for day in {item["date"] for item in CSV["transactions"]}
                        | {TODAY.isoformat()}
                    ]
                )
                card_id, cash_id = (str(card.id), str(cash.id))
            payment_targets = {}
            async with session_scope() as db:
                for item in CSV["statements"]:
                    fields = {
                        k: v
                        for k, v in item.items()
                        if k
                        in {
                            "cycle_start_date",
                            "closing_date",
                            "due_date",
                            "carry_forward_disabled",
                            "carry_forward_updated_at",
                            "manual_close_date",
                            "manual_close_updated_at",
                        }
                    }
                    for key, value in fields.items():
                        if value is None:
                            continue
                        if key.endswith("_date"):
                            fields[key] = date.fromisoformat(value)
                        elif key.endswith("_at"):
                            fields[key] = datetime.fromisoformat(value)
                        elif key not in {"status", "source", "carry_forward_disabled"}:
                            fields[key] = D(value)
                    row = CreditCardStatementModel(
                        account_id=uuid.UUID(card_id), ledger_id=ledger, **fields
                    )
                    db.add(row)
                    await db.flush()
                    for link in item["payment_links"]:
                        payment_targets[link["transaction_index"]] = (
                            row.id,
                            D(link["amount"]),
                        )
            writer = LedgerTransactionModule(
                ledger_id=str(ledger), market_data_provider=PROVIDER
            )
            transaction_ids = []
            for index, item in enumerate(CSV["transactions"]):
                payload = {
                    k: item[k]
                    for k in [
                        "date",
                        "type",
                        "amount",
                        "currency",
                        "entry_kind",
                        "source_type",
                    ]
                }
                if D(item["card_amount"]) < 0:
                    payload["source_account_id"] = card_id
                else:
                    payload.update(
                        source_account_id=cash_id,
                        destination_account_id=card_id,
                        settled_amount=item["card_amount"],
                        settled_currency="CNY",
                    )
                if index in payment_targets:
                    payload["source_id"] = str(payment_targets[index][0])
                result = await writer.create(payload)
                transaction_ids.append(result["transaction"]["id"])
            async with session_scope() as db:
                for index, (statement_id, amount) in payment_targets.items():
                    db.add(
                        CreditCardStatementPaymentModel(
                            statement_id=statement_id,
                            transaction_id=uuid.UUID(transaction_ids[index]),
                            amount=amount,
                            request_payload={},
                        )
                    )
            repo = CreditCardStatementRepository(owner_user_id=owner)
            accounts = LedgerAccountRepository(
                owner_user_id=owner, market_data_provider=PROVIDER
            )
            app = FastAPI()
            app.include_router(router, prefix="/accounts")
            app.dependency_overrides[get_current_user] = lambda: CurrentUser(
                id=uuid.UUID(owner),
                username="validation",
                display_name=None,
                avatar_url=None,
                is_admin=False,
            )
            app.dependency_overrides[get_market_data_engine] = lambda: PROVIDER
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as http:
                yield (repo, accounts, card_id, http)
        finally:
            await _delete_test_ledger(ledger)
            await close_ledger_engine()


async def test_csv_multi_cycle_close_carry_restore_and_fx_payment(pulse_case):
    repo, accounts, card, http = pulse_case
    url = f"/accounts/{card}/statements"
    response = await http.get(url)
    assert response.status_code == 200, response.text
    rows = {r["closing_date"]: r for r in response.json()}
    assert len(rows) == 5
    june, september, october = (rows[f"2026-{m}-14"] for m in ("06", "09", "10"))
    assert june["statement_balance"] == 282
    assert june["settled_amount"] == 0
    assert september["statement_balance"] == 212
    assert september["remaining_due"] == 96
    assert september["cash_paid_amount"] == 116
    assert october["cycle_cash_payments"] == 116
    assert october["cash_paid_amount"] == 0
    assert october["statement_credit_amount"] == 0
    assert october["statement_balance"] == 1603.3
    assert (await accounts.get_account_by_id(card))["current_balance"] == D("-1981.30")
    for row in (june, september):
        result = await http.patch(
            f"{url}/{row['id']}/carry-forward", json={"disabled": True}
        )
        assert result.status_code == 200, result.text
    for disabled, expected_exclusion in (
        (True, 378),
        (False, 282),
        (True, 378),
        (False, 282),
    ):
        result = await http.patch(
            f"{url}/{september['id']}/carry-forward", json={"disabled": disabled}
        )
        assert result.status_code == 200, result.text
        current = (await http.get(url)).json()[0]
        assert D(str(current["remaining_due"])) == D("1981.3") - expected_exclusion
        assert current["excluded_carry_amount"] == expected_exclusion
    for closed in (True, False, True, False):
        result = await http.patch(
            f"{url}/{september['id']}/manual-close", json={"closed": closed}
        )
        assert result.status_code == 200, result.text
        result = result.json()
        assert result["remaining_due"] == 96
        assert result["manually_closed"] is closed
        assert result["cycle_state"] == "naturally_closed"
    future = await repo.list_statements(card, as_of=date(2026, 11, 15))
    assert [r["statement_balance"] for r in future[:3]] == [D("1699.30")] * 3
    assert (await accounts.get_account_by_id(card))["current_balance"] == D("-1981.30")


async def test_csv_statement_tools_preserve_evidence_through_lifecycle(
    pulse_case, monkeypatch
):
    repo, accounts, card, http = pulse_case
    monkeypatch.setattr(
        "vestry.application.services.ledger_reads.ledger_business_date", lambda: TODAY
    )
    catalog = build_catalog(PROVIDER)

    async def read(stage):
        bundle, snapshot, model = await execute_vql(
            {
                "queries": [
                    {
                        "name": "statements",
                        "domain": "account",
                        "view": "statements",
                        "parameters": {"account_id": card},
                    },
                    {
                        "name": "options",
                        "domain": "account",
                        "view": "payment_options",
                        "parameters": {"account_id": card, "as_of": TODAY.isoformat()},
                    },
                    {
                        "name": "payments",
                        "domain": "payment",
                        "parameters": {
                            "as_of": TODAY.isoformat(),
                            "horizon_days": 60,
                            "include_overdue": True,
                            "source_types": ["card_statement"],
                        },
                    },
                ],
                "views": [
                    {
                        "name": "details",
                        "source": "options",
                        "columns": list(
                            catalog.resolve("account", "payment_options").columns
                        ),
                    }
                ],
                "outputs": ["details", "statements", "payments"],
            },
            market_data_provider=PROVIDER,
            run_id=f"csv-card-{stage}",
        )
        assert snapshot.evidence
        answer = AnswerAttributor.compile_results(
            references=tuple(item["ref"] for item in model["items"].values()),
            evidence=snapshot,
        )
        check = GuardianAgent().validate(answer)
        assert not check.issues, check.issues
        sources = {source["producer"]: source["data"] for source in bundle["sources"]}
        options = sources["account.payment_options"]
        history = sources["account.statements"]["cards"][0]
        for row_index, statement in enumerate(model["items"]["details"]["rows"]):
            original = next(
                row
                for row in options["cards"][0]["payable_statements"]
                if row["statement_id"] == statement["statement_id"]
            )
            for field in (
                "settled_amount",
                "cash_paid_amount",
                "remaining_due",
                "minimum_payment_due",
            ):
                coordinate = bundle["items"]["details"]["rows"][row_index]["cells"][
                    field
                ]
                evidence = next(e for e in snapshot.evidence if e.locator == coordinate)
                assert evidence.quantity.decimal_value == D(str(original[field]))
                assert evidence.quantity.currency == "CNY"
                assert evidence.quantity.temporal_scope == original["closing_date"]
                assert evidence.metadata["statement_id"] == original["statement_id"]
                for state in ("cycle_state", "obligation_state", "reminder_state"):
                    assert evidence.metadata[state] == original[state]
                previous = next(
                    row
                    for row in history["statements"]
                    if row["id"] == original["statement_id"]
                )
                assert D(str(previous[field])) == D(str(original[field]))
        return {
            row["closing_date"]: row
            for row in options["cards"][0]["payable_statements"]
        }, history

    rows = await repo.list_statements(card, as_of=TODAY)
    september_id = next(
        row["id"] for row in rows if row["closing_date"] == "2026-09-14"
    )
    control_url = f"/accounts/{card}/statements/{september_id}"
    for step, closed in enumerate((False, True, False)):
        response = await http.patch(
            f"{control_url}/manual-close", json={"closed": closed}
        )
        assert response.status_code == 200, response.text
        options, preview = await read(f"close-{step}")
        assert ("2026-09-14" in options) is not closed
        if not closed:
            september = options["2026-09-14"]
            assert (
                D(september["settled_amount"])
                == D(september["cash_paid_amount"])
                == 116
            )
            # June's 282 is excluded before this bill is projected.
            assert D(september["remaining_due"]) == 96
            assert september["recommendation_allowed"]
        history = {row["closing_date"]: row for row in preview["statements"]}
        assert ("2026-09-14" in history) is not closed
        if not closed:
            assert D(history["2026-09-14"]["cash_paid_amount"]) == 116
        assert D(history["2026-10-14"]["statement_balance"]) == D("1603.30")
    for disabled in (True, False):
        response = await http.patch(
            f"{control_url}/carry-forward", json={"disabled": disabled}
        )
        assert response.status_code == 200, response.text
        options, preview = await read(f"carry-{disabled}")
        assert "2026-10-14" not in options  # Open forecasts are not payable bills.
        history = {row["closing_date"]: row for row in preview["statements"]}
        assert D(history["2026-10-14"]["remaining_due"]) == (
            D("1603.30") if disabled else D("1699.30")
        )
        assert history["2026-09-14"]["carry_forward_disabled"] is disabled
        assert D(history["2026-10-14"]["excluded_carry_amount"]) == (
            378 if disabled else 282
        )
    await accounts.update_account(
        card, credit_card={"statement_day": 6, "payment_due_day": 2}
    )
    options, preview = await read("calendar-6-2")
    expected = {row["id"]: row for row in await repo.list_statements(card, as_of=TODAY)}
    september = next(row for row in preview["statements"] if row["id"] == september_id)
    # The newly issued October bill owns payment eligibility; September remains
    # readable history, not another payment target for the same carried debt.
    assert september_id not in {row["statement_id"] for row in options.values()}
    assert september["closing_date"] == expected[september_id]["closing_date"]
    assert D(september["cash_paid_amount"]) == 116
    assert D(september["remaining_due"]) == expected[september_id]["remaining_due"]
    october = options["2026-10-06"]
    assert october["due_date"] == "2026-11-02"
    assert (
        D(october["remaining_due"])
        == expected[october["statement_id"]]["remaining_due"]
    )
    await repo.create_confirmed_statement(
        account_id=card,
        statement_balance=D("2069.10"),
        closing_date=date(2026, 10, 6),
        due_date=date(2026, 11, 2),
        minimum_payment_due=D(300),
        previous_balance=D(116),
        as_of=TODAY,
    )
    options, _ = await read("bank-confirmed")
    assert options["2026-10-06"]["is_confirmed"]
    assert D(options["2026-10-06"]["remaining_due"]) == D("2069.10")
    assert (await accounts.get_account_by_id(card))["current_balance"] == D("-1981.30")


async def test_bank_confirmation_keeps_issuer_amount_and_discloses_ledger_gap(
    pulse_case,
):
    repo, accounts, card, _http = pulse_case
    await accounts.update_account(
        card, credit_card={"statement_day": 6, "payment_due_day": 2}
    )
    confirmed = await repo.create_confirmed_statement(
        account_id=card,
        statement_balance=D("2069.10"),
        closing_date=date(2026, 10, 6),
        due_date=date(2026, 11, 2),
        minimum_payment_due=D(300),
        previous_balance=D(116),
        as_of=TODAY,
    )
    rows = await repo.list_statements(card, as_of=TODAY)
    bank = next(r for r in rows if r["id"] == confirmed["id"])
    assert bank["statement_balance"] == bank["remaining_due"] == D("2069.10")
    assert bank["ledger_difference"] == D("87.80")
    assert bank["minimum_remaining_due"] == 300
    assert bank["due_date"] == "2026-11-02"
    assert bank["cycle_cash_payments"] == 116
    assert bank["cash_paid_amount"] == 0
    assert rows[0]["statement_balance"] == D("2069.10")
    assert (await accounts.get_account_by_id(card))["current_balance"] == D("-1981.30")
    assert D("98") - (D("190") - D("183.80")) - (D("120") - D("116")) == D("87.80")


async def test_legacy_csv_calendar_correction_stays_internal_and_preserves_money(
    pulse_case,
):
    repo, accounts, card, http = pulse_case
    before = await repo.list_statements(card, as_of=TODAY)
    september_id = next(r["id"] for r in before if r["closing_date"] == "2026-09-14")
    october_id = before[0]["id"]
    response = await http.put(
        f"/accounts/{card}",
        json={"credit_card": {"statement_day": 6, "payment_due_day": 2}},
    )
    # Public edits now require concrete dates and must not rewrite prior cycles.
    # Legacy import reconciliation still uses the internal repository contract.
    assert response.status_code == 422, response.text
    assert {error["loc"][-1] for error in response.json()["detail"]} == {
        "statement_day",
        "payment_due_day",
    }
    await accounts.update_account(
        card, credit_card={"statement_day": 6, "payment_due_day": 2}
    )
    rows = await repo.list_statements(card, as_of=TODAY)
    september = next(r for r in rows if r["id"] == september_id)
    october = next(r for r in rows if r["id"] == october_id)
    assert september["closing_date"] == "2026-09-06"
    assert september["statement_balance"] == 120
    assert september["cash_paid_amount"] == 116
    assert september["remaining_due"] == 4
    assert september["manually_closed"]
    assert october["closing_date"] == "2026-10-06"
    assert october["due_date"] == "2026-11-02"
    assert october["new_charges"] == D("1977.30")
    assert october["cycle_cash_payments"] == 116
    assert october["cash_paid_amount"] == 0
    assert october["statement_balance"] == D("1977.30")
    for disabled in (False, True, False):
        await repo.update_carry_forward(
            account_id=card, statement_id=september_id, disabled=disabled, as_of=TODAY
        )
        refreshed = await repo.list_statements(card, as_of=TODAY)
        assert all(
            r["remaining_due"] == D("1977.30" if disabled else "1981.30")
            for r in refreshed[:2]
        )
        assert (await accounts.get_account_by_id(card))["current_balance"] == D(
            "-1981.30"
        )


async def test_late_import_changes_ledger_gap_without_rewriting_bank_snapshot(
    pulse_case,
):
    repo, accounts, card, _http = pulse_case
    await accounts.update_account(
        card, credit_card={"statement_day": 6, "payment_due_day": 2}
    )
    await repo.create_confirmed_statement(
        account_id=card,
        statement_balance=D("2069.10"),
        closing_date=date(2026, 10, 6),
        due_date=date(2026, 11, 2),
        minimum_payment_due=D(300),
        previous_balance=D(116),
        as_of=TODAY,
    )
    async with session_scope() as db:
        account = await db.get(AccountModel, uuid.UUID(card))
        ledger_id = str(account.ledger_id)
    writer = LedgerTransactionModule(ledger_id=ledger_id, market_data_provider=PROVIDER)
    added = await writer.create(
        {
            "date": "2026-09-19",
            "type": "expense",
            "amount": "98",
            "currency": "CNY",
            "source_account_id": card,
            "description": "Source-dependency control",
        }
    )
    rows = await repo.list_statements(card, as_of=TODAY)
    bank = next(r for r in rows if r["closing_date"] == "2026-10-06")
    assert bank["statement_balance"] == D("2069.10")
    assert bank["ledger_difference"] == D("-10.20")
    assert (await accounts.get_account_by_id(card))["current_balance"] == D("-2079.30")
    await writer.void(added["transaction"]["id"])
    restored = await repo.list_statements(card, as_of=TODAY)
    bank = next(r for r in restored if r["closing_date"] == "2026-10-06")
    assert bank["statement_balance"] == D("2069.10")
    assert bank["ledger_difference"] == D("87.80")
    assert (await accounts.get_account_by_id(card))["current_balance"] == D("-1981.30")


async def test_chat_statement_controls_use_approval_and_preserve_csv_money(
    pulse_case, monkeypatch
):
    from tests.support.tool_evidence import materialize_configured_evidence
    from vestry.config import settings
    from vestry.ledger.tenancy import get_ledger_owner_user_id

    repo, accounts, card, _http = pulse_case
    monkeypatch.setattr(settings, "proposal_store_backend", "postgres")
    service = command_service.build_proposal_service(market_data_provider=PROVIDER)
    _tools, handlers = command_harness(service, market_data_provider=PROVIDER)
    owner = get_ledger_owner_user_id()
    session_id = str(uuid.uuid4())
    rows = await repo.list_statements(card)
    september = next(row for row in rows if row["closing_date"] == "2026-09-14")
    statement_id = september["id"]
    money_fields = (
        "statement_balance",
        "settled_amount",
        "cash_paid_amount",
        "remaining_due",
    )
    baseline = {r["id"]: {f: r[f] for f in money_fields} for r in rows}

    async def propose(control, enabled):
        result = await handlers["payment.statement_control"](
            {
                "account_id": card,
                "statement_id": statement_id,
                "action": ("reopen" if enabled else "close")
                if control == "reminders"
                else "restore_carry_forward"
                if enabled
                else "disable_carry_forward",
            },
            session_id=session_id,
            actor=owner,
        )
        evidence = materialize_configured_evidence("vql_propose", result)["evidence"]
        assert evidence
        assert all(not item.get("quantity") for item in evidence)
        assert all(
            item["metadata"]["statement_id"] == statement_id for item in evidence
        )
        assert all(
            item["metadata"]["proposal_status"] == "pending" for item in evidence
        )
        from vestry.attribution.references import model_evidence_cell

        for item in evidence:
            cell = model_evidence_cell("v1", item)
            assert cell["action"] == (
                ("reopen" if enabled else "close")
                if control == "reminders"
                else "restore_carry_forward"
                if enabled
                else "disable_carry_forward"
            )
            assert "obligation_state" not in cell
            assert "remaining_due" not in cell
            assert cell["ref"] == "v1"
        return result["proposal_group"]

    for control, enabled in (
        ("reminders", True),
        ("reminders", False),
        ("carry_forward", True),
        ("carry_forward", False),
    ):
        before = await repo.list_statements(card)
        group = await propose(control, enabled)
        assert group["kind"] == "credit_card_statement_control"
        details = group["items"][0]["current_revision"]["details"]
        if control == "reminders":
            assert details["manually_closed_after"] is not enabled
            assert "obligation_state" not in details
        assert before == await repo.list_statements(card), (
            "Preparation must not mutate controls"
        )
        approved = await service.approve_all(
            group["group_id"], actor=owner, expected_version=group["version"]
        )
        assert approved.status == "approved"
        after = await repo.list_statements(card)
        row = next(r for r in after if r["id"] == statement_id)
        field = (
            "manually_closed" if control == "reminders" else "carry_forward_disabled"
        )
        assert row[field] is not enabled
        # The source obligation remains intact; only later derived bills reset.
        assert {f: row[f] for f in money_fields} == baseline[statement_id]
        october = next(r for r in after if r["closing_date"] == "2026-10-14")
        expected = "1699.30" if control == "carry_forward" and enabled else "1603.30"
        assert october["statement_balance"] == D(expected)
        assert (await accounts.get_account_by_id(card))["current_balance"] == D(
            "-1981.30"
        )
        replay = await service.approve_all(
            group["group_id"], actor=owner, expected_version=group["version"]
        )
        assert replay.status == "approved"
        assert after == await repo.list_statements(card), (
            "Replay must not rewrite control history"
        )
    before = await repo.list_statements(card)
    group = await propose("reminders", True)
    await service.reject_all(
        group["group_id"], actor=owner, expected_version=group["version"]
    )
    assert before == await repo.list_statements(card)
    group = await propose("reminders", True)
    await accounts.update_account(
        card, credit_card={"statement_day": 6, "payment_due_day": 2}
    )
    with pytest.raises(ValueError, match="Statement control changed"):
        await service.approve_all(
            group["group_id"], actor=owner, expected_version=group["version"]
        )
    row = next(r for r in await repo.list_statements(card) if r["id"] == statement_id)
    assert row["manually_closed"]
    assert row["closing_date"] == "2026-09-06"
    assert row["cash_paid_amount"] == 116
    assert row["remaining_due"] == 4
    group = await propose("carry_forward", True)
    await accounts.update_account(
        card, credit_card={"statement_day": 6, "payment_due_day": 3}
    )
    with pytest.raises(ValueError, match="Statement control changed"):
        await service.approve_all(
            group["group_id"], actor=owner, expected_version=group["version"]
        )
    group = await propose("carry_forward", True)
    await repo.update_carry_forward(
        account_id=card, statement_id=statement_id, disabled=False
    )
    await repo.update_carry_forward(
        account_id=card, statement_id=statement_id, disabled=True
    )
    with pytest.raises(ValueError, match="Statement control changed"):
        await service.approve_all(
            group["group_id"], actor=owner, expected_version=group["version"]
        )
    with (
        ledger_owner_scope(str(uuid.uuid4())),
        pytest.raises(ValueError, match="Credit card account not found"),
    ):
        await propose("reminders", True)


async def test_closed_statement_blocks_chat_payment_preparation_and_pending_approval(
    pulse_case, monkeypatch
):
    from vestry.application.services.credit_card_payment import (
        CreditCardPaymentSnapshotConflictError,
    )
    from vestry.application.services.ledger_reads import LedgerReadService
    from vestry.config import settings
    from vestry.ledger.tenancy import get_ledger_owner_user_id

    repo, accounts, card, _http = pulse_case
    monkeypatch.setattr(settings, "proposal_store_backend", "postgres")
    service = command_service.build_proposal_service(market_data_provider=PROVIDER)
    _, handlers = command_harness(service, market_data_provider=PROVIDER)
    owner = get_ledger_owner_user_id()
    rows = await repo.list_statements(card)
    september = next(r for r in rows if r["closing_date"] == "2026-09-14")
    read = LedgerReadService(market_data_provider=PROVIDER)
    options = await read.credit_card_payment_options(account_id=card, as_of=TODAY)
    args = {
        "account_id": card,
        "statement_id": september["id"],
        "payment_date": TODAY.isoformat(),
        "mode": "custom",
        "custom_amount": "1.00",
        "funding_amount": "1.17",
        "funding_account_id": options["funding_accounts"][0]["account_id"],
    }

    async def propose():
        return await handlers["payment.pay_statement"](
            args,
            session_id=str(uuid.uuid4()),
            actor=owner,
            source=await read.credit_card_payment_options(account_id=card, as_of=TODAY),
        )

    assert september["manually_closed"]
    with pytest.raises(ValueError, match="not a payable obligation"):
        await propose()
    await repo.update_manual_close(
        account_id=card, statement_id=september["id"], closed=False
    )
    prepared = await propose()
    group = prepared["proposal_group"]
    await repo.update_manual_close(
        account_id=card, statement_id=september["id"], closed=True
    )
    before = await repo.list_statements(card)
    with pytest.raises(
        CreditCardPaymentSnapshotConflictError, match="no longer available"
    ):
        await service.approve_all(
            group["group_id"], actor=owner, expected_version=group["version"]
        )
    assert await repo.list_statements(card) == before
    assert (await accounts.get_account_by_id(card))["current_balance"] == D("-1981.30")
    pending = await service.get_group_document(group["group_id"], actor=owner)
    assert pending.status == "pending"


async def test_csv_partial_and_full_payment_evidence_keep_settlement_state(
    pulse_case, monkeypatch
):
    from tests.support.tool_evidence import materialize_configured_evidence
    from vestry.application.services.ledger_reads import LedgerReadService
    from vestry.attribution.references import model_evidence_cell
    from vestry.config import settings
    from vestry.ledger.tenancy import get_ledger_owner_user_id

    repo, accounts, card, _http = pulse_case
    monkeypatch.setattr(settings, "proposal_store_backend", "postgres")
    await accounts.update_account(
        card, credit_card={"statement_day": 6, "payment_due_day": 2}
    )
    service = command_service.build_proposal_service(market_data_provider=PROVIDER)
    _, handlers = command_harness(service, market_data_provider=PROVIDER)
    owner = get_ledger_owner_user_id()
    reads = LedgerReadService(market_data_provider=PROVIDER)
    session = str(uuid.uuid4())
    for amount, debit, kind, before_state, after_state, remaining in (
        ("100", "117", "under", "unpaid", "partially_paid", "1877.30"),
        ("1877.30", "2196.44", "exact", "partially_paid", "paid", "0"),
    ):
        options = await reads.credit_card_payment_options(account_id=card, as_of=TODAY)
        selected = next(
            s
            for s in options["cards"][0]["payable_statements"]
            if s["closing_date"] == "2026-10-06"
        )
        result = await handlers["payment.pay_statement"](
            {
                "account_id": card,
                "statement_id": selected["statement_id"],
                "mode": "custom",
                "custom_amount": amount,
                "funding_amount": debit,
                "funding_account_id": options["funding_accounts"][0]["account_id"],
                "payment_date": TODAY.isoformat(),
            },
            session_id=session,
            actor=owner,
            source=options,
        )
        proposal_evidence = materialize_configured_evidence("vql_propose", result)[
            "evidence"
        ]
        for item in proposal_evidence:
            cell = model_evidence_cell("v1", item)
            assert cell["payment_kind"] == kind
            assert cell["obligation_state_before"] == before_state
            assert cell["proposal_status"] == "pending"
            assert "obligation_state" not in cell
        group = result["proposal_group"]
        approved = await service.approve_all(
            group["group_id"], actor=owner, expected_version=group["version"]
        )
        assert approved.status == "approved"
        row = next(
            r
            for r in await repo.list_statements(card)
            if r["id"] == selected["statement_id"]
        )
        assert row["obligation_state"] == after_state
        assert D(str(row["remaining_due"])) == D(remaining)
        output = await reads.card_statements(account_id=card)
        evidence = attach_relation_evidence("account", output, view="statements")[
            "evidence"
        ]
        entries = [
            e for e in evidence if e["metadata"].get("statement_id") == row["id"]
        ]
        assert entries
        for entry in entries:
            cell = model_evidence_cell("v1", entry)
            assert cell["obligation_state"] == after_state
            assert cell["cycle_state"] == "naturally_closed"
            assert cell["reminder_state"] == row["reminder_state"]
        assert (await accounts.get_account_by_id(card))["current_balance"] == -(
            D(remaining) + D(4)
        )
        assert (
            proposal_evidence[0]["metadata"]["obligation_state_before"] == before_state
        )
    for enabled in (False, True):
        result = await handlers["payment.statement_control"](
            {
                "account_id": card,
                "statement_id": row["id"],
                "action": "reopen" if enabled else "close",
            },
            session_id=session,
            actor=owner,
        )
        group = result["proposal_group"]
        details = group["items"][0]["current_revision"]["details"]
        assert details["manually_closed_after"] is not enabled
        assert "obligation_state" not in details
        await service.approve_all(
            group["group_id"], actor=owner, expected_version=group["version"]
        )
        settled = next(
            r for r in await repo.list_statements(card) if r["id"] == row["id"]
        )
        assert settled["manually_closed"] is not enabled
        assert settled["obligation_state"] == "paid"
        assert settled["reminder_state"] == "resolved"
        assert D(str(settled["remaining_due"])) == 0
        assert D(str(settled["settled_amount"])) == D("1977.30")
        assert (await accounts.get_account_by_id(card))["current_balance"] == -4


async def test_handled_csv_statements_are_absent_from_tool_and_evidence(pulse_case):
    """Reproduce closed history plus excluded next-cycle carry from the screenshot."""
    import json

    from vestry.application.services.ledger_reads import LedgerReadService

    repo, accounts, card, _http = pulse_case
    await accounts.update_account(
        card, credit_card={"statement_day": 6, "payment_due_day": 2}
    )
    before = await repo.list_statements(card)
    handled_ids = set()
    for row in before:
        if row["cycle_state"] == "naturally_closed":
            handled_ids.add(row["id"])
            await repo.update_manual_close(
                account_id=card, statement_id=row["id"], closed=True
            )
            await repo.update_carry_forward(
                account_id=card, statement_id=row["id"], disabled=True
            )
    # Carry controls intentionally change later projections; reads must preserve
    # the resulting money, not the state from before those commands.
    before = await repo.list_statements(card)
    reads = LedgerReadService(
        market_data_provider=PROVIDER, today_provider=lambda: TODAY
    )
    statements = attach_relation_evidence(
        "account", await reads.card_statements(account_id=card), view="statements"
    )
    options = attach_relation_evidence(
        "account",
        await reads.credit_card_payment_options(account_id=card, as_of=TODAY),
        view="payment_options",
    )
    account_facts = attach_relation_evidence("account", await reads.accounts_summary())
    assert "credit_card_repayment_summaries" not in account_facts
    assert all("repayment_summary" not in a for a in account_facts["accounts"])
    assert all(
        e.get("group") != "card_repayment_summary" for e in account_facts["evidence"]
    )
    _bundle, evidence, model = await execute_vql(
        {
            "queries": [{"name": "accounts", "domain": "account"}],
            "views": [
                {
                    "name": "account_state",
                    "source": "accounts",
                    "columns": [
                        "id",
                        "name",
                        "current_balance",
                        "statement_payment_status",
                    ],
                }
            ],
            "outputs": ["account_state"],
        },
        market_data_provider=PROVIDER,
    )
    selected = next(
        row for row in model["items"]["account_state"]["rows"] if row["id"] == card
    )
    assert D(selected["current_balance"]) == D("-1981.30")
    assert selected["statement_payment_status"] == "no_payment_required"
    assert any(
        e.quantity and e.quantity.decimal_value == D("-1981.30")
        for e in evidence.evidence
    )
    assert statements["cards"][0]["statement_payment_status"] == "no_payment_required"
    assert D(str((await accounts.get_account_by_id(card))["current_balance"])) == D(
        "-1981.30"
    )
    assert statements["cards"][0]["statements"] == []
    assert options["cards"][0]["payable_statements"] == []
    serialized = json.dumps([statements, options], default=str)
    assert all(statement_id not in serialized for statement_id in handled_ids)
    assert "1981.30" not in serialized and "1981.3" not in serialized
    after = await repo.list_statements(card)
    money = ("statement_balance", "settled_amount", "cash_paid_amount", "remaining_due")
    assert [{k: r[k] for k in money} for r in before] == [
        {k: r[k] for k in money} for r in after
    ]
    target = next(r for r in after if r["closing_date"] == "2026-10-06")
    await repo.update_manual_close(
        account_id=card, statement_id=target["id"], closed=False
    )
    reopened = await reads.card_statements(account_id=card)
    assert [r["id"] for r in reopened["cards"][0]["statements"]] == [target["id"]]
    assert reopened["cards"][0]["statement_payment_status"] == "payment_required"
    reopened_options = await reads.credit_card_payment_options(
        account_id=card, as_of=TODAY
    )
    assert target["id"] in {
        r["statement_id"] for r in reopened_options["cards"][0]["payable_statements"]
    }
