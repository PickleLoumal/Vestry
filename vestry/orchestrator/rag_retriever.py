"""
RAG retriever for tool discovery.

Supports two-phase tool selection:
- Phase 1: Retrieve data tools (quant, scout) based on user query
- Phase 2: Retrieve output tools (strategist) based on data context
"""

from __future__ import annotations

from typing import Any, Literal

from vestry.config import get_settings
from vestry.infrastructure.rag import RagStore
from vestry.infrastructure.rag.collections import DEFAULT_COLLECTIONS
from vestry.infrastructure.rag.loaders import ToolDescription, load_tool_descriptions
from vestry.logging import get_logger
from vestry.mcp_servers.base import BaseMcpServer, ToolSpec

logger = get_logger(__name__)


ToolType = Literal["data", "output"]


class RagToolRetriever:
    """
    Async tool retriever backed by PostgreSQL + pgvector.

    Indexes MCP tools on startup and retrieves top-k tools for a query.

    Supports two-phase tool selection:
    - Phase 1: retrieve_data_tools() for Quant/Scout tools
    - Phase 2: retrieve_output_tools() for Strategist tools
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
        Retrieve relevant tools for a query (all tool types).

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

    async def retrieve_data_tools(
        self,
        query: str,
        k: int | None = None,
    ) -> list[dict[str, Any]]:
        """
        Retrieve data tools (Quant/Scout) - for Phase 1 tool selection.

        Args:
            query: User query text
            k: Number of results (defaults to settings.rag_retrieval_k)

        Returns:
            List of data tool documents with metadata
        """
        if not self._indexed:
            await self.index_tools()

        settings = get_settings()
        n_results = k or settings.rag_retrieval_k
        logger.debug(
            "rag_retrieve_data_tools_start",
            query_preview=query[:80],
            n_results=n_results,
            filter={"tool_type": "data"},
        )

        results = await self._store.query(
            collection_name=DEFAULT_COLLECTIONS.agent_tools,
            query_text=query,
            n_results=n_results,
            filter_dict={"tool_type": "data"},
        )

        # Extract tool names and similarity scores for logging
        tools_with_scores = [
            {
                "tool": r.get("metadata", {}).get("tool_name", "unknown"),
                "server": r.get("metadata", {}).get("server", "unknown"),
                "similarity": round(r.get("similarity", 0), 3),
            }
            for r in results
        ]
        logger.info(
            "rag_retrieve_data_tools_complete",
            query_preview=query[:50],
            result_count=len(results),
            tools=tools_with_scores,
        )

        return results

    async def retrieve_output_tools(
        self,
        query: str,
        data_summary: str | None = None,
        k: int = 4,
    ) -> list[dict[str, Any]]:
        """
        Retrieve output tools (Strategist) - for Phase 2 tool selection.

        Args:
            query: Original user query
            data_summary: Summary of data tool results (enhances retrieval)
            k: Number of results (default 4 to return all strategist tools)

        Returns:
            List of output tool documents with metadata
        """
        if not self._indexed:
            await self.index_tools()

        # Construct enhanced query with data context if provided
        enhanced_query = query
        if data_summary:
            enhanced_query = f"{query}\n\nData context: {data_summary}"

        logger.debug(
            "rag_retrieve_output_tools_start",
            query_preview=query[:80],
            n_results=k,
            has_data_summary=data_summary is not None,
            enhanced_query_len=len(enhanced_query),
            filter={"tool_type": "output"},
        )

        results = await self._store.query(
            collection_name=DEFAULT_COLLECTIONS.agent_tools,
            query_text=enhanced_query,
            n_results=k,
            filter_dict={"tool_type": "output"},
        )

        # Extract tool names and similarity scores for logging
        tools_with_scores = [
            {
                "tool": r.get("metadata", {}).get("tool_name", "unknown"),
                "server": r.get("metadata", {}).get("server", "unknown"),
                "similarity": round(r.get("similarity", 0), 3),
            }
            for r in results
        ]
        logger.info(
            "rag_retrieve_output_tools_complete",
            query_preview=query[:50],
            has_data_summary=data_summary is not None,
            result_count=len(results),
            tools=tools_with_scores,
        )

        return results
