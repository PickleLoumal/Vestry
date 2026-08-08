from __future__ import annotations

import pytest

from vestry.ledger import db as ledger_db


@pytest.mark.asyncio
async def test_initialize_ledger_engine_does_not_require_schema_autocreation(
    monkeypatch,
):
    class _DummyEngine:
        pass

    dummy_engine = _DummyEngine()

    monkeypatch.setattr(ledger_db, "_engine", None)
    monkeypatch.setattr(ledger_db, "_session_factory", None)
    monkeypatch.setattr(
        ledger_db,
        "create_async_engine",
        lambda *_args, **_kwargs: dummy_engine,
    )
    monkeypatch.setattr(
        ledger_db,
        "async_sessionmaker",
        lambda **_kwargs: "session-factory",
    )

    engine = await ledger_db.initialize_ledger_engine()

    assert engine is dummy_engine
    assert ledger_db.get_async_session_factory() == "session-factory"


@pytest.mark.asyncio
async def test_initialize_ledger_engine_uses_configured_pool_limits(monkeypatch):
    captured: dict[str, object] = {}

    class _DummyEngine:
        pass

    dummy_engine = _DummyEngine()

    def _create_async_engine(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return dummy_engine

    monkeypatch.setattr(ledger_db, "_engine", None)
    monkeypatch.setattr(ledger_db, "_session_factory", None)
    monkeypatch.setattr(ledger_db, "create_async_engine", _create_async_engine)
    monkeypatch.setattr(
        ledger_db,
        "async_sessionmaker",
        lambda **_kwargs: "session-factory",
    )
    monkeypatch.setattr(ledger_db.settings, "ledger_db_pool_size_override", 4)
    monkeypatch.setattr(ledger_db.settings, "ledger_db_max_overflow_override", 2)
    monkeypatch.setattr(ledger_db.settings, "ledger_db_pool_timeout_override", 10)
    monkeypatch.setattr(ledger_db.settings, "ledger_db_pool_pre_ping_override", True)

    engine = await ledger_db.initialize_ledger_engine()

    assert engine is dummy_engine
    assert captured["kwargs"] == {
        "pool_pre_ping": True,
        "pool_size": 4,
        "max_overflow": 2,
        "pool_timeout": 10,
        "connect_args": {},
    }
