"""Capture SQL result sets in the host, at the database commit boundary.

The coding process sends a program, not evidence. One execution owns one bridge;
committed rows stay in its canonical result even if later program code fails.
"""

from __future__ import annotations

import asyncio
import json
import struct
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

import asyncpg

from vestry.analysis_runtime.contracts import sha256_hex
from vestry.canonical_json import canonical_json_bytes


def _json(value):
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(type(value).__name__)


class LedgerExecutionBridge:
    def __init__(self, environment, *, execute_operation=None):
        self.environment = environment
        self.execute_operation = execute_operation
        self.results = []
        self.server = None
        self.tasks = set()

    async def start(self):
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        return str(self.server.sockets[0].getsockname()[1])

    async def close(self):
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()
        if self.tasks:
            pending = tuple(self.tasks)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    async def _handle(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            try:
                length = struct.unpack("!Q", await reader.readexactly(8))[0]
                request = json.loads(await reader.readexactly(length))
                operation = request.get("operation", "sql")
                if operation == "describe":
                    if self.execute_operation is None:
                        raise RuntimeError(
                            "Canonical ledger operations are unavailable"
                        )
                    # Discovery is metadata, not a committed financial fact.
                    response = await self.execute_operation(request)
                else:
                    state = None
                    if operation != "sql":
                        if self.execute_operation is None:
                            raise RuntimeError(
                                "Canonical ledger operations are unavailable"
                            )
                        completed = await self.execute_operation(request)
                        items, state = completed["rows"], completed["ledger_state"]
                        column_types = {}
                    else:
                        items, column_types = await self._execute_sql(
                            request["statements"]
                        )
                    # The writer or SQL transaction has committed before publication.
                    items = json.loads(json.dumps(items, default=_json))
                    result = {
                        "committed": True,
                        "operation": operation,
                        "statements": request.get("statements", []),
                        "columns": list(items[0]) if items else [],
                        "column_types": column_types,
                        "rows": items,
                        "row_count": len(items),
                        "include_rows": bool(request.get("include_rows", False)),
                    }
                    totals = {}
                    for row in items:
                        if row.get("amount") is not None and row.get("currency"):
                            currency = row["currency"]
                            totals[currency] = totals.get(
                                currency, Decimal(0)
                            ) + Decimal(str(row["amount"]))
                    result["totals"] = {
                        currency: str(amount) for currency, amount in totals.items()
                    }
                    if state is not None:
                        result["ledger_state"] = state
                    result["source_revision"] = sha256_hex(canonical_json_bytes(result))
                    self.results.append(result)
                    response = {
                        key: result[key]
                        for key in (
                            "committed",
                            "operation",
                            "row_count",
                            "totals",
                            "source_revision",
                        )
                    }
                    response["result_index"] = len(self.results) - 1
                    if state is not None:
                        response["ledger_state"] = state
                    if result["include_rows"]:
                        response["rows"] = items
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                response = {"error": f"{type(exc).__name__}: {exc}"}
            data = json.dumps(response).encode()
            writer.write(struct.pack("!Q", len(data)) + data)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
            self.tasks.discard(task)

    async def _execute_sql(self, statements):
        if (
            not isinstance(statements, list)
            or not statements
            or not all(isinstance(sql, str) for sql in statements)
        ):
            raise ValueError("statements must be a non-empty list of SQL strings")
        connection = await asyncpg.connect(self.environment["VESTRY_LEDGER_DSN"])
        try:
            async with connection.transaction():
                schema = self.environment.get("VESTRY_LEDGER_SCHEMA", "public")
                await connection.execute(
                    "SELECT set_config('search_path', $1, true)", schema
                )
                for sql in statements[:-1]:
                    await connection.execute(sql)
                statement = await connection.prepare(statements[-1])
                attributes = statement.get_attributes()
                if len({field.name for field in attributes}) != len(attributes):
                    raise ValueError(
                        "Result columns require distinct names; alias joined fields"
                    )
                rows = await statement.fetch()
                items = json.loads(
                    json.dumps([dict(row) for row in rows], default=_json)
                )
                column_types = {field.name: field.type.name for field in attributes}
            return items, column_types
        finally:
            await connection.close()
