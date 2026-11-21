"""Actor-owned declaration-based plugin installation and connection controls.

Catalog reads never start transports. Explicit connection refresh performs
discovery; ordinary tool execution remains in the runtime permission pipeline.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from vestry.plugins.platform.models import (
    ApprovalMode,
    CapabilityPolicy,
    Connection,
    ConnectionStatus,
    ConnectorSpec,
    Installation,
    PluginManifest,
    PluginPlatformError,
)
from vestry.plugins.platform.packages import MAX_ARCHIVE_BYTES
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.runtime.plugin_mentions import PLUGIN_MENTION_DEFINITIONS


class PluginRoute(APIRoute):
    """Credential-bearing config errors must not echo request input."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def safe_handler(request: Request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "invalid_plugin_request",
                        "issues": [
                            {"location": error["loc"], "type": error["type"]}
                            for error in exc.errors()
                        ],
                    },
                ) from None

        return safe_handler


class PluginValidationIssue(BaseModel):
    location: list[str | int]
    type: str


class PluginValidationDetail(BaseModel):
    code: Literal["invalid_plugin_request"]
    issues: list[PluginValidationIssue]


class PluginValidationErrorResponse(BaseModel):
    detail: PluginValidationDetail


router = APIRouter(
    prefix="/plugins",
    tags=["Plugin Platform"],
    route_class=PluginRoute,
    responses={422: {"model": PluginValidationErrorResponse}},
)
User = Annotated[CurrentUser, Depends(get_current_user)]


def platform():
    from vestry.plugins.platform.runtime import get_plugin_platform

    return get_plugin_platform()


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InstallRequest(Input):
    manifest: PluginManifest


class InstallationMutation(Input):
    expected_generation: int = Field(ge=1)


class EnabledRequest(InstallationMutation):
    enabled: bool


class ConnectionCommand(Input):
    expected_installation_generation: int = Field(ge=1)


class ConnectionConfiguration(ConnectionCommand):
    config: ConnectorSpec
    account_label: str = Field(default="", max_length=256)
    access_token: SecretStr | None = Field(default=None, min_length=1, max_length=16384)
    approval_mode: ApprovalMode = "prompt"
    tool_policy: CapabilityPolicy | None = None


class CreateConnectionRequest(ConnectionConfiguration):
    action: Literal["create"]


class UpdateConnectionRequest(ConnectionConfiguration):
    action: Literal["update"]
    connection_id: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=1)


class BindConnectionRequest(ConnectionCommand):
    action: Literal["bind"]
    connection_id: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=1)


ConnectionRequest = Annotated[
    CreateConnectionRequest | UpdateConnectionRequest | BindConnectionRequest,
    Field(discriminator="action"),
]
ConnectionAction = Literal[
    "connect", "refresh", "reconnect", "configure", "retry", "upgrade"
]


class ConnectorView(BaseModel):
    id: str
    config: ConnectorSpec
    connection_id: str | None
    revision: int | None
    status: ConnectionStatus | Literal["not_connected"]
    error_code: str | None
    next_action: ConnectionAction | None
    account_label: str
    has_credentials: bool
    approval_mode: ApprovalMode
    tool_policy: CapabilityPolicy


class SkillView(BaseModel):
    id: str
    name: str
    description: str


class PluginView(BaseModel):
    id: str
    generation: int | None
    package_id: str
    name: str
    description: str
    overview: str
    version: str
    publisher: str | None
    builtin: bool
    enabled: bool
    status: Literal[
        "builtin",
        "disabled",
        "quarantined",
        "unavailable",
        "needs_connection",
        "configured",
        "ready",
        "error",
        "disconnected",
        "unsupported",
    ]
    connectors: list[ConnectorView]
    skills: list[SkillView]


class CatalogPage(BaseModel):
    items: list[PluginView]
    total: int
    next_offset: int | None
    local_execution_allowed: bool


class SavedConnectionView(BaseModel):
    id: str
    revision: int
    connector_id: str
    account_label: str
    transport: Literal["stdio", "http"]
    status: ConnectionStatus
    error_code: str | None
    next_action: ConnectionAction | None
    enabled: bool
    approval_mode: ApprovalMode
    tool_policy: CapabilityPolicy


class ConnectionPage(BaseModel):
    items: list[SavedConnectionView]
    total: int
    next_offset: int | None


def _error(exc: PluginPlatformError) -> HTTPException:
    code = exc.code
    status = 404 if code.endswith("_not_found") else 409
    detail = {"code": code}
    if code in {"plugin_connection_changed", "plugin_installation_changed"}:
        detail["message"] = (
            "These settings changed in another session. "
            "Reopen Manage to load the latest settings before saving."
        )
    return HTTPException(status_code=status, detail=detail)


def _allow_specs(runtime, specs) -> None:
    if not runtime.local_execution_allowed and any(
        item.transport == "stdio" or item.env_refs for item in specs
    ):
        raise HTTPException(
            status_code=403, detail={"code": "local_plugin_requires_desktop"}
        )


def _next_action(connection: Connection) -> ConnectionAction | None:
    if not connection.enabled or connection.status == "disconnected":
        return "reconnect"
    if connection.status == "unsupported":
        return "upgrade"
    if connection.status == "configured":
        return "refresh"
    if connection.status == "error":
        if connection.error_code == "plugin_credentials_unavailable":
            return "reconnect"
        if connection.error_code in {
            "plugin_http_destination_not_allowed",
            "plugin_environment_reference_not_allowed",
            "plugin_environment_reference_unavailable",
            "plugin_local_execution_unavailable",
        }:
            return "configure"
        return "retry"
    return None


def _view(runtime, actor: str, installation: Installation) -> PluginView:
    manifest = runtime.store.get_revision(installation.revision_id).manifest
    bindings = {item.connector_id: item.connection_id for item in installation.bindings}
    connectors = []
    for spec in manifest.connectors:
        connection_id = bindings.get(spec.id)
        connection = (
            runtime.store.get_connection(actor, connection_id)
            if connection_id
            else None
        )
        config = (
            ConnectorSpec.model_validate(
                {
                    **connection.model_dump(include=set(ConnectorSpec.model_fields)),
                    "id": spec.id,
                }
            )
            if connection
            else spec
        )
        connectors.append(
            ConnectorView(
                id=spec.id,
                config=config,
                connection_id=connection_id,
                revision=connection.revision if connection else None,
                status=(connection.status if connection.enabled else "disconnected")
                if connection
                else "not_connected",
                error_code=connection.error_code if connection else None,
                next_action=_next_action(connection) if connection else "connect",
                account_label=connection.account_label if connection else "",
                has_credentials=bool(connection and connection.secret_ref),
                approval_mode=connection.approval_mode if connection else "prompt",
                tool_policy=connection.tool_policy
                if connection
                else CapabilityPolicy(),
            )
        )
    status = installation.status
    if not installation.enabled:
        status = "disabled"
    elif installation.status == "installed":
        states = {item.status for item in connectors}
        status = "ready"
        for candidate in (
            "unsupported",
            "error",
            "disconnected",
            "not_connected",
            "configured",
        ):
            if candidate in states:
                status = (
                    "needs_connection" if candidate == "not_connected" else candidate
                )
                break
    return PluginView(
        id=installation.id,
        generation=installation.generation,
        package_id=manifest.package_id,
        name=manifest.name,
        description=manifest.description,
        overview=manifest.overview,
        version=manifest.version,
        publisher=manifest.publisher,
        builtin=False,
        enabled=installation.enabled,
        status=status,
        connectors=connectors,
        skills=[
            SkillView(
                id=item.id, name=item.name or item.id, description=item.description
            )
            for item in manifest.skills
        ],
    )


def _safe_view(runtime, actor: str, installation: Installation) -> PluginView:
    try:
        return _view(runtime, actor, installation)
    except PluginPlatformError:
        return PluginView(
            id=installation.id,
            generation=installation.generation,
            publisher=None,
            builtin=False,
            connectors=[],
            skills=[],
            package_id=installation.package_id,
            name=installation.package_id,
            description="Plugin package unavailable",
            overview="Reinstall this plugin to restore its package.",
            version="unknown",
            enabled=False,
            status="unavailable",
        )


@router.get("/catalog", response_model=CatalogPage)
def catalog(
    user: User,
    q: str = Query(default="", max_length=256),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    scope: Literal["all", "personal", "builtin"] = "all",
):
    runtime = platform()
    needle = q.casefold().strip()
    entries = []
    if scope != "personal":
        for item in PLUGIN_MENTION_DEFINITIONS.values():
            entries.append(
                PluginView(
                    id=item.plugin_id,
                    generation=None,
                    connectors=[],
                    skills=[],
                    package_id=item.plugin_id,
                    name=item.label,
                    description=item.description,
                    overview=item.overview,
                    version="builtin",
                    publisher="Vestry",
                    builtin=True,
                    enabled=True,
                    status="builtin",
                )
            )
    try:
        if scope != "builtin":
            entries.extend(
                _safe_view(runtime, user.actor, item)
                for item in runtime.store.list_installations(user.actor)
            )
    except PluginPlatformError as exc:
        raise _error(exc) from None
    entries = sorted(
        (
            item
            for item in entries
            if needle in f"{item.name} {item.description} {item.package_id}".casefold()
        ),
        key=lambda item: (item.name.casefold(), item.id),
    )
    items = entries[offset : offset + limit]
    return CatalogPage(
        items=items,
        total=len(entries),
        next_offset=offset + len(items) if offset + len(items) < len(entries) else None,
        local_execution_allowed=runtime.local_execution_allowed,
    )


@router.get("/installations/{installation_id}", response_model=PluginView)
def installation(installation_id: str, user: User):
    runtime = platform()
    try:
        return _safe_view(
            runtime,
            user.actor,
            runtime.store.get_installation(user.actor, installation_id),
        )
    except PluginPlatformError as exc:
        raise _error(exc) from None


@router.get("/connections", response_model=ConnectionPage)
def connections(
    user: User,
    connector_id: str | None = Query(default=None, max_length=128),
    q: str = Query(default="", max_length=256),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
):
    try:
        entries = sorted(
            (
                item
                for item in platform().store.list_connections(user.actor)
                if (connector_id is None or item.connector_id == connector_id)
                and q.casefold().strip() in item.account_label.casefold()
            ),
            key=lambda item: (item.account_label.casefold(), item.id),
        )
        items = entries[offset : offset + limit]
        return ConnectionPage(
            items=[
                SavedConnectionView.model_validate(
                    {
                        **item.model_dump(
                            include=set(SavedConnectionView.model_fields)
                        ),
                        "next_action": _next_action(item),
                    }
                )
                for item in items
            ],
            total=len(entries),
            next_offset=offset + len(items)
            if offset + len(items) < len(entries)
            else None,
        )
    except PluginPlatformError as exc:
        raise _error(exc) from None


@router.post("/installations", response_model=PluginView, status_code=201)
def install(payload: InstallRequest, user: User):
    runtime = platform()
    _allow_specs(runtime, payload.manifest.connectors)
    try:
        installed = runtime.store.install_manifest(user.actor, payload.manifest)
        return _view(runtime, user.actor, installed)
    except PluginPlatformError as exc:
        raise _error(exc) from None


@router.post(
    "/packages",
    response_model=PluginView,
    status_code=201,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/zip": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def install_package(request: Request, user: User):
    """Bounded archive ingress; package validation never executes its contents."""
    runtime = platform()
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_ARCHIVE_BYTES:
            raise HTTPException(
                status_code=413, detail={"code": "package_resource_limit"}
            )
        body.extend(chunk)

    def activate():
        installed = runtime.store.install_bundle(
            user.actor,
            bytes(body),
            validate_manifest=lambda manifest: _allow_specs(
                runtime, manifest.connectors
            ),
        )
        return _view(runtime, user.actor, installed)

    try:
        return await asyncio.to_thread(activate)
    except PluginPlatformError as exc:
        raise _error(exc) from None


@router.patch("/installations/{installation_id}", response_model=PluginView)
def set_enabled(installation_id: str, payload: EnabledRequest, user: User):
    runtime = platform()
    try:
        return _view(
            runtime,
            user.actor,
            runtime.store.set_enabled(
                user.actor,
                installation_id,
                payload.enabled,
                expected_generation=payload.expected_generation,
            ),
        )
    except PluginPlatformError as exc:
        raise _error(exc) from None


@router.post("/installations/{installation_id}/rollback", response_model=PluginView)
def rollback(installation_id: str, payload: InstallationMutation, user: User):
    runtime = platform()
    try:
        return _view(
            runtime,
            user.actor,
            runtime.store.rollback(
                user.actor,
                installation_id,
                expected_generation=payload.expected_generation,
            ),
        )
    except PluginPlatformError as exc:
        raise _error(exc) from None


@router.delete("/installations/{installation_id}", status_code=204)
def uninstall(installation_id: str, user: User, expected_generation: int = Query(ge=1)):
    try:
        platform().store.uninstall(
            user.actor, installation_id, expected_generation=expected_generation
        )
    except PluginPlatformError as exc:
        raise _error(exc) from None
    return Response(status_code=204)


@router.put(
    "/installations/{installation_id}/connectors/{connector_id}",
    response_model=PluginView,
)
async def configure(
    installation_id: str, connector_id: str, payload: ConnectionRequest, user: User
):
    runtime = platform()

    def commit():
        if payload.action == "bind":
            connection = runtime.store.get_connection(user.actor, payload.connection_id)
            _allow_specs(runtime, (connection,))
            installed = runtime.store.bind_connection(
                user.actor,
                installation_id,
                connector_id,
                connection.id,
                expected_installation_generation=payload.expected_installation_generation,
                expected_connection_revision=payload.expected_revision,
            )
        else:
            if payload.config.id != connector_id:
                raise PluginPlatformError("plugin_connector_mismatch")
            _allow_specs(runtime, (payload.config,))
            runtime.store.configure_connection(
                user.actor,
                payload.config,
                connection_id=payload.connection_id
                if payload.action == "update"
                else None,
                expected_revision=payload.expected_revision
                if payload.action == "update"
                else None,
                installation_id=installation_id,
                expected_installation_generation=payload.expected_installation_generation,
                account_label=payload.account_label,
                credentials={"bearer_token": payload.access_token.get_secret_value()}
                if payload.access_token is not None
                else None,
                approval_mode=payload.approval_mode,
                tool_policy=payload.tool_policy,
            )
            installed = runtime.store.get_installation(user.actor, installation_id)
        return _view(runtime, user.actor, installed)

    try:
        view = await asyncio.to_thread(commit)
        if payload.action == "update":
            await runtime.manager.invalidate_connection(
                user.actor, payload.connection_id
            )
        return view
    except PluginPlatformError as exc:
        raise _error(exc) from None


@router.post("/installations/{installation_id}/refresh")
async def refresh(installation_id: str, user: User):
    try:
        return await platform().refresh(user.actor, installation_id)
    except PluginPlatformError as exc:
        raise _error(exc) from None


@router.delete("/connections/{connection_id}", status_code=204)
async def disconnect(
    connection_id: str, user: User, expected_revision: int = Query(ge=1)
):
    try:
        await platform().disconnect(
            user.actor, connection_id, expected_revision=expected_revision
        )
    except PluginPlatformError as exc:
        raise _error(exc) from None
    return Response(status_code=204)
