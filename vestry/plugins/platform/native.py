"""Trusted first-party adapter registrations.

Only host-owned code may register Python factories. External packages enter via
the declarative platform/MCP adapter and cannot name a Python import here.
"""

from __future__ import annotations


def builtin_plugin_tools(workspace):
    from vestry.orchestrator.tools.gmail import make_gmail_tools
    from vestry.orchestrator.tools.messages import make_messages_tools
    from vestry.orchestrator.tools.view_image import make_view_image_tool
    from vestry.orchestrator.tools.spreadsheets import make_spreadsheet_tool

    adapters = {
        "gmail": lambda: make_gmail_tools(workspace),
        "messages": lambda: make_messages_tools(workspace),
        "view_image": lambda: (make_view_image_tool(workspace),),
        "spreadsheets": lambda: (make_spreadsheet_tool(workspace),),
    }
    return tuple(tool for factory in adapters.values() for tool in factory())
