"""Shared execution budget for owner-run PostgreSQL data migrations."""

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from vestry.infrastructure.runtime_store.store import RuntimeStore


class _ConnectionBoundStore:
    """Use the startup owner's transaction instead of acquiring another pool slot."""

    def __init__(self, connection: Any) -> None:
        self.connection = connection

    @asynccontextmanager
    async def _connection(self):
        yield self.connection


def connection_bound_store(connection: Any) -> "RuntimeStore":
    # Migration services depend only on the connection provider. Existing
    # RuntimeStore annotations do not imply a second independently ready pool.
    return cast("RuntimeStore", _ConnectionBoundStore(connection))


MIGRATION_STATEMENT_TIMEOUT_SECONDS = 600
MIGRATION_EXECUTION_TIMEOUT_SECONDS = 660


__all__ = [
    "MIGRATION_EXECUTION_TIMEOUT_SECONDS",
    "MIGRATION_STATEMENT_TIMEOUT_SECONDS",
    "connection_bound_store",
]
