from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.application.services.session_history import RuntimeSessionHistoryBackend
from vestry.infrastructure.runtime_store.store import RuntimeStore


@pytest.mark.asyncio
async def test_exact_document_filter_reaches_storage_before_history_hydration():
    backend = SimpleNamespace(retrieve_session_history=AsyncMock(return_value=[]))
    history = RuntimeSessionHistoryBackend(backend)
    assert await history.get_session_history(
        'session', user_id='owner', document_id='published-answer'
    ) == []
    backend.retrieve_session_history.assert_awaited_once_with(
        session_id='session', limit=50, user_id='owner', document_id='published-answer'
    )


@pytest.mark.asyncio
async def test_document_read_preserves_owner_session_and_published_answer_authority():
    connection = SimpleNamespace(fetch=AsyncMock(return_value=[]))

    @asynccontextmanager
    async def connect():
        yield connection

    store = SimpleNamespace(_connection=connect, _default_user_id='default')
    assert await RuntimeStore.retrieve_session_history(
        store, 'session', user_id='owner', document_id='published-answer'
    ) == []
    sql, *args = connection.fetch.call_args.args
    assert args == ['session', 10, 'owner', 'published-answer']
    assert 'c.session_id = $1 AND c.user_id = $3' in sql
    assert "ELSE published.body->'document' END)->>'document_id' = $4" in sql
    assert sql.index("END)->>'document_id' = $4") < sql.index('LIMIT $2')
