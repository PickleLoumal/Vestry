from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from vestry.domain.entities.transaction import Transaction, TransactionType


def _make_tx(
    *,
    tid: str,
    amount: str | Decimal,
    description: str,
    source_account: str | None = "AccA",
    category: str | None = "CatA",
    ledger_id: str | None = "L1",
    tags: list[str] | None = None,
) -> Transaction:
    return Transaction(
        id=tid,
        amount=Decimal(str(amount)),
        currency="HKD",
        transaction_type=TransactionType.EXPENSE,
        date=date(2026, 1, 1),
        description=description,
        source_account=source_account,
        category=category,
        ledger_id=ledger_id,
        tags=list(tags or []),
    )


def _patch_tx_repo(
    monkeypatch: pytest.MonkeyPatch,
    habit_mod: object,
    txs: list[Transaction],
) -> None:
    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs

    async def fake_ledgers(_self: object):
        return [{"id": "L1", "name": "Primary"}]

    monkeypatch.setattr(habit_mod.LedgerTransactionRepository, "get_all", fake_get_all)
    monkeypatch.setattr(
        habit_mod.LedgerTransactionRepository,
        "get_all_ledgers",
        fake_ledgers,
    )


@pytest.mark.asyncio
async def test_habit_amount_field_narrows(monkeypatch: pytest.MonkeyPatch) -> None:
    from vestry.application.services import habit as habit_mod

    txs = [
        _make_tx(
            tid="1",
            amount="35",
            description="午餐",
            source_account="Cash",
            category="Meals",
        ),
        _make_tx(
            tid="2",
            amount="120",
            description="午餐聚餐",
            source_account="Card",
            category="Social",
        ),
    ]
    _patch_tx_repo(monkeypatch, habit_mod, txs)

    out = await habit_mod.HabitService().get_defaults(
        "午餐",
        ledger_id="L1",
        amount=Decimal("120"),
    )
    assert out.account_name == "Card"
    assert out.category_name == "Social"


@pytest.mark.asyncio
async def test_habit_desc_numeric_token(monkeypatch: pytest.MonkeyPatch) -> None:
    from vestry.application.services import habit as habit_mod

    txs = [
        _make_tx(
            tid="1",
            amount="40",
            description="咖啡 35 特价",
            source_account="A1",
            category="C1",
        ),
        _make_tx(
            tid="2",
            amount="40",
            description="咖啡 88 套餐",
            source_account="A2",
            category="C2",
        ),
    ]
    _patch_tx_repo(monkeypatch, habit_mod, txs)

    out = await habit_mod.HabitService().get_defaults("咖啡 35", ledger_id="L1")
    assert out.account_name == "A1"
    assert out.category_name == "C1"


@pytest.mark.asyncio
async def test_habit_tags_narrow(monkeypatch: pytest.MonkeyPatch) -> None:
    from vestry.application.services import habit as habit_mod

    txs = [
        _make_tx(
            tid="1",
            amount="10",
            description="打车",
            source_account="Cash",
            category="Travel",
            tags=["business"],
        ),
        _make_tx(
            tid="2",
            amount="10",
            description="打车回家",
            source_account="Card",
            category="Personal",
            tags=["personal"],
        ),
    ]
    _patch_tx_repo(monkeypatch, habit_mod, txs)

    out = await habit_mod.HabitService().get_defaults(
        "打车",
        ledger_id="L1",
        tags=["Business"],
    )
    assert out.account_name == "Cash"
    assert out.category_name == "Travel"
    assert "business" in {t.lower() for t in out.tags}


@pytest.mark.asyncio
async def test_habit_tag_suggestions_frequency(monkeypatch: pytest.MonkeyPatch) -> None:
    from vestry.application.services import habit as habit_mod

    txs = [
        _make_tx(
            tid="1",
            amount="20",
            description="早餐面包",
            source_account="Cash",
            category="Food",
            tags=["meal"],
        ),
        _make_tx(
            tid="2",
            amount="25",
            description="早餐牛奶",
            source_account="Cash",
            category="Food",
            tags=["meal", "dairy"],
        ),
    ]
    _patch_tx_repo(monkeypatch, habit_mod, txs)

    out = await habit_mod.HabitService().get_defaults("早餐", ledger_id="L1")
    assert out.tags
    assert out.tags[0].lower() == "meal"
    assert any(t.lower() == "dairy" for t in out.tags)


@pytest.mark.asyncio
async def test_habit_no_desc_amount_tags(monkeypatch: pytest.MonkeyPatch) -> None:
    from vestry.application.services import habit as habit_mod

    txs = [
        _make_tx(
            tid="1",
            amount="99",
            description="x",
            source_account="S1",
            category="K1",
            tags=["sub"],
        ),
        _make_tx(
            tid="2",
            amount="99",
            description="y",
            source_account="S2",
            category="K2",
            tags=["other"],
        ),
    ]
    _patch_tx_repo(monkeypatch, habit_mod, txs)

    out = await habit_mod.HabitService().get_defaults(
        "",
        ledger_id="L1",
        amount="99",
        tags=["sub"],
    )
    assert out.account_name == "S1"
    assert out.category_name == "K1"
