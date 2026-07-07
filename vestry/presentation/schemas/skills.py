"""Runtime Skill catalog and preference API schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field

from vestry.presentation.schemas.base import STRICT_CONFIG


class SkillCatalogItem(BaseModel):
    model_config = STRICT_CONFIG

    id: str = Field(..., min_length=1)
    display_name: str
    description: str = ""
    when_to_use: str = ""
    body_markdown: str = ""
    source_files: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    enabled_by_default: bool = True
    user_enabled: bool = True


class SkillCatalogResponse(BaseModel):
    model_config = STRICT_CONFIG

    items: list[SkillCatalogItem]


class SkillSourceFileResponse(BaseModel):
    model_config = STRICT_CONFIG

    skill_id: str = Field(..., min_length=1)
    file_name: str = Field(..., min_length=1)
    markdown: str = ""


class UserSkillPreferencesResponse(BaseModel):
    model_config = STRICT_CONFIG

    disabled_ids: list[str] = Field(default_factory=list)
    version: int = 1


class UserSkillPreferencesUpdate(BaseModel):
    model_config = STRICT_CONFIG

    disabled_ids: list[str] = Field(default_factory=list)
