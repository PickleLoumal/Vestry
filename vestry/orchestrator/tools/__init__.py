"""Responses-native tool registry package.

This package was split out of the former single-module ``tools.py``. The public
surface is re-exported here so existing imports such as
``from vestry.orchestrator.tools import create_all_tools`` and
``import vestry.orchestrator.tools as ot`` (including the test-accessed
underscore symbols ``ot._attach_facts`` / ``ot._ASK_USER_QUESTION_TOOL``)
continue to resolve unchanged.
"""

from __future__ import annotations

from vestry.orchestrator.tools.facts import (
    TOOL_FACT_CONFIGS,
    ToolFactConfig,
    _attach_facts,
)
from vestry.orchestrator.tools.registry import (
    ResponseToolRegistry,
    create_all_tools,
    create_request_tool_pool,
    create_tool_registry,
)
from vestry.orchestrator.tools.spec import _ASK_USER_QUESTION_TOOL

__all__ = [
    "TOOL_FACT_CONFIGS",
    "_ASK_USER_QUESTION_TOOL",
    "ResponseToolRegistry",
    "ToolFactConfig",
    "_attach_facts",
    "create_all_tools",
    "create_request_tool_pool",
    "create_tool_registry",
]
