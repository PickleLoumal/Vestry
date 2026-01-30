"""
Case loader for historical success examples.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from vestry.infrastructure.rag.collections import DEFAULT_COLLECTIONS
from vestry.infrastructure.rag.store import RagStore
from vestry.logging import get_logger

logger = get_logger(__name__)


class SuccessCase(BaseModel):
    """Historical successful query and tool usage case."""

    case_id: str
    query: str
    tools_used: list[str] = Field(default_factory=list)
    outcome_summary: str
    metadata: dict[str, Any] = Field(default_factory=dict)


def load_success_cases(store: RagStore, cases: list[SuccessCase]) -> int:
    if not cases:
        return 0

    documents = []
    metadatas = []
    ids = []

    for case in cases:
        documents.append(
            "\n".join(
                [
                    f"Query: {case.query}",
                    f"Outcome: {case.outcome_summary}",
                    f"Tools: {', '.join(case.tools_used)}",
                ]
            )
        )
        metadatas.append(
            {
                "tools_used": case.tools_used,
                **case.metadata,
            }
        )
        ids.append(case.case_id)

    store.upsert(
        collection_name=DEFAULT_COLLECTIONS.success_cases,
        documents=documents,
        metadatas=metadatas,
        ids=ids,
    )
    logger.info("rag_cases_indexed", count=len(cases))
    return len(cases)
