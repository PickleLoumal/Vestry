"""Web search runs on the selected model deployment."""

from vestry.orchestrator.tool_contract import (
    NativeToolAdapter,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_display import build_tool_display
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.runtime.providers.model_info import resolve_provider_model_info

WEB_SEARCH_TOOL_NAME = "web_search"


def _search_type(request: ToolPoolRequest) -> str | None:
    model_info = resolve_provider_model_info(
        provider=request.provider or "", model=request.model or ""
    )
    return model_info.web_search_tool if model_info else None


WEB_SEARCH_TOOL = ToolDef(
    name=WEB_SEARCH_TOOL_NAME,
    input_schema=None,
    handler=NativeToolAdapter(
        name=WEB_SEARCH_TOOL_NAME,
        payload_builder=lambda request: {
            "type": _search_type(request)
            if request is not None
            else WEB_SEARCH_TOOL_NAME
        },
    ),
    description_builder="Search the public web for current news and information, or open a webpage. Use the selected model’s built-in search directly.",
    semantics=ToolSemanticsSpec(
        is_enabled=lambda request: bool(_search_type(request)),
        is_open_world=lambda _request: True,
    ),
    display=ToolDisplaySpec(
        user_facing_name="Web Search",
        group="web",
        capability_kind="search",
        collapse_kind="search",
        result_kind="table",
    ),
    catalog=ToolCatalogSpec(
        namespace="web", contract_version="6", permission_class="read"
    ),
)


def native_web_work_display(status: str) -> dict:
    """Native execution shares the tool registry's presentation contract."""
    return build_tool_display(
        WEB_SEARCH_TOOL,
        tool_name=WEB_SEARCH_TOOL.name,
        state={"started": "running", "completed": "success", "failed": "error"}[status],
    )
