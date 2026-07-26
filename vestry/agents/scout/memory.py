"""
Vector Memory Module for Scout Agent.
Powered by ChromaDB (Local).
Implements Semantic Search & RAG capabilities.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import chromadb
from pydantic import BaseModel


class MemoryItem(BaseModel):
    """A unit of knowledge to be stored."""

    content: str
    metadata: dict[str, Any]
    id: str = ""


class ScoutMemory:
    def __init__(self, persist_path: str | Path | None = None):
        """
        Initialize local ChromaDB client.
        """
        configured_path = persist_path or os.environ.get(
            "VESTRY_SCOUT_MEMORY_ROOT",
            "./data/chroma_db",
        )
        resolved_path = Path(configured_path).expanduser()
        self.client = chromadb.PersistentClient(path=str(resolved_path))

        # Create or get collection
        self.collection = self.client.get_or_create_collection(
            name="scout_knowledge",
            metadata={"hnsw:space": "cosine"},  # Cosine similarity for semantic search
        )

    def add(self, text: str, meta: dict[str, Any] | None = None) -> str:
        """
        Embed and store a text chunk.
        """
        doc_id = str(uuid.uuid4())
        timestamp = datetime.now(timezone.utc).isoformat()

        metadata = meta or {}
        metadata["timestamp"] = timestamp

        self.collection.add(documents=[text], metadatas=[metadata], ids=[doc_id])
        return doc_id

    def add_batch(self, items: list[MemoryItem]):
        """
        Batch insert multiple items.
        """
        if not items:
            return

        ids = [item.id or str(uuid.uuid4()) for item in items]
        docs = [item.content for item in items]
        metas = []
        timestamp = datetime.now(timezone.utc).isoformat()

        for item in items:
            m = item.metadata.copy()
            m["timestamp"] = timestamp
            metas.append(m)

        self.collection.add(documents=docs, metadatas=metas, ids=ids)

    def query(
        self,
        query_text: str,
        n_results: int = 5,
        filter_dict: dict[str, Any] | None = None,
    ) -> list[MemoryItem]:
        """
        Semantic search for relevant context.
        """
        results = self.collection.query(
            query_texts=[query_text],
            n_results=n_results,
            where=filter_dict,  # e.g. {"source": "10-k"}
        )

        items: list[MemoryItem] = []

        # Chroma returns lists of lists (for multiple queries)
        if results["documents"]:
            docs = results["documents"][0]
            metas = results["metadatas"][0]
            ids = results["ids"][0]

            for i in range(len(docs)):
                if docs[i]:  # Filter empty
                    items.append(
                        MemoryItem(id=ids[i], content=docs[i], metadata=metas[i])
                    )

        return items

    def count(self) -> int:
        return self.collection.count()

    def delete(self, doc_id: str):
        self.collection.delete(ids=[doc_id])
