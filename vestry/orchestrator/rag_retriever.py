"""
RAG retriever for tool discovery.
"""

from __future__ import annotations

from typing import Any

from vestry.config import get_settings
from vestry.infrastructure.rag import RagStore
from vestry.infrastructure.rag.collections import DEFAULT_COLLECTIONS
from vestry.infrastructure.rag.loaders import ToolDescription, load_tool_descriptions
from vestry.logging import get_logger
from vestry.mcp_servers.base import BaseMcpServer, ToolSpec

logger = get_logger(__name__)


class RagToolRetriever:
    """
    Async tool retriever backed by PostgreSQL + pgvector.

    Indexes MCP tools on startup and retrieves top-k tools for a query.
    """

    def __init__(self, rag_store: RagStore, mcp_servers: list[BaseMcpServer]) -> None:
        self._store = rag_store
        self._servers = mcp_servers
        self._indexed = False

    def _spec_to_description(self, spec: ToolSpec) -> ToolDescription:
        return ToolDescription(
            name=spec.name,
            description=spec.description,
            server=spec.server,
            input_schema=spec.input_schema,
            output_schema=spec.output_schema,
            tags=spec.tags,
            examples=spec.examples,
        )

    async def index_tools(self) -> int:
        """
        Index all tools from MCP servers into the RAG store.

        Returns:
            Number of tools indexed.
        """
        tools: list[ToolDescription] = []
        for server in self._servers:
            for spec in server.list_tools():
                tools.append(self._spec_to_description(spec))

        indexed = await load_tool_descriptions(self._store, tools)
        self._indexed = True
        logger.info("rag_retriever_indexed", tool_count=indexed)
        return indexed

    async def retrieve(self, query: str, k: int | None = None) -> list[dict[str, Any]]:
        """
        Retrieve relevant tools for a query.

        Args:
            query: User query text
            k: Number of results (defaults to settings.rag_retrieval_k)

        Returns:
            List of tool documents with metadata
        """
        if not self._indexed:
            await self.index_tools()

        settings = get_settings()
        results = await self._store.query(
            collection_name=DEFAULT_COLLECTIONS.agent_tools,
            query_text=query,
            n_results=k or settings.rag_retrieval_k,
        )

        logger.debug(
            "rag_retriever_query",
            query_preview=query[:50],
            result_count=len(results),
        )

        return results
