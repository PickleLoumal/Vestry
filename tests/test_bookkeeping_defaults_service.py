"""Tests for ``BookkeepingDefaultsService`` (chat bookkeeping suggestions)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
    construction_only_proposal_service,
)
from vestry.application.services.bookkeeping_defaults_contract import (
    validate_bookkeeping_defaults_materialized_result,
    validate_bookkeeping_defaults_result,
)
from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.ledger.repositories.transaction import LedgerTransactionRepository


@pytest.fixture(autouse=True)
def _canonical_ledger_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    async def resolved_ledger_id(_self: object) -> str:
        return "11111111-1111-1111-1111-111111111111"

    monkeypatch.setattr(
        LedgerTransactionRepository,
        "resolved_ledger_id",
        resolved_ledger_id,
    )


def _tx(
    *,
    tid: str,
    description: str,
    amount: str,
    source_id: str,
    source_name: str,
    category_id: str,
    category_path: str,
    category_name: str = "Dining",
    transaction_type: TransactionType = TransactionType.EXPENSE,
    tags: list[str] | None = None,
) -> Transaction:
    return Transaction(
        id=tid,
        amount=Decimal(amount),
        currency="HKD",
        transaction_type=transaction_type,
        date=date(2026, 3, 1),
        description=description,
        journal_entry_id=f"journal-{tid}",
        entry_kind=transaction_type.value,
        source_account_id=source_id,
        source_account=source_name,
        category_id=category_id,
        category_path=category_path,
        category_name=category_name,
        tags=list(tags or []),
        created_at=datetime(2026, 3, 1, 12, 0, tzinfo=UTC),
    )


@pytest.mark.asyncio
async def test_suggest_prefers_hsbc_for_mcdonalds_and_amount(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )

    hsbc_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    cat_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    txs = [
        _tx(
            tid="1",
            description="晚餐麦当劳",
            amount="58",
            source_id=hsbc_id,
            source_name="汇丰One(3197)",
            category_id=cat_id,
            category_path="餐饮 / 外出就餐",
        ),
        _tx(
            tid="2",
            description="麦当劳早餐35",
            amount="35",
            source_id=hsbc_id,
            source_name="汇丰One(3197)",
            category_id=cat_id,
            category_path="餐饮 / 外出就餐",
        ),
        _tx(
            tid="3",
            description="现金咖啡40",
            amount="40",
            source_id="cccccccc-dddd-eeee-ffff-000000000001",
            source_name="现金",
            category_id=cat_id,
            category_path="餐饮 / 外出就餐",
        ),
    ]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs

    monkeypatch.setattr(
        bd_mod.LedgerTransactionRepository,
        "get_all",
        fake_get_all,
    )

    out = await BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).suggest(
        query="\u8bb0\u8d26:\u665a\u991358\u9ea6\u5f53\u52b3",
        amount=58,
        transaction_type="expense",
        as_of=date(2026, 3, 31),
    )
    validate_bookkeeping_defaults_result(out)
    materialized = validate_bookkeeping_defaults_materialized_result(
        {
            **out,
            "evidence": [],
            "tool_name": "bookkeeping_suggest_defaults",
        }
    )
    assert materialized["tool_name"] == "bookkeeping_suggest_defaults"
    assert set(out["matched_transaction_ids"]) >= {
        item["transaction_id"] for item in out["recent_matches"]
    }
    assert out["top_account"] is not None
    assert out["top_account"]["id"] == hsbc_id
    assert out["top_account"]["name"] == "汇丰One(3197)"
    assert out["top_category"] is not None
    assert out["top_category"]["id"] == cat_id
    assert out["match_count"] >= 1
    assert "summary" in out and "Ledger habit:" in out["summary"]


@pytest.mark.asyncio
async def test_suggest_does_not_infer_a_category_from_amount_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )

    hsbc_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    cat_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    txs = [
        _tx(
            tid="1",
            description="吃饭",
            amount="106.90",
            source_id=hsbc_id,
            source_name="汇丰One(3197)",
            category_id=cat_id,
            category_path="餐饮",
            category_name="餐饮",
        ),
        _tx(
            tid="2",
            description="今天早餐",
            amount="71.30",
            source_id=hsbc_id,
            source_name="汇丰One(3197)",
            category_id=cat_id,
            category_path="餐饮",
            category_name="餐饮",
        ),
    ]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs

    monkeypatch.setattr(
        bd_mod.LedgerTransactionRepository,
        "get_all",
        fake_get_all,
    )

    out = await BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).suggest(
        query="午餐106.9",
        amount=106.9,
        transaction_type="expense",
        as_of=date(2026, 3, 31),
    )
    assert out["top_account"] is None
    assert out["top_category"] is None
    assert out["match_count"] == 0


@pytest.mark.asyncio
async def test_suggested_tags_include_only_canonical_business_tags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )

    txs = [
        _tx(
            tid="subscription-1",
            description="Linear subscription",
            amount="80",
            source_id="account-1",
            source_name="Visa Gold",
            category_id="category-1",
            category_path="App subscriptions / Productivity",
            tags=["Fixed Expenses", "personal"],
        )
    ]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs

    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, "get_all", fake_get_all)

    result = await BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).suggest(
        query="Linear subscription",
        amount=Decimal("80"),
        transaction_type="expense",
        as_of=date(2026, 3, 31),
    )

    assert result["suggested_tags"] == ["Fixed Expenses"]
    assert "personal" not in result["suggested_tags"]


@pytest.mark.asyncio
async def test_suggest_matches_short_chinese_lifestyle_description_without_same_amount(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )

    hsbc_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    dining_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    shopping_id = "cccccccc-dddd-eeee-ffff-000000000001"
    txs = [
        _tx(
            tid="1",
            description="午餐",
            amount="96.70",
            source_id=hsbc_id,
            source_name="汇丰One(3197)",
            category_id=dining_id,
            category_path="餐饮",
            category_name="餐饮",
        ),
        _tx(
            tid="2",
            description="晚餐芥末卡邦尼意粉 芝麻烤鸡翅",
            amount="112.50",
            source_id=hsbc_id,
            source_name="汇丰One(3197)",
            category_id=dining_id,
            category_path="餐饮",
            category_name="餐饮",
        ),
        _tx(
            tid="3",
            description="无印良品家居香薰",
            amount="129.00",
            source_id=hsbc_id,
            source_name="汇丰One(3197)",
            category_id=shopping_id,
            category_path="购物 / 生活",
            category_name="生活",
        ),
    ]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs

    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, "get_all", fake_get_all)

    out = await BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).suggest(
        query="午餐",
        amount=Decimal("150.40"),
        transaction_type="expense",
        as_of=date(2026, 3, 31),
    )

    assert out["match_basis"] == "text_similarity"
    assert out["top_account"]["id"] == hsbc_id
    assert out["top_category"]["id"] == dining_id
    assert out["confidence"] in {"medium", "high"}
    assert out["top_account_confidence"] in {"medium", "high"}
    assert out["top_category_confidence"] in {"medium", "high"}
    assert out["overall_score"] is not None
    assert "午餐" in out["matched_terms"]


@pytest.mark.asyncio
async def test_suggest_amount_only_boost_does_not_block_text_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )

    hsbc_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    dining_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    txs = [
        _tx(
            tid="1",
            description="早餐麦当劳",
            amount="61.00",
            source_id=hsbc_id,
            source_name="汇丰One(3197)",
            category_id=dining_id,
            category_path="餐饮",
            category_name="餐饮",
        )
    ]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs

    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, "get_all", fake_get_all)

    out = await BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).suggest(
        query="早餐麦当劳",
        amount=Decimal("999.00"),
        transaction_type="expense",
        as_of=date(2026, 3, 31),
    )

    assert out["match_basis"] == "text_similarity"
    assert out["top_account"]["id"] == hsbc_id
    assert out["top_category"]["id"] == dining_id
    assert out["top_category_confidence"] in {"medium", "high"}


@pytest.mark.asyncio
async def test_suggest_keeps_overall_low_when_account_evidence_is_split(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )

    dining_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    txs = [
        _tx(
            tid="1",
            description="午餐披萨",
            amount="100.00",
            source_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            source_name="汇丰One(3197)",
            category_id=dining_id,
            category_path="餐饮",
            category_name="餐饮",
        ),
        _tx(
            tid="2",
            description="午餐意面",
            amount="110.00",
            source_id="cccccccc-dddd-eeee-ffff-000000000001",
            source_name="现金",
            category_id=dining_id,
            category_path="餐饮",
            category_name="餐饮",
        ),
    ]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs

    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, "get_all", fake_get_all)

    out = await BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).suggest(
        query="午餐",
        amount=Decimal("150.40"),
        transaction_type="expense",
        as_of=date(2026, 3, 31),
    )

    assert out["top_category"]["id"] == dining_id
    assert out["top_category_confidence"] in {"medium", "high"}
    assert out["top_account_confidence"] == "low"
    assert out["confidence"] == "low"


@pytest.mark.asyncio
async def test_suggest_applies_new_matcher_to_income_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )

    account_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    income_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    txs = [
        _tx(
            tid="1",
            description="三月工资",
            amount="50000.00",
            source_id=account_id,
            source_name="汇丰One(3197)",
            category_id=income_id,
            category_path="工资",
            category_name="工资",
            transaction_type=TransactionType.INCOME,
        )
    ]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs

    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, "get_all", fake_get_all)

    out = await BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).suggest(
        query="四月工资",
        amount=Decimal("50000.00"),
        transaction_type="income",
        as_of=date(2026, 3, 31),
    )

    assert out["match_basis"] == "text_similarity"
    assert out["top_account"]["id"] == account_id
    assert out["top_category"]["id"] == income_id
    assert out["confidence"] in {"medium", "high"}


@pytest.mark.asyncio
async def test_suggest_does_not_replace_description_with_same_amount_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )

    hsbc_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    transport_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    txs = [
        _tx(
            tid="1",
            description="购物",
            amount="200",
            source_id=hsbc_id,
            source_name="汇丰One(3197)",
            category_id=transport_id,
            category_path="交通",
            category_name="交通",
        ),
        _tx(
            tid="2",
            description="生活用品",
            amount="200",
            source_id=hsbc_id,
            source_name="汇丰One(3197)",
            category_id=transport_id,
            category_path="交通",
            category_name="交通",
        ),
    ]

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return txs

    monkeypatch.setattr(
        bd_mod.LedgerTransactionRepository,
        "get_all",
        fake_get_all,
    )

    out = await BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).suggest(
        query="代写定金200",
        amount=200,
        transaction_type="expense",
        as_of=date(2026, 3, 31),
    )
    assert out["top_account"] is None
    assert out["top_category"] is None
    assert out["match_basis"] == "none"


@pytest.mark.asyncio
async def test_suggest_empty_when_no_keyword_signal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vestry.application.services.bookkeeping_defaults as bd_mod
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )

    async def fake_get_all(_self: object, *_a: object, **_k: object):
        return []

    monkeypatch.setattr(bd_mod.LedgerTransactionRepository, "get_all", fake_get_all)

    out = await BookkeepingDefaultsService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).suggest(
        query="   ",
        as_of=date(2026, 3, 31),
    )
    assert out["confidence"] == "none"
    assert out["match_count"] == 0


@pytest.mark.asyncio
async def test_bookkeeping_suggest_defaults_tool_handler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    proposal_service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": lambda _p: {"ok": True}},
    )
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    assert "bookkeeping_suggest_defaults" in registry.handlers
    tool_def = registry.get_tool_def("bookkeeping_suggest_defaults")
    assert tool_def is not None
    assert tool_def.display.result_kind == "table"

    async def fake_suggest(_self, **kwargs: object):
        _ = kwargs
        return {
            "summary": "Ledger habit: test.",
            "confidence": "high",
            "top_account_confidence": "high",
            "top_category_confidence": "none",
            "match_count": 2,
            "match_basis": "description",
            "top_account": {"id": "a", "name": "Acc", "count": 2},
            "top_category": None,
            "top_accounts": [],
            "top_categories": [],
            "suggested_tags": [],
            "recent_matches": [],
            "description_signal": "",
        }

    monkeypatch.setattr(
        ledger_tools.BookkeepingDefaultsService,
        "suggest",
        fake_suggest,
    )

    out = await registry.handlers["bookkeeping_suggest_defaults"](
        {
            "query": "\u8bb0\u8d26:x",
            "amount": 10.0,
            "type": "expense",
            "as_of": "2026-03-31",
        },
    )
    assert out["summary"] == "Ledger habit: test."
    assert out["confidence"] == "high"


def test_bookkeeping_suggest_tool_summary_softens_amount_only_fallback_language() -> (
    None
):
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    tool_def = registry.get_tool_def("bookkeeping_suggest_defaults")
    assert tool_def is not None
    assert tool_def.display.result_summary is not None

    summary = tool_def.display.result_summary(
        {
            "output": {
                "confidence": "low",
                "match_basis": "amount_only_fallback",
                "top_account": {"id": "a", "name": "汇丰One(3197)", "count": 2},
                "top_category": {"id": "b", "name": "交通", "path": "交通", "count": 2},
            }
        }
    )

    assert (
        summary
        == "Found same-amount history on 汇丰One(3197); category needs confirmation"
    )


def test_suggest_line_item_title_from_noisier_query() -> None:
    from vestry.application.services.bookkeeping_defaults import (
        _suggest_line_item_title,
    )

    title, confidence = _suggest_line_item_title(
        "today morning coffee 48",
        [{"description": "Morning coffee", "score": 0.9}],
    )
    assert title == "Morning coffee"
    assert confidence == "medium"

    same_title, same_confidence = _suggest_line_item_title(
        "Morning coffee",
        [{"description": "Morning coffee", "score": 0.9}],
    )
    assert same_title is None
    assert same_confidence == "none"


@pytest.mark.asyncio
async def test_bookkeeping_suggest_defaults_requires_query() -> None:
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    proposal_service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": lambda _p: {"ok": True}},
    )
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    with pytest.raises(ValueError, match="query"):
        await registry.handlers["bookkeeping_suggest_defaults"](
            {"query": ""},
        )
