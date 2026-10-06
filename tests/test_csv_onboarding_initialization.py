from __future__ import annotations

from dataclasses import replace

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from tests.test_csv_import_analysis import _seed_import
from tests.test_csv_import_service import SwitchableDispatcher, _ledger_id
from vestry.imports import analysis
from vestry.imports.analysis import CsvImportAnalysisContext, CsvImportAnalysisService
from vestry.imports.errors import CsvImportStateError
from vestry.imports.matching import ExistingAccount, ExistingCategory
from vestry.imports.onboarding_extraction import OnboardingEntities
from vestry.imports.service import CsvImportService
from vestry.imports.store import InMemoryCsvImportStore


async def test_initialization_keeps_entities_without_posting_review(monkeypatch):
    raw = (
        b"Date,Description,Amount,Currency,Account,Category\n"
        b"2026-01-01,Coffee,-10,HKD,Daily card 1234,Food / Dining\n"
        b"2026-01-01,Coffee,-10,HKD,Daily card 1234,Food / Dining\n"
        b"2026-01-02,Hotel,-20,HKD,Travel card 5678,Travel / Dining\n"
    )
    store, session = await _seed_import(raw)
    await store.create_session(
        replace(session, mapping={"initialization_only": True}), raw_bytes=raw
    )

    def posting_only(*_args, **_kwargs):
        raise AssertionError("Initialization executed transaction posting analysis")

    for name in (
        "detect_transaction_duplicates",
        "_recompute_duplicate_detection",
        "select_semantic_review_rows",
        "apply_historical_fx_preflight",
        "apply_ledger_precheck",
        "_enforce_commit_readiness",
        "detect_deterministic_subscription_candidates",
    ):
        monkeypatch.setattr(analysis, name, posting_only)

    async def extract(**kwargs):
        assert kwargs["raw_bytes"] == raw
        return OnboardingEntities.model_validate(
            {
                "accounts": [
                    {
                        "source_name": name,
                        "name": name,
                        "account_type": "asset",
                        "currency": "HKD",
                        "last4": last4,
                    }
                    for name, last4 in [
                        ("Daily card 1234", "1234"),
                        ("Travel card 5678", "5678"),
                    ]
                ],
                "categories": [
                    {"path": [parent, "Dining"], "category_type": "expense"}
                    for parent in ["Food", "Travel"]
                ],
            }
        )

    monkeypatch.setattr(analysis, "_analyze_rows", posting_only)
    monkeypatch.setattr(analysis, "summarize_csv_cash_flow", posting_only)
    result = await CsvImportAnalysisService(
        store=store,
        initialization_extractor=extract,
    ).analyze_import(
        session_id=session.id, owner_user_id=session.owner_user_id, version=1
    )
    assert result.mapping["initialization_only"] is True
    assert len(result.account_matches) == 2
    assert {tuple(m["path"]) for m in result.category_matches} == {
        ("Food", "Dining"),
        ("Travel", "Dining"),
    }
    assert result.counts["total"] == 3
    assert result.counts["included"] == 0
    assert "cash_flow_summary" not in result.mapping
    assert result.mapping["analysis_strategy"]["model"] == "deepseek-flash"
    assert result.mapping["analysis_strategy"]["thinking"] is False
    assert result.counts["duplicates"] == 0
    assert not any(q["field"] == "rows" for q in result.mapping["questions"])


async def test_initialization_scope_persists_and_cannot_post_transactions():
    store = InMemoryCsvImportStore()
    dispatcher = SwitchableDispatcher()
    service = CsvImportService(
        store=store,
        task_dispatcher=dispatcher,
        ledger_id_resolver=_ledger_id,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )
    session = await service.create_import(
        owner_user_id="owner-1",
        filename="statement.csv",
        content_type="text/csv",
        raw_bytes=b"Date,Amount\n2026-01-01,-10\n",
        initialization_only=True,
    )
    assert session.mapping["initialization_only"] is True
    with pytest.raises(
        CsvImportStateError, match="initializes accounts and categories only"
    ):
        await service.approve(
            owner_user_id=session.owner_user_id,
            session_id=session.id,
            version=session.version,
            idempotency_key="test",
        )
    assert dispatcher.commit_versions == []


async def test_coding_entities_reuse_identities_and_keep_unknown_currency():
    raw = b"account,category\nWallet,Food / Dining\n"
    store, session = await _seed_import(raw)
    await store.create_session(
        replace(session, mapping={"initialization_only": True}), raw_bytes=raw
    )

    async def extract(**kwargs):
        assert kwargs["existing_categories"][0].name == "Food"
        return OnboardingEntities.model_validate(
            {
                "accounts": [
                    {
                        "source_name": "Wallet",
                        "name": "Wallet",
                        "account_type": "asset",
                        "currency": "HKD",
                    },
                    {
                        "source_name": "Wallet",
                        "name": "Wallet",
                        "account_type": "asset",
                        "currency": "HKD",
                    },
                    {
                        "source_name": "Card 3423",
                        "name": "Card 3423",
                        "account_type": "asset",
                        "currency": None,
                        "last4": "3423",
                    },
                    {
                        "source_name": "Card 7654",
                        "name": "Card 7654",
                        "account_type": "asset",
                        "currency": None,
                        "last4": "7654",
                    },
                ],
                "categories": [
                    {"path": ["Food", "Dining"], "category_type": "expense"},
                    {"path": ["Travel", "Dining"], "category_type": "expense"},
                    {"path": ["Food", "Dining"], "category_type": "expense"},
                ],
            }
        )

    async def context(*_args):
        return CsvImportAnalysisContext(
            accounts=(
                ExistingAccount(
                    account_id="wallet-id",
                    name="Wallet",
                    currency="HKD",
                    account_type="asset",
                ),
            ),
            categories=(
                ExistingCategory(
                    category_id="food-parent", name="Food", category_type="expense"
                ),
                ExistingCategory(
                    category_id="food-id",
                    name="Dining",
                    parent_id="food-parent",
                    category_type="expense",
                ),
            ),
        )

    result = await CsvImportAnalysisService(
        store=store,
        initialization_extractor=extract,
        context_provider=context,
    ).analyze_import(
        session_id=session.id, owner_user_id=session.owner_user_id, version=1
    )
    assert len(result.account_matches) == 3
    assert result.account_matches[0]["entity_id"] == "wallet-id"
    assert {m["card_last4"] for m in result.account_matches[1:]} == {"3423", "7654"}
    assert all(m["currency"] is None for m in result.account_matches[1:])
    assert len(result.category_matches) == 2
    assert result.category_matches[0]["entity_id"] == "food-id"
    confirmed = await store.confirm_accounts(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=result.version,
        assignments=[
            {
                "source_value": "Card 3423",
                "proposal_key": result.account_matches[1]["proposal_key"],
                "name": "Card 3423",
                "account_type": "asset",
                "currency": "CNY",
            }
        ],
    )
    assert len(confirmed.account_matches) == 3
    assert confirmed.account_matches[1]["resolution"] == "reuse"
    assert confirmed.account_matches[1]["currency"] == "CNY"


async def test_coding_failure_does_not_fall_back_to_transaction_analysis(monkeypatch):
    raw = b"Date,Amount\n2026-01-01,-10\n"
    store, session = await _seed_import(raw)
    await store.create_session(
        replace(session, mapping={"initialization_only": True}), raw_bytes=raw
    )

    async def fail(**_kwargs):
        raise RuntimeError("Provider unavailable")

    def old_analysis(*_args, **_kwargs):
        raise AssertionError("Unexpected old CSV analysis")

    monkeypatch.setattr(analysis, "_analyze_rows", old_analysis)
    with pytest.raises(RuntimeError, match="Provider unavailable"):
        await CsvImportAnalysisService(
            store=store, initialization_extractor=fail
        ).analyze_import(
            session_id=session.id,
            owner_user_id=session.owner_user_id,
            version=1,
        )


async def test_inferred_categories_without_category_column_reach_confirmation():
    raw = b"payment_method,counterparty,description\nWallet,Cafe,Coffee\n"
    store, session = await _seed_import(raw)
    await store.create_session(
        replace(session, mapping={"initialization_only": True}), raw_bytes=raw
    )

    async def extract(**_kwargs):
        return OnboardingEntities.model_validate(
            {
                "accounts": [
                    {
                        "source_name": "Wallet",
                        "name": "Wallet",
                        "account_type": "asset",
                        "currency": "HKD",
                    }
                ],
                "categories": [{"path": ["Dining"], "category_type": "expense"}],
            }
        )

    result = await CsvImportAnalysisService(
        store=store, initialization_extractor=extract
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=1,
    )
    assert result.mapping["ai_enabled"] is True
    assert result.category_matches[0]["path"] == ["Dining"]
    account_confirmed = await store.confirm_accounts(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=result.version,
        assignments=[
            {
                "source_value": "Wallet",
                "name": "Wallet",
                "account_type": "asset",
                "currency": "HKD",
            }
        ],
    )
    confirmed = await store.confirm_categories(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=account_confirmed.version,
        source="csv",
        strategy_id=None,
        tree=[
            {
                "name": "Dining",
                "category_type": "expense",
                "source_values": ["Dining"],
                "children": [],
            }
        ],
    )
    assert confirmed.category_matches[0]["resolution"] == "reuse"
    assert confirmed.entity_setup["categories_confirmed_at"]
    assert confirmed.counts["committed"] == 0
