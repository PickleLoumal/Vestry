"""
Authentication dependencies.
"""

from __future__ import annotations

import os

from fastapi import Header, HTTPException

from vestry.logging import get_logger

logger = get_logger(__name__)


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
    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Invalid authorization header format. Use 'Bearer <token>'",
        )

    token = authorization[7:]  # Remove "Bearer " prefix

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
