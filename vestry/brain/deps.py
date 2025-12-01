"""
Common dependencies for Vestry Brain (FastAPI).
Handles env loading and simple bearer token auth.
"""
from __future__ import annotations

import os
import sys
from typing import Optional

from fastapi import Header, HTTPException, status
from vestry.firefly_client import load_env


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        print(f"[vestry-brain] Missing env var: {name}", file=sys.stderr)
        sys.exit(1)
    return value


def get_brain_token() -> Optional[str]:
    """Optional: when set, all requests must present matching Bearer token."""
    load_env()
    return os.getenv("VESTRY_BRAIN_TOKEN")


def verify_bearer_token(authorization: Optional[str] = Header(default=None)) -> None:
    expected = get_brain_token()
    if not expected:
        return  # no auth enforced
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
    token = authorization.split(" ", 1)[1]
    if token != expected:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid bearer token")
