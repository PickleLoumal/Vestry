from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal, TypeAlias

from vestry.attribution.tool_evidence import EvidenceObservation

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
EvidenceExtractor: TypeAlias = Callable[[dict[str, Any]], list[EvidenceObservation]]
EvidenceEmptyResultPredicate: TypeAlias = Callable[[dict[str, Any]], bool]
ModelOutputProjector: TypeAlias = Callable[[Any], Any]
ToolResultValidator: TypeAlias = Callable[[Any], Any]
EvidenceSource = Literal["quant", "calc", "scout", "ledger", "web", "user"]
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
ToolExposure: TypeAlias = Literal["direct", "searchable", "internal"]
ToolReadiness: TypeAlias = Literal["ready", "partial", "unavailable"]
ResourceAccess: TypeAlias = Literal["read", "write"]


def render_json_path(segments: Sequence[Any]) -> str:
    """Render a value-free JSON path shared by public and internal validators."""

    path = "$"
    for segment in segments:
        if isinstance(segment, int):
            path += f"[{segment}]"
        elif isinstance(segment, str) and segment.isidentifier():
            path += f".{segment}"
        else:
            escaped = str(segment).replace("\\", "\\\\").replace('"', '\\"')
            path += f'["{escaped}"]'
    return path


class ToolOutputContractError(ValueError):
    """A tool executed, but its result failed the owned output/evidence contract."""

    def __init__(
        self,
        tool_name: str,
        *,
        stage: str,
        cause: Exception,
    ) -> None:
        super().__init__(f"{tool_name} output failed during {stage}")
        self.tool_name = tool_name
        self.stage = stage
        self.cause_type = cause.__class__.__name__


class ToolInputContractError(ValueError):
    """A validated tool boundary rejected authored input arguments."""

    def __init__(
        self,
        tool_name: str,
        *,
        cause: Exception,
    ) -> None:
        super().__init__(f"{tool_name} input failed contract validation")
        self.tool_name = tool_name
        self.cause = cause
        self.cause_type = cause.__class__.__name__


@dataclass(frozen=True, slots=True)
class ResourceClaim:
    resource_type: str
    resource_id: str = "*"
    access: ResourceAccess = "read"


ResourceClaimBuilder: TypeAlias = Callable[[ToolArgs], tuple[ResourceClaim, ...]]


@dataclass(frozen=True, slots=True)
class ToolCatalogSpec:
    """Versioned catalog metadata, independent from provider rendering."""

    namespace: str = "vestry"
    contract_version: str = "1"
    exposure: ToolExposure = "direct"
    provider_compatibility: tuple[str, ...] = ()
    readiness: ToolReadiness = "ready"
    permission_class: Literal["read", "write", "dynamic"] = "read"
    resource_claims: tuple[ResourceClaim, ...] | ResourceClaimBuilder = ()


def always_true(_context: Any = None) -> bool:
    return True


@dataclass(frozen=True, slots=True)
class ToolSemanticsSpec:
    is_enabled: ToolBoolFn | None = None
    inputs_equivalent: InputComparator | None = None
    is_read_only: ToolBoolFn = always_true
    # Explicitly permits a completed tool call to execute while the provider
    # response is still streaming. Reserve this for idempotent, run-owned
    # checkpoint materialization; external actions remain sealed by default.
    can_execute_online: ToolBoolFn | None = None
    is_destructive: ToolBoolFn | None = None
    interrupt_behavior: Literal["cancel", "block"] = "block"
    deadline_seconds: float | None = None
    is_open_world: ToolBoolFn | None = None
    requires_user_interaction: bool = False
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ToolPermissionSpec:
    validate_input: InputValidator | None = None
    check_permissions: PermissionChecker | None = None
    prepare_permission_matcher: PermissionMatcherFactory | None = None


@dataclass(frozen=True, slots=True)
class ToolResultSpec:
    output_schema: dict[str, Any] | None = None
    validate_output: ToolResultValidator | None = None
    persist_above_chars: int | None = None
    never_persist: bool = False
    fetch_tool_name: str | None = "tool_result_fetch"
    reference_kind: Literal["json_ref", "text_ref"] = "json_ref"
    model_view: Literal[
        "full",
        "analysis",
        "evidence_only",
        "interaction_ref",
    ] = "full"
    model_projector: ModelOutputProjector | None = None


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
    result_kind: Literal[
        "text", "metric", "table", "document", "artifact_ref", "approval"
    ] = "text"
    transparent_wrapper: bool = False
    render_grouped: bool = False
    activity_description: DisplayFormatter | None = None
    tool_use_summary: DisplayFormatter | None = None
    result_summary: DisplayFormatter | None = None
    error_summary: DisplayFormatter | None = None
    rejection_summary: DisplayFormatter | None = None
    tag_builder: DisplayFormatter | None = None


@dataclass(frozen=True, slots=True)
class ToolEvidenceSpec:
    extractors: tuple[EvidenceExtractor, ...] = ()
    source_override: EvidenceSource | None = None
    default_summary: str = ""
    fail_on_unresolved_locator: bool = True
    requires_evidence: bool = False
    is_empty_result: EvidenceEmptyResultPredicate | None = None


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


def _resolve_text(
    builder: ToolDescriptionBuilder | ToolPromptBuilder | None, context: Any = None
) -> str | None:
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
    evidence: ToolEvidenceSpec = field(default_factory=ToolEvidenceSpec)
    catalog: ToolCatalogSpec = field(default_factory=ToolCatalogSpec)

    @property
    def tool_ref(self) -> str:
        return f"{self.name}@{self.catalog.contract_version}"

    @property
    def schema_digest(self) -> str:
        encoded = json.dumps(
            self.input_schema or {"type": "object", "properties": {}},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return f"sha256:{hashlib.sha256(encoded).hexdigest()}"

    def supports_provider(self, provider: str | None) -> bool:
        compatibility = self.catalog.provider_compatibility
        return not compatibility or provider is None or provider in compatibility

    def resolve_resource_claims(self, arguments: ToolArgs) -> tuple[ResourceClaim, ...]:
        claims = self.catalog.resource_claims
        if callable(claims):
            return tuple(claims(dict(arguments)))
        return tuple(claims)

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
