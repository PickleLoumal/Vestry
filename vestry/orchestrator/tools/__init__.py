"""Responses-native tool registry package with explicit lazy Interfaces."""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORT_MODULES = {
    "TOOL_EVIDENCE_CONFIGS": "vestry.orchestrator.tools.evidence",
    "ToolEvidenceConfig": "vestry.orchestrator.tools.evidence",
    "_attach_evidence": "vestry.orchestrator.tools.evidence",
    "ResponseToolRegistry": "vestry.orchestrator.tools.registry",
    "create_all_tools": "vestry.orchestrator.tools.registry",
    "create_request_tool_pool": "vestry.orchestrator.tools.registry",
    "create_tool_registry": "vestry.orchestrator.tools.registry",
    "_ASK_USER_QUESTION_TOOL": "vestry.orchestrator.tools.spec",
}

__all__ = list(_EXPORT_MODULES)


def __getattr__(name: str) -> Any:
    """Import only the Module that owns the requested public Interface."""

    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(name)
    return getattr(import_module(module_name), name)
