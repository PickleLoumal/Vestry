from __future__ import annotations

import asyncio
import json
import time
from datetime import date
from decimal import Decimal
from typing import Any
from unittest.mock import ANY

import pytest

from vestry.application.services.transaction_defaults_suggestion import (
    TransactionDefaultsSuggestionService,
)
from vestry.ledger.business_date import business_date_scope
from vestry.runtime.model_routing import (
    ModelSlot,
    SlotOverride,
    UserModelPreferences,
    preferences_scope,
)


def _fallback() -> dict[str, Any]:
    return {
        "summary": "Ledger habit: coffee usually used Cash.",
        "confidence": "medium",
        "top_account_confidence": "medium",
        "top_category_confidence": "medium",
        "match_count": 3,
        "match_basis": "text_similarity",
        "top_account": {
            "id": "acc-cash",
            "name": "Cash",
            "count": 2,
            "score": 0.82,
        },
        "top_category": {
            "id": "cat-coffee",
            "name": "Coffee",
            "path": "Dining / Coffee",
            "count": 2,
            "score": 0.84,
        },
        "top_accounts": [
            {
                "id": "acc-cash",
                "name": "Cash",
                "count": 2,
                "score": 0.82,
            }
        ],
        "top_categories": [
            {
                "id": "cat-coffee",
                "name": "Coffee",
                "path": "Dining / Coffee",
                "count": 2,
                "score": 0.84,
            }
        ],
        "suggested_tags": ["Daily Expenses"],
        "suggested_title": None,
        "title_confidence": "none",
        "recent_matches": [],
        "matched_transaction_ids": ["transaction-1", "transaction-2", "transaction-3"],
        "description_signal": "Client coffee",
        "match_strategy": "text_similarity",
        "overall_score": 0.84,
        "top_account_score": 0.82,
        "top_category_score": 0.84,
        "matched_terms": ["coffee"],
        "candidate_source": "recent_rows",
        "tag_confidence": "medium",
        "ledger_id": "ledger-1",
        "as_of": "2026-08-08",
        "scope_fingerprint": "a" * 64,
        "source_revision": "b" * 64,
    }


def _uncertain_fallback() -> dict[str, Any]:
    fallback = _fallback()
    fallback["confidence"] = "low"
    fallback["top_account_confidence"] = "low"
    fallback["top_category_confidence"] = "low"
    fallback["tag_confidence"] = "low"
    return fallback


class _DeterministicDefaults:
    def __init__(self, result: dict[str, Any] | None = None) -> None:
        self.result = result or _fallback()
        self.calls: list[dict[str, Any]] = []

    async def suggest(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return self.result


class _CanonicalRepository:
    async def get_all_accounts(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "acc-cash",
                "name": "Cash",
                "type": "asset",
                "currency_code": "HKD",
            },
            {
                "id": "acc-business",
                "name": "Business Card",
                "type": "liability",
                "currency_code": "HKD",
            },
        ]

    async def get_categories(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "cat-coffee",
                "name": "Coffee",
                "full_path": "Dining / Coffee",
                "type": "expense",
                "is_leaf": True,
                "is_budgetable": True,
            },
            {
                "id": "cat-client",
                "name": "Client entertainment",
                "full_path": "Work / Client entertainment",
                "type": "expense",
                "is_leaf": True,
                "is_budgetable": True,
            },
            {
                "id": "cat-parent",
                "name": "Work",
                "full_path": "Work",
                "type": "expense",
                "is_leaf": False,
                "is_budgetable": True,
            },
        ]


class _FakeLLM:
    enabled = True

    def __init__(self, response: dict[str, Any]) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    async def chat(self, **kwargs: Any) -> str:
        self.calls.append(kwargs)
        return json.dumps(self.response)

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_model_selects_only_canonical_candidates_with_binding_mode() -> None:
    deterministic = _DeterministicDefaults(_uncertain_fallback())
    llm = _FakeLLM(
        {
            "account_id": "acc-business",
            "category_id": "cat-client",
            "tags": ["Daily Expenses"],
            "account_confidence": "high",
            "category_confidence": "high",
            "tag_confidence": "medium",
            "reason": "Client coffee is most consistent with a business expense.",
        }
    )
    service = TransactionDefaultsSuggestionService(
        deterministic_service=deterministic,
        llm=llm,
        repository=_CanonicalRepository(),
    )

    with business_date_scope(date(2026, 8, 8)):
        result = await service.suggest(
            query="Client coffee",
            amount=Decimal("48.00"),
            transaction_type="expense",
        )

    assert deterministic.calls == [
        {
            "query": "Client coffee",
            "amount": Decimal("48.00"),
            "transaction_type": "expense",
            "as_of": date(2026, 8, 8),
        }
    ]
    assert result["top_account"] == {
        "id": "acc-business",
        "name": "Business Card",
        "count": 0,
        "score": None,
    }
    assert result["top_category"] == {
        "id": "cat-client",
        "name": "Client entertainment",
        "path": "Work / Client entertainment",
        "count": 0,
        "score": None,
    }
    assert result["top_account_confidence"] == "medium"
    assert result["top_category_confidence"] == "medium"
    assert result["suggested_tags"] == ["Daily Expenses"]
    assert result["match_basis"] == "llm_rerank"
    assert result["candidate_source"] == "model_canonical"
    assert llm.calls == [
        {
            "messages": ANY,
            "max_tokens": 1024,
            "temperature": 0.0,
            "json_mode": True,
            "model": "Qwen3.6-27B",
            "provider_options": {"thinking": False},
        }
    ]
    prompt = llm.calls[0]["messages"]
    assert "cat-parent" not in json.dumps(prompt)
    assert "acc-business" in json.dumps(prompt)
    assert "cat-client" in json.dumps(prompt)


@pytest.mark.asyncio
async def test_model_title_only_response_keeps_deterministic_suggestions() -> None:
    """A title-only rerank must not erase account/category/tag evidence."""
    fallback = _uncertain_fallback()
    fallback["suggested_title"] = None
    fallback["title_confidence"] = "none"
    llm = _FakeLLM(
        {
            "account_id": None,
            "category_id": None,
            "tags": [],
            "suggested_title": "Morning coffee",
            "account_confidence": "none",
            "category_confidence": "none",
            "tag_confidence": "none",
            "title_confidence": "medium",
            "reason": "Only the title could be summarized confidently.",
        }
    )
    service = TransactionDefaultsSuggestionService(
        deterministic_service=_DeterministicDefaults(fallback),
        llm=llm,
        repository=_CanonicalRepository(),
    )

    result = await service.suggest(
        query="today morning coffee 48",
        amount=Decimal("48.00"),
        transaction_type="expense",
    )

    assert result["suggested_title"] == "Morning coffee"
    assert result["title_confidence"] == "medium"
    # Deterministic evidence survives the model's null picks.
    assert result["top_account"] == fallback["top_account"]
    assert result["top_account_confidence"] == "low"
    assert result["top_category"] == fallback["top_category"]
    assert result["top_category_confidence"] == "low"
    assert result["suggested_tags"] == ["Daily Expenses"]
    assert result["tag_confidence"] == "low"


@pytest.mark.asyncio
async def test_model_discards_invented_ids_and_tags() -> None:
    fallback = _uncertain_fallback()
    llm = _FakeLLM(
        {
            "account_id": "invented-account",
            "category_id": "invented-category",
            "tags": ["invented-tag"],
            "account_confidence": "high",
            "category_confidence": "high",
            "tag_confidence": "high",
            "reason": "Invented values should never escape validation.",
        }
    )
    service = TransactionDefaultsSuggestionService(
        deterministic_service=_DeterministicDefaults(fallback),
        llm=llm,
        repository=_CanonicalRepository(),
    )

    result = await service.suggest(
        query="Client coffee",
        amount=Decimal("48.00"),
        transaction_type="expense",
    )

    assert result == fallback


@pytest.mark.asyncio
async def test_high_confidence_deterministic_skips_llm() -> None:
    fallback = _fallback()
    fallback["confidence"] = "high"
    fallback["top_account_confidence"] = "high"
    fallback["top_category_confidence"] = "high"
    fallback["tag_confidence"] = "high"

    class _UnusedLLM(_FakeLLM):
        async def chat(self, **_kwargs: Any) -> str:
            raise AssertionError("high-confidence deterministic must skip LLM")

    service = TransactionDefaultsSuggestionService(
        deterministic_service=_DeterministicDefaults(fallback),
        llm=_UnusedLLM({}),
        repository=_CanonicalRepository(),
    )

    result = await service.suggest(
        query="和朋友聚餐",
        amount=Decimal("680"),
        transaction_type="expense",
    )

    assert result == fallback
    assert result["confidence"] == "high"
    assert result["match_basis"] == "text_similarity"


@pytest.mark.asyncio
async def test_actionable_local_suggestions_do_not_wait_for_llm() -> None:
    fallback = _fallback()

    class _SlowLLM(_FakeLLM):
        async def chat(self, **_kwargs: Any) -> str:
            await asyncio.sleep(0.25)
            return "not-json"

    service = TransactionDefaultsSuggestionService(
        deterministic_service=_DeterministicDefaults(fallback),
        llm=_SlowLLM({}),
        repository=_CanonicalRepository(),
    )

    started_at = time.perf_counter()
    result = await service.suggest(
        query="Client coffee",
        amount=Decimal("48.00"),
        transaction_type="expense",
    )
    elapsed = time.perf_counter() - started_at

    assert result == fallback
    assert elapsed < 0.1


@pytest.mark.asyncio
async def test_model_enrichment_timeout_returns_deterministic_fallback() -> None:
    fallback = _uncertain_fallback()

    class _SlowLLM(_FakeLLM):
        async def chat(self, **_kwargs: Any) -> str:
            await asyncio.sleep(0.25)
            return "not-json"

    service = TransactionDefaultsSuggestionService(
        deterministic_service=_DeterministicDefaults(fallback),
        llm=_SlowLLM({}),
        repository=_CanonicalRepository(),
        model_timeout_seconds=0.02,
    )

    started_at = time.perf_counter()
    result = await service.suggest(
        query="A new merchant",
        amount=Decimal("48.00"),
        transaction_type="expense",
    )
    elapsed = time.perf_counter() - started_at

    assert result == fallback
    assert elapsed < 0.1


@pytest.mark.asyncio
async def test_model_enrichment_uses_latency_bound_actor_mode() -> None:
    llm = _FakeLLM(
        {
            "account_id": None,
            "category_id": None,
            "tags": [],
            "suggested_title": "New merchant",
            "title_confidence": "medium",
        }
    )
    service = TransactionDefaultsSuggestionService(
        deterministic_service=_DeterministicDefaults(_uncertain_fallback()),
        llm=llm,
        repository=_CanonicalRepository(),
    )
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.TRANSACTION_DEFAULTS: SlotOverride(
                provider="deepseek",
                model="deepseek-v4-flash",
                mode="deepseek-v4-flash-effort-high",
            )
        }
    )

    with preferences_scope(prefs):
        await service.suggest(
            query="A new merchant",
            amount=Decimal("48.00"),
            transaction_type="expense",
        )

    assert llm.calls[0]["provider_options"] == {
        "thinking": True,
        "reasoning_effort": "low",
    }


@pytest.mark.asyncio
async def test_missing_model_configuration_returns_deterministic_fallback() -> None:
    fallback = _fallback()

    class _DisabledLLM(_FakeLLM):
        enabled = False

        async def chat(self, **_kwargs: Any) -> str:
            raise AssertionError("disabled model must not be called")

    service = TransactionDefaultsSuggestionService(
        deterministic_service=_DeterministicDefaults(fallback),
        llm=_DisabledLLM({}),
        repository=_CanonicalRepository(),
    )

    result = await service.suggest(
        query="Client coffee",
        amount=Decimal("48.00"),
        transaction_type="expense",
    )

    assert result == fallback


@pytest.mark.asyncio
async def test_backend_markers_are_removed_even_when_model_is_disabled() -> None:
    fallback = _fallback()
    fallback["suggested_tags"] = ["subscription", "credit-card-payment"]
    fallback["tag_confidence"] = "high"

    class _DisabledLLM(_FakeLLM):
        enabled = False

        async def chat(self, **_kwargs: Any) -> str:
            raise AssertionError("disabled model must not be called")

    service = TransactionDefaultsSuggestionService(
        deterministic_service=_DeterministicDefaults(fallback),
        llm=_DisabledLLM({}),
        repository=_CanonicalRepository(),
    )

    result = await service.suggest(
        query="Linear subscription",
        amount=Decimal("80"),
        transaction_type="expense",
    )

    assert result["suggested_tags"] == []
    assert result["tag_confidence"] == "none"


@pytest.mark.asyncio
@pytest.mark.parametrize("response", ["not-json", "[]"])
async def test_model_invalid_response_degrades_to_deterministic_fallback(
    response: str,
) -> None:
    fallback = _uncertain_fallback()

    class _InvalidLLM(_FakeLLM):
        async def chat(self, **kwargs: Any) -> str:
            self.calls.append(kwargs)
            return response

    service = TransactionDefaultsSuggestionService(
        deterministic_service=_DeterministicDefaults(fallback),
        llm=_InvalidLLM({}),
        repository=_CanonicalRepository(),
    )

    result = await service.suggest(
        query="Client coffee",
        amount=Decimal("48.00"),
        transaction_type="expense",
    )

    assert result == fallback
