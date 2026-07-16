from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import Any, Literal, TypeAlias

ToolArgs: TypeAlias = dict[str, Any]
ToolHandler: TypeAlias = Callable[..., Awaitable[Any]]
ToolBoolFn: TypeAlias = Callable[[Any], bool]
InputComparator: TypeAlias = Callable[[ToolArgs, ToolArgs], bool]
InputValidator: TypeAlias = Callable[[ToolArgs], ToolArgs]
PermissionChecker: TypeAlias = Callable[[Any], Any]
PermissionMatcherFactory: TypeAlias = Callable[[Any], Any]
DisplayFormatter: TypeAlias = Callable[[Any], str]
ToolDescriptionBuilder: TypeAlias = Callable[[Any], str] | str
ToolPromptBuilder: TypeAlias = Callable[[Any], str] | str
FactExtractor: TypeAlias = Callable[[dict[str, Any]], list[dict[str, Any]]]
FactSource = Literal["quant", "calc", "scout"]
ToolCapabilityKind: TypeAlias = Literal[
    "skill",
    "read",
    "search",
    "command",
    "analysis",
    "action",
]
ToolInteractionKind: TypeAlias = Literal["none", "question", "permission", "proposal"]
ToolSurface: TypeAlias = Literal["work", "interaction", "answer_body"]


def always_true(_context: Any = None) -> bool:
    return True


@dataclass(frozen=True, slots=True)
class ToolSemanticsSpec:
    is_enabled: ToolBoolFn | None = None
    inputs_equivalent: InputComparator | None = None
    is_read_only: ToolBoolFn = always_true
    is_destructive: ToolBoolFn | None = None
    is_concurrent_safe: ToolBoolFn = always_true
    interrupt_behavior: Literal["cancel", "block"] = "block"
    deadline_seconds: float | None = None
    is_open_world: ToolBoolFn | None = None
    requires_user_interaction: bool = False
    should_defer: bool = False
    always_load: bool = False
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ToolPermissionSpec:
    validate_input: InputValidator | None = None
    check_permissions: PermissionChecker | None = None
    prepare_permission_matcher: PermissionMatcherFactory | None = None


@dataclass(frozen=True, slots=True)
class ToolResultSpec:
    output_schema: dict[str, Any] | None = None
    max_result_chars: int = 30_000
    persist_above_chars: int | None = 12_000
    never_persist: bool = False
    fetch_tool_name: str | None = "tool_result_fetch"
    reference_kind: Literal["json_ref", "text_ref"] = "json_ref"
    model_view: Literal["full", "facts_only", "interaction_ref"] = "full"


@dataclass(frozen=True, slots=True)
class ToolDisplaySpec:
    user_facing_name: str = ""
    group: str = "custom"
    search_hint: str = ""
    # Stable semantic role consumed by timeline grammar and icons. Unlike
    # `collapse_kind`, this is not a CSS/rendering hint and must not be inferred
    # from tool names or user-facing copy.
    capability_kind: ToolCapabilityKind | None = None
    # Declares whether the tool owns a durable interaction surface outside the
    # compact work timeline. Runtime permission events may promote `none` to
    # `permission`, but question/proposal ownership is authored here.
    interaction_kind: ToolInteractionKind = "none"
    # Compact lifecycle activity and rich result/interaction are separate
    # surfaces. A proposal, for example, keeps one compact audit row in `work`
    # while its editable card is anchored inside `answer_body`.
    activity_surface: ToolSurface = "work"
    result_surface: ToolSurface = "work"
    collapse_kind: Literal["default", "search", "read", "list", "skill"] = "default"
    result_kind: Literal["text", "metric", "table", "document", "artifact_ref", "approval"] = "text"
    transparent_wrapper: bool = False
    render_grouped: bool = False
    activity_description: DisplayFormatter | None = None
    tool_use_summary: DisplayFormatter | None = None
    result_summary: DisplayFormatter | None = None
    error_summary: DisplayFormatter | None = None
    rejection_summary: DisplayFormatter | None = None
    tag_builder: DisplayFormatter | None = None


@dataclass(frozen=True, slots=True)
class ToolFactSpec:
    extractors: tuple[FactExtractor, ...] = ()
    fact_source_override: FactSource | None = None
    default_summary: str = ""


@dataclass(frozen=True, slots=True)
class NativeToolAdapter:
    name: str
    payload: dict[str, Any] | None = None
    payload_builder: Callable[[Any], dict[str, Any]] | None = None

    def render(self, context: Any = None) -> dict[str, Any]:
        if self.payload_builder is not None:
            return dict(self.payload_builder(context))
        if self.payload is not None:
            return dict(self.payload)
        return {"type": self.name}


def _resolve_text(builder: ToolDescriptionBuilder | ToolPromptBuilder | None, context: Any = None) -> str | None:
    if builder is None:
        return None
    if callable(builder):
        return builder(context)
    return builder


@dataclass(frozen=True, slots=True)
class ToolDef:
    name: str
    input_schema: dict[str, Any] | None
    handler: ToolHandler | NativeToolAdapter | None
    description_builder: ToolDescriptionBuilder = ""
    prompt_builder: ToolPromptBuilder | None = None
    semantics: ToolSemanticsSpec = field(default_factory=ToolSemanticsSpec)
    permissions: ToolPermissionSpec = field(default_factory=ToolPermissionSpec)
    results: ToolResultSpec = field(default_factory=ToolResultSpec)
    display: ToolDisplaySpec = field(default_factory=ToolDisplaySpec)
    facts: ToolFactSpec = field(default_factory=ToolFactSpec)

    @property
    def is_native(self) -> bool:
        return isinstance(self.handler, NativeToolAdapter)

    @property
    def custom_handler(self) -> ToolHandler | None:
        if self.handler is None or self.is_native or not callable(self.handler):
            return None
        return self.handler

    def render_description(self, context: Any = None) -> str:
        return _resolve_text(self.description_builder, context) or ""

    def render_prompt(self, context: Any = None) -> str | None:
        return _resolve_text(self.prompt_builder, context)

    def matches_name(self, candidate: str) -> bool:
        return candidate == self.name or candidate in self.semantics.aliases

    def render_tool(self, context: Any = None) -> dict[str, Any]:
        if isinstance(self.handler, NativeToolAdapter):
            return self.handler.render(context)

        parameters = (
            dict(self.input_schema)
            if self.input_schema is not None
            else {"type": "object", "properties": {}}
        )
        return {
            "type": "function",
            "name": self.name,
            "description": self.render_description(context),
            "parameters": parameters,
            "strict": False,
        }

    def with_aliases(self, *aliases: str) -> ToolDef:
        merged_aliases = tuple(dict.fromkeys((*self.semantics.aliases, *aliases)))
        return replace(
            self,
            semantics=replace(self.semantics, aliases=merged_aliases),
        )
