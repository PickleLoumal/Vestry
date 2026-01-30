"""
Tool-driven Orchestrator (v5.0).

The orchestrator selects tools dynamically using RAG and MCP-style routing.
"""

from vestry.orchestrator.agent import Orchestrator
from vestry.orchestrator.models import (
    OrchestrationResult,
    QuantDirectives,
    ScoutDirectives,
    ToolCallRecord,
    ToolCallSpec,
)
from vestry.orchestrator.rag_retriever import RagToolRetriever
from vestry.orchestrator.tools import McpToolRouter

__all__ = [
    "Orchestrator",
    "OrchestrationResult",
    "QuantDirectives",
    "ScoutDirectives",
    "ToolCallRecord",
    "ToolCallSpec",
    "RagToolRetriever",
    "McpToolRouter",
]
