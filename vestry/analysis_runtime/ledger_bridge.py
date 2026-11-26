"""Execute native VQL programs and retain their host-owned evidence.

The coding process sends a program, not evidence. One execution owns one bridge;
committed rows stay in its canonical result even if later program code fails.
"""

from __future__ import annotations

import asyncio
import json
import struct
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy.exc import DBAPIError

from vestry.analysis_runtime.contracts import AnalysisVqlOperation
from vestry.logging import get_logger
from vestry.runtime.json_types import normalize_json_input

logger = get_logger(__name__)


class LedgerExecutionBridge:
    def __init__(
        self,
        *,
        domain_write=None,
        domain_query=None,
        domain_catalog=None,
    ):
        self.domain_write = domain_write
        self.domain_query = domain_query
        self.domain_catalog = domain_catalog
        self.results = []
        self.errors = []
        self.activity = []
        self.server = None
        self.socket_directory = None
        self.tasks = set()

    async def start(self):
        self.socket_directory = TemporaryDirectory(prefix="vql-", dir="/tmp")
        path = Path(self.socket_directory.name).resolve() / "ledger.sock"
        self.server = await asyncio.start_unix_server(self._handle, path=path)
        return str(path)

    async def close(self):
        if self.server is not None:
            self.server.close()
        if self.tasks:
            pending = tuple(self.tasks)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        if self.server is not None:
            await self.server.wait_closed()
        if self.socket_directory is not None:
            self.socket_directory.cleanup()

    def _record_activity(self, operation, program, *, completed):
        program = program if isinstance(program, Mapping) else {}
        if operation == "catalog":
            sources = (program,)
        elif operation == "query":
            sources = program.get("queries", ())
        else:
            sources = program.get("commands", (program,) if "domain" in program else ())
        if not isinstance(sources, (tuple, list)):
            sources = ()
        targets = tuple(
            dict.fromkeys(
                ".".join(
                    part
                    for part in (
                        source.get("domain"),
                        source.get("view") or source.get("action"),
                    )
                    if isinstance(part, str) and part
                )
                for source in sources
                if isinstance(source, Mapping) and source.get("domain")
            )
        )
        # Keep query coordinates, not Python variable names or generated prose.
        # View predicates and join endpoints retain the actual filter/comparison
        # relationship; result rows and executable expressions stay in their owner.
        context = {}
        if completed and operation == "query":
            context = {
                key: tuple(
                    {field: item[field] for field in fields if field in item}
                    for item in program.get(key, ())
                    if isinstance(item, Mapping)
                )
                for key, fields in (
                    ("queries", ("name", "domain", "view", "parameters")),
                    ("views", ("name", "source", "where")),
                    ("joins", ("name", "left", "right", "how", "on")),
                )
            }
            context["outputs"] = tuple(program.get("outputs") or ())
        activity = AnalysisVqlOperation(
            operation=operation, completed=completed, targets=targets, **context
        )
        if activity not in self.activity:
            self.activity.append(activity)

    async def _handle(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            if self.server is None or self.server.is_serving():
                await self._serve_request(reader, writer)
        finally:
            self.tasks.discard(task)
            writer.close()
            with suppress(ConnectionError):
                await writer.wait_closed()

    async def _serve_request(self, reader, writer):
        operation = None
        coordinates = {}
        try:
            length = struct.unpack("!Q", await reader.readexactly(8))[0]
            request = json.loads(await reader.readexactly(length))
            if request.get("operation") == "vql_catalog":
                operation = "catalog"
                coordinates = request
                response = self.domain_catalog(
                    writable=self.domain_write is not None,
                    **{
                        key: value
                        for key, value in request.items()
                        if key != "operation"
                    },
                )
            elif request.get("operation") in ("vql", "vql_write"):
                operation = "write" if request["operation"] == "vql_write" else "query"
                coordinates = request["program"]
                execute = (
                    self.domain_write if operation == "write" else self.domain_query
                )
                if execute is None:
                    raise ValueError("Direct writes require Unlimited mode")
                result = await execute(coordinates)
                if result.receipt["result"]["items"]:
                    self.results.append(result.receipt)
                response = result.result
            else:
                raise ValueError(f"Unknown VQL operation: {request.get('operation')}")
        except Exception as exc:
            if isinstance(exc, DBAPIError):
                logger.exception("vql_database_execution_failed")
            response = {
                "error": {
                    "type": type(exc).__name__,
                    "message": (
                        str(exc.orig) if isinstance(exc, DBAPIError) else str(exc)
                    ),
                    "details": normalize_json_input(getattr(exc, "details", {})),
                }
            }
            self.errors.append(response["error"])
        if operation is not None:
            self._record_activity(
                operation, coordinates, completed="error" not in response
            )
        data = json.dumps(response).encode()
        writer.write(struct.pack("!Q", len(data)) + data)
        with suppress(ConnectionError):
            await writer.drain()
