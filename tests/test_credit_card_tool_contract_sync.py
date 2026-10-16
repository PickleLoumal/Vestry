"""Chat contracts follow the account page without broadening payment authority."""

from datetime import date
from decimal import Decimal

import pytest

from tests.test_ledger_read_routes_and_tools import _statement_history_payload
from tests.test_ledger_read_service import _service
from vestry.agents.ledger import tools as ledger_tools
from vestry.application.services.credit_card_payment import (
    CreditCardPaymentActionCommand,
)
from vestry.application.services.ledger_read_contract import (
    LedgerCardStatementHistoryReadResponse,
)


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


async def test_cycle_model_summary_has_evidence_and_retains_raw_series(monkeypatch):
    from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    from tests.test_ledger_read_routes_and_tools import _runtime_tool_defs
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.orchestrator.tools.handlers import ledger_reads as handlers_module
    from vestry.orchestrator.tools.model_projection import (
        project_card_statement_for_model,
    )

    payload = _statement_history_payload()
    row = payload["cards"][0]["statements"][0]
    row["spending_progress"] = cycle_progress()
    payload["cards"][0]["statements"] = [
        _service()._card_statement_history_item(
            row, current_id=row["id"], currency="HKD"
        )
    ]

    class ReadService:
        async def card_statements(self, **_kwargs):
            return payload

    monkeypatch.setattr(
        handlers_module, "LedgerReadService", lambda **_kwargs: ReadService()
    )
    handlers = handlers_module.build_ledger_read_handlers(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    runtime = build_runtime_tool_handlers(
        custom_tool_handlers={
            "ledger_card_statement_read": handlers["ledger_card_statement_read"]
        },
        tool_defs=_runtime_tool_defs("ledger_card_statement_read"),
        attribution_run=AttributionRun.open(
            run_id="cycle-chart", session_id="cycle-chart"
        ),
    )
    result = (
        await runtime["ledger_card_statement_read"]({}, call_id="read")
    ).public_payload()
    model_statement = project_card_statement_for_model(result)["cards"][0][
        "statements"
    ][0]
    summary = model_statement["spending_progress"]
    assert summary["series_locator"] == "cards.0.statements.0.spending_progress"
    assert "daily_spend" not in summary
    assert (
        result["cards"][0]["statements"][0]["spending_progress"][
            "daily_statement_balances"
        ][0]
        is None
    )
    for field, amount in (
        ("credit_limit", "10000"),
        ("projected_due_date_amount", "20.50"),
        ("daily_average_amount", "5.25"),
    ):
        cell = summary[field]
        evidence = next(
            e["item"] for e in result["evidence"] if e["model_ref"] == cell["ref"]
        )
        assert Decimal(evidence["quantity"]["decimal_value"]) == Decimal(amount)
        assert evidence["quantity"]["entity_scope"] == "statement-1"
    assert model_statement["is_current"]["ref"]
    assert model_statement["payment_eligible"]["ref"]
