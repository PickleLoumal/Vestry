"""Terminal bookings use one ledger context and confirm canonical values."""

from unittest.mock import AsyncMock

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER as PROVIDER,
)
from vestry.application.services.transaction_parse_contract import (
    TransactionParseContext,
)
from vestry.cli.booking import prepare_booking

LEDGER = {"id": "mine", "name": "Personal", "reporting_currency": "HKD"}


@pytest.fixture
def parser(monkeypatch):
    from vestry.cli import booking

    context = TransactionParseContext(
        accounts=[
            {"id": "card", "name": "Bank card", "currency": "HKD"},
            {"id": "cash", "name": "Cash", "currency": "HKD"},
        ],
        categories=[
            {
                "id": "food",
                "name": "Dining",
                "full_path": "Food / Dining",
                "type": "expense",
            },
            {
                "id": "family",
                "name": "Dining",
                "full_path": "Family / Dining",
                "type": "expense",
            },
            {"id": "pay", "name": "Salary", "full_path": "Salary", "type": "income"},
        ],
        timezone="Asia/Hong_Kong",
        as_of="2026-12-03",
        default_currency="HKD",
    )
    load = AsyncMock(return_value=context)
    parse = AsyncMock(
        return_value={
            "type": "expense",
            "amount": 49,
            "amount_decimal": "49.00",
            "currency": "HKD",
            "description": "Lunch",
            "date": "2026-12-02",
            "source_account_id": "card",
            "category_id": "family",
            "category_name": "Dining",
        }
    )
    suggest = AsyncMock(
        return_value={
            "top_accounts": [{"id": "cash"}],
            "top_categories": [{"id": "food"}],
            "suggested_tags": ["Daily Expenses"],
        }
    )
    monkeypatch.setattr(booking, "load_transaction_parse_context", load)
    monkeypatch.setattr(booking.TransactionParseService, "parse", parse)
    monkeypatch.setattr(booking.BookkeepingDefaultsService, "suggest", suggest)
    return load, parse, suggest


@pytest.mark.asyncio
async def test_booking_draft_keeps_exact_ids_and_only_fills_missing_values(parser):
    load, parse, suggest = parser
    draft = await prepare_booking("Lunch", LEDGER, PROVIDER)
    load.assert_awaited_once_with(market_data_provider=PROVIDER, ledger=LEDGER)
    parse.assert_awaited_once_with("Lunch", context=draft.context)
    assert draft.payload()["source_account_id"] == "card"
    assert draft.payload()["category_id"] == "family"
    assert draft.payload()["amount"] == "49.00"
    assert draft.payload()["tags"] == ["Daily Expenses"]
    assert suggest.await_args.kwargs["transaction_type"] == "expense"
    assert suggest.await_args.kwargs["currency"] == "HKD"
    assert suggest.await_args.kwargs["ledger_id"] == "mine"
    assert str(suggest.await_args.kwargs["as_of"]) == "2026-12-02"

    parse.return_value.update(
        type="income",
        category_id="pay",
        amount_decimal="99999999999999.0001",
        amount=99999999999999.0,
    )
    suggest.reset_mock()
    income = await prepare_booking("Salary", LEDGER, PROVIDER)
    suggest.assert_not_awaited()
    assert income.payload()["category_id"] == "pay"
    assert income.payload()["tags"] == []
    assert income.payload()["amount"] == "99999999999999.0001"


@pytest.mark.asyncio
async def test_repl_confirms_the_selected_category_and_tag(parser, monkeypatch):
    from vestry.cli import repl

    monkeypatch.setattr(repl, "initialize_ledger_engine", AsyncMock())
    monkeypatch.setattr(
        repl.LedgerRepository, "list_ledgers", AsyncMock(return_value=[LEDGER])
    )
    choose = AsyncMock(side_effect=["Food / Dining", "Unexpected Expenses"])
    monkeypatch.setattr(repl, "_ask_select", choose)
    monkeypatch.setattr(repl, "_ask_input", AsyncMock(return_value="y"))
    write = AsyncMock(return_value={"success": True, "transaction": {}})
    monkeypatch.setattr(repl.LedgerTransactionModule, "create", write)
    await repl._cmd_book("Lunch", "mine", None, market_data_provider=PROVIDER)
    assert choose.await_count == 2
    assert choose.await_args_list[0].kwargs["default"] == "Family / Dining"
    assert write.await_args.args[0]["category_id"] == "food"
    assert write.await_args.args[0]["tags"] == ["Unexpected Expenses"]


@pytest.mark.asyncio
async def test_tui_category_and_budget_tag_are_editable_before_writing(
    parser, monkeypatch
):
    pytest.importorskip("textual")
    from textual.widgets import Select
    from vestry.cli.tui.app import VestryApp
    from vestry.application.services.transaction_write import LedgerTransactionModule

    app = VestryApp()
    write = AsyncMock(return_value={"success": True, "transaction": {}})
    monkeypatch.setattr(LedgerTransactionModule, "create", write)
    async with app.run_test() as pilot:
        await app._prepare_booking(text="Lunch", ledger=LEDGER)
        category = app.query_one("#booking-category", Select)
        tag = app.query_one("#booking-tag", Select)
        assert category.value == "family"
        category.value = "food"
        tag.clear()
        await app._handle_line("y")
        write.assert_not_awaited()
        tag.value = "Unexpected Expenses"
        await app._handle_line("y")
        await pilot.pause()
        assert write.await_args.args[0]["tags"] == ["Unexpected Expenses"]
        assert write.await_args.args[0]["category_id"] == "food"
        assert not category.display


def test_typer_create_reports_missing_classification_before_accessing_a_ledger():
    from typer.testing import CliRunner
    from vestry.cli.transactions import app

    args = [
        "create",
        "--type",
        "expense",
        "--amount",
        "49",
        "--description",
        "Lunch",
        "--source-account-id",
        "card",
    ]
    for flags, message in (
        ([], "category_id"),
        (["--category-id", "food"], "budget tag"),
    ):
        result = CliRunner().invoke(app, [*args, *flags])
        assert result.exit_code == 1
        assert message in result.output


@pytest.mark.asyncio
async def test_selected_ledger_loads_identity_catalogs_once(monkeypatch):
    from vestry.application.services.transaction_parse import (
        load_transaction_parse_context,
    )
    from vestry.ledger.repositories.ledger import LedgerRepository
    from vestry.ledger.repositories.transaction import LedgerTransactionRepository

    account_calls, category_calls = [], []

    async def accounts(self):
        account_calls.append(self)
        return [{"id": "card", "name": "Card", "currency_code": "HKD"}]

    async def categories(self):
        category_calls.append(self)
        return [
            {
                "id": "food",
                "name": "Dining",
                "full_path": "Food / Dining",
                "type": "expense",
            }
        ]

    currency_read = AsyncMock()
    monkeypatch.setattr(LedgerTransactionRepository, "get_account_identities", accounts)
    monkeypatch.setattr(LedgerTransactionRepository, "get_categories", categories)
    monkeypatch.setattr(LedgerRepository, "get_reporting_currency", currency_read)
    context = await load_transaction_parse_context(
        market_data_provider=PROVIDER, ledger=LEDGER
    )
    assert len(account_calls) == 1 and account_calls == category_calls
    assert context.categories[0].id == "food"
    assert context.default_currency == "HKD"
    currency_read.assert_not_awaited()


@pytest.mark.asyncio
async def test_transfer_uses_both_resolved_accounts_without_expense_classification(
    parser,
):
    _, parse, suggest = parser
    parse.return_value.update(
        type="transfer",
        category_id=None,
        category_name=None,
        destination_account_id="cash",
    )
    draft = await prepare_booking("Transfer", LEDGER, PROVIDER)
    assert draft.payload()["source_account_id"] == "card"
    assert draft.payload()["destination_account_id"] == "cash"
    assert draft.payload()["tags"] == []
    suggest.assert_not_awaited()
