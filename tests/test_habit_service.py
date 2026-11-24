"""Habit presentation Adapter tests over the canonical bookkeeping matcher."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.habit import HabitService


@pytest.mark.asyncio
async def test_habit_adapter_projects_canonical_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    async def suggest(_self: object, **kwargs: object) -> dict[str, object]:
        captured.update(kwargs)
        return {
            "ledger_id": "11111111-1111-1111-1111-111111111111",
            "top_accounts": [{"id": "account-1", "name": "HSBC One"}],
            "top_categories": [
                {
                    "id": "category-1",
                    "name": "Dining",
                    "path": "Living / Dining",
                }
            ],
            "suggested_tags": ["Daily"],
        }

    async def get_ledger(_self: object, _ledger_id: str) -> dict[str, object]:
        return {
            "id": "11111111-1111-1111-1111-111111111111",
            "name": "Primary Ledger",
        }

    monkeypatch.setattr(
        "vestry.application.services.habit.BookkeepingDefaultsService.suggest",
        suggest,
    )
    monkeypatch.setattr(
        "vestry.application.services.habit.LedgerRepository.get_ledger",
        get_ledger,
    )

    as_of = date(2026, 3, 31)
    result = await HabitService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).get_defaults(
        "McDonald's 58",
        ledger_id="11111111-1111-1111-1111-111111111111",
        amount=Decimal("58"),
        tags=["Daily"],
        as_of=as_of,
    )

    assert captured == {
        "query": "McDonald's 58",
        "amount": Decimal("58"),
        "tags": ["Daily"],
        "ledger_id": "11111111-1111-1111-1111-111111111111",
        "as_of": as_of,
    }
    assert result.ledger_name == "Primary Ledger"
    assert result.account_name == "HSBC One"
    assert result.category_name == "Living / Dining"
    assert result.tags == ["Daily"]


@pytest.mark.asyncio
async def test_habit_adapter_preserves_empty_canonical_suggestion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def suggest(_self: object, **_kwargs: object) -> dict[str, object]:
        return {
            "ledger_id": "11111111-1111-1111-1111-111111111111",
            "top_accounts": [],
            "top_categories": [],
            "suggested_tags": [],
        }

    async def get_ledger(_self: object, _ledger_id: str) -> None:
        return None

    monkeypatch.setattr(
        "vestry.application.services.habit.BookkeepingDefaultsService.suggest",
        suggest,
    )
    monkeypatch.setattr(
        "vestry.application.services.habit.LedgerRepository.get_ledger",
        get_ledger,
    )

    result = await HabitService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).get_defaults("", as_of=date(2026, 3, 31))

    assert result.ledger_name is None
    assert result.account_name is None
    assert result.category_name is None
    assert result.tags == []
