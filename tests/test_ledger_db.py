from __future__ import annotations

import pytest

from vestry.ledger import db as ledger_db


@pytest.mark.asyncio
async def test_initialize_ledger_engine_does_not_require_schema_autocreation(monkeypatch):
    class _DummyEngine:
        pass

    dummy_engine = _DummyEngine()

    monkeypatch.setattr(ledger_db, "_engine", None)
    monkeypatch.setattr(ledger_db, "_session_factory", None)
    monkeypatch.setattr(ledger_db, "create_async_engine", lambda *_args, **_kwargs: dummy_engine)
    monkeypatch.setattr(ledger_db, "async_sessionmaker", lambda **_kwargs: "session-factory")

    engine = await ledger_db.initialize_ledger_engine()

    assert engine is dummy_engine
    assert ledger_db.get_async_session_factory() == "session-factory"
