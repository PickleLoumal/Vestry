"""API schemas for the unified AI model preferences settings surface."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ModelOptionSchema(BaseModel):
    model_config = ConfigDict(strict=True)

    provider: Literal[
        "xai", "gemini", "glm", "deepseek", "qwen", "openai", "chatgpt", "typesafe"
    ]
    model: str
    label: str
    key: str


class ModelSlotStateSchema(BaseModel):
    model_config = ConfigDict(strict=True)

    slot: str
    group: str
    title: str
    description: str
    provider: Literal[
        "xai", "gemini", "glm", "deepseek", "qwen", "openai", "chatgpt", "typesafe"
    ]
    model: str
    label: str
    enabled: bool
    has_enable_flag: bool
    allowed_keys: list[str] = Field(default_factory=list)
    source: Literal["override", "settings", "catalog"]
    mode: str | None = None


class ModelPreferencesResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    version: int = 1
    options: list[ModelOptionSchema] = Field(default_factory=list)
    slots: list[ModelSlotStateSchema] = Field(default_factory=list)


class ModelSlotUpdateSchema(BaseModel):
    model_config = ConfigDict(strict=True)

    slot: str
    provider: Literal[
        "xai", "gemini", "glm", "deepseek", "qwen", "openai", "chatgpt", "typesafe"
    ]
    model: str
    enabled: bool | None = None
    mode: str | None = None


class ModelPreferencesUpdate(BaseModel):
    model_config = ConfigDict(strict=True)

    slots: list[ModelSlotUpdateSchema] = Field(default_factory=list)
    scope: list[str] | None = None
    """Replace only these slots; omitted scope retains whole-document PUT semantics."""
