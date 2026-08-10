"""
Embedding adapters for the RAG store.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Literal

from vestry.config import get_settings
from vestry.infrastructure.ai_pricing import (
    estimate_voyage_embedding_cost_usd_ticks,
)
from vestry.infrastructure.ai_usage import record_ai_usage, resolve_ai_usage_context
from vestry.infrastructure.credit_costs import (
    ProviderUsageAttempt,
    mark_provider_usage_attempt_uncertain,
    start_provider_usage_attempt,
)
from vestry.logging import get_logger
from vestry.runtime.provider_credentials import (
    MeteredProviderCredential,
    resolve_metered_provider_credential,
)

logger = get_logger(__name__)
_uncertain_attempt_tasks: set[asyncio.Task[None]] = set()

VoyageInputType = Literal["query", "document"]


@dataclass(frozen=True, slots=True)
class VoyageEmbeddingResult:
    embeddings: list[list[float]]
    total_tokens: int
    input_type: VoyageInputType
    model: str
    provider_request_id: str


VoyageEmbeddingCacheKey = tuple[
    str,
    str,
    VoyageInputType,
    tuple[str, ...],
]
_voyage_embedding_request_cache: ContextVar[
    dict[VoyageEmbeddingCacheKey, asyncio.Task[VoyageEmbeddingResult]] | None
] = ContextVar("voyage_embedding_request_cache", default=None)


@asynccontextmanager
async def voyage_embedding_request_scope() -> AsyncIterator[None]:
    """Deduplicate identical Voyage calls within one retrieval request."""

    existing_cache = _voyage_embedding_request_cache.get()
    if existing_cache is not None:
        yield
        return

    cache: dict[VoyageEmbeddingCacheKey, asyncio.Task[VoyageEmbeddingResult]] = {}
    token = _voyage_embedding_request_cache.set(cache)
    try:
        yield
    finally:
        try:
            pending = [task for task in cache.values() if not task.done()]
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        finally:
            _voyage_embedding_request_cache.reset(token)


class VoyageEmbeddingFunction:
    """
    Strictly metered Voyage embedding adapter.

    Callers must classify every request as ``query`` or ``document``. The
    adapter preserves Voyage's ``total_tokens`` and commits an authoritative
    shadow-Credit receipt before returning vectors to the caller.
    """

    def __init__(self, model: str | None = None) -> None:
        settings = get_settings()
        self._deployment_api_key = settings.voyage_api_key
        self._provider_account_id = settings.voyage_provider_account_id
        self._model = model or settings.voyage_model
        self._timeout_seconds = settings.voyage_timeout_seconds

        if self._credential() is None:
            logger.warning("voyage_embedding_missing_key")

    def _credential(self) -> MeteredProviderCredential | None:
        return resolve_metered_provider_credential(
            "voyage",
            deployment_fallback=self._deployment_api_key,
            provider_account_id=self._provider_account_id,
        )

    def __bool__(self) -> bool:
        """Let existing RAG callers degrade cleanly when this user has no key."""
        return self._credential() is not None

    def _embed_sync(
        self,
        texts: list[str],
        *,
        input_type: VoyageInputType,
        api_key: str,
    ) -> tuple[list[list[float]], int]:
        import voyageai

        client = voyageai.Client(
            api_key=api_key,
            timeout=self._timeout_seconds,
        )
        response = client.embed(
            texts,
            model=self._model,
            input_type=input_type,
        )
        return [list(vector) for vector in response.embeddings], int(
            response.total_tokens
        )

    async def embed(
        self,
        input: Iterable[str],
        *,
        input_type: VoyageInputType,
        user_id: str | None = None,
        scenario: str = "voyage_embedding",
        metadata: Mapping[str, str] | None = None,
    ) -> VoyageEmbeddingResult:
        texts = list(input)
        if not texts:
            return VoyageEmbeddingResult(
                embeddings=[],
                total_tokens=0,
                input_type=input_type,
                model=self._model,
                provider_request_id="",
            )

        credential = self._credential()
        if credential is None:
            raise RuntimeError("Voyage API key is not configured.")

        cache = _voyage_embedding_request_cache.get()
        if cache is None:
            return await self._embed_uncached(
                texts,
                input_type=input_type,
                user_id=user_id,
                scenario=scenario,
                metadata=metadata,
                credential=credential,
            )

        cache_key: VoyageEmbeddingCacheKey = (
            credential.provider_account_id,
            self._model,
            input_type,
            tuple(texts),
        )
        task = cache.get(cache_key)
        if task is None:
            task = asyncio.create_task(
                self._embed_uncached(
                    texts,
                    input_type=input_type,
                    user_id=user_id,
                    scenario=scenario,
                    metadata=metadata,
                    credential=credential,
                ),
                name="voyage-embedding-singleflight",
            )
            cache[cache_key] = task
        return await asyncio.shield(task)

    async def _embed_uncached(
        self,
        texts: list[str],
        *,
        input_type: VoyageInputType,
        user_id: str | None,
        scenario: str,
        metadata: Mapping[str, str] | None,
        credential: MeteredProviderCredential,
    ) -> VoyageEmbeddingResult:
        usage_metadata = dict(metadata or {})
        usage_metadata.setdefault("usage_scenario", scenario)
        if user_id:
            usage_metadata.setdefault("user_id", user_id)
        usage_context = resolve_ai_usage_context(usage_metadata)
        attempt = await start_provider_usage_attempt(
            provider="voyage",
            provider_account_id=credential.provider_account_id,
            model=self._model,
            usage_kind="embedding",
            input_type=input_type,
            user_id=usage_context.user_id,
            scenario=usage_context.scenario or "other",
            run_id=usage_context.run_id,
            session_id=usage_context.session_id,
        )
        provider_request_id = attempt.fallback_provider_request_id
        started_at = time.perf_counter()
        try:
            embeddings, total_tokens = await asyncio.to_thread(
                self._embed_sync,
                texts,
                input_type=input_type,
                api_key=credential.api_key,
            )
            if len(embeddings) != len(texts):
                raise ValueError(
                    "Voyage returned an unexpected embedding count: "
                    f"expected {len(texts)}, got {len(embeddings)}"
                )
            cost_usd_ticks = estimate_voyage_embedding_cost_usd_ticks(
                model=self._model,
                total_tokens=total_tokens,
            )
            if cost_usd_ticks is None:
                raise ValueError(
                    f"Voyage model {self._model!r} has no pinned Credit price"
                )
            await record_ai_usage(
                provider="voyage",
                model=self._model,
                usage={
                    "input_tokens": total_tokens,
                    "total_tokens": total_tokens,
                },
                metadata=usage_metadata,
                duration_ms=int((time.perf_counter() - started_at) * 1000),
                cost_usd_ticks=cost_usd_ticks,
                provider_request_id=provider_request_id,
                provider_account_id=credential.provider_account_id,
                provider_occurred_at=attempt.request_started_at,
                provider_attempt=attempt,
                usage_kind="embedding",
                input_type=input_type,
                strict_credit_receipt=True,
            )
        except BaseException as exc:
            await self._preserve_uncertain_attempt(attempt, exc)
            raise
        return VoyageEmbeddingResult(
            embeddings=embeddings,
            total_tokens=total_tokens,
            input_type=input_type,
            model=self._model,
            provider_request_id=provider_request_id,
        )

    @staticmethod
    def _observe_background_attempt_task(task: asyncio.Task[None]) -> None:
        _uncertain_attempt_tasks.discard(task)
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:
            logger.error(
                "voyage_attempt_uncertain_persist_failed",
                error=str(error),
            )

    async def _preserve_uncertain_attempt(
        self,
        attempt: ProviderUsageAttempt,
        error: BaseException,
    ) -> None:
        kwargs = {
            "error_code": type(error).__name__,
            "error_message": str(error) or type(error).__name__,
            "provider_request_id": attempt.fallback_provider_request_id,
            "provider_occurred_at": attempt.request_started_at,
        }
        if isinstance(error, asyncio.CancelledError):
            task = asyncio.create_task(
                mark_provider_usage_attempt_uncertain(attempt, **kwargs)
            )
            _uncertain_attempt_tasks.add(task)
            task.add_done_callback(self._observe_background_attempt_task)
            return
        await mark_provider_usage_attempt_uncertain(attempt, **kwargs)
