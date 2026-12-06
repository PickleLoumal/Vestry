from __future__ import annotations

import hashlib
import inspect
import json
import types
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from enum import Enum, StrEnum
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel

from vestry.attribution.contracts import (
    EvidenceHandle,
    EvidenceReference,
    EvidenceSource,
)
from vestry.attribution.source_snapshot import ToolResultProofRef, ToolResultSnapshot
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.runtime.contracts import ExecutionMode, ToolActivityTitle, ToolLogicalIdentity
from vestry.runtime.json_types import freeze_json_value, thaw_json_value

if TYPE_CHECKING:
    from vestry.attribution.authoring import EvidenceAuthoringResolver
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_runtime_context import ToolInvocationContext

type ToolArgs = dict[str, Any]
type ToolHandler = Callable[..., Awaitable[Any]]

_RUNTIME_WRAPPER_ORIGIN_ATTR = "__vestry_tool_handler_origin__"


def _code_contract_payload(code: types.CodeType) -> dict[str, Any]:
    constants: list[Any] = []
    for value in code.co_consts:
        if isinstance(value, types.CodeType):
            constants.append({"code": _code_contract_payload(value)})
        elif isinstance(value, (str, int, float, bool, type(None))):
            constants.append(value)
        elif isinstance(value, tuple):
            constants.append([repr(item) for item in value])
        else:
            constants.append({"type": type(value).__qualname__})
    return {
        "bytecode": code.co_code.hex(),
        "constants": constants,
        "names": code.co_names,
        "varnames": code.co_varnames,
        "argcount": code.co_argcount,
        "posonlyargcount": code.co_posonlyargcount,
        "kwonlyargcount": code.co_kwonlyargcount,
        "flags": code.co_flags,
    }


def _closure_contract_value(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool, type(None))):
        return value
    if isinstance(value, Enum):
        return {
            "enum": f"{type(value).__module__}.{type(value).__qualname__}",
            "value": _closure_contract_value(value.value),
        }
    if isinstance(value, (tuple, list)):
        return [_closure_contract_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        normalized = [_closure_contract_value(item) for item in value]
        return sorted(normalized, key=lambda item: json.dumps(item, sort_keys=True))
    if isinstance(value, Mapping):
        return {
            str(key): _closure_contract_value(item)
            for key, item in sorted(value.items(), key=lambda item: str(item[0]))
        }
    if callable(value):
        return {"callable": callable_contract_digest(value)}
    return {"instance_type": f"{type(value).__module__}.{type(value).__qualname__}"}


def callable_contract_digest(value: Callable[..., Any] | None) -> str | None:
    """Fingerprint callable behavior without runtime instance identity.

    Function bytecode, constants, defaults, referenced names, and semantic
    closure values are included. Captured service instances contribute their
    stable class identity rather than an address-dependent repr.
    """

    if value is None:
        return None
    if isinstance(value, partial):
        payload: dict[str, Any] = {
            "kind": "partial",
            "callable": callable_contract_digest(value.func),
            "args": [_closure_contract_value(item) for item in value.args],
            "keywords": _closure_contract_value(value.keywords or {}),
        }
    else:
        target = value.__func__ if inspect.ismethod(value) else value
        code = getattr(target, "__code__", None)
        if type(code) is types.CodeType:
            closure = getattr(target, "__closure__", None) or ()
            payload = {
                "kind": "python",
                "module": getattr(target, "__module__", ""),
                "qualname": getattr(target, "__qualname__", ""),
                "code": _code_contract_payload(code),
                "defaults": _closure_contract_value(
                    getattr(target, "__defaults__", None)
                ),
                "kwdefaults": _closure_contract_value(
                    getattr(target, "__kwdefaults__", None)
                ),
                "closure": [
                    _closure_contract_value(cell.cell_contents) for cell in closure
                ],
            }
        else:
            call = type(value).__call__
            call_code = getattr(call, "__code__", None)
            payload = {
                "kind": "callable_object",
                "type": f"{type(value).__module__}.{type(value).__qualname__}",
                "call": (
                    {
                        "module": getattr(call, "__module__", ""),
                        "qualname": getattr(call, "__qualname__", ""),
                        "code": _code_contract_payload(call_code),
                    }
                    if type(call_code) is types.CodeType
                    else {"type": f"{type(call).__module__}.{type(call).__qualname__}"}
                ),
            }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def mark_runtime_tool_handler_wrapper(
    wrapper: ToolHandler,
    *,
    origin: ToolHandler,
) -> ToolHandler:
    """Mark a one-for-one runtime wrapper with its exact in-memory origin."""

    setattr(wrapper, _RUNTIME_WRAPPER_ORIGIN_ATTR, origin)
    return wrapper


def is_runtime_tool_handler_wrapper(
    candidate: ToolHandler,
    *,
    origin: ToolHandler,
) -> bool:
    current: ToolHandler | None = candidate
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        current = getattr(current, _RUNTIME_WRAPPER_ORIGIN_ATTR, None)
        if current is origin:
            return True
    return False


type ToolRequestPredicate = Callable[[Any], bool]
type ToolArgumentPredicate = Callable[[ToolArgs], bool]
type InputComparator = Callable[[ToolArgs, ToolArgs], bool]
type InputValidator = Callable[[ToolArgs], ToolArgs]
type PermissionChecker = Callable[[Any], Any]
type PermissionMatcherFactory = Callable[[Any], Any]
type DisplayFormatter = Callable[[Any], str]
type ToolDescriptionBuilder = Callable[[Any], str] | str
type ToolPromptBuilder = Callable[[Any], str] | str
type EvidenceExtractor = Callable[
    [dict[str, Any]], list[EvidenceObservation | EvidenceReference]
]
type EvidenceEmptyResultPredicate = Callable[[dict[str, Any]], bool]
type ModelOutputProjector = Callable[[Any], Any]
type ReferencePreviewProjector = Callable[[Any, int | None], dict[str, Any]]
type ToolResultValidator = Callable[[Any], dict[str, Any] | BaseModel]
type AutomationCompletionResolver = Callable[[dict[str, Any]], Any | Awaitable[Any]]
type ToolCapabilityKind = Literal[
    "skill",
    "read",
    "search",
    "command",
    "analysis",
    "action",
]
type ToolInteractionKind = Literal["none", "question", "permission", "proposal"]
type ToolSurface = Literal["work", "interaction", "answer_body"]
type ToolExposure = Literal["direct", "searchable", "internal"]
type ToolReadiness = Literal["ready", "partial", "unavailable"]
type ResourceAccess = Literal["read", "write"]


class ToolResultSnapshotPolicy(StrEnum):
    """When a successful tool result must capture a generation-time proof."""

    REQUIRED = "required"
    WHEN_EVIDENCE = "when_evidence"
    NONE = "none"


type ToolLogicalIdentityBuilder = Callable[[ToolArgs], ToolLogicalIdentity]


@dataclass(frozen=True, slots=True)
class PreparedToolArguments:
    """Tool-owned runtime arguments and their canonical proof projection."""

    handler_arguments: Mapping[str, Any]
    snapshot_arguments: Mapping[str, Any]
    input_proof_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        handler_arguments = dict(self.handler_arguments)
        snapshot_arguments = dict(self.snapshot_arguments)
        if "_input_proof_refs" in snapshot_arguments:
            raise ValueError(
                "prepared snapshot arguments cannot author reserved input proof refs"
            )
        proof_refs: list[str] = []
        for raw_reference in self.input_proof_refs:
            if not isinstance(raw_reference, str):
                raise TypeError("prepared tool input proof refs must be strings")
            reference = raw_reference.strip()
            if not (
                reference.startswith("trs_")
                and len(reference) == 44
                and all(character in "0123456789abcdef" for character in reference[4:])
            ):
                raise ValueError(
                    "prepared tool input proof refs must be snapshot identities"
                )
            proof_refs.append(reference)
        if len(proof_refs) != len(set(proof_refs)):
            raise ValueError("prepared tool input proof refs must be unique")
        object.__setattr__(self, "handler_arguments", handler_arguments)
        object.__setattr__(self, "snapshot_arguments", snapshot_arguments)
        object.__setattr__(self, "input_proof_refs", tuple(proof_refs))

    @classmethod
    def passthrough(cls, arguments: Mapping[str, Any]) -> PreparedToolArguments:
        copied = dict(arguments)
        return cls(handler_arguments=copied, snapshot_arguments=copied)


@dataclass(frozen=True, slots=True)
class ToolResultPublication:
    proof: ToolResultProofRef
    handles: Mapping[str, EvidenceHandle]


@dataclass(frozen=True, slots=True)
class ToolRuntimePreparationContext:
    """Run-owned source resolution and result publication services."""

    attribution_run: AttributionRun
    evidence_resolver: EvidenceAuthoringResolver
    invocation: ToolInvocationContext
    source_snapshot_resolver: ToolSourceSnapshotResolver | None = None
    publish_result: Callable[..., Awaitable[ToolResultPublication]] | None = None

    async def resolve_source_snapshots(
        self,
        proof_refs: tuple[ToolResultProofRef, ...],
    ) -> tuple[ToolResultSnapshot, ...]:
        """Load and verify the exact run-owned proof closure requested by a tool."""

        if not proof_refs:
            return ()
        resolver = self.source_snapshot_resolver
        if resolver is None:
            raise RuntimeError("tool source snapshot resolver is unavailable")
        snapshots = await resolver(proof_refs)
        if not isinstance(snapshots, tuple):
            raise TypeError("tool source snapshot resolver must return a tuple")
        expected = {(ref.run_id, ref.call_id) for ref in proof_refs}
        received = {(item.run_id, item.call_id) for item in snapshots}
        if len(received) != len(snapshots):
            raise RuntimeError("tool source snapshot resolver returned duplicates")
        if received != expected:
            raise RuntimeError(
                "tool source snapshot resolver returned an incomplete proof closure"
            )
        return snapshots


type ToolRuntimeArgumentPreparer = Callable[
    [ToolArgs, ToolRuntimePreparationContext],
    PreparedToolArguments | Awaitable[PreparedToolArguments],
]
type ToolSourceSnapshotResolver = Callable[
    [tuple[ToolResultProofRef, ...]],
    Awaitable[tuple[ToolResultSnapshot, ...]],
]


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
        path_prefix: tuple[str, ...] = (),
    ) -> None:
        super().__init__(f"{tool_name} input failed contract validation")
        self.tool_name = tool_name
        self.cause = cause
        self.cause_type = cause.__class__.__name__
        self.path_prefix = path_prefix


class ToolInputRepairError(ValueError):
    """Runtime input is schema-valid but needs a model-authored semantic repair."""

    def __init__(
        self,
        summary: str,
        *,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        normalized = summary.strip()
        if not normalized:
            raise ValueError("tool input repair error requires a summary")
        super().__init__(normalized)
        self.summary = normalized
        self.details = dict(details or {})


@dataclass(frozen=True, slots=True)
class ResourceClaim:
    resource_type: str
    resource_id: str = "*"
    access: ResourceAccess = "read"


type ResourceClaimBuilder = Callable[[ToolArgs], tuple[ResourceClaim, ...]]


@dataclass(frozen=True, slots=True)
class PluginCapabilitySource:
    """Product and account identity retained independently of the wire name."""

    package_id: str
    package_name: str
    installation_id: str
    connector_id: str
    connection_id: str
    account_label: str


@dataclass(frozen=True, slots=True)
class ToolCatalogSpec:
    """Versioned catalog metadata, independent from provider rendering."""

    namespace: str = "vestry"
    # Internal identity is independent of the provider-compatible wire name.
    capability_id: str | None = None
    plugin: PluginCapabilitySource | None = None
    server_instructions: str = ""
    contract_version: str = "1"
    exposure: ToolExposure = "direct"
    provider_compatibility: tuple[str, ...] = ()
    readiness: ToolReadiness = "ready"
    permission_class: Literal["read", "write", "dynamic"] = "read"
    resource_claims: tuple[ResourceClaim, ...] | ResourceClaimBuilder = ()
    open_input_schema_paths: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.capability_id is not None and (
            not self.capability_id.strip()
            or len(self.capability_id) > 1024
            or any(ord(char) < 32 for char in self.capability_id)
        ):
            raise ValueError("capability_id must be a bounded, nonempty identifier")


def always_true(_context: Any = None) -> bool:
    return True


@dataclass(frozen=True, slots=True)
class ToolSemanticsSpec:
    is_enabled: ToolRequestPredicate | None = None
    inputs_equivalent: InputComparator | None = None
    # Explicitly permits a completed tool call to execute while the provider
    # response is still streaming. Reserve this for idempotent, run-owned
    # checkpoint materialization; external actions remain sealed by default.
    can_execute_online: ToolArgumentPredicate | None = None
    is_destructive: ToolArgumentPredicate | None = None
    interrupt_behavior: Literal["cancel", "block"] = "block"
    deadline_seconds: float | None = None
    is_open_world: ToolRequestPredicate | None = None
    requires_user_interaction: bool = False
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ToolRuntimeSpec:
    """Physical execution and run-owned preparation contract for one tool."""

    execution_mode: ExecutionMode = ExecutionMode.READ
    logical_identity_builder: ToolLogicalIdentityBuilder | None = None
    prepare_arguments: ToolRuntimeArgumentPreparer | None = None
    # Tools reading the complete response evidence must wait for native tool receipts.
    requires_committed_response: bool = False
    # A typed preparer may own validation instead of the generic schema gate.
    # It must reject invalid input with ToolInputContractError before dispatch.
    input_validation: Literal["schema", "preparation"] = "schema"

    def __post_init__(self):
        if self.input_validation == "preparation" and self.prepare_arguments is None:
            raise ValueError("preparation-owned input requires an argument preparer")


@dataclass(frozen=True, slots=True)
class ToolApprovalResolutionContext:
    """Trusted identity of the user decision for one pending tool invocation."""

    actor_id: str
    session_id: str
    call_id: str
    tool_name: str


type ToolApprovalResolver = Callable[
    [ToolArgs, dict[str, str], ToolApprovalResolutionContext], ToolArgs
]
type ToolApprovalDiscarder = Callable[[ToolArgs, ToolApprovalResolutionContext], None]


@dataclass(frozen=True, slots=True)
class ToolPermissionSpec:
    validate_input: InputValidator | None = None
    check_permissions: PermissionChecker | None = None
    prepare_permission_matcher: PermissionMatcherFactory | None = None
    resolve_approval: ToolApprovalResolver | None = None
    discard_approval: ToolApprovalDiscarder | None = None


@dataclass(frozen=True, slots=True)
class ToolResultSpec:
    """Producer output and projections; evidence is owned by its materializer.

    ``validate_output`` decodes untyped handler results when needed. Handlers
    that construct their typed result directly do not need a second decoder.
    """

    output_schema: Mapping[str, Any] | None = None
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
    preview_projector: ReferencePreviewProjector | None = None
    event_projector: ModelOutputProjector | None = None
    snapshot_policy: ToolResultSnapshotPolicy = ToolResultSnapshotPolicy.WHEN_EVIDENCE
    restore_output: (
        Callable[[dict[str, Any], ToolRuntimePreparationContext], Awaitable[None]]
        | None
    ) = None
    # Converts a canonical successful tool result into an Automation's terminal
    # publication draft. The resolver may also stage run memory before returning.
    # ``None`` means this result is non-terminal (for example, a blocked commit).
    automation_completion_resolver: AutomationCompletionResolver | None = None

    @property
    def requires_proof_store(self) -> bool:
        return (
            self.snapshot_policy is ToolResultSnapshotPolicy.REQUIRED
            or self.restore_output is not None
        )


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
    model_activity_title: bool = False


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
    payload: Mapping[str, Any] | None = None
    payload_builder: Callable[[Any], dict[str, Any]] | None = None

    def render(self, context: Any = None) -> dict[str, Any]:
        if self.payload_builder is not None:
            return dict(self.payload_builder(context))
        if self.payload is not None:
            rendered = thaw_json_value(self.payload)
            if isinstance(rendered, dict):
                return rendered
            raise TypeError("native tool payload must be a JSON object")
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
class ToolSearchDocument:
    """Derived static discovery data shared by immutable catalog views."""

    schema_bytes: int
    terms: Mapping[str, int]
    length: int


@dataclass(frozen=True, slots=True)
class ToolDef:
    name: str
    input_schema: Mapping[str, Any] | None
    handler: ToolHandler | NativeToolAdapter | None
    description_builder: ToolDescriptionBuilder = ""
    prompt_builder: ToolPromptBuilder | None = None
    semantics: ToolSemanticsSpec = field(default_factory=ToolSemanticsSpec)
    runtime: ToolRuntimeSpec = field(default_factory=ToolRuntimeSpec)
    permissions: ToolPermissionSpec = field(default_factory=ToolPermissionSpec)
    results: ToolResultSpec = field(default_factory=ToolResultSpec)
    display: ToolDisplaySpec = field(default_factory=ToolDisplaySpec)
    evidence: ToolEvidenceSpec = field(default_factory=ToolEvidenceSpec)
    catalog: ToolCatalogSpec = field(default_factory=ToolCatalogSpec)
    _frozen: bool = field(default=False, init=False, repr=False, compare=False)
    _execution_contract_validated: bool = field(
        default=False, init=False, repr=False, compare=False
    )
    _schema_digest: str | None = field(
        default=None, init=False, repr=False, compare=False
    )
    _contract_digest: str | None = field(
        default=None, init=False, repr=False, compare=False
    )
    _search_document: ToolSearchDocument | None = field(
        default=None, init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if not 1 <= len(self.name) <= 64 or any(
            not ((character.isascii() and character.isalnum()) or character in "_-")
            for character in self.name
        ):
            raise ValueError(
                "tool name must be 1..64 ASCII letters, digits, underscores, or hyphens"
            )

    @property
    def tool_ref(self) -> str:
        return (
            f"{self.catalog.capability_id or self.name}@{self.catalog.contract_version}"
        )

    @property
    def schema_digest(self) -> str:
        if self._schema_digest is not None:
            return self._schema_digest
        input_schema = (
            self.input_schema
            if self.input_schema is not None
            else {"type": "object", "properties": {}}
        )
        encoded = json.dumps(
            thaw_json_value(input_schema),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return f"sha256:{hashlib.sha256(encoded).hexdigest()}"

    @property
    def contract_digest(self) -> str:
        """Hash the declarative contract consumed by the execution runtime.

        Direct Python callable behavior is fingerprinted from stable code and
        closure semantics; live service identities are retained only in the
        in-memory snapshot. Changes in transitive service behavior remain an
        explicit contract change and require ``contract_version`` to advance.
        """

        if self._contract_digest is not None:
            return self._contract_digest
        claims = self.catalog.resource_claims
        if callable(claims):
            rendered_claims: object = {
                "builder": callable_contract_digest(claims),
            }
        else:
            rendered_claims = [
                {
                    "resource_type": claim.resource_type,
                    "resource_id": claim.resource_id,
                    "access": claim.access,
                }
                for claim in claims
            ]
        payload = {
            "tool_ref": self.tool_ref,
            **({"wire_name": self.name} if self.catalog.capability_id else {}),
            "description": self.render_description(),
            "description_builder": (
                callable_contract_digest(self.description_builder)
                if callable(self.description_builder)
                else None
            ),
            "prompt": self.render_prompt(),
            "prompt_builder": (
                callable_contract_digest(self.prompt_builder)
                if callable(self.prompt_builder)
                else None
            ),
            "input_schema": thaw_json_value(self.input_schema),
            "output_schema": thaw_json_value(self.results.output_schema),
            "catalog": {
                "namespace": self.catalog.namespace,
                **(
                    {"plugin": asdict(self.catalog.plugin)}
                    if self.catalog.plugin is not None
                    else {}
                ),
                **(
                    {"server_instructions": self.catalog.server_instructions}
                    if self.catalog.server_instructions
                    else {}
                ),
                **(
                    {"capability_id": self.catalog.capability_id}
                    if self.catalog.capability_id
                    else {}
                ),
                "exposure": self.catalog.exposure,
                "provider_compatibility": self.catalog.provider_compatibility,
                "readiness": self.catalog.readiness,
                "permission_class": self.catalog.permission_class,
                "resource_claims": rendered_claims,
                "open_input_schema_paths": self.catalog.open_input_schema_paths,
            },
            "semantics": {
                "interrupt_behavior": self.semantics.interrupt_behavior,
                "deadline_seconds": self.semantics.deadline_seconds,
                "requires_user_interaction": (self.semantics.requires_user_interaction),
                "aliases": self.semantics.aliases,
                "enablement_policy": callable_contract_digest(
                    self.semantics.is_enabled
                ),
                "inputs_equivalent": callable_contract_digest(
                    self.semantics.inputs_equivalent
                ),
                "can_execute_online": callable_contract_digest(
                    self.semantics.can_execute_online
                ),
                "destructive_policy": callable_contract_digest(
                    self.semantics.is_destructive
                ),
                "open_world_policy": callable_contract_digest(
                    self.semantics.is_open_world
                ),
            },
            "runtime": {
                **(
                    {"input_validation": "preparation"}
                    if self.runtime.input_validation == "preparation"
                    else {}
                ),
                **({"requires_committed_response": True} if self.runtime.requires_committed_response else {}),
                "execution_mode": self.runtime.execution_mode,
                "logical_identity_builder": callable_contract_digest(
                    self.runtime.logical_identity_builder
                ),
                "prepare_arguments": callable_contract_digest(
                    self.runtime.prepare_arguments
                ),
            },
            "permissions": {
                "input_validator": callable_contract_digest(
                    self.permissions.validate_input
                ),
                "permission_checker": callable_contract_digest(
                    self.permissions.check_permissions
                ),
                "permission_matcher": callable_contract_digest(
                    self.permissions.prepare_permission_matcher
                ),
                "approval_resolver": callable_contract_digest(
                    self.permissions.resolve_approval
                ),
                "approval_discarder": callable_contract_digest(
                    self.permissions.discard_approval
                ),
            },
            "results": {
                "output_validator": callable_contract_digest(
                    self.results.validate_output
                ),
                "persist_above_chars": self.results.persist_above_chars,
                "never_persist": self.results.never_persist,
                "fetch_tool_name": self.results.fetch_tool_name,
                "reference_kind": self.results.reference_kind,
                "model_view": self.results.model_view,
                "model_projector": callable_contract_digest(
                    self.results.model_projector
                ),
                "event_projector": callable_contract_digest(
                    self.results.event_projector
                ),
                "snapshot_policy": self.results.snapshot_policy,
                "automation_completion_resolver": callable_contract_digest(
                    self.results.automation_completion_resolver
                ),
            },
            "display": {
                "user_facing_name": self.display.user_facing_name,
                "group": self.display.group,
                "search_hint": self.display.search_hint,
                "capability_kind": self.display.capability_kind,
                "interaction_kind": self.display.interaction_kind,
                "activity_surface": self.display.activity_surface,
                "result_surface": self.display.result_surface,
                "collapse_kind": self.display.collapse_kind,
                "result_kind": self.display.result_kind,
                "transparent_wrapper": self.display.transparent_wrapper,
                "render_grouped": self.display.render_grouped,
                "activity_description": callable_contract_digest(
                    self.display.activity_description
                ),
                "tool_use_summary": callable_contract_digest(
                    self.display.tool_use_summary
                ),
                "result_summary": callable_contract_digest(self.display.result_summary),
                "error_summary": callable_contract_digest(self.display.error_summary),
                "rejection_summary": callable_contract_digest(
                    self.display.rejection_summary
                ),
                "tag_builder": callable_contract_digest(self.display.tag_builder),
            },
            "evidence": {
                "extractors": [
                    callable_contract_digest(extractor)
                    for extractor in self.evidence.extractors
                ],
                "source_override": self.evidence.source_override,
                "default_summary": self.evidence.default_summary,
                "requires_evidence": self.evidence.requires_evidence,
                "fail_on_unresolved_locator": (
                    self.evidence.fail_on_unresolved_locator
                ),
                "empty_result_policy": callable_contract_digest(
                    self.evidence.is_empty_result
                ),
            },
            "handler": (
                {
                    "native_name": self.handler.name,
                    "native_payload": thaw_json_value(self.handler.payload),
                    "native_payload_builder": callable_contract_digest(
                        self.handler.payload_builder
                    ),
                }
                if isinstance(self.handler, NativeToolAdapter)
                else callable_contract_digest(self.custom_handler)
            ),
        }
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return f"sha256:{hashlib.sha256(encoded).hexdigest()}"

    def supports_provider(self, provider: str | None) -> bool:
        compatibility = self.catalog.provider_compatibility
        return not compatibility or provider is None or provider in compatibility

    @property
    def is_read_only(self) -> bool:
        """Return whether business policy classifies this capability as read-only.

        This property is intentionally permission-only. Physical execution is
        owned independently by ``runtime.execution_mode``; orchestration code
        must not use this property for retry, coalescing, or side-effect state.
        """

        return self.catalog.permission_class != "write"

    @property
    def execution_mode(self) -> ExecutionMode:
        return self.runtime.execution_mode

    def resolve_logical_identity(
        self,
        arguments: ToolArgs,
    ) -> ToolLogicalIdentity | None:
        builder = self.runtime.logical_identity_builder
        if builder is None:
            return None
        identity = builder(dict(arguments))
        if isinstance(identity, str):
            normalized = identity.strip()
            if not normalized:
                raise ValueError("tool logical identity cannot be blank")
            return normalized
        if isinstance(identity, Mapping):
            if not identity:
                raise ValueError("tool logical identity cannot be empty")
            frozen = freeze_json_value(identity)
            if not isinstance(frozen, Mapping):
                raise TypeError("tool logical identity must be a JSON object")
            return frozen
        raise TypeError("tool logical identity builder must return a string or object")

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
        return (
            candidate in (self.name, self.catalog.capability_id, self.tool_ref)
            or candidate in self.semantics.aliases
        )

    def render_tool(self, context: Any = None) -> dict[str, Any]:
        if isinstance(self.handler, NativeToolAdapter):
            return self.handler.render(context)

        input_schema = (
            self.input_schema
            if self.input_schema is not None
            else {"type": "object", "properties": {}}
        )
        parameters = thaw_json_value(input_schema)
        if not isinstance(parameters, dict):
            raise TypeError("tool input schema must be a JSON object")
        description = self.render_description(context)
        if self.display.model_activity_title:
            parameters["properties"]["activity_title"] = (
                ToolActivityTitle.model_json_schema()
            )
            description += (
                "\nWrite activity_title from the arguments of this specific call. "
                "Describe the operation and its target in plain language. Match the "
                "level of detail returned: sorting keeps individual records; grouping "
                "and calculating totals produces a summary. Describe a selection by "
                "what its filter actually tests. A keyword match establishes a text "
                "match only. Leave the broader purpose, inferred classifications, "
                "financial amounts and conclusions for the answer."
            )
        return {
            "type": "function",
            "name": self.name,
            "description": description,
            "parameters": parameters,
            "strict": False,
        }

    def with_aliases(self, *aliases: str) -> ToolDef:
        merged_aliases = tuple(dict.fromkeys((*self.semantics.aliases, *aliases)))
        return replace(
            self,
            semantics=replace(self.semantics, aliases=merged_aliases),
        )

    def freeze_contract(self) -> ToolDef:
        """Freeze and fingerprint once; safe to share across run-owned views."""
        if self._frozen:
            return self

        input_schema = (
            freeze_json_value(self.input_schema)
            if self.input_schema is not None
            else None
        )
        if input_schema is not None and not isinstance(input_schema, Mapping):
            raise TypeError("tool input schema must be a JSON object")

        output_schema = (
            freeze_json_value(self.results.output_schema)
            if self.results.output_schema is not None
            else None
        )
        if output_schema is not None and not isinstance(output_schema, Mapping):
            raise TypeError("tool output schema must be a JSON object")

        handler = self.handler
        if isinstance(handler, NativeToolAdapter) and handler.payload is not None:
            payload = freeze_json_value(handler.payload)
            if not isinstance(payload, Mapping):
                raise TypeError("native tool payload must be a JSON object")
            handler = replace(handler, payload=payload)

        frozen = replace(
            self,
            input_schema=input_schema,
            handler=handler,
            results=replace(
                self.results,
                output_schema=output_schema,
            ),
        )
        object.__setattr__(frozen, "_schema_digest", frozen.schema_digest)
        object.__setattr__(frozen, "_contract_digest", frozen.contract_digest)
        object.__setattr__(frozen, "_frozen", True)
        return frozen


class LazyToolHandlerBindings(Mapping[str, ToolHandler]):
    """Run-owned wrappers, allocated on first access without copying the catalog."""

    def __init__(
        self,
        origins: Mapping[str, ToolHandler],
        factory: Callable[[str, ToolHandler], ToolHandler],
    ) -> None:
        self.origins = origins
        self._factory = factory
        self._bound: dict[str, ToolHandler] = {}

    def __getitem__(self, name: str) -> ToolHandler:
        if name not in self._bound:
            origin = self.origins[name]
            wrapper = self._factory(name, origin)
            if not is_runtime_tool_handler_wrapper(wrapper, origin=origin):
                raise TypeError("lazy runtime handler must preserve its origin")
            self._bound[name] = wrapper
        return self._bound[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self.origins)

    def __len__(self) -> int:
        return len(self.origins)

    def __contains__(self, name: object) -> bool:
        return name in self.origins

    @property
    def bound_count(self) -> int:
        return len(self._bound)
