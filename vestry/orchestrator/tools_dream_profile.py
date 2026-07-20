"""Ordinary read/write capabilities for the user-owned Dream profile."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol
from uuid import UUID

from vestry.orchestrator.runtime_context import get_runtime_user_id
from vestry.orchestrator.tool_contract import (
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolSemanticsSpec,
)

DREAM_PROFILE_READ_TOOL_NAME = "dream_profile_read"
DREAM_PROFILE_WRITE_TOOL_NAME = "dream_profile_write"


class DreamProfileServiceLike(Protocol):
    async def get_current(self, *, user_id: str) -> Any: ...

    async def write_document(
        self,
        *,
        user_id: str,
        title: str,
        base_revision_id: UUID | None,
        content_markdown: str,
        source: str = "user_edit",
    ) -> Any: ...


def _payload(block: Any) -> dict[str, Any]:
    revision = getattr(block, "current_revision_id", None)
    return {
        "title": str(getattr(block, "title", "Dream financial profile")),
        "current_revision_id": str(revision) if revision is not None else None,
        "content_markdown": str(getattr(block, "content_markdown", "")),
        "exists": bool(getattr(block, "exists", False)),
    }


def make_dream_profile_tool_defs(
    service: DreamProfileServiceLike,
    *,
    user_id_resolver: Callable[[], str | None] = get_runtime_user_id,
) -> tuple[ToolDef, ToolDef]:
    def require_user() -> str:
        user_id = user_id_resolver()
        if not user_id:
            raise RuntimeError("Dream profile tools require an authenticated user")
        return user_id

    async def read_handler(_arguments: dict[str, Any]) -> dict[str, Any]:
        return _payload(await service.get_current(user_id=require_user()))

    async def write_handler(arguments: dict[str, Any]) -> dict[str, Any]:
        title = str(arguments.get("title") or "").strip()
        content_markdown = arguments.get("content_markdown")
        if not title:
            raise ValueError("title is required")
        if not isinstance(content_markdown, str):
            raise ValueError("content_markdown must be a string")
        raw_revision = arguments.get("base_revision_id")
        try:
            base_revision_id = UUID(str(raw_revision)) if raw_revision else None
        except ValueError as exc:
            raise ValueError("base_revision_id must be a UUID or null") from exc
        block = await service.write_document(
            user_id=require_user(),
            title=title,
            base_revision_id=base_revision_id,
            content_markdown=content_markdown,
            source="automation",
        )
        return _payload(block)

    read = ToolDef(
        name=DREAM_PROFILE_READ_TOOL_NAME,
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=read_handler,
        description_builder="Read the current user's Dream profile and revision.",
        semantics=ToolSemanticsSpec(is_read_only=lambda _request: True),
        display=ToolDisplaySpec(
            user_facing_name="Dream profile read",
            group="memory",
            capability_kind="read",
        ),
    )
    write = ToolDef(
        name=DREAM_PROFILE_WRITE_TOOL_NAME,
        input_schema={
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "base_revision_id": {"type": ["string", "null"]},
                "content_markdown": {"type": "string"},
            },
            "required": ["title", "content_markdown"],
            "additionalProperties": False,
        },
        handler=write_handler,
        description_builder=(
            "Replace the current user's Dream profile Markdown document "
            "using revision safety."
        ),
        semantics=ToolSemanticsSpec(is_read_only=lambda _request: False),
        catalog=ToolCatalogSpec(
            namespace="dream_profile",
            permission_class="write",
            resource_claims=(ResourceClaim("dream_profile", "*", "write"),),
        ),
        display=ToolDisplaySpec(
            user_facing_name="Dream profile write",
            group="memory",
            capability_kind="action",
        ),
    )
    return read, write


__all__ = [
    "DREAM_PROFILE_READ_TOOL_NAME",
    "DREAM_PROFILE_WRITE_TOOL_NAME",
    "make_dream_profile_tool_defs",
]
