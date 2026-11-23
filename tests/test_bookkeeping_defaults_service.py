"""Tests for ``BookkeepingDefaultsService`` (chat bookkeeping suggestions)."""
from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
    construction_only_proposal_service,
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
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='记账:晚餓58麦当劳', amount=58, transaction_type='expense', as_of=date(2026, 3, 31))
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
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='午餐106.9', amount=106.9, transaction_type='expense', as_of=date(2026, 3, 31))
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
    result = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='Linear subscription', amount=Decimal('80'), transaction_type='expense', as_of=date(2026, 3, 31))
    assert result['suggested_tags'] == ['Fixed Expenses']
    assert 'personal' not in result['suggested_tags']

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
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='午餐', amount=Decimal('150.40'), transaction_type='expense', as_of=date(2026, 3, 31))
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
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='早餐麦当劳', amount=Decimal('999.00'), transaction_type='expense', as_of=date(2026, 3, 31))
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
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='午餐', amount=Decimal('150.40'), transaction_type='expense', as_of=date(2026, 3, 31))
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
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='四月工资', amount=Decimal('50000.00'), transaction_type='income', as_of=date(2026, 3, 31))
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
    out = await BookkeepingDefaultsService(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER).suggest(query='代写定金200', amount=200, transaction_type='expense', as_of=date(2026, 3, 31))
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
    from vestry.application.services.bookkeeping_defaults import BookkeepingDefaultsService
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
    assert 'confidence' in relation.columns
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
    from vestry.application.services.vql import build_domain_engine
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        await build_domain_engine(None).execute({'queries': [{'name': 'defaults', 'domain': 'transaction', 'view': 'defaults', 'parameters': {'query': '', 'as_of': '2026-03-31'}}]})


@pytest.mark.asyncio
async def test_expanding_income_history_scores_each_row_once_and_skips_transfer_history(monkeypatch):
    from collections import Counter
    from unittest.mock import AsyncMock
    from vestry.application.services import bookkeeping_defaults as defaults

    income = [
        _tx(
            tid=str(i),
            description="现金收入" if i == 200 else "工资",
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
    score = defaults._score_transaction
    counts = Counter()

    def counted(tx, **kwargs):
        counts[tx.id] += 1
        return score(tx, **kwargs)

    monkeypatch.setattr(defaults, "_score_transaction", counted)
    service = defaults.BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    day = date(2026, 3, 31)
    result = await service.suggest(
        query="现金收入", transaction_type="income", as_of=day
    )
    assert result["matched_transaction_ids"] == ["200"]
    assert result["candidate_source"] == "expanded_history"
    assert counts == {tx.id: 1 for tx in income}
    assert result["suggested_tags"] == []
    result = await service.suggest(query="转账", transaction_type="transfer", as_of=day)
    assert result["match_count"] == 0 and result["candidate_source"] == "none"
    read.assert_awaited_once_with(
        limit=1000, max_pages=1, as_of=day, transaction_type="income"
    )
