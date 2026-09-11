from __future__ import annotations

import asyncio
import json
import time
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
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


def _empty_fallback() -> dict[str, Any]:
    result = _uncertain_fallback()
    result.update(
        match_count=0,
        matched_transaction_ids=[],
        matched_terms=[],
        match_basis="none",
        match_strategy="none",
        overall_score=None,
        top_account=None,
        top_category=None,
        top_accounts=[],
        top_categories=[],
        suggested_tags=[],
        top_account_confidence="none",
        top_category_confidence="none",
        tag_confidence="none",
        confidence="none",
        top_account_score=None,
        top_category_score=None,
    )
    return result


class _DeterministicDefaults:
    def __init__(self, result: dict[str, Any] | None = None) -> None:
        self.result = result or _fallback()
        self.calls: list[dict[str, Any]] = []

    async def suggest(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return self.result


class _CanonicalRepository:
    async def get_all(self, **_kwargs: Any) -> list[Any]:
        return []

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
    deterministic = _DeterministicDefaults(_empty_fallback())
    llm = _FakeLLM(
        {
            "account_id": "acc-business",
            "category_id": "cat-parent",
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
        "id": "cat-parent",
        "name": "Work",
        "path": "Work",
        "count": 0,
        "score": None,
    }
    assert result["top_account_confidence"] == "high"
    assert result["top_category_confidence"] == "high"
    assert result["suggested_tags"] == ["Daily Expenses"]
    assert result["match_basis"] == "llm_rerank"
    assert result["candidate_source"] == "model_canonical"
    assert llm.calls == [
        {
            "messages": ANY,
            "max_tokens": 4096,
            "temperature": 0.0,
            "json_mode": True,
            "model": "Qwen3.6-27B",
            "provider_options": {"thinking": False},
        }
    ]
    prompt = llm.calls[0]["messages"]
    assert "cat-parent" in json.dumps(prompt)
    assert "acc-business" in json.dumps(prompt)
    assert "cat-client" in json.dumps(prompt)


@pytest.mark.asyncio
async def test_model_discards_invented_ids_and_tags() -> None:
    fallback = _empty_fallback()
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
async def test_stream_publishes_only_ai_choices_before_fallback() -> None:
    release = asyncio.Event()
    category_ready = asyncio.Event()
    updates: list[dict[str, Any]] = []

    class _StreamingLLM(_FakeLLM):
        async def chat_stream(self, **_kwargs: Any):
            yield '{"category_id":"cat-coffee","category_confidence":"high",'
            category_ready.set()
            await release.wait()
            yield '"tags":["Daily Expenses"]}'

    service = TransactionDefaultsSuggestionService(
        deterministic_service=_DeterministicDefaults(_empty_fallback()),
        llm=_StreamingLLM({}),
        repository=_CanonicalRepository(),
    )
    task = asyncio.create_task(
        service.suggest(
            query="coffee",
            transaction_type="expense",
            on_update=updates.append,
        )
    )
    try:
        await asyncio.wait_for(category_ready.wait(), timeout=1)
        assert not task.done()
        assert all(update["top_account"] is None for update in updates)
        assert updates[-1]["top_category"]["id"] == "cat-coffee"
        release.set()
        result = await task
        assert result["suggested_tags"] == ["Daily Expenses"]
        assert result["top_account"] is not None
    finally:
        release.set()
        await task


@pytest.mark.asyncio
async def test_missing_account_uses_category_habit_before_global_frequency() -> None:
    from vestry.domain.entities.transaction import TransactionType

    class _HistoryRepository(_CanonicalRepository):
        async def get_all(self, **_kwargs: Any) -> list[Any]:
            return [
                SimpleNamespace(
                    transaction_type=TransactionType.EXPENSE,
                    source_account_id="acc-cash",
                    category_id="cat-client",
                )
                for _ in range(10)
            ] + [
                SimpleNamespace(
                    transaction_type=TransactionType.EXPENSE,
                    source_account_id="acc-business",
                    category_id="cat-coffee",
                )
            ]

    llm = _FakeLLM({"category_id": "cat-coffee", "category_confidence": "high"})
    service = TransactionDefaultsSuggestionService(
        deterministic_service=_DeterministicDefaults(_empty_fallback()),
        llm=llm,
        repository=_HistoryRepository(),
    )
    result = await service.suggest(query="coffee", transaction_type="expense")
    assert result["top_account"]["id"] == "acc-business"
    assert result["top_account"]["count"] == 0
    assert result["top_account_confidence"] == "low"
    assert result["top_category"]["id"] == "cat-coffee"
    payload = json.loads(llm.calls[0]["messages"][1]["content"])
    assert payload["canonical_accounts"][0]["usage_count"] == 10


@pytest.mark.asyncio
async def test_model_result_after_three_seconds_is_not_discarded() -> None:
    class _DelayedLLM(_FakeLLM):
        async def chat(self, **kwargs: Any) -> str:
            await asyncio.sleep(3.05)
            return await super().chat(**kwargs)

    service = TransactionDefaultsSuggestionService(
        deterministic_service=_DeterministicDefaults(_empty_fallback()),
        llm=_DelayedLLM({"category_id": "cat-coffee", "category_confidence": "low"}),
        repository=_CanonicalRepository(),
    )
    result = await service.suggest(query="coffee", transaction_type="expense")
    assert result["top_category"]["id"] == "cat-coffee"
    assert result["top_category_confidence"] == "low"


@pytest.mark.asyncio
async def test_model_enrichment_timeout_surfaces_failure_for_retry() -> None:
    fallback = _empty_fallback()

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
    with pytest.raises(TimeoutError, match="Please retry"):
        await service.suggest(
            query="A new merchant",
            amount=Decimal("48.00"),
            transaction_type="expense",
        )
    elapsed = time.perf_counter() - started_at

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
        deterministic_service=_DeterministicDefaults(_empty_fallback()),
        llm=llm,
        repository=_CanonicalRepository(),
    )
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.TRANSACTION_DEFAULTS: SlotOverride(
                provider="deepseek",
                model="deepseek-v4-flash-vision-exp",
                mode="deepseek-v4-flash-vision-effort-high",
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
    fallback = _empty_fallback()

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
