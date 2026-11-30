"""Bounded byte transports below the MCP SDK's JSON and event parsers."""

from __future__ import annotations

import os
import re
import sys
import zlib
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

import anyio
import httpx
from mcp.client.stdio import get_default_environment
from mcp.os.posix.utilities import terminate_posix_process_tree
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCMessage

from .models import PluginPlatformError


@dataclass(frozen=True, slots=True)
class IngressLimits:
    frame_bytes: int

    def __post_init__(self):
        if self.frame_bytes < 1:
            raise ValueError("MCP frame budget must be positive")


class _FrameBudget:
    def __init__(self, limit: int, *, events: bool):
        self.limit = limit
        self.events = events
        self.size = 0
        self.line_size = 0
        self.after_cr = False
        self.completed_cr_size = 0

    def feed(self, chunk: bytes) -> None:
        if not chunk:
            # Decompression may emit nothing between the two halves of CRLF.
            return
        if not self.events:
            self.size += len(chunk)
            self._check()
            return
        # SSE permits LF, CRLF and CR line endings, including split chunks.
        if self.after_cr and chunk.startswith(b"\n"):
            if self.completed_cr_size:
                if self.completed_cr_size + 1 > self.limit:
                    raise PluginPlatformError("plugin_message_limit")
            else:
                self.size += 1
                self._check()
            chunk = chunk[1:]
        self.completed_cr_size = 0
        offset = 0
        for match in re.finditer(rb"\r\n|\r|\n", chunk):
            self.size += match.end() - offset
            self.line_size += match.start() - offset
            self._check()
            if self.line_size == 0:
                if match.end() == len(chunk) and match.group() == b"\r":
                    self.completed_cr_size = self.size
                self.size = 0
            self.line_size = 0
            offset = match.end()
        self.after_cr = chunk.endswith(b"\r")
        self.size += len(chunk) - offset
        self.line_size += len(chunk) - offset
        self._check()

    def _check(self) -> None:
        if self.size > self.limit:
            raise PluginPlatformError("plugin_message_limit")


class _BoundedResponse(httpx.AsyncByteStream):
    def __init__(self, stream, *, encoding, events, limits, on_error):
        self._stream = stream
        self._budget = _FrameBudget(limits.frame_bytes, events=events)
        self._on_error = on_error
        self._decoder = (
            zlib.decompressobj(31 if encoding == "gzip" else zlib.MAX_WBITS)
            if encoding in {"gzip", "deflate"}
            else None
        )

    async def __aiter__(self) -> AsyncIterator[bytes]:
        try:
            async for chunk in self._stream:
                if self._decoder is None:
                    self._budget.feed(chunk)
                    yield chunk
                    continue
                pending = chunk
                while pending:
                    decoded = self._decoder.decompress(pending, 16384)
                    pending = self._decoder.unconsumed_tail
                    self._budget.feed(decoded)
                    if decoded:
                        yield decoded
                if self._decoder.unused_data:
                    raise PluginPlatformError("plugin_http_encoding_invalid")
            if self._decoder is not None and not self._decoder.eof:
                raise PluginPlatformError("plugin_http_encoding_invalid")
        except (PluginPlatformError, zlib.error, httpx.TransportError) as exc:
            error = (
                exc
                if isinstance(exc, PluginPlatformError)
                else PluginPlatformError(
                    "plugin_http_encoding_invalid"
                    if isinstance(exc, zlib.error)
                    else "plugin_transport_failed"
                )
            )
            self._on_error(error)
            raise error from None

    async def aclose(self):
        await self._stream.aclose()


class BoundedHttpTransport(httpx.AsyncBaseTransport):
    def __init__(self, limits, on_error, *, transport=None):
        self._limits = limits
        self._on_error = on_error
        self._transport = transport or httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request):
        try:
            response = await self._transport.handle_async_request(request)
        except httpx.TransportError:
            error = PluginPlatformError("plugin_transport_failed")
            self._on_error(error)
            raise error from None
        encoding = response.headers.get("content-encoding", "identity").lower()
        error_code = (
            "plugin_http_redirect_denied"
            if response.is_redirect
            else "plugin_http_encoding_unsupported"
            if encoding not in {"identity", "gzip", "deflate"}
            else None
        )
        if error_code:
            await response.aclose()
            error = PluginPlatformError(error_code)
            self._on_error(error)
            raise error
        return httpx.Response(
            response.status_code,
            headers=[
                (key, value)
                for key, value in response.headers.raw
                if key.lower() not in {b"content-encoding", b"content-length"}
            ],
            stream=_BoundedResponse(
                response.stream,
                encoding=encoding,
                events=response.headers.get("content-type", "")
                .lower()
                .startswith("text/event-stream"),
                limits=self._limits,
                on_error=self._on_error,
            ),
            extensions=response.extensions,
        )

    async def aclose(self):
        await self._transport.aclose()


@asynccontextmanager
async def bounded_stdio(config, limits: IngressLimits, on_error: Callable):
    """Own process lifecycle and bounded framing; ClientSession owns MCP."""
    read_writer, read_stream = anyio.create_memory_object_stream(0)
    write_stream, write_reader = anyio.create_memory_object_stream(0)
    process = await anyio.open_process(
        [config.command, *config.args],
        cwd=config.cwd,
        env={**get_default_environment(), **config.env},
        stderr=sys.stderr,
        start_new_session=os.name == "posix",
    )

    async def read_frames():
        pending = bytearray()
        try:
            async with read_writer:
                while True:
                    chunk = await process.stdout.receive(16384)
                    for part in chunk.splitlines(keepends=True):
                        pending.extend(part)
                        if len(pending) > limits.frame_bytes:
                            raise PluginPlatformError("plugin_message_limit")
                        if pending.endswith(b"\n"):
                            message = JSONRPCMessage.model_validate_json(pending)
                            pending.clear()
                            await read_writer.send(SessionMessage(message))
        except anyio.EndOfStream:
            on_error(PluginPlatformError("plugin_connection_closed"))
        except Exception as exc:
            error = (
                exc
                if isinstance(exc, PluginPlatformError)
                else PluginPlatformError("plugin_message_invalid")
            )
            on_error(error)

    async def write_frames():
        async with write_reader:
            async for message in write_reader:
                data = message.message.model_dump_json(
                    by_alias=True, exclude_none=True
                ).encode()
                await process.stdin.send(data + b"\n")

    async with process, anyio.create_task_group() as tasks:
        tasks.start_soon(read_frames)
        tasks.start_soon(write_frames)
        try:
            yield read_stream, write_stream
        finally:
            tasks.cancel_scope.cancel()
            with anyio.CancelScope(shield=True):
                await process.stdin.aclose()
                with anyio.move_on_after(2) as grace:
                    await process.wait()
                if grace.cancel_called:
                    if os.name == "posix":
                        await terminate_posix_process_tree(process, 2)
                    else:
                        process.kill()
                        await process.wait()
                await read_stream.aclose()
                await write_stream.aclose()
