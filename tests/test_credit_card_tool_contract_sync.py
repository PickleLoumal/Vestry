"""Chat contracts follow the account page without broadening payment authority."""

from datetime import date
from decimal import Decimal

import pytest

from tests.test_ledger_read_service import _service
from vestry.application.services.credit_card_payment import (
    CreditCardPaymentActionCommand,
)
from vestry.application.services.ledger_commands import support as ledger_tools
from vestry.application.services.ledger_read_contract import (
    LedgerCardStatementHistoryReadResponse,
)
from vestry.attribution.scope import scope_payload_with_fingerprint


def _statement_history_payload():
    row = {
        "id": "statement-1",
        "cycle_start_date": "2026-04-18",
        "closing_date": "2026-05-18",
        "due_date": "2026-06-02",
        "previous_balance": Decimal("1000"),
        "new_charges": Decimal("300"),
        "payments_credits": Decimal("100"),
        "statement_balance": Decimal("1200"),
        "paid_amount": Decimal("100"),
        "cash_paid_amount": Decimal("70"),
        "remaining_due": Decimal("1100"),
        "minimum_payment_due": Decimal("200"),
        "excluded_carry_amount": Decimal("200"),
        "excluded_carry_settlement_amount": Decimal("0"),
        "planned_payment_amount": Decimal("900"),
        "balance_correction_amount": Decimal("0"),
        "cycle_cash_payments": Decimal("70"),
        "statement_credit_amount": Decimal("30"),
        "balance_basis_adjustment": Decimal("0"),
        "ledger_difference": Decimal("0"),
        "cycle_state": "naturally_closed",
        "obligation_state": "partially_paid",
        "reminder_state": "overdue",
        "manually_closed": False,
        "carry_forward_disabled": True,
        "is_confirmed": True,
        "payment_attribution_basis": "posting_date",
    }
    return {
        "cards": [
            {
                "account_id": "card-1",
                "account_name": "HSBC Pulse HKD",
                "card_network": "visa",
                "card_last4": "1234",
                "currency": "HKD",
                "statements": [row],
                "visible_statement_count": 1,
                "statement_payment_status": "payment_required",
            }
        ],
        "count": 1,
        "visible_statement_count": 1,
        "query_scope": scope_payload_with_fingerprint(
            {
                "ledger_id": "ledger-test",
                "entity_scope": "account:card-1",
                "as_of": "2026-06-10",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    }


def _rows():
    template = _statement_history_payload()["cards"][0]["statements"][0]
    return [
        dict(template, id="old", closing_date="2026-09-14", due_date="2026-10-08"),
        dict(template, id="current", closing_date="2026-10-14", due_date="2026-11-08"),
        dict(
            template,
            id="next",
            closing_date="2026-11-14",
            due_date="2026-12-08",
            cycle_state="open",
            obligation_state="forecast",
        ),
    ]


@pytest.mark.parametrize("ledger_difference", [None, Decimal("7.51")])
@pytest.mark.asyncio
async def test_statement_read_and_vql_preserve_complete_balance_components(
    ledger_difference,
):
    from dataclasses import replace

    from tests.support.vql_publication import NativeRuntime, returned_item
    from tests.vql.test_domain_protocol import engine
    from vestry.application.services.ledger_evidence import (
        extract_card_statement_read_evidence,
    )
    from vestry.application.services.vql import build_catalog
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.vql.catalog import Catalog
    from vestry.vql.coordinates import field_reference

    components = {
        "cycle_cash_payments": Decimal("70"),
        "statement_credit_amount": Decimal("30"),
        "balance_basis_adjustment": Decimal("33.25"),
        "ledger_difference": ledger_difference,
    }
    payload = _statement_history_payload()
    row = payload["cards"][0]["statements"][0]
    row.update(components)
    item = _service()._card_statement_history_item(
        row, current_id=row["id"], currency="HKD"
    )
    for name, value in components.items():
        assert name in item
        assert item[name] == value
    payload["cards"][0]["statements"] = [item]
    validated = LedgerCardStatementHistoryReadResponse.model_validate(payload)
    assert validated.cards[0].statements[0].ledger_difference == ledger_difference
    columns = build_catalog(None).resolve("account", "statements").columns
    evidence = {
        o.locator.rsplit(".", 1)[-1]: o
        for o in extract_card_statement_read_evidence(payload)
    }
    for name, value in components.items():
        assert name in columns
        assert columns[name]["description"]
        if value is not None:
            assert evidence[name].numeric_value == value
            assert evidence[name].calculation_method == columns[name]["description"]

    async def read(_):
        return payload

    service, _ = engine()
    service.catalog = Catalog(
        [replace(build_catalog(None).resolve("account", "statements"), execute=read)]
    )
    native = NativeRuntime(service)
    result = await native.query(
        {
            "queries": [
                {
                    "name": "statements",
                    "domain": "account",
                    "view": "statements",
                }
            ]
        }
    )
    table = returned_item(result, "statements")
    refs = [field_reference(table["result_id"], 0, name) for name in components]
    for ref, value in zip(refs, components.values(), strict=True):
        item = native.run.reference_index().evidence_for_reference(ref)
        assert item is not None
        if value is None:
            assert item.literal.datatype == "null"
        else:
            assert item.quantity.decimal_value == value
            assert item.quantity.currency == "HKD"
    answer = AnswerAttributor.compile(
        raw_markdown=" ".join(f"[value:{ref}]" for ref in refs),
        evidence=native.run.freeze(),
    )
    checked = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert checked.status == "passed", checked.model_dump_json()


@pytest.mark.parametrize(
    "today,expected",
    [
        (date(2026, 10, 13), "old"),
        (date(2026, 10, 14), "current"),
        (date(2026, 11, 9), "current"),
        (date(2026, 11, 14), "next"),
    ],
)
async def test_payment_options_advance_on_close_not_due(today, expected):
    rows = _rows()
    if expected == "next":
        rows[2].update(cycle_state="naturally_closed", obligation_state="unpaid")
    service = _service(
        accounts=[
            {
                "id": "card",
                "name": "Card",
                "type": "credit_card",
                "currency_code": "HKD",
                "credit_card": {"statement_day": 14, "payment_due_day": 8},
            }
        ],
        statements_by_account={"card": rows},
    )
    result = await service.credit_card_payment_options(as_of=today)
    assert [r["statement_id"] for r in result["cards"][0]["payable_statements"]] == [
        expected
    ]


@pytest.mark.parametrize(
    "update",
    [
        {"remaining_due": Decimal("0"), "obligation_state": "paid"},
        {"manually_closed": True},
        {"reminder_state": "suppressed"},
    ],
)
async def test_no_fallback_to_old_or_open_bill_when_current_unavailable(update):
    rows = _rows()
    rows[1].update(update)
    service = _service(
        accounts=[
            {
                "id": "card",
                "name": "Card",
                "type": "credit_card",
                "currency_code": "HKD",
                "credit_card": {"statement_day": 14, "payment_due_day": 8},
            }
        ],
        statements_by_account={"card": rows},
    )
    result = await service.credit_card_payment_options(as_of=date(2026, 10, 17))
    assert result["cards"][0]["payable_statements"] == []
    visible = await service._assistant_card_statements("card", as_of=date(2026, 10, 17))
    assert {"old", "next"} <= {r["id"] for r in visible}


async def test_open_cycle_is_readable_without_becoming_a_payment_target():
    rows = [_rows()[2]]
    service = _service(
        accounts=[
            {
                "id": "card",
                "name": "Card",
                "type": "credit_card",
                "currency_code": "HKD",
                "credit_card": {"statement_day": 14, "payment_due_day": 8},
            }
        ],
        statements_by_account={"card": rows},
    )
    result = await service.credit_card_payment_options(as_of=date(2026, 10, 17))
    assert result["cards"][0]["payable_statements"] == []
    visible = await service._assistant_card_statements("card", as_of=date(2026, 10, 17))
    assert visible == rows


@pytest.mark.parametrize(
    "profile",
    [
        {"statement_day": 14, "payment_due_day": 8},
        {"closing_date": "2026-10-14"},
        {"due_date": "2026-11-08"},
        {"closing_date": "2026-10-14", "due_date": "2026-10-14"},
        {"closing_date": "2026-10-14", "due_date": "2026-10-13"},
    ],
)
def test_tool_rejects_legacy_partial_or_unordered_cycles(profile):
    with pytest.raises(ValueError):
        ledger_tools._account_change_request("update", {"credit_card": profile})


def test_payment_command_rejects_retired_contract():
    from pydantic import ValidationError

    with pytest.raises(ValidationError) as error:
        CreditCardPaymentActionCommand.model_validate(
            {"action_contract_ref": "propose_credit_card_payment@4"}
        )
    assert any(
        e["loc"] == ("action_contract_ref",) and e["type"] == "literal_error"
        for e in error.value.errors()
    )


def cycle_progress():
    return {
        "as_of_date": "2026-06-10",
        "period_day_count": 45,
        "observed_day_count": 35,
        "closing_day": 30,
        "credit_limit": 10000.0,
        "daily_spend": [0.0, 10.25],
        "cumulative_spend": [0.0, 10.25],
        "daily_payments": [0.0, 5.0],
        "cumulative_payments": [0.0, 5.0],
        "daily_statement_balances": [None, 1200.0],
        "projected_cumulative_spend": [0.0, 10.25],
        "projected_due_date_amount": 20.5,
        "daily_average_amount": 5.25,
        "exhaustion_day": None,
        "exhaustion_date": None,
    }


def test_cycle_read_normalizes_chart_money_and_preserves_unknown_coverage():
    service = _service()
    payload = _statement_history_payload()
    row = payload["cards"][0]["statements"][0]
    row["spending_progress"] = cycle_progress()
    item = service._card_statement_history_item(
        row, current_id=row["id"], currency="HKD"
    )
    payload["cards"][0]["statements"] = [item]
    validated = LedgerCardStatementHistoryReadResponse.model_validate(payload)
    statement = validated.cards[0].statements[0]
    assert statement.is_current and statement.payment_eligible
    assert statement.spending_progress.daily_spend == [Decimal("0"), Decimal("10.25")]
    assert statement.spending_progress.daily_statement_balances == [
        None,
        Decimal("1200"),
    ]
    assert statement.spending_progress.projected_due_date_amount == Decimal("20.50")
    assert row["spending_progress"]["daily_spend"] == [0.0, 10.25]


def test_native_cycle_evidence_retains_raw_series():
    from vestry.application.services.vql import build_catalog
    from vestry.attribution.source_locator import resolve_source_locator

    payload = _statement_history_payload()
    row = payload["cards"][0]["statements"][0]
    row["spending_progress"] = cycle_progress()
    payload["cards"][0]["statements"] = [
        _service()._card_statement_history_item(
            row, current_id=row["id"], currency="HKD"
        )
    ]
    relation = build_catalog(None).resolve("account", "statements")
    observations = [
        item for extractor in relation.extractors for item in extractor(payload)
    ]
    by_locator = {item.locator: item for item in observations}
    prefix = "cards.0.statements.0."
    for field in ("credit_limit", "projected_due_date_amount", "daily_average_amount"):
        locator = prefix + "spending_progress." + field
        assert locator in by_locator
        assert by_locator[locator].numeric_value == Decimal(
            str(cycle_progress()[field])
        )
        assert resolve_source_locator(payload, locator)[0] == Decimal(
            str(cycle_progress()[field])
        )
    assert prefix + "is_current" in by_locator
    assert prefix + "payment_eligible" in by_locator
    assert (
        payload["cards"][0]["statements"][0]["spending_progress"][
            "daily_statement_balances"
        ][0]
        is None
    )
