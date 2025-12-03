"""
Base schema configuration.

Common settings for all Pydantic models.
"""

from pydantic import ConfigDict


# Strict mode configuration for all schemas
STRICT_CONFIG = ConfigDict(
    strict=True,
    frozen=False,
    validate_assignment=True,
    extra="forbid",
    str_strip_whitespace=True,
)

