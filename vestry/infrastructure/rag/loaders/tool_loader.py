"""
Tool description loader for RAG.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from vestry.infrastructure.rag.collections import DEFAULT_COLLECTIONS
from vestry.logging import get_logger

if TYPE_CHECKING:
    from vestry.infrastructure.rag.store import RagStore

logger = get_logger(__name__)


class ToolDescription(BaseModel):
    """Structured tool metadata for vector indexing."""

    name: str
    description: str
    server: str
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] | None = None
    tags: list[str] = Field(default_factory=list)
    examples: list[str] = Field(default_factory=list)

    @property
    def tool_id(self) -> str:
        return f"{self.server}:{self.name}"


def _tool_to_document(tool: ToolDescription) -> str:
    parts = [
        f"Tool: {tool.name}",
        f"Server: {tool.server}",
        f"Description: {tool.description}",
    ]
    if tool.tags:
        parts.append(f"Tags: {', '.join(tool.tags)}")
    if tool.examples:
        parts.append("Examples:")
        parts.extend([f"- {ex}" for ex in tool.examples])
    if tool.input_schema:
        parts.append(f"InputSchema: {json.dumps(tool.input_schema, ensure_ascii=True)}")
    if tool.output_schema:
        parts.append(f"OutputSchema: {json.dumps(tool.output_schema, ensure_ascii=True)}")
    return "\n".join(parts)


def _get_tool_type(server: str) -> str:
    """
    Determine tool type based on server name.

    Tool types:
    - "data": Tools that fetch/compute data (quant, scout)
    - "output": Tools that format output (strategist)

    This enables two-phase tool selection:
    - Phase 1: Select data tools based on query
    - Phase 2: Select output tools based on data context
    """
    if server == "strategist":
        return "output"
    return "data"


async def load_tool_descriptions(store: RagStore, tools: list[ToolDescription]) -> int:
    """
    Upsert tool descriptions into the RAG store.

    Args:
        store: RagStore instance (async pgvector)
        tools: List of ToolDescription to index

    Returns:
        Number of tools indexed.
    """
    if not tools:
        return 0

    documents = []
    metadatas = []
    ids = []
    for tool in tools:
        documents.append(_tool_to_document(tool))
        metadatas.append(
            {
                "tool_name": tool.name,
                "server": tool.server,
                "tags": tool.tags,
                "tool_type": _get_tool_type(tool.server),
            }
        )
        ids.append(tool.tool_id)

    await store.upsert(
        collection_name=DEFAULT_COLLECTIONS.agent_tools,
        documents=documents,
        metadatas=metadatas,
        ids=ids,
    )

    logger.info("rag_tools_indexed", count=len(tools))
    return len(tools)
