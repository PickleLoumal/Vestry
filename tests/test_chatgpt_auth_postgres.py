"""Real PostgreSQL acceptance; requires a disposable, explicitly named local DB.

VESTRY_OPENAI_TEST_DB_DSN=postgresql://...@127.0.0.1:55439/vestry_openai_test
pytest tests/test_chatgpt_auth_postgres.py

No OpenAI requests or real credentials. Separate worker processes prove that
the rotation lock is a database lock, not merely an in-process asyncio lock.
"""

from __future__ import annotations

import asyncio
import base64
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from sqlalchemy import delete, text

from vestry.config import settings
from vestry.ledger import db
from vestry.ledger.models import ProviderCredentialModel
from vestry.runtime import chatgpt_auth as auth


def configure(dsn: str) -> None:
    target = urlsplit(dsn)
    if (
        target.hostname not in {"127.0.0.1", "localhost"}
        or target.path != "/vestry_openai_test"
    ):
        raise ValueError(
            "Integration tests require the disposable local vestry_openai_test database"
        )
    settings.ledger_db_local_dsn = dsn
    settings.ledger_db_local_schema = "public"
    settings.ledger_db_mode = "local"
    settings.ledger_db_pool_size_override = 1
    settings.ledger_db_max_overflow_override = 1
    settings.runtime_mode = "local_app"
    settings.chatgpt_credential_encryption_key = base64.urlsafe_b64encode(
        b"k" * 32
    ).decode()


@pytest.fixture
async def database():
    dsn = os.environ.get("VESTRY_OPENAI_TEST_DB_DSN")
    if not dsn:
        pytest.skip("Set VESTRY_OPENAI_TEST_DB_DSN to the disposable local test DB")
    previous = settings.model_copy(deep=True)
    await db.close_ledger_engine()
    configure(dsn)
    owner = f"oauth-test-{uuid4().hex}"
    initialized = False
    try:
        engine = await db.initialize_ledger_engine()
        async with asyncio.timeout(10), engine.begin() as connection:
            await connection.run_sync(
                lambda conn: ProviderCredentialModel.__table__.create(
                    conn, checkfirst=True
                )
            )
        initialized = True
        yield dsn, owner
    finally:
        if initialized:
            async with db.independent_session_scope() as session:
                await session.execute(
                    delete(ProviderCredentialModel).where(
                        ProviderCredentialModel.owner_user_id == owner
                    )
                )
        await db.close_ledger_engine()
        for name in (
            "ledger_db_local_dsn",
            "ledger_db_local_schema",
            "ledger_db_mode",
            "ledger_db_pool_size_override",
            "ledger_db_max_overflow_override",
            "runtime_mode",
            "chatgpt_credential_encryption_key",
        ):
            setattr(settings, name, getattr(previous, name))


def state_for(owner: str) -> auth.ChatGPTState:
    return auth.ChatGPTState(
        owner_user_id=owner,
        active_profile_id="profile",
        profiles=[
            auth.ChatGPTProfile(
                id="profile",
                client_id="test-issued-client",
                subject="test-subject",
                status="connected",
                scopes=auth.SCOPES.split(),
                credentials=auth.Credentials(
                    access_token="test-old-access",
                    refresh_token="test-old-refresh",
                    expires_at=0,
                ),
            ),
        ],
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_rotation_commit_survives_outer_business_rollback(database):
    _, owner = database

    class BusinessRollback(Exception):
        pass

    with pytest.raises(BusinessRollback):
        async with db.get_async_session_factory()() as outer, outer.begin():
            await outer.execute(text("SELECT 1"))
            with db.ledger_unit_of_work_scope(outer):
                async with auth._account_lock(owner):
                    await auth._save(state_for(owner))
                raise BusinessRollback
    saved = await auth._read(owner)
    assert saved.profile().credentials.refresh_token == "test-old-refresh"
    async with db.independent_session_scope() as session:
        encrypted = await session.scalar(
            text(
                "SELECT encrypted_secret FROM provider_credentials "
                "WHERE owner_user_id=:owner"
            ),
            {"owner": owner},
        )
    assert "test-old-refresh" not in encrypted


@pytest.mark.integration
@pytest.mark.asyncio
async def test_two_processes_consume_refresh_grant_exactly_once(database, tmp_path):
    dsn, owner = database
    async with auth._account_lock(owner):
        await auth._save(state_for(owner))
    log = tmp_path / "issuer-calls.txt"
    workers = [
        await asyncio.create_subprocess_exec(
            sys.executable,
            str(Path(__file__).resolve()),
            dsn,
            owner,
            str(log),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        for _ in range(2)
    ]
    try:
        async with asyncio.timeout(20):
            results = await asyncio.gather(
                *(worker.communicate() for worker in workers)
            )
        assert all(worker.returncode == 0 for worker in workers), [
            error.decode() for _, error in results
        ]
        assert log.read_text().splitlines() == ["refresh"]
        assert (
            await auth._read(owner)
        ).profile().credentials.refresh_token == "test-new-refresh"
    finally:
        for worker in workers:
            if worker.returncode is None:
                worker.kill()
                await worker.wait()


async def worker(dsn: str, owner: str, log_path: str) -> None:
    configure(dsn)
    settings.ledger_db_max_overflow_override = 0

    async def discovery():
        return {"token_endpoint": "https://issuer.example.invalid/token"}

    async def request(_url, **kwargs):
        assert kwargs["data"]["refresh_token"] == "test-old-refresh"
        with Path(log_path).open("a") as output:
            output.write("refresh\n")
        await asyncio.sleep(0.1)
        return {
            "token_type": "Bearer",
            "access_token": "test-new-access",
            "refresh_token": "test-new-refresh",
            "expires_in": 3600,
        }

    auth._discovery = discovery
    auth._request = request
    try:
        assert await auth.access_token(owner, "profile") == "test-new-access"
        assert (await auth._read(owner)).profile().credentials.expires_at > time.time()
    finally:
        await db.close_ledger_engine()


if __name__ == "__main__":
    asyncio.run(worker(*sys.argv[1:]))
