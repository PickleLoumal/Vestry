"""
Embedding adapters for the RAG store.
"""

from __future__ import annotations

from typing import Iterable, List

from vestry.config import get_settings
from vestry.logging import get_logger
from vestry.runtime.provider_credentials import resolve_provider_api_key

logger = get_logger(__name__)


class VoyageEmbeddingFunction:
    """
    ChromaDB-compatible embedding function using Voyage AI.

    ChromaDB expects a callable that accepts a list of strings and returns
    a list of embedding vectors.
    """

    def __init__(self, model: str | None = None) -> None:
        settings = get_settings()
        self._deployment_api_key = settings.voyage_api_key
        self._model = model or settings.voyage_model

        if not self._api_key():
            logger.warning("voyage_embedding_missing_key")

    def _api_key(self) -> str | None:
        return resolve_provider_api_key(
            "voyage", deployment_fallback=self._deployment_api_key
        )

    def __bool__(self) -> bool:
        """Let existing RAG callers degrade cleanly when this user has no key."""
        return bool(self._api_key())

    def __call__(self, input: Iterable[str]) -> List[List[float]]:  # noqa: A002
        api_key = self._api_key()
        if not api_key:
            raise RuntimeError("Voyage API key is not configured.")

        import voyageai

        client = voyageai.Client(api_key=api_key)
        texts = list(input)

        if not texts:
            return []

        response = client.embed(texts, model=self._model)
        return response.embeddings
