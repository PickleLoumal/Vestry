from __future__ import annotations
from enum import Enum
from typing import List, Any, Optional
from pydantic import BaseModel, Field

class IssueSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"

class Issue(BaseModel):
    code: str
    message: str
    severity: IssueSeverity = IssueSeverity.WARNING
    context: Optional[dict[str, Any]] = None

class ValidationResult(BaseModel):
    is_valid: bool
    issues: List[Issue] = Field(default_factory=list)
    modified_payload: Optional[dict[str, Any]] = None

