from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from vestry.ledger import db as ledger_db
from vestry.ledger.tenancy import set_ledger_owner_user_id


@pytest.mark.parametrize(
    "sslmode", ["disable", "allow", "prefer", "require", "verify-ca", "verify-full"]
)
def test_ledger_dsn_normalizer_maps_sslmode_for_sqlalchemy_asyncpg(sslmode) -> None:
    normalized = ledger_db._normalize_ledger_dsn(
        f"postgresql://user:pass@example.test:5432/postgres?sslmode={sslmode}"
    )

    # Inspect the actual driver arguments without opening a database connection.
    engine = create_async_engine(normalized)
    _, connect_args = engine.dialect.create_connect_args(engine.url)
    assert connect_args["ssl"] == sslmode
    assert "sslmode" not in connect_args


@pytest.mark.parametrize(
    "query", ["sslmode=require&ssl=prefer", "ssl=prefer&sslmode=require"]
)
def test_ledger_dsn_normalizer_preserves_existing_ssl_query(query) -> None:
    normalized = ledger_db._normalize_ledger_dsn(
        f"postgresql://user:pass@example.test:5432/postgres?{query}"
    )

    assert normalized == (
        "postgresql+asyncpg://user:pass@example.test:5432/postgres?ssl=prefer"
    )


class _FakeSession:
    def __init__(self) -> None:
        self.executed: list[tuple[str, dict[str, str] | None]] = []
        self.committed = False
        self.rolled_back = False
        self.connection_options = None
        self.info = {}

    async def __aenter__(self) -> _FakeSession:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def execute(self, statement, params=None):
        self.executed.append((str(statement), params))

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True

    async def connection(self, *, execution_options=None):
        self.connection_options = execution_options
        return object()


@pytest.mark.asyncio
async def test_session_scope_sets_transaction_local_rls_user_context(
    monkeypatch,
) -> None:
    session = _FakeSession()

    async def _initialize() -> object:
        return object()

    monkeypatch.setattr(ledger_db, "initialize_ledger_engine", _initialize)
    monkeypatch.setattr(ledger_db, "get_async_session_factory", lambda: lambda: session)
    set_ledger_owner_user_id("auth-user-1")

    async with ledger_db.session_scope() as yielded:
        assert yielded is session

    assert (
        "SELECT set_config('app.current_user_id', :user_id, true)",
        {"user_id": "auth-user-1"},
    ) in session.executed
    assert session.committed is True


@pytest.mark.asyncio
async def test_session_scope_sets_configured_schema_search_path(monkeypatch) -> None:
    session = _FakeSession()

    async def _initialize() -> object:
        return object()

    monkeypatch.setattr(ledger_db, "initialize_ledger_engine", _initialize)
    monkeypatch.setattr(ledger_db, "get_async_session_factory", lambda: lambda: session)
    monkeypatch.setattr(ledger_db.settings, "ledger_db_schema_override", "app")
    monkeypatch.setattr(ledger_db.settings, "ledger_db_mode", "custom")
    set_ledger_owner_user_id(None)

    async with ledger_db.session_scope() as yielded:
        assert yielded is session

    assert ('SET search_path TO "app", public', None) in session.executed
    assert session.committed is True


@pytest.mark.asyncio
async def test_session_scope_rejects_unsafe_schema_identifier(monkeypatch) -> None:
    session = _FakeSession()

    async def _initialize() -> object:
        return object()

    monkeypatch.setattr(ledger_db, "initialize_ledger_engine", _initialize)
    monkeypatch.setattr(ledger_db, "get_async_session_factory", lambda: lambda: session)
    monkeypatch.setattr(ledger_db.settings, "ledger_db_schema_override", "app;drop")
    monkeypatch.setattr(ledger_db.settings, "ledger_db_mode", "custom")
    set_ledger_owner_user_id(None)

    with pytest.raises(ValueError, match="LEDGER_DB_SCHEMA"):
        async with ledger_db.session_scope():
            pass


@pytest.mark.asyncio
async def test_session_scope_borrows_caller_owned_unit_of_work(monkeypatch) -> None:
    session = _FakeSession()

    async def _must_not_initialize() -> object:
        raise AssertionError("borrowed Ledger session must not initialize an engine")

    monkeypatch.setattr(ledger_db, "initialize_ledger_engine", _must_not_initialize)

    with ledger_db.ledger_unit_of_work_scope(session):  # type: ignore[arg-type]
        async with ledger_db.session_scope() as yielded:
            assert yielded is session

    assert session.executed == []
    assert session.committed is False
    assert session.rolled_back is False


def test_ledger_unit_of_work_rejects_a_different_nested_session() -> None:
    first = _FakeSession()
    second = _FakeSession()

    with (
        ledger_db.ledger_unit_of_work_scope(first),  # type: ignore[arg-type]
        pytest.raises(RuntimeError, match="cannot mix"),
        ledger_db.ledger_unit_of_work_scope(second),  # type: ignore[arg-type]
    ):
        pass


@pytest.mark.asyncio
async def test_ledger_read_snapshot_scope_is_readonly_repeatable_and_borrowed(
    monkeypatch,
) -> None:
    session = _FakeSession()

    async def _initialize() -> object:
        return object()

    monkeypatch.setattr(ledger_db, "initialize_ledger_engine", _initialize)
    monkeypatch.setattr(ledger_db, "get_async_session_factory", lambda: lambda: session)
    set_ledger_owner_user_id("auth-user-1")

    async with (
        ledger_db.ledger_read_snapshot_scope() as yielded,
        ledger_db.session_scope() as borrowed,
    ):
        assert borrowed is yielded

    assert session.connection_options == {
        "isolation_level": "REPEATABLE READ",
        "postgresql_readonly": True,
    }
    assert session.committed is False
    assert session.rolled_back is True
