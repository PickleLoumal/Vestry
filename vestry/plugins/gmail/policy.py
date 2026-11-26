"""Codex AppToolApproval semantics, with account and per-tool preferences.

Reference: openai/codex 67f0994, core/src/mcp_tool_call.rs:2595-2625.
These are the single ordinary tool-policy decision, not an additional gate.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .contracts import CATALOG, Capability

ApprovalMode = Literal["auto", "prompt", "writes", "approve"]


class ToolPreference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    approval_mode: ApprovalMode | None = None


class GmailPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    default_tools_approval_mode: ApprovalMode = "auto"
    tools: dict[str, ToolPreference] = Field(default_factory=dict)

    def tool_enabled(self, name: str) -> bool:
        preference = self.tools.get(name)
        return self.enabled and (preference is None or preference.enabled)


def requires_approval(capability: Capability, mode: ApprovalMode) -> bool:
    if mode == "approve":
        return False
    if mode == "prompt":
        return True
    if mode == "writes":
        return capability.write
    if capability.destructive:
        return True
    if not capability.write:
        return False
    return capability.open_world


def validate_preferences(preferences: GmailPreferences) -> GmailPreferences:
    unknown = preferences.tools.keys() - {tool.name for tool in CATALOG}
    if unknown:
        raise ValueError("Unknown Gmail tool preference")
    return preferences
