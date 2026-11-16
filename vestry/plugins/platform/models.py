"""Versioned plugin identities, separate from provider-facing tool names.

Models contain metadata and secret references only. Credentials are owned by the
store and never enter manifests, catalog descriptors, or execution prompts.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import PurePosixPath
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")]
RevisionId = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
MAX_PREVIOUS_REVISIONS = 3


class PlatformModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PluginPlatformError(ValueError):
    """Stable, value-free code suitable for an API or model boundary."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def relative_package_path(value: str) -> str:
    path = PurePosixPath(value)
    if (
        not value
        or "\\" in value
        or "\x00" in value
        or path.is_absolute()
        or any(part in {"", ".", ".."} for part in value.split("/"))
        or ":" in path.parts[0]
    ):
        raise ValueError("package path must be a normalized relative path")
    return path.as_posix()


class ConnectorSpec(PlatformModel):
    id: Identifier
    transport: Literal["stdio", "http"]
    command: str | None = Field(default=None, max_length=4096)
    args: tuple[str, ...] = Field(default=(), max_length=128)
    url: str | None = Field(default=None, max_length=4096)
    env: dict[str, str] = Field(default_factory=dict)
    env_refs: dict[str, str] = Field(default_factory=dict)
    startup_timeout_seconds: float = Field(default=10, gt=0, le=120)
    call_timeout_seconds: float = Field(default=60, gt=0, le=600)

    @model_validator(mode="after")
    def validate_transport(self):
        if self.transport == "stdio":
            if not self.command or not self.command.strip() or self.url is not None:
                raise ValueError("stdio requires command and no URL")
        else:
            parsed = urlsplit(self.url or "")
            if (
                parsed.scheme not in {"https", "http"}
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.fragment
            ):
                raise ValueError(
                    "HTTP transport requires a credential-free HTTP(S) URL"
                )
            if self.command is not None or self.args:
                raise ValueError("HTTP transport cannot include a command")
        if len(self.env) + len(self.env_refs) > 128:
            raise ValueError("too many environment entries")
        return self


class SkillComponent(PlatformModel):
    id: Identifier
    path: str = Field(min_length=1, max_length=1024)
    name: str = Field(default="", max_length=256)
    description: str = Field(default="", max_length=4096)

    @model_validator(mode="after")
    def validate_path(self):
        relative_package_path(self.path)
        if not self.path.endswith("/SKILL.md") and self.path != "SKILL.md":
            raise ValueError("skill path must identify a SKILL.md entrypoint")
        return self


class PluginManifest(PlatformModel):
    schema_version: Literal[1] = 1
    package_id: Identifier
    name: str = Field(min_length=1, max_length=256)
    version: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=4096)
    overview: str = Field(default="", max_length=16000)
    publisher: str | None = Field(default=None, max_length=256)
    connectors: tuple[ConnectorSpec, ...] = Field(default=(), max_length=64)
    skills: tuple[SkillComponent, ...] = Field(default=(), max_length=256)

    @model_validator(mode="after")
    def unique_components(self):
        for components in (self.connectors, self.skills):
            ids = [component.id for component in components]
            if len(ids) != len(set(ids)):
                raise ValueError("duplicate component id")
        return self


class PackageRevision(PlatformModel):
    revision_id: RevisionId
    manifest: PluginManifest
    source: str = Field(default="local", max_length=4096)
    files: tuple[str, ...] = ()
    file_digests: dict[str, str] = Field(default_factory=dict)
    size_bytes: int = Field(ge=0)


class ConnectorBinding(PlatformModel):
    connector_id: Identifier
    connection_id: Identifier


class Installation(PlatformModel):
    id: Identifier
    owner_id: str = Field(min_length=1)
    scope_id: str = Field(default="personal", min_length=1, max_length=256)
    package_id: Identifier
    revision_id: RevisionId
    enabled: bool = True
    status: Literal["installed", "quarantined"] = "installed"
    error_code: str | None = None
    bindings: tuple[ConnectorBinding, ...] = ()
    previous_revisions: tuple[RevisionId, ...] = Field(
        default=(), max_length=MAX_PREVIOUS_REVISIONS
    )
    generation: int = Field(default=1, ge=1)


ApprovalMode = Literal["prompt", "writes", "approve"]
ConnectionStatus = Literal[
    "configured", "ready", "disconnected", "error", "unsupported"
]


class CapabilityPolicy(PlatformModel):
    enabled_tools: tuple[str, ...] | None = Field(default=None, max_length=4096)
    disabled_tools: tuple[str, ...] = Field(default=(), max_length=4096)
    tool_approval_modes: dict[str, ApprovalMode] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_names(self):
        names = (
            *(self.enabled_tools or ()),
            *self.disabled_tools,
            *self.tool_approval_modes,
        )
        if len(self.tool_approval_modes) > 4096 or any(
            not name or len(name) > 256 for name in names
        ):
            raise ValueError("invalid capability policy tool name")
        return self

    def allows(self, tool_name: str) -> bool:
        return (
            self.enabled_tools is None or tool_name in self.enabled_tools
        ) and tool_name not in self.disabled_tools

    def approval_for(self, tool_name: str, default: ApprovalMode) -> ApprovalMode:
        return self.tool_approval_modes.get(tool_name, default)


class Connection(ConnectorSpec):
    id: Identifier
    owner_id: str = Field(min_length=1)
    connector_id: Identifier
    account_label: str = Field(default="", max_length=256)
    secret_ref: Identifier | None = None
    revision: int = Field(default=1, ge=1)
    enabled: bool = True
    status: ConnectionStatus = "configured"
    error_code: str | None = None
    approval_mode: ApprovalMode = "prompt"
    tool_policy: CapabilityPolicy = Field(default_factory=CapabilityPolicy)


class CapabilityDescriptor(PlatformModel):
    canonical_id: str = Field(min_length=1, max_length=1024)
    package_id: Identifier
    connector_id: Identifier
    connection_id: Identifier
    local_name: str = Field(min_length=1, max_length=256)
    description: str = Field(default="", max_length=16000)
    kind: Literal["tool", "skill", "resource", "prompt"] = "tool"
    schema_digest: str = Field(min_length=1, max_length=128)
    toolset_revision: str = Field(min_length=1, max_length=128)


def canonical_capability_id(package_id: str, connector_id: str, local_name: str) -> str:
    # JSON encodes each component unambiguously, including names containing '/'.
    return json.dumps([package_id, connector_id, local_name], separators=(",", ":"))


def provider_wire_name(canonical_id: str, connection_id: str = "") -> str:
    digest = hashlib.sha256(
        json.dumps([canonical_id, connection_id], separators=(",", ":")).encode()
    ).hexdigest()
    return "plugin_" + digest[:48]
