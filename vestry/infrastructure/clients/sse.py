"""Shared byte-stream framing for Server-Sent Events provider transports."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from dataclasses import dataclass, field

import httpx


@dataclass
class SSEDataDecoder:
    """Incrementally decode SSE ``data`` frames across arbitrary HTTP chunks."""

    buffer: str = ""
    data_lines: list[str] = field(default_factory=list)

    previous_chunk_ended_in_cr: bool = False

    def feed(self, chunk: str, *, eof: bool = False) -> list[str]:
        if chunk:
            skip_lf = self.previous_chunk_ended_in_cr and chunk.startswith("\n")
            self.previous_chunk_ended_in_cr = chunk.endswith("\r")
            if skip_lf:
                chunk = chunk[1:]
            self.buffer += chunk.replace("\r\n", "\n").replace("\r", "\n")
        payloads: list[str] = []
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            self._accept_line(line, payloads)
        if eof:
            if self.buffer:
                self._accept_line(self.buffer, payloads)
                self.buffer = ""
            self._dispatch(payloads)
        return payloads

    def _accept_line(self, line: str, payloads: list[str]) -> None:
        if line == "":
            self._dispatch(payloads)
            return
        if line.startswith(":") or not line.startswith("data:"):
            return
        value = line[5:]
        if value.startswith(" "):
            value = value[1:]
        self.data_lines.append(value)

    def _dispatch(self, payloads: list[str]) -> None:
        if self.data_lines:
            payloads.append("\n".join(self.data_lines))
            self.data_lines.clear()


async def iter_sse_data_payloads(
    response: httpx.Response,
) -> AsyncGenerator[str, None]:
    """Yield complete SSE ``data`` payloads from an HTTP response stream."""

    decoder = SSEDataDecoder()
    async for chunk in response.aiter_text():
        for payload in decoder.feed(chunk):
            yield payload
    for payload in decoder.feed("", eof=True):
        yield payload


__all__ = ["SSEDataDecoder", "iter_sse_data_payloads"]
