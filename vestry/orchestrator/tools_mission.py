"""Native tools for the durable Financial Mission control plane."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    model_validator,
)

from vestry.config import get_settings
from vestry.mission.contracts import (
    CreateFinancialMission,
    FinancialMission,
    FinancialMissionAcceptanceClause,
    FinancialMissionEvent,
    FinancialMissionNodeProgressUpdate,
    FinancialMissionProjection,
    FinancialMissionStatus,
    ReplaceFinancialMissionGraph,
    UpdateFinancialMissionProgress,
    project_financial_mission,
)
from vestry.mission.public_contracts import (
    FinancialMissionDefinitionChanges,
    validate_public_acceptance_contract,
)
from vestry.orchestrator.mission_tool_names import (
    FINANCIAL_MISSION_MANAGE_TOOL_NAME,
    FINANCIAL_MISSION_QUERY_TOOL_NAME,
)
from vestry.orchestrator.runtime_context import (
    get_runtime_active_ledger_id,
    get_runtime_session_id,
    get_runtime_user_id,
)
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolPermissionSpec,
    ToolResultSpec,
    ToolRuntimeSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_outcome import (
    ToolRuntimeFatalError,
)
from vestry.orchestrator.tool_policy import PermissionDecision, ToolPermissionContext
from vestry.orchestrator.tool_runtime_context import get_active_tool_runtime_state

if TYPE_CHECKING:
    from vestry.mission.service import FinancialMissionService

_DEFAULT_LIST_LIMIT = 20
_MAX_LIST_LIMIT = 100
_DEFAULT_EVENT_LIMIT = 100
_MAX_EVENT_LIMIT = 200


class _ToolContract(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        str_strip_whitespace=True,
    )


def _provider_object_schema(adapter: TypeAdapter[Any]) -> dict[str, Any]:
    """Keep discriminated-union schemas valid for strict function providers."""

    schema = adapter.json_schema()
    if schema.get("type") == "object":
        return schema
    definitions = schema.get("$defs")
    property_variants: dict[str, list[dict[str, Any]]] = {}
    branch_required: list[set[str]] = []
    if isinstance(definitions, Mapping):
        for branch in schema.get("oneOf", ()):
            if not isinstance(branch, Mapping):
                continue
            reference = branch.get("$ref")
            if not isinstance(reference, str) or not reference.startswith("#/$defs/"):
                continue
            definition = definitions.get(reference.removeprefix("#/$defs/"))
            properties = (
                definition.get("properties")
                if isinstance(definition, Mapping)
                else None
            )
            if isinstance(properties, Mapping):
                branch_required.append(set(definition.get("required", ())))
                for name, property_schema in properties.items():
                    variants = property_variants.setdefault(str(name), [])
                    if property_schema not in variants:
                        variants.append(dict(property_schema))
    return {
        **schema,
        "type": "object",
        # Keep the action-specific oneOf authoritative, while exposing usable
        # field types at the object root instead of unconstrained placeholders.
        "properties": {
            name: variants[0] if len(variants) == 1 else {"anyOf": variants}
            for name, variants in property_variants.items()
        },
        "required": sorted(set.intersection(*branch_required)),
        "additionalProperties": False,
    }


class _MissionListQuery(_ToolContract):
    action: Literal["list"]
    ledger_id: UUID | None = None
    statuses: tuple[FinancialMissionStatus, ...] | None = None
    limit: int = Field(default=_DEFAULT_LIST_LIMIT, ge=1, le=_MAX_LIST_LIMIT)
    cursor: str | None = Field(default=None, min_length=1)


class _MissionGetQuery(_ToolContract):
    action: Literal["get"]
    mission_id: UUID


class _MissionBySessionQuery(_ToolContract):
    action: Literal["by_session"]
    session_id: str | None = Field(default=None, min_length=1)


class _MissionEventsQuery(_ToolContract):
    action: Literal["events"]
    mission_id: UUID
    after_seq: int = Field(default=0, ge=0)
    limit: int = Field(default=_DEFAULT_EVENT_LIMIT, ge=1, le=_MAX_EVENT_LIMIT)


FinancialMissionQueryArgs = Annotated[
    _MissionListQuery | _MissionGetQuery | _MissionBySessionQuery | _MissionEventsQuery,
    Field(discriminator="action"),
]
_QUERY_ARGS = TypeAdapter(FinancialMissionQueryArgs)


class _MissionCreate(_ToolContract):
    action: Literal["create"]
    command_id: str = Field(min_length=1, max_length=191)
    objective: str = Field(min_length=1, max_length=4_000)
    acceptance_clauses: tuple[FinancialMissionAcceptanceClause, ...] = ()
    token_budget: int | None = Field(default=None, gt=0)
    deadline_at: datetime | None = None
    graph: ReplaceFinancialMissionGraph

    @model_validator(mode="after")
    def validate_acceptance(self) -> _MissionCreate:
        validate_public_acceptance_contract(self.acceptance_clauses)
        return self


class _MissionUpdateDefinition(_ToolContract):
    action: Literal["update_definition"]
    command_id: str = Field(min_length=1, max_length=191)
    mission_id: UUID
    expected_version: int = Field(ge=1)
    changes: FinancialMissionDefinitionChanges
    graph: ReplaceFinancialMissionGraph | None = None


class _MissionReplaceGraph(_ToolContract):
    action: Literal["replace_graph"]
    command_id: str = Field(min_length=1, max_length=191)
    mission_id: UUID
    expected_version: int = Field(ge=1)
    graph: ReplaceFinancialMissionGraph


class _MissionUpdateProgress(_ToolContract):
    action: Literal["update_progress"]
    command_id: str = Field(min_length=1, max_length=191)
    mission_id: UUID
    expected_version: int = Field(ge=1)
    updates: tuple[FinancialMissionNodeProgressUpdate, ...] = Field(min_length=1)


class _MissionCancel(_ToolContract):
    action: Literal["cancel"]
    command_id: str = Field(min_length=1, max_length=191)
    mission_id: UUID
    expected_version: int = Field(ge=1)


class _MissionReopen(_ToolContract):
    action: Literal["reopen"]
    command_id: str = Field(min_length=1, max_length=191)
    mission_id: UUID
    expected_version: int = Field(ge=1)


FinancialMissionManageArgs = Annotated[
    _MissionCreate
    | _MissionUpdateDefinition
    | _MissionReplaceGraph
    | _MissionUpdateProgress
    | _MissionCancel
    | _MissionReopen,
    Field(discriminator="action"),
]
_MANAGE_ARGS = TypeAdapter(FinancialMissionManageArgs)


class FinancialMissionQueryResult(_ToolContract):
    action: Literal["list", "get", "by_session", "events"]
    summary: str
    availability: Literal["available", "unavailable"] = "available"
    missions: tuple[FinancialMission, ...] = ()
    mission: FinancialMissionProjection | None = None
    events: tuple[FinancialMissionEvent, ...] = ()
    next_cursor: str | None = None
    next_after_seq: int = Field(default=0, ge=0)
    has_more: bool = False


class FinancialMissionManageResult(_ToolContract):
    action: Literal[
        "create",
        "update_definition",
        "replace_graph",
        "update_progress",
        "cancel",
        "reopen",
    ]
    summary: str
    mission: FinancialMissionProjection
    event: FinancialMissionEvent
    already_applied: bool = False


def _financial_mission_tool_enabled(request: object) -> bool:
    return (
        get_settings().financial_missions_enabled
        and getattr(request, "mode", None) == "financial_mission"
    )


def _require_user_id() -> str:
    user_id = get_runtime_user_id()
    if not user_id:
        raise RuntimeError("Financial Mission tools require an authenticated Chat user")
    return user_id


def _required_session_id(explicit: str | None) -> str:
    session_id = explicit or get_runtime_session_id()
    if not session_id:
        raise ValueError("session_id is required outside an active Chat session")
    return session_id


def _require_active_ledger_id() -> UUID:
    raw_ledger_id = get_runtime_active_ledger_id()
    if not raw_ledger_id:
        raise RuntimeError(
            "Financial Mission creation requires an active Ledger in Chat"
        )
    try:
        return UUID(raw_ledger_id)
    except ValueError as exc:
        raise RuntimeError("The active Ledger id is invalid") from exc


def _query_result_payload(result: FinancialMissionQueryResult) -> dict[str, Any]:
    return result.model_dump(mode="json")


def _manage_result_payload(result: FinancialMissionManageResult) -> dict[str, Any]:
    return result.model_dump(mode="json")


def _project_mission_for_model(value: dict[str, Any]) -> dict[str, Any]:
    """Keep actionable Mission state; persistence/WS retain the full projection."""

    projected = dict(value)
    projection = projected.get("mission")
    if not isinstance(projection, dict):
        return projected
    database_fields = {
        "user_id",
        "mission_id",
        "created_at",
        "updated_at",
        "completed_at",
        "input_fingerprint",
        "executed_input_fingerprint",
        "output_fingerprint",
        "content_hash",
        "created_version",
        "updated_version",
        "outcome_evaluation_plan",
    }
    nested = {
        "mission": {
            key: item
            for key, item in projection["mission"].items()
            if key not in database_fields
        },
        **{
            name: [
                {
                    key: item
                    for key, item in record.items()
                    if key not in database_fields
                }
                for record in projection[name]
                if name != "nodes" or record.get("status") != "cancelled"
            ]
            for name in ("nodes", "edges", "resources")
        },
    }
    projected["mission"] = nested
    return projected


def _query_model_projector(output: Any) -> dict[str, Any]:
    payload = FinancialMissionQueryResult.model_validate(output).model_dump(mode="json")
    payload = _project_mission_for_model(payload)
    payload["missions"] = [
        {key: value for key, value in item.items() if key != "user_id"}
        if isinstance(item, dict)
        else item
        for item in payload["missions"]
    ]
    payload["events"] = [
        {key: value for key, value in item.items() if key != "user_id"}
        if isinstance(item, dict)
        else item
        for item in payload["events"]
    ]
    return payload


def _manage_model_projector(output: Any) -> dict[str, Any]:
    payload = FinancialMissionManageResult.model_validate(output).model_dump(
        mode="json"
    )
    payload = _project_mission_for_model(payload)
    event = payload.get("event")
    if isinstance(event, dict):
        payload["event"] = {
            "seq": event["seq"],
            "event_type": event["event_type"],
        }
    return payload


def _allow_mission_management(
    _context: ToolPermissionContext,
) -> PermissionDecision:
    # Mission commands update the durable analysis control plane. They do not
    # execute a ledger proposal or an external side effect, so they are not a
    # user-interaction gate.
    return PermissionDecision.allow()


def _mission_write_claims(arguments: dict[str, Any]) -> tuple[ResourceClaim, ...]:
    mission_id = arguments.get("mission_id")
    if mission_id is not None:
        resource_id = str(mission_id)
    else:
        resource_id = f"ledger:{_require_active_ledger_id()}"
    return (ResourceClaim("financial_mission", resource_id, "write"),)


def make_financial_mission_tool_defs(
    service: FinancialMissionService,
) -> tuple[ToolDef, ToolDef]:
    """Build the owner-scoped query and mutation tools for Chat."""

    async def query_handler(arguments: dict[str, Any]) -> dict[str, Any]:
        args = _QUERY_ARGS.validate_python(arguments)
        user_id = _require_user_id()

        if isinstance(args, _MissionListQuery):
            missions = await service.list_missions(
                user_id=user_id,
                ledger_id=args.ledger_id,
                statuses=args.statuses,
                limit=args.limit + 1,
                cursor=args.cursor,
            )
            page = tuple(missions[: args.limit])
            has_more = len(missions) > args.limit
            return _query_result_payload(
                FinancialMissionQueryResult(
                    action=args.action,
                    summary=f"Loaded {len(page)} Financial Missions.",
                    missions=page,
                    next_cursor=(str(page[-1].id) if has_more else None),
                    has_more=has_more,
                )
            )

        if isinstance(args, _MissionGetQuery):
            mission = await service.get_mission(
                user_id=user_id,
                mission_id=args.mission_id,
            )
            return _query_result_payload(
                FinancialMissionQueryResult(
                    action=args.action,
                    summary=(
                        "Loaded the Financial Mission."
                        if mission is not None
                        else "No matching Financial Mission was found."
                    ),
                    availability="available" if mission is not None else "unavailable",
                    mission=mission,
                )
            )

        if isinstance(args, _MissionBySessionQuery):
            mission = await service.get_mission_by_origin_session(
                user_id=user_id,
                origin_session_id=_required_session_id(args.session_id),
            )
            return _query_result_payload(
                FinancialMissionQueryResult(
                    action=args.action,
                    summary=(
                        "Loaded the Financial Mission attached to this Chat."
                        if mission is not None
                        else "This Chat has no attached Financial Mission."
                    ),
                    availability="available" if mission is not None else "unavailable",
                    mission=mission,
                )
            )

        events = await service.read_events(
            user_id=user_id,
            mission_id=args.mission_id,
            after_seq=args.after_seq,
            limit=args.limit + 1,
        )
        page = tuple(events[: args.limit])
        return _query_result_payload(
            FinancialMissionQueryResult(
                action=args.action,
                summary=f"Loaded {len(page)} Financial Mission events.",
                events=page,
                next_after_seq=(page[-1].seq if page else args.after_seq),
                has_more=len(events) > args.limit,
            )
        )

    async def manage_handler(arguments: dict[str, Any]) -> dict[str, Any]:
        args = _MANAGE_ARGS.validate_python(arguments)
        user_id = _require_user_id()
        runtime_state = get_active_tool_runtime_state()
        binding = (
            runtime_state.financial_mission_binding
            if runtime_state is not None
            else None
        )
        if isinstance(args, _MissionCreate):
            if binding is not None:
                raise ToolRuntimeFatalError(
                    "This Chat turn is already bound to a Financial Mission"
                )
        elif binding is not None and str(args.mission_id) != binding.mission_id:
            raise ToolRuntimeFatalError(
                "Financial Mission mutations must target the Mission bound to this "
                "Chat turn"
            )

        if isinstance(args, _MissionCreate):
            # The service owns mission identity and pins the Ledger revision it
            # reads; the tool only supplies the turn's scope and the plan.
            command = CreateFinancialMission(
                user_id=user_id,
                ledger_id=_require_active_ledger_id(),
                origin_session_id=_required_session_id(None),
                objective=args.objective,
                acceptance_clauses=args.acceptance_clauses,
                token_budget=args.token_budget,
                deadline_at=args.deadline_at,
            )
            commit = await service.create_mission(
                command,
                command_id=args.command_id,
                graph=args.graph,
            )
        elif isinstance(args, _MissionUpdateDefinition):
            commit = await service.update_definition(
                user_id=user_id,
                mission_id=args.mission_id,
                expected_version=args.expected_version,
                command_id=args.command_id,
                changes=args.changes.to_domain(),
                graph=args.graph,
            )
        elif isinstance(args, _MissionReplaceGraph):
            commit = await service.replace_graph(
                user_id=user_id,
                mission_id=args.mission_id,
                expected_version=args.expected_version,
                command_id=args.command_id,
                graph=args.graph,
            )
        elif isinstance(args, _MissionUpdateProgress):
            commit = await service.update_progress(
                user_id=user_id,
                mission_id=args.mission_id,
                command=UpdateFinancialMissionProgress(
                    expected_version=args.expected_version,
                    command_id=args.command_id,
                    updates=args.updates,
                ),
            )
        elif isinstance(args, _MissionCancel):
            commit = await service.cancel_mission(
                user_id=user_id,
                mission_id=args.mission_id,
                expected_version=args.expected_version,
                command_id=args.command_id,
            )
        else:
            commit = await service.resume_mission(
                user_id=user_id,
                mission_id=args.mission_id,
                expected_version=args.expected_version,
                command_id=args.command_id,
            )

        result = FinancialMissionManageResult(
            action=args.action,
            summary=(
                f"Financial Mission command {args.action} committed at "
                f"version {commit.snapshot.mission.version}."
            ),
            mission=project_financial_mission(commit.snapshot),
            event=commit.event,
            already_applied=commit.already_applied,
        )
        return _manage_result_payload(result)

    query = ToolDef(
        name=FINANCIAL_MISSION_QUERY_TOOL_NAME,
        input_schema=_provider_object_schema(_QUERY_ARGS),
        handler=query_handler,
        description_builder=(
            "Inspect durable Financial Missions for the current user. Query by "
            "Mission id or Chat session, list Missions, or replay their ordered "
            "event stream. Use the returned version as expected_version for a "
            "subsequent mutation."
        ),
        results=ToolResultSpec(
            output_schema=FinancialMissionQueryResult.model_json_schema(),
            validate_output=FinancialMissionQueryResult.model_validate,
            model_projector=_query_model_projector,
        ),
        display=ToolDisplaySpec(
            user_facing_name="Financial Mission query",
            group="mission",
            capability_kind="read",
            collapse_kind="list",
            result_kind="document",
        ),
        catalog=ToolCatalogSpec(
            namespace="mission",
            contract_version="2",
            permission_class="read",
            resource_claims=(ResourceClaim("financial_mission", "*", "read"),),
        ),
        semantics=ToolSemanticsSpec(is_enabled=_financial_mission_tool_enabled),
    )

    manage = ToolDef(
        name=FINANCIAL_MISSION_MANAGE_TOOL_NAME,
        input_schema=_provider_object_schema(_MANAGE_ARGS),
        handler=manage_handler,
        description_builder=(
            "Create or revise a durable Financial Mission. Creation writes the "
            "objective and short node plan atomically. Nodes need node_key and title; "
            "add edges only for real dependencies. Acceptance clauses are optional "
            "explicit output requirements; the server evaluates all declared clauses. "
            "Later commands are optimistic, idempotent mutations: "
            "reuse a command_id only when retrying exactly the same command, and "
            "use the version from the last successful Mission result as "
            "expected_version. No pre-update query is needed. If a "
            "financial_mission_conflict is returned, query it again, rebuild the "
            "intended mutation against the new snapshot, and submit it with a new "
            "command_id; changing arguments is never an exact retry. During the "
            "owning Chat turn, use update_progress to atomically finish the current "
            "node and start the next ready node; at most one node may be running. "
            "Mission completion is settled from the verified Chat terminal."
        ),
        semantics=ToolSemanticsSpec(is_enabled=_financial_mission_tool_enabled),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        permissions=ToolPermissionSpec(
            check_permissions=_allow_mission_management,
        ),
        results=ToolResultSpec(
            output_schema=FinancialMissionManageResult.model_json_schema(),
            validate_output=FinancialMissionManageResult.model_validate,
            model_projector=_manage_model_projector,
        ),
        display=ToolDisplaySpec(
            user_facing_name="Financial Mission",
            group="mission",
            capability_kind="action",
            collapse_kind="default",
            result_kind="document",
        ),
        catalog=ToolCatalogSpec(
            namespace="mission",
            contract_version="2",
            permission_class="write",
            resource_claims=_mission_write_claims,
        ),
    )
    return query, manage


__all__ = [
    "FINANCIAL_MISSION_MANAGE_TOOL_NAME",
    "FINANCIAL_MISSION_QUERY_TOOL_NAME",
    "FinancialMissionManageResult",
    "FinancialMissionQueryResult",
    "make_financial_mission_tool_defs",
]
