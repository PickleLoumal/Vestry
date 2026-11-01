"""Execute native VQL programs and retain their host-owned evidence.

The coding process sends a program, not evidence. One execution owns one bridge;
committed rows stay in its canonical result even if later program code fails.
"""

from __future__ import annotations

import asyncio
import json
import struct
from collections.abc import Mapping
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
            await self.server.wait_closed()
        if self.tasks:
            pending = tuple(self.tasks)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        if self.socket_directory is not None:
            self.socket_directory.cleanup()

    def _record_activity(self, request):
        operation = {
            "vql_catalog": "catalog",
            "vql": "query",
            "vql_write": "write",
        }.get(request.get("operation"))
        if operation is None:
            return
        if operation == "catalog":
            sources = (request,)
        else:
            program = request.get("program")
            if not isinstance(program, Mapping):
                return
            sources = (
                program.get("queries", ())
                if operation == "query"
                else program.get("commands", (program,) if "domain" in program else ())
            )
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
        if operation == "query":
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
        activity = AnalysisVqlOperation(operation=operation, targets=targets, **context)
        if activity not in self.activity:
            self.activity.append(activity)

    async def _handle(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            length = struct.unpack("!Q", await reader.readexactly(8))[0]
            request = json.loads(await reader.readexactly(length))
            self._record_activity(request)
            if request.get("operation") == "vql_catalog":
                response = self.domain_catalog(
                    writable=self.domain_write is not None,
                    **{
                        key: value
                        for key, value in request.items()
                        if key != "operation"
                    },
                )
            elif request.get("operation") in {"vql", "vql_write"}:
                execute = (
                    self.domain_write
                    if request["operation"] == "vql_write"
                    else self.domain_query
                )
                if execute is None:
                    raise ValueError("Direct writes require Unlimited mode")
                result = await execute(request["program"])
                if result.receipt["result"]["items"]:
                    self.results.append(result.receipt)
                response = result.result
            else:
                raise ValueError(f"Unknown VQL operation: {request.get('operation')}")
        except asyncio.CancelledError:
            writer.close()
            self.tasks.discard(task)
            raise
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
        try:
            data = json.dumps(response).encode()
            writer.write(struct.pack("!Q", len(data)) + data)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
            self.tasks.discard(task)
