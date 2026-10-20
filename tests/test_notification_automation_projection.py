from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from vestry.notifications.store import NotificationStore


@pytest.mark.asyncio
async def test_automation_projection_uses_exact_run_and_preserves_read_state():
    run_id, automation_id = str(uuid4()), str(uuid4())
    now = datetime.now(UTC)
    result = {
        "schema_version": 2,
        "title": "Monthly spending review",
        "summary": "Dining decreased",
        "publication_availability": "available",
        "publication_verification_status": "passed",
        "full_text": "Verified report",
        "document_id": "document",
        "document_digest": "a" * 64,
        "source": "verified_answer_output",
    }

    class Connection:
        def transaction(self):
            return connection()

        async def fetch(self, sql, *args):
            assert args[0] == "owner"
            if "FROM memory.automation_runs" in sql:
                assert args[1] == [run_id]
                return [
                    {
                        "id": run_id,
                        "automation_id": automation_id,
                        "result": result,
                        "error": None,
                        "name": "Weekly CFO",
                    }
                ]
            return [
                {
                    "id": 1,
                    "event_key": f"automation:{run_id}:succeeded",
                    "category": "automation",
                    "severity": "info",
                    "title": "Automation completed",
                    "body": "Weekly CFO",
                    "href": f"/automations/{automation_id}",
                    "occurred_at": now,
                    "read_at": now,
                    "favorite": True,
                }
            ]

        async def fetchval(self, _sql, *_args):
            return None if "EXTRACT(EPOCH" in _sql else 0

    @asynccontextmanager
    async def connection():
        yield Connection()

    page = await NotificationStore(SimpleNamespace(_connection=connection)).list_page(
        "owner"
    )
    item = page.items[0]
    assert item.title == "Monthly spending review"
    assert item.body == "Dining decreased"
    assert item.source_id == automation_id
    assert item.read_at == now and item.favorite
    assert item.event_key == f"automation:{run_id}:succeeded"
