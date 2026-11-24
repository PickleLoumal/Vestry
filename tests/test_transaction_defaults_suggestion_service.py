from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.transaction_defaults_suggestion import (
    TransactionDefaultsSuggestionService,
)
from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.infrastructure.clients.typesafe import Evaluation, TypeSafeError


def transaction(**changes):
    values = {
        "id": "t1",
        "amount": Decimal("35"),
        "currency": "HKD",
        "transaction_type": TransactionType.EXPENSE,
        "date": date(2026, 9, 19),
        "description": "Morning coffee",
        "journal_entry_id": "j1",
        "entry_kind": "expense",
        "category_id": "coffee",
        "source_account_id": "cash",
        "destination_account_id": None,
    }
    return Transaction(**(values | changes))


class Repository:
    def __init__(self, history=None):
        self.history = [transaction()] if history is None else history
        self.accounts = [
            {"id": "cash", "name": "Cash"},
            {"id": "card", "name": "HSBC Card"},
        ]
        self.categories = [
            {
                "id": "coffee",
                "name": "Coffee",
                "full_path": "Dining / Coffee",
                "type": "expense",
                "is_leaf": True,
                "is_budgetable": True,
            },
            {
                "id": "client",
                "name": "Client meals",
                "full_path": "Work / Client meals",
                "type": "expense",
                "is_leaf": True,
                "is_budgetable": True,
            },
            {"id": "parent", "name": "Dining", "type": "expense", "is_leaf": False},
            {
                "id": "internal",
                "name": "Adjustment",
                "type": "expense",
                "is_leaf": True,
                "is_budgetable": False,
            },
            {"id": "salary", "name": "Salary", "type": "income", "is_leaf": True},
        ]

    async def resolved_ledger_id(self):
        return "ledger-1"

    async def get_all(self, **kwargs):
        assert kwargs["limit"] == 1000
        return [
            tx
            for tx in self.history
            if tx.transaction_type.value == kwargs["transaction_type"]
        ]

    async def get_account_identities(self):
        return self.accounts

    async def get_categories(self):
        return self.categories


class Client:
    def __init__(self, **choices):
        self.choices = {
            "category": "coffee",
            "explicit_account": "unstated",
            "tag": "Daily Expenses",
            "history": "none",
        } | choices
        self.calls = []

    async def evaluate(self, **kwargs):
        self.calls.append(kwargs)
        return Evaluation.model_validate(
            {
                "model": kwargs["model"],
                "usage": {"input_tokens": 300, "output_tokens": 30},
                "answers": {
                    name: {
                        "type": "choice",
                        "choice": self.choices[name],
                        "confidence": 0.9,
                        "probabilities": {
                            key: 1.0 if key == self.choices[name] else 0.0
                            for key in question.criteria
                        },
                    }
                    for name, question in kwargs["questions"].items()
                },
            }
        )


def service(repo=None, client=None, **kwargs):
    return TransactionDefaultsSuggestionService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        repository=repo or Repository(),
        client=client or Client(),
        **kwargs,
    )


@pytest.mark.asyncio
async def test_independent_jev_choices_and_code_owned_habit():
    client = Client(category="client")
    result = await service(client=client).suggest(
        query="客户午餐", amount=None, transaction_type="expense"
    )
    assert result["top_categories"][0]["id"] == "client"
    assert result["top_accounts"][0]["id"] == "cash"
    assert result["top_accounts"][0]["score"] is None
    assert result["top_account_confidence"] == "low"
    assert result["match_count"] == 0
    assert result["suggested_tags"] == ["Daily Expenses"]
    assert result["match_basis"] == "jev_choice"
    assert len(result["source_revision"]) == 64
    assert len(client.calls) == 1
    call = client.calls[0]
    assert call["model"] == "jev-1.13.0"
    assert set(call["questions"]) == {"category", "explicit_account", "tag", "history"}
    assert set(call["questions"]["category"].criteria) == {
        "coffee",
        "client",
        "parent",
        "none",
    }
    assert "usage" not in str(call["state"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "choice,expected", [("card", "card"), ("ambiguous", None), ("unavailable", None)]
)
async def test_explicit_account_and_abstentions_override_habits(choice, expected):
    result = await service(client=Client(explicit_account=choice)).suggest(
        query="coffee", transaction_type="expense"
    )
    assert (result["top_accounts"][0]["id"] if result["top_accounts"] else None) == expected


@pytest.mark.asyncio
async def test_category_specific_habits_win_over_global_habits():
    repo = Repository(
        [
            transaction(id=f"t{i}", category_id="client", source_account_id="card")
            for i in range(10)
        ]
        + [transaction()]
    )
    result = await service(repo=repo).suggest(query="咖啡", transaction_type="expense")
    assert result["top_accounts"][0]["id"] == "cash"


@pytest.mark.asyncio
async def test_no_history_does_not_invent_an_account_or_title():
    client = Client()
    result = await service(repo=Repository([]), client=client).suggest(
        query="咖啡", transaction_type="expense"
    )
    assert result["top_accounts"] == []
    assert result["suggested_title"] is None
    assert "history" not in client.calls[0]["questions"]
    assert result["top_categories"][0]["id"] == "coffee"


@pytest.mark.asyncio
async def test_income_uses_receiving_account_and_never_expense_tags():
    repo = Repository(
        [
            transaction(
                transaction_type=TransactionType.INCOME,
                category_id="salary",
                source_account_id="cash",
                destination_account_id=None,
            )
        ]
    )
    client = Client(category="salary")
    result = await service(repo=repo, client=client).suggest(
        query="salary", transaction_type="income"
    )
    assert result["top_accounts"][0]["id"] == "cash"
    assert result["suggested_tags"] == []
    assert "tag" not in client.calls[0]["questions"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "category,title,match_count", [("coffee", "Morning coffee", 1), ("client", None, 0)]
)
async def test_title_is_copied_only_from_compatible_jev_selected_history(
    category, title, match_count
):
    result = await service(client=Client(category=category, history="h0")).suggest(
        query="咖啡", transaction_type="expense"
    )
    assert result["suggested_title"] == title
    assert result["match_count"] == match_count


@pytest.mark.asyncio
async def test_empty_candidates_and_transfer_do_not_call_provider():
    repo = Repository([])
    repo.categories = []
    repo.accounts = []
    client = Client()
    for type_ in ("income", "transfer"):
        result = await service(repo=repo, client=client).suggest(
            query="something", transaction_type=type_
        )
        assert result["confidence"] == "none"
    assert client.calls == []


@pytest.mark.asyncio
async def test_unknown_category_and_tag_stay_empty():
    result = await service(
        client=Client(category="none", tag="none", explicit_account="ambiguous")
    ).suggest(query="something", transaction_type="expense")
    assert result["top_categories"] == []
    assert result["suggested_tags"] == []
    assert result["confidence"] == "none"


@pytest.mark.asyncio
async def test_catalog_overflow_is_not_silently_truncated():
    repo = Repository([])
    repo.accounts = [{"id": str(i), "name": str(i)} for i in range(253)]
    client = Client()
    with pytest.raises(TypeSafeError, match="Too many"):
        await service(repo=repo, client=client).suggest(
            query="coffee", transaction_type="expense"
        )
    assert not client.calls


@pytest.mark.asyncio
async def test_provider_failure_is_not_replaced_by_rule_matches():
    client = Client()
    client.evaluate = AsyncMock(side_effect=TypeSafeError("provider unavailable"))
    with pytest.raises(TypeSafeError, match="unavailable"):
        await service(client=client).suggest(query="coffee", transaction_type="expense")


@pytest.mark.asyncio
async def test_timeout_and_cancellation_stop_the_request():
    entered = asyncio.Event()
    cancelled = asyncio.Event()

    async def evaluate(**_kwargs):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    client = Client()
    client.evaluate = evaluate
    with pytest.raises(TypeSafeError, match="timed out"):
        await service(client=client, model_timeout_seconds=0.01).suggest(
            query="coffee", transaction_type="expense"
        )
    assert cancelled.is_set()
    entered.clear()
    cancelled.clear()
    task = asyncio.create_task(
        service(client=client).suggest(query="coffee", transaction_type="expense")
    )
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_uncertain_unstated_account_does_not_trigger_habit():
    client = Client()
    evaluate = client.evaluate

    async def uncertain(**kwargs):
        result = await evaluate(**kwargs)
        answer = result.answers["explicit_account"]
        answer.probabilities.update(unstated=0.53, unavailable=0.46, card=0.01)
        answer.confidence = 0.42
        return result

    client.evaluate = uncertain
    result = await service(client=client).suggest(
        query="用没登记的XYZ银行买咖啡", transaction_type="expense"
    )
    assert result["top_accounts"] == []
    assert result["top_categories"][0]["id"] == "coffee"


@pytest.mark.asyncio
async def test_parent_category_can_be_suggested():
    result = await service(client=Client(category="parent")).suggest(
        query="Dining", amount=None, transaction_type="expense"
    )
    assert result["top_categories"][0]["id"] == "parent"
