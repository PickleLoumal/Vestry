"""Cloud AI host using the desktop's shared provider registry and HTTP lifecycle.

Run with uvicorn vestry.presentation.ai_app:app. The database stores existing
provider usage receipts only; device reference snapshots and images are transient.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException

from vestry.ledger.db import (
    close_ledger_engine,
    health_check_ledger_db,
    initialize_ledger_engine,
)
from vestry.presentation.dependencies.ai import AIRequestRuntime, get_ai_request_runtime
from vestry.presentation.dependencies.auth import (
    SupabaseIdentity,
    get_supabase_identity,
)
from vestry.presentation.routers.ai import router as ai_router
from vestry.presentation.routers.transaction_parse import (
    get_transaction_parse_context,
    require_device_context,
)
from vestry.presentation.routers.transaction_parse import (
    router as transaction_router,
)
from vestry.runtime.providers import get_runtime_provider_registry


async def _cloud_ai_runtime(
    identity: Annotated[SupabaseIdentity, Depends(get_supabase_identity)],
) -> AIRequestRuntime:
    # Verify identity without provisioning a profile, ledger or automation.
    # No actor credential scope: reuse the deployment credential path.
    return AIRequestRuntime(actor=identity.actor)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    await initialize_ledger_engine()
    try:
        yield
    finally:
        try:
            await get_runtime_provider_registry().close()
        finally:
            await close_ledger_engine()


def create_app() -> FastAPI:
    app = FastAPI(title="Vestry AI", lifespan=_lifespan)
    app.dependency_overrides[get_ai_request_runtime] = _cloud_ai_runtime
    app.dependency_overrides[get_transaction_parse_context] = require_device_context
    app.include_router(ai_router, prefix="/ai", tags=["AI"])
    app.include_router(
        transaction_router, prefix="/transactions", tags=["Transactions"]
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        if not await health_check_ledger_db():
            raise HTTPException(
                status_code=503, detail="Provider usage storage unavailable"
            )
        return {"status": "ok"}

    return app


app = create_app()
