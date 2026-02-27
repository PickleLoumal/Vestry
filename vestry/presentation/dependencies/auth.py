"""
Authentication dependencies.
"""

from __future__ import annotations

import os

from fastapi import Header, HTTPException

from vestry.logging import get_logger

logger = get_logger(__name__)


def _extract_bearer_token(authorization: str) -> str:
    """Extract raw token from Authorization header."""
    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Invalid authorization header format. Use 'Bearer <token>'",
        )
    return authorization[7:]


async def verify_bearer_token(
    authorization: str = Header(..., description="Bearer token for authentication"),
) -> str:
    """
    Verify the Bearer token from Authorization header.

    Args:
        authorization: Authorization header value.

    Returns:
        The validated token.

    Raises:
        HTTPException: If token is missing or invalid.
    """
    token = _extract_bearer_token(authorization)

    expected_token = os.getenv("VESTRY_API_TOKEN", "")

    # DEBUG: Log token status
    if expected_token:
        logger.debug(
            "auth_token_check",
            token_configured=True,
            token_length=len(expected_token),
            received_prefix=token[:3] if len(token) >= 3 else "",
        )
    else:
        logger.debug("auth_token_check", token_configured=False, mode="development")

    if not expected_token:
        # No token configured - allow any token (development mode)
        return token

    if token != expected_token:
        raise HTTPException(status_code=401, detail="Invalid token")

    return token


async def verify_strict_bearer_token(
    authorization: str = Header(..., description="Bearer token for admin endpoints"),
) -> str:
    """
    Strict token verification.

    Unlike verify_bearer_token, this dependency requires VESTRY_API_TOKEN
    to be configured and to match exactly. It is intended for destructive
    admin routes.
    """
    token = _extract_bearer_token(authorization)
    expected_token = os.getenv("VESTRY_API_TOKEN", "")
    if not expected_token:
        raise HTTPException(
            status_code=503,
            detail="Admin API unavailable: VESTRY_API_TOKEN is not configured.",
        )
    if token != expected_token:
        raise HTTPException(status_code=401, detail="Invalid token")
    return token
