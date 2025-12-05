from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class IssueSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class Issue(BaseModel):
    code: str
    message: str
    severity: IssueSeverity = IssueSeverity.WARNING
    context: dict[str, Any] | None = None


class ValidationResult(BaseModel):
    is_valid: bool
    issues: list[Issue] = Field(default_factory=list)
    modified_payload: dict[str, Any] | None = None
