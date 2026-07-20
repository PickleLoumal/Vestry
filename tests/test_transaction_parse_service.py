from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.application.services import transaction_parse as transaction_parse_module
from vestry.application.services.transaction_parse import TransactionParseService


def _stub_repository(monkeypatch: pytest.MonkeyPatch):
    repository = SimpleNamespace(
        get_all_accounts=AsyncMock(return_value=[]),
        get_categories=AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(
        transaction_parse_module,
        "LedgerTransactionRepository",
        lambda: repository,
    )
    return repository


@pytest.mark.asyncio
async def test_parse_closes_slot_owned_llm_after_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_repository(monkeypatch)
    llm = SimpleNamespace(
        chat=AsyncMock(
            return_value=(
                '{"type":"expense","amount":80,"description":"Lunch",'
                '"date":"2026-07-20","category_id":null,'
                '"source_account_hint":null,"destination_account_hint":null}'
            )
        ),
        close=AsyncMock(),
    )
    monkeypatch.setattr(
        transaction_parse_module,
        "open_llm",
        lambda _slot: (llm, SimpleNamespace(model="glm-test")),
    )

    result = await TransactionParseService().parse("Lunch 80")

    assert result["amount"] == 80
    llm.close.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_parse_closes_slot_owned_llm_when_repository_load_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = _stub_repository(monkeypatch)
    repository.get_all_accounts.side_effect = RuntimeError("ledger unavailable")
    llm = SimpleNamespace(chat=AsyncMock(), close=AsyncMock())
    monkeypatch.setattr(
        transaction_parse_module,
        "open_llm",
        lambda _slot: (llm, SimpleNamespace(model="glm-test")),
    )

    with pytest.raises(RuntimeError, match="ledger unavailable"):
        await TransactionParseService().parse("Lunch 80")

    llm.close.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_parse_leaves_injected_llm_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_repository(monkeypatch)
    llm = SimpleNamespace(
        chat=AsyncMock(return_value="{}"),
        close=AsyncMock(),
    )
    monkeypatch.setattr(
        transaction_parse_module,
        "resolve_binding",
        lambda _slot: SimpleNamespace(model="injected-test"),
    )

    await TransactionParseService(llm=llm).parse("Lunch 80")

    llm.close.assert_not_awaited()
