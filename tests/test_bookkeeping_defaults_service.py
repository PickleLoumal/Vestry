"""Tests for ``BookkeepingDefaultsService`` (chat bookkeeping suggestions)."""
from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
)
from vestry.application.services.bookkeeping_defaults_contract import (
    validate_bookkeeping_defaults_result,
)
from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.ledger.repositories.transaction import LedgerTransactionRepository


@pytest.fixture(autouse=True)
def _canonical_ledger_scope(monkeypatch: pytest.MonkeyPatch) -> None:

    async def resolved_ledger_id(_self: object) -> str:
        return '11111111-1111-1111-1111-111111111111'
    monkeypatch.setattr(LedgerTransactionRepository, 'resolved_ledger_id', resolved_ledger_id)

def _tx(*, tid: str, description: str, amount: str, source_id: str, source_name: str, category_id: str, category_path: str, category_name: str='Dining', transaction_type: TransactionType=TransactionType.EXPENSE, tags: list[str] | None=None) -> Transaction:
    return Transaction(id=tid, amount=Decimal(amount), currency='HKD', transaction_type=transaction_type, date=date(2026, 3, 1), description=description, journal_entry_id=f'journal-{tid}', entry_kind=transaction_type.value, source_account_id=source_id, source_account=source_name, category_id=category_id, category_path=category_path, category_name=category_name, tags=list(tags or []), created_at=datetime(2026, 3, 1, 12, 0, tzinfo=UTC))

@pytest.mark.asyncio
async def test_suggest_prefers_hsbc_for_mcdonalds_and_amount(monkeypatch: pytest.MonkeyPatch) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )
    hsbc_id = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
    cat_id = 'bbbbbbbb-cccc-dddd-eeee-ffffffffffff'
    txs = [_tx(tid='1', description='晚餐麦当劳', amount='58', source_id=hsbc_id, source_name='汇丰One(3197)', category_id=cat_id, category_path='餐饮 / 外出就餐'), _tx(tid='2', description='麦当劳早餐35', amount='35', source_id=hsbc_id, source_name='汇丰One(3197)', category_id=cat_id, category_path='餐饮 / 外出就餐'), _tx(tid='3', description='现金咖啡40', amount='40', source_id='cccccccc-dddd-eeee-ffff-000000000001', source_name='现金', category_id=cat_id, category_path='餐饮 / 外出就餐')]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs
    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, 'get_all', fake_get_all)
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='记账:晚餓58麦当劳', amount=58, currency='HKD', transaction_type='expense', as_of=date(2026, 3, 31))
    validate_bookkeeping_defaults_result(out)
    assert set(out['matched_transaction_ids']) >= {item['transaction_id'] for item in out['recent_matches']}
    assert out['top_accounts']
    assert out['top_accounts'][0]['id'] == hsbc_id
    assert out['top_accounts'][0]['name'] == '汇丰One(3197)'
    assert out['top_categories']
    assert out['top_categories'][0]['id'] == cat_id
    assert out['match_count'] >= 1
    assert 'summary' in out and 'Ledger habit:' in out['summary']

@pytest.mark.asyncio
async def test_suggest_does_not_infer_a_category_from_amount_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )
    hsbc_id = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
    cat_id = 'bbbbbbbb-cccc-dddd-eeee-ffffffffffff'
    txs = [_tx(tid='1', description='吃饭', amount='106.90', source_id=hsbc_id, source_name='汇丰One(3197)', category_id=cat_id, category_path='餐饮', category_name='餐饮'), _tx(tid='2', description='今天早餐', amount='71.30', source_id=hsbc_id, source_name='汇丰One(3197)', category_id=cat_id, category_path='餐饮', category_name='餐饮')]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs
    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, 'get_all', fake_get_all)
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='午餐106.9', amount=106.9, currency='HKD', transaction_type='expense', as_of=date(2026, 3, 31))
    assert out['top_accounts'] == []
    assert out['top_categories'] == []
    assert out['match_count'] == 0

@pytest.mark.asyncio
async def test_suggested_tags_include_only_canonical_business_tags(monkeypatch: pytest.MonkeyPatch) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )
    txs = [_tx(tid='subscription-1', description='Linear subscription', amount='80', source_id='account-1', source_name='Visa Gold', category_id='category-1', category_path='App subscriptions / Productivity', tags=['Fixed Expenses', 'personal'])]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs
    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, 'get_all', fake_get_all)
    result = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='Linear subscription', amount=Decimal('80'), currency='HKD', transaction_type='expense', as_of=date(2026, 3, 31))
    assert result['suggested_tags'] == ['Fixed Expenses']
    assert 'personal' not in result['suggested_tags']

@pytest.mark.asyncio
async def test_matching_history_keeps_each_recorded_budget_tag(monkeypatch):
    from vestry.application.services.bookkeeping_defaults import BookkeepingDefaultsService

    recorded = {"visit-a": "Daily Expenses", "visit-b": "Unexpected Expenses", "visit-c": None}
    visits = [_tx(tid=key, description="皮肤医生", amount="80", source_id="card",
                  source_name="Card", category_id="medical", category_path="身体 / 医疗服务",
                  tags=[tag] if tag else []) for key, tag in recorded.items()]

    async def history(*args, **kwargs):
        return visits

    monkeypatch.setattr(LedgerTransactionRepository, "get_all", history)
    result = await BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).suggest(query="皮肤医生", transaction_type="expense", as_of=date(2026, 3, 31))
    assert {row["transaction_id"]: row.get("budget_tag") for row in result["recent_matches"]} == recorded

@pytest.mark.asyncio
async def test_suggest_matches_short_chinese_lifestyle_description_without_same_amount(monkeypatch: pytest.MonkeyPatch) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )
    hsbc_id = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
    dining_id = 'bbbbbbbb-cccc-dddd-eeee-ffffffffffff'
    shopping_id = 'cccccccc-dddd-eeee-ffff-000000000001'
    txs = [_tx(tid='1', description='午餐', amount='96.70', source_id=hsbc_id, source_name='汇丰One(3197)', category_id=dining_id, category_path='餐饮', category_name='餐饮'), _tx(tid='2', description='晚餐芥末卡邦尼意粉 芝麻烤鸡翅', amount='112.50', source_id=hsbc_id, source_name='汇丰One(3197)', category_id=dining_id, category_path='餐饮', category_name='餐饮'), _tx(tid='3', description='无印良品家居香薰', amount='129.00', source_id=hsbc_id, source_name='汇丰One(3197)', category_id=shopping_id, category_path='购物 / 生活', category_name='生活')]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs
    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, 'get_all', fake_get_all)
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='午餐', amount=Decimal('150.40'), currency='HKD', transaction_type='expense', as_of=date(2026, 3, 31))
    assert out['match_basis'] == 'text_similarity'
    assert out['top_accounts'][0]['id'] == hsbc_id
    assert out['top_categories'][0]['id'] == dining_id
    assert out['confidence'] in {'medium', 'high'}
    assert out['top_account_confidence'] in {'medium', 'high'}
    assert out['top_category_confidence'] in {'medium', 'high'}
    assert out['overall_score'] is not None
    assert '午餐' in out['matched_terms']

@pytest.mark.asyncio
async def test_suggest_amount_only_boost_does_not_block_text_match(monkeypatch: pytest.MonkeyPatch) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )
    hsbc_id = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
    dining_id = 'bbbbbbbb-cccc-dddd-eeee-ffffffffffff'
    txs = [_tx(tid='1', description='早餐麦当劳', amount='61.00', source_id=hsbc_id, source_name='汇丰One(3197)', category_id=dining_id, category_path='餐饮', category_name='餐饮')]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs
    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, 'get_all', fake_get_all)
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='早餐麦当劳', amount=Decimal('999.00'), currency='HKD', transaction_type='expense', as_of=date(2026, 3, 31))
    assert out['match_basis'] == 'text_similarity'
    assert out['top_accounts'][0]['id'] == hsbc_id
    assert out['top_categories'][0]['id'] == dining_id
    assert out['top_category_confidence'] in {'medium', 'high'}

@pytest.mark.asyncio
async def test_suggest_keeps_overall_low_when_account_evidence_is_split(monkeypatch: pytest.MonkeyPatch) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )
    dining_id = 'bbbbbbbb-cccc-dddd-eeee-ffffffffffff'
    txs = [_tx(tid='1', description='午餐披萨', amount='100.00', source_id='aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee', source_name='汇丰One(3197)', category_id=dining_id, category_path='餐饮', category_name='餐饮'), _tx(tid='2', description='午餐意面', amount='110.00', source_id='cccccccc-dddd-eeee-ffff-000000000001', source_name='现金', category_id=dining_id, category_path='餐饮', category_name='餐饮')]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs
    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, 'get_all', fake_get_all)
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='午餐', amount=Decimal('150.40'), currency='HKD', transaction_type='expense', as_of=date(2026, 3, 31))
    assert out['top_categories'][0]['id'] == dining_id
    assert out['top_category_confidence'] in {'medium', 'high'}
    assert out['top_account_confidence'] == 'low'
    assert out['confidence'] == 'low'

@pytest.mark.asyncio
async def test_suggest_applies_new_matcher_to_income_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )
    account_id = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
    income_id = 'bbbbbbbb-cccc-dddd-eeee-ffffffffffff'
    txs = [_tx(tid='1', description='三月工资', amount='50000.00', source_id=account_id, source_name='汇丰One(3197)', category_id=income_id, category_path='工资', category_name='工资', transaction_type=TransactionType.INCOME)]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs
    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, 'get_all', fake_get_all)
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='四月工资', amount=Decimal('50000.00'), currency='HKD', transaction_type='income', as_of=date(2026, 3, 31))
    assert out['match_basis'] == 'text_similarity'
    assert out['top_accounts'][0]['id'] == account_id
    assert out['top_categories'][0]['id'] == income_id
    assert out['confidence'] in {'medium', 'high'}

@pytest.mark.asyncio
async def test_suggest_does_not_replace_description_with_same_amount_history(monkeypatch: pytest.MonkeyPatch) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )
    hsbc_id = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
    transport_id = 'bbbbbbbb-cccc-dddd-eeee-ffffffffffff'
    txs = [_tx(tid='1', description='购物', amount='200', source_id=hsbc_id, source_name='汇丰One(3197)', category_id=transport_id, category_path='交通', category_name='交通'), _tx(tid='2', description='生活用品', amount='200', source_id=hsbc_id, source_name='汇丰One(3197)', category_id=transport_id, category_path='交通', category_name='交通')]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs
    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, 'get_all', fake_get_all)
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='代写定金200', amount=200, currency='HKD', transaction_type='expense', as_of=date(2026, 3, 31))
    assert out['top_accounts'] == []
    assert out['top_categories'] == []
    assert out['match_basis'] == 'none'

@pytest.mark.asyncio
async def test_suggest_empty_when_no_keyword_signal(monkeypatch: pytest.MonkeyPatch) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return []
    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, 'get_all', fake_get_all)
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='   ', as_of=date(2026, 3, 31))
    assert out['confidence'] == 'none'
    assert out['match_count'] == 0

@pytest.mark.asyncio
async def test_bookkeeping_defaults_native_relation(monkeypatch):
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )
    from vestry.application.services.vql import build_catalog
    async def suggest(_self, **kwargs):
        assert kwargs['query'] == 'coffee'
        assert kwargs['as_of'] == date(2026, 3, 31)
        return {'ledger_id': 'L1', 'as_of': '2026-03-31', 'summary': 'Ledger habit: coffee', 'confidence': 'high'}
    monkeypatch.setattr(BookkeepingDefaultsService, 'suggest', suggest)
    relation = build_catalog(None).resolve('transaction', 'defaults')
    result = await relation.execute(relation.parameters.model_validate({'query': 'coffee', 'as_of': '2026-03-31'}))
    assert result['summary'] == 'Ledger habit: coffee'
    assert result['query_scope']['ledger_id'] == 'L1'
    assert result['query_scope']['as_of'] == '2026-03-31'


def test_bookkeeping_defaults_preserve_confidence_and_matching_basis():
    from vestry.application.services.vql import build_catalog
    relation = build_catalog(None).resolve('transaction', 'defaults')
    assert {'top_category_confidence', 'tag_confidence', 'top_account_confidence'} <= relation.columns.keys()
    assert {'confidence', 'overall_score', 'summary'}.isdisjoint(relation.columns)
    assert 'match_basis' in relation.columns
    assert relation.extractors


def test_suggest_line_item_title_from_noisier_query() -> None:
    from vestry.application.services.bookkeeping_defaults import (
        _suggest_line_item_title,
    )
    title, confidence = _suggest_line_item_title('today morning coffee 48', [{'description': 'Morning coffee', 'score': 0.9}])
    assert title == 'Morning coffee'
    assert confidence == 'medium'
    same_title, same_confidence = _suggest_line_item_title('Morning coffee', [{'description': 'Morning coffee', 'score': 0.9}])
    assert same_title is None
    assert same_confidence == 'none'

@pytest.mark.asyncio
async def test_defaults_reject_invalid_query_before_read():
    from pydantic import ValidationError

    from vestry.application.services.vql import build_domain_engine
    with pytest.raises(ValidationError):
        await build_domain_engine(None).execute({'queries': [{'name': 'defaults', 'domain': 'transaction', 'view': 'defaults', 'parameters': {'query': '', 'as_of': '2026-03-31'}}]})


@pytest.mark.asyncio
async def test_expansion_scores_distinct_descriptions_once_and_skips_transfer_history(
    monkeypatch,
):
    from collections import Counter
    from unittest.mock import AsyncMock

    from vestry.application.services import bookkeeping_defaults as defaults

    income = [
        _tx(
            tid=str(i),
            description="现金收入" if i == 200 else ("工资" if i % 2 else "  工资！"),
            amount="15",
            source_id="eur-cash",
            source_name="欧元现金",
            category_id="income",
            category_path="收入",
            transaction_type=TransactionType.INCOME,
            tags=["Daily Expenses"],
        )
        for i in range(201)
    ]
    read = AsyncMock(return_value=income)
    monkeypatch.setattr(LedgerTransactionRepository, "get_all", read)
    score = defaults.text_similarity
    counts = Counter()

    def counted(query, candidate):
        counts[candidate.text] += 1
        return score(query, candidate)

    monkeypatch.setattr(defaults, "text_similarity", counted)
    service = defaults.BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    day = date(2026, 3, 31)
    result = await service.suggest(
        query="现金收入", transaction_type="income", as_of=day
    )
    assert result["matched_transaction_ids"] == ["200"]
    assert result["candidate_source"] == "expanded_history"
    assert counts == {"现金收入": 1, "工资": 1}
    assert result["suggested_tags"] == []
    result = await service.suggest(query="转账", transaction_type="transfer", as_of=day)
    assert result["match_count"] == 0 and result["candidate_source"] == "none"
    read.assert_awaited_once_with(
        limit=1000, max_pages=1, as_of=day, transaction_type="income", include_fx=False
    )


@pytest.mark.asyncio
async def test_weighted_tag_choice_and_category_rank_use_the_published_scores(
    monkeypatch,
):
    from unittest.mock import AsyncMock

    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )

    query = "Kiona hamburger dinner restaurant"

    def transaction(index, description, category, tag, amount):
        return _tx(
            tid=str(index),
            description=description,
            amount=amount,
            category_id=category,
            category_path=category,
            tags=[tag],
            source_id="card",
            source_name="card",
        )

    # The most frequent tag differs from the one supported by the most weight.
    recent = [
        transaction(i, query, "dining", "Daily Expenses", "49") for i in range(11)
    ]
    older = [
        transaction(
            20 + i,
            "Kiona taxi across HK island",
            "transport",
            "Unexpected Expenses",
            "200",
        )
        for i in range(12)
    ]
    read = AsyncMock(return_value=recent + older)
    monkeypatch.setattr(LedgerTransactionRepository, "get_all", read)
    service = BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    args = dict(
        query=query,
        amount=49,
        currency="HKD",
        transaction_type="expense",
        as_of=date(2026, 3, 31),
    )
    result = await service.suggest(**args)
    assert result["suggested_tags"] == ["Daily Expenses", "Unexpected Expenses"]
    assert result["tag_confidence"] == "medium"

    # Many weak matches can outweigh one exact one. The displayed scores identify
    # the same winning category as the ranking even in this case.
    read.return_value = recent[:1] + older[:4]
    result = await service.suggest(**args)
    winner, runner_up = result["top_categories"]
    assert winner["id"] == "transport" and runner_up["id"] == "dining"
    assert winner["score"] > runner_up["score"]


@pytest.mark.asyncio
async def test_distinct_descriptions_share_only_matching_history_scope(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    from vestry.application.services import bookkeeping_defaults as defaults
    from vestry.query_session import (
        QuerySession,
        query_session_scope,
        read_version_scope,
    )

    read = AsyncMock(return_value=[])
    revision = Mock(wraps=defaults.transaction_source_revision)
    monkeypatch.setattr(LedgerTransactionRepository, "get_all", read)
    monkeypatch.setattr(defaults, "transaction_source_revision", revision)
    service = defaults.BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    day = date(2026, 3, 31)
    with query_session_scope(QuerySession(), "actor-ledger"):
        with read_version_scope(1):
            for description in ("yogurt", "hamburger", "cream puff"):
                await service.suggest(
                    query=description, transaction_type="expense", as_of=day
                )
            assert read.await_count == revision.call_count == 1
            await service.suggest(query="pay", transaction_type="income", as_of=day)
            await service.suggest(
                query="yogurt", transaction_type="expense", as_of=date(2026, 3, 30)
            )
        with read_version_scope(2):
            await service.suggest(query="yogurt", transaction_type="expense", as_of=day)
    assert read.await_count == revision.call_count == 4


@pytest.mark.asyncio
async def test_category_profile_fallback_keeps_its_supporting_frontier(monkeypatch):
    from unittest.mock import AsyncMock

    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )

    # Individual weak terms fail the lexical threshold. They occur together in
    # the vocabulary of one category, whose exact contributors remain auditable.
    rows = [
        _tx(
            tid=str(i),
            description=description,
            amount="4",
            source_id="card",
            source_name="card",
            category_id="meals",
            category_path="Meals",
        )
        for i, description in enumerate(
            ("ab xxxxxxxxxx", "cd yyyyyyyyyy", "ef zzzzzzzzzz", "gh wwwwwwwwww")
        )
    ]
    read = AsyncMock(return_value=rows)
    monkeypatch.setattr(LedgerTransactionRepository, "get_all", read)
    result = await BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).suggest(query="ab cd ef gh", transaction_type="expense", as_of=date(2026, 3, 31))
    validate_bookkeeping_defaults_result(result)
    assert result["candidate_source"] == result["match_basis"] == "category_profile"
    assert result["recent_matches"] == []
    assert result["match_count"] == result["top_categories"][0]["count"] == len(rows)
    assert result["matched_transaction_ids"] == [row.id for row in rows]
    assert result["top_categories"][0]["id"] == "meals"
    assert not result["top_accounts"] and not result["suggested_tags"]


@pytest.mark.asyncio
async def test_matching_amounts_require_a_shared_currency(monkeypatch):
    from dataclasses import replace
    from unittest.mock import AsyncMock

    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )

    hkd = _tx(
        tid="local",
        description="Lunch",
        amount="49",
        source_id="hk",
        source_name="HK",
        category_id="meal",
        category_path="Meals",
    )
    usd = replace(hkd, id="foreign", currency="USD", source_account_id="us")
    monkeypatch.setattr(
        LedgerTransactionRepository, "get_all", AsyncMock(return_value=[hkd, usd])
    )
    service = BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    args = dict(amount=49, transaction_type="expense", as_of=date(2026, 3, 31))
    no_currency = await service.suggest(query="49", **args)
    assert no_currency["match_basis"] == "none"
    one_currency = await service.suggest(currency="USD", **args)
    assert one_currency["match_basis"] == "amount_only"
    assert one_currency["matched_transaction_ids"] == ["foreign"]
    # A numeric merchant description is still a name even when a same-valued
    # transaction amount was supplied separately.
    numbered_merchant = await service.suggest(query="49", currency="USD", **args)
    assert numbered_merchant["match_count"] == 0
    lexical = await service.suggest(query="lunch", currency="USD", **args)
    assert lexical["matched_transaction_ids"] == ["foreign", "local"]


@pytest.mark.asyncio
async def test_numeric_merchants_and_price_noise_keep_distinct_category_evidence(
    monkeypatch,
):
    from unittest.mock import AsyncMock

    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )

    def row(tid, title, category):
        return _tx(
            tid=tid,
            description=title,
            amount="49",
            source_id="card",
            source_name="Card",
            category_id=category,
            category_path=category,
        )

    rows = [
        row("store", "７１１ 旺角店", "food"),
        row("substring", "17119", "other"),
        row("decimal", "711.00 HKD", "transfer"),
        row("coffee", "咖啡 49", "dining"),
        row("fare", "车票 49", "transit"),
    ]
    monkeypatch.setattr(
        LedgerTransactionRepository, "get_all", AsyncMock(return_value=rows)
    )
    service = BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    args = dict(
        as_of=date(2026, 3, 31), transaction_type="expense", currency="HKD", amount=49
    )
    merchant = await service.suggest(query="711", **args)
    assert merchant["matched_transaction_ids"] == ["store"]
    assert merchant["top_categories"][0]["id"] == "food"
    purchase = await service.suggest(query="咖啡 49", **args)
    assert purchase["matched_transaction_ids"] == ["coffee"]
    assert purchase["top_categories"][0]["id"] == "dining"


def test_lexical_similarity_keeps_numeric_names_models_and_exact_identifiers_distinct():
    from vestry.vql.text_match import TextFeatures, normalize_literal, text_similarity

    def compare(left, right):
        return text_similarity(
            TextFeatures.from_text(left), TextFeatures.from_text(right)
        )

    assert compare("７１１", "711").score == 1
    assert compare("711", "711买酸奶").is_match
    for different in ("17119", "711.00 HKD", "712"):
        assert not compare("711", different).is_match
    assert (
        compare("iPhone 14", "iPhone 14").score
        > compare("iPhone 14", "iPhone 15").score
    )
    assert not compare("2026-12-02", "2026-12-03").is_match
    assert not compare("4321", "14321").is_match
    assert not compare("咖啡 49", "车票 49").is_match
    assert compare("Coffeee 49", "Coffee 49").is_match
    # Two distinct references can resemble one another lexically. Exact account
    # and source predicates compare the identifiers themselves.
    assert normalize_literal("receipt-743") != normalize_literal("receipt-744")
    assert compare("receipt-743", "receipt-744").is_match
