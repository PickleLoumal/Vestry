"""Public landing-page endpoints (marketing-site access capture).

The ``POST /landing/access-requests`` endpoint is intentionally public (no
auth) so the marketing site can capture waitlist emails. A separate
admin-authenticated router exposes the captured leads for retrieval.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from vestry.ledger.repositories.landing_access import LandingAccessRequestRepository
from vestry.logging import get_logger
from vestry.presentation.dependencies.auth import verify_admin_principal
from vestry.presentation.schemas.landing import (
    AccessRequestCreate,
    AccessRequestItem,
    AccessRequestListResponse,
    AccessRequestResponse,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/landing", tags=["Landing"])

admin_router = APIRouter(
    prefix="/admin/landing",
    tags=["Admin"],
    dependencies=[Depends(verify_admin_principal)],
)

_MAX_USER_AGENT_LEN = 512
_MAX_REFERRER_LEN = 1024


def _truncate(value: str | None, limit: int) -> str | None:
    if not value:
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    return trimmed[:limit]


@router.post("/access-requests", response_model=AccessRequestResponse)
async def create_access_request(
    payload: AccessRequestCreate,
    request: Request,
) -> AccessRequestResponse:
    """Capture a waitlist email. Idempotent on the normalized address."""
    repo = LandingAccessRequestRepository()
    user_agent = _truncate(request.headers.get("user-agent"), _MAX_USER_AGENT_LEN)
    referrer = _truncate(request.headers.get("referer"), _MAX_REFERRER_LEN)

    result = await repo.create(
        email=payload.email,
        source=payload.source,
        user_agent=user_agent,
        referrer=referrer,
    )

    # Never log the captured email (PII); source + outcome is enough for ops.
    logger.info(
        "landing_access_request",
        source=payload.source,
        created=result.created,
    )
    # Keep the public endpoint idempotent without turning it into an email
    # enumeration oracle. Ops can still see duplicate/new state in structured logs.
    return AccessRequestResponse(status="ok", already_registered=False)


@admin_router.get("/access-requests", response_model=AccessRequestListResponse)
async def list_access_requests(
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> AccessRequestListResponse:
    """Admin-only: list captured access requests, newest first."""
    repo = LandingAccessRequestRepository()
    records, total = await repo.list_recent(limit=limit, offset=offset)
    return AccessRequestListResponse(
        items=[
            AccessRequestItem(
                id=record.id,
                email=record.email,
                source=record.source,
                user_agent=record.user_agent,
                referrer=record.referrer,
                created_at=record.created_at,
            )
            for record in records
        ],
        total=total,
    )
