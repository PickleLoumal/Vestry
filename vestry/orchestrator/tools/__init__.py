"""Responses-native tool registry package.

The package exposes registry construction and strict evidence materialization as
one cohesive tool-runtime surface.
"""

from __future__ import annotations

from vestry.orchestrator.tools.evidence import (
    TOOL_EVIDENCE_CONFIGS,
    ToolEvidenceConfig,
    _attach_evidence,
)
from vestry.orchestrator.tools.registry import (
    ResponseToolRegistry,
    create_all_tools,
    create_request_tool_pool,
    create_tool_registry,
)
from vestry.orchestrator.tools.spec import _ASK_USER_QUESTION_TOOL

__all__ = [
    "TOOL_EVIDENCE_CONFIGS",
    "_ASK_USER_QUESTION_TOOL",
    "ResponseToolRegistry",
    "ToolEvidenceConfig",
    "_attach_evidence",
    "create_all_tools",
    "create_request_tool_pool",
    "create_tool_registry",
]
