"""Single Vestry ``RunError`` to Codex v2 ``TurnError`` projection."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from vestry.runtime.contracts import RunError

_CODEX_ERROR_INFO_BY_CODE = {
    "CONTEXT_WINDOW_EXCEEDED": "contextWindowExceeded",
    "SESSION_BUDGET_EXCEEDED": "sessionBudgetExceeded",
    "USAGE_LIMIT_EXCEEDED": "usageLimitExceeded",
    "SERVER_OVERLOADED": "serverOverloaded",
    "CYBER_POLICY": "cyberPolicy",
    "INTERNAL_SERVER_ERROR": "internalServerError",
    "UNAUTHORIZED": "unauthorized",
    "BAD_REQUEST": "badRequest",
    "THREAD_ROLLBACK_FAILED": "threadRollbackFailed",
    "SANDBOX_ERROR": "sandboxError",
}


def project_codex_turn_error(
    error: RunError | Mapping[str, Any] | None,
    *,
    fallback_message: str = "Chat turn failed",
) -> dict[str, Any]:
    """Return the one canonical Codex ``TurnError`` shape used everywhere."""

    if isinstance(error, RunError):
        message = error.message
        code = error.code
        details: object = error.details
    else:
        value = error or {}
        raw_message = value.get("message")
        raw_code = value.get("code")
        message = raw_message if isinstance(raw_message, str) else fallback_message
        code = raw_code if isinstance(raw_code, str) else None
        details = value.get("details")

    return {
        "message": message,
        "codexErrorInfo": (
            _CODEX_ERROR_INFO_BY_CODE.get(code, "other") if code else None
        ),
        "additionalDetails": (
            json.dumps(dict(details), ensure_ascii=False, sort_keys=True)
            if isinstance(details, Mapping) and details
            else None
        ),
    }


__all__ = ["project_codex_turn_error"]
