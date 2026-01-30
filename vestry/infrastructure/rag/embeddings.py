"""
Embedding adapters for the RAG store.
"""

from __future__ import annotations

from typing import Iterable, List

from vestry.config import get_settings
from vestry.logging import get_logger

logger = get_logger(__name__)


class VoyageEmbeddingFunction:
    """
    ChromaDB-compatible embedding function using Voyage AI.

    ChromaDB expects a callable that accepts a list of strings and returns
    a list of embedding vectors.
    """

    def __init__(self, model: str | None = None) -> None:
        settings = get_settings()
        self._api_key = settings.voyage_api_key
        self._model = model or settings.voyage_model

        if not self._api_key:
            logger.warning("voyage_embedding_missing_key")

    def __call__(self, input: Iterable[str]) -> List[List[float]]:  # noqa: A002
        if not self._api_key:
            raise RuntimeError("Voyage API key is not configured.")

        import voyageai

        client = voyageai.Client(api_key=self._api_key)
        texts = list(input)

        if not texts:
            return []

        response = client.embed(texts, model=self._model)
        return response.embeddings
