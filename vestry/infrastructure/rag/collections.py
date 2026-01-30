"""
RAG collection names and metadata.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RagCollections:
    """Canonical collection names for the RAG store."""

    agent_tools: str = "agent_tools"
    success_cases: str = "success_cases"
    domain_knowledge: str = "domain_knowledge"


DEFAULT_COLLECTIONS = RagCollections()
