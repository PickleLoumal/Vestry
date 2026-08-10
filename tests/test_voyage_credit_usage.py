from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pytest
import voyageai

from vestry.infrastructure.credit_costs import ProviderUsageAttempt
from vestry.infrastructure.rag import embeddings as embeddings_module
from vestry.infrastructure.rag.embeddings import (
    VoyageEmbeddingFunction,
    voyage_embedding_request_scope,
)
from vestry.runtime.provider_credentials import MeteredProviderCredential


def _install_accounting_mocks(
    monkeypatch: pytest.MonkeyPatch,
    *,
    uncertain_calls: list[dict[str, Any]] | None = None,
) -> None:
    monkeypatch.setattr(
        embeddings_module,
        "resolve_metered_provider_credential",
        lambda *_args, **_kwargs: MeteredProviderCredential(
            provider="voyage",
            api_key="voyage-test-key",
            provider_account_id="voyage-platform-default",
            credential_source="actor",
        ),
    )

    async def start(**kwargs: Any) -> ProviderUsageAttempt:
        return ProviderUsageAttempt(
            id="voyage-attempt-1",
            provider="voyage",
            provider_account_id=kwargs["provider_account_id"],
            model=kwargs["model"],
            usage_kind="embedding",
            input_type=kwargs["input_type"],
            user_id=kwargs["user_id"],
            billing_scope="user",
            scenario=kwargs["scenario"],
            run_id=kwargs["run_id"],
            session_id=kwargs["session_id"],
            provider_pricing_version="voyage-finance-2-2026-07-23",
            request_started_at=datetime(2026, 7, 23, tzinfo=timezone.utc),
            status="started",
            payload_hash="voyage-attempt-hash",
        )

    async def mark(*_args: Any, **kwargs: Any) -> None:
        if uncertain_calls is not None:
            uncertain_calls.append(kwargs)

    monkeypatch.setattr(embeddings_module, "start_provider_usage_attempt", start)
    monkeypatch.setattr(
        embeddings_module,
        "mark_provider_usage_attempt_uncertain",
        mark,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("input_type", ["query", "document"])
async def test_voyage_preserves_input_type_total_tokens_and_strict_receipt(
    monkeypatch: pytest.MonkeyPatch,
    input_type: str,
) -> None:
    provider_calls: list[dict[str, Any]] = []
    receipt_calls: list[dict[str, Any]] = []

    class FakeClient:
        def __init__(self, *, api_key: str, timeout: float) -> None:
            assert api_key == "voyage-test-key"
            assert timeout > 0

        def embed(
            self,
            texts: list[str],
            *,
            model: str,
            input_type: str,
        ) -> SimpleNamespace:
            provider_calls.append(
                {
                    "texts": texts,
                    "model": model,
                    "input_type": input_type,
                }
            )
            return SimpleNamespace(
                embeddings=[[0.1, 0.2] for _ in texts],
                total_tokens=250,
            )

    async def record(**kwargs: Any) -> None:
        receipt_calls.append(kwargs)

    _install_accounting_mocks(monkeypatch)
    monkeypatch.setattr(voyageai, "Client", FakeClient)
    monkeypatch.setattr(embeddings_module, "record_ai_usage", record)

    embedder = VoyageEmbeddingFunction(model="voyage-finance-2")
    result = await embedder.embed(
        ["alpha", "beta"],
        input_type=input_type,  # type: ignore[arg-type]
        user_id="user-1",
    )

    assert provider_calls == [
        {
            "texts": ["alpha", "beta"],
            "model": "voyage-finance-2",
            "input_type": input_type,
        }
    ]
    assert result.total_tokens == 250
    assert result.input_type == input_type
    assert result.embeddings == [[0.1, 0.2], [0.1, 0.2]]
    assert result.provider_request_id == "vestry-attempt:voyage-attempt-1"
    assert receipt_calls[0]["usage"] == {
        "input_tokens": 250,
        "total_tokens": 250,
    }
    assert receipt_calls[0]["cost_usd_ticks"] == 300_000
    assert receipt_calls[0]["provider_request_id"] == result.provider_request_id
    assert receipt_calls[0]["provider_account_id"] == "voyage-platform-default"
    assert receipt_calls[0]["provider_attempt"].id == "voyage-attempt-1"
    assert receipt_calls[0]["usage_kind"] == "embedding"
    assert receipt_calls[0]["input_type"] == input_type
    assert receipt_calls[0]["strict_credit_receipt"] is True


@pytest.mark.asyncio
async def test_voyage_request_scope_deduplicates_identical_parallel_queries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider_calls: list[dict[str, Any]] = []
    receipt_calls: list[dict[str, Any]] = []

    class FakeClient:
        def __init__(self, *, api_key: str, timeout: float) -> None:
            assert api_key == "voyage-test-key"
            assert timeout > 0

        def embed(
            self,
            texts: list[str],
            *,
            model: str,
            input_type: str,
        ) -> SimpleNamespace:
            provider_calls.append(
                {"texts": texts, "model": model, "input_type": input_type}
            )
            return SimpleNamespace(embeddings=[[0.1, 0.2]], total_tokens=4)

    async def record(**kwargs: Any) -> None:
        receipt_calls.append(kwargs)

    _install_accounting_mocks(monkeypatch)
    monkeypatch.setattr(voyageai, "Client", FakeClient)
    monkeypatch.setattr(embeddings_module, "record_ai_usage", record)

    first = VoyageEmbeddingFunction(model="voyage-finance-2")
    second = VoyageEmbeddingFunction(model="voyage-finance-2")
    async with voyage_embedding_request_scope():
        results = await asyncio.gather(
            first.embed(["same query"], input_type="query", user_id="user-1"),
            second.embed(["same query"], input_type="query", user_id="user-1"),
            first.embed(["different query"], input_type="query", user_id="user-1"),
            first.embed(["same query"], input_type="document", user_id="user-1"),
        )

    assert len(provider_calls) == 3
    assert len(receipt_calls) == 3
    assert results[0] == results[1]
    assert results[2].input_type == "query"
    assert results[3].input_type == "document"
    assert {
        (tuple(call["texts"]), call["input_type"])
        for call in provider_calls
    } == {
        (("same query",), "query"),
        (("different query",), "query"),
        (("same query",), "document"),
    }


@pytest.mark.asyncio
async def test_voyage_does_not_return_vectors_when_receipt_persistence_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uncertain_calls: list[dict[str, Any]] = []

    class FakeClient:
        def __init__(self, *, api_key: str, timeout: float) -> None:
            _ = (api_key, timeout)

        def embed(
            self,
            texts: list[str],
            *,
            model: str,
            input_type: str,
        ) -> SimpleNamespace:
            _ = (texts, model, input_type)
            return SimpleNamespace(embeddings=[[0.1]], total_tokens=1)

    async def fail_receipt(**_kwargs: Any) -> None:
        raise RuntimeError("credit receipt unavailable")

    _install_accounting_mocks(
        monkeypatch,
        uncertain_calls=uncertain_calls,
    )
    monkeypatch.setattr(voyageai, "Client", FakeClient)
    monkeypatch.setattr(embeddings_module, "record_ai_usage", fail_receipt)

    embedder = VoyageEmbeddingFunction(model="voyage-finance-2")
    with pytest.raises(RuntimeError, match="credit receipt unavailable"):
        await embedder.embed(["alpha"], input_type="query", user_id="user-1")
    assert uncertain_calls[0]["provider_request_id"] == (
        "vestry-attempt:voyage-attempt-1"
    )


@pytest.mark.asyncio
async def test_voyage_rejects_incomplete_embedding_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uncertain_calls: list[dict[str, Any]] = []
    receipt_calls: list[dict[str, Any]] = []

    class FakeClient:
        def __init__(self, *, api_key: str, timeout: float) -> None:
            _ = (api_key, timeout)

        def embed(
            self,
            texts: list[str],
            *,
            model: str,
            input_type: str,
        ) -> SimpleNamespace:
            _ = (texts, model, input_type)
            return SimpleNamespace(embeddings=[[0.1]], total_tokens=2)

    async def record(**kwargs: Any) -> None:
        receipt_calls.append(kwargs)

    _install_accounting_mocks(
        monkeypatch,
        uncertain_calls=uncertain_calls,
    )
    monkeypatch.setattr(voyageai, "Client", FakeClient)
    monkeypatch.setattr(embeddings_module, "record_ai_usage", record)

    embedder = VoyageEmbeddingFunction(model="voyage-finance-2")
    with pytest.raises(
        ValueError,
        match="unexpected embedding count: expected 2, got 1",
    ):
        await embedder.embed(
            ["alpha", "beta"],
            input_type="document",
            user_id="user-1",
        )

    assert receipt_calls == []
    assert uncertain_calls[0]["error_code"] == "ValueError"
