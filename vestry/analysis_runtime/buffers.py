"""Thread-safe incremental output capture for analysis processes."""

from __future__ import annotations

import threading

from vestry.analysis_runtime.contracts import AnalysisLogSnapshot

_OMISSION_TEMPLATE = "\n... {omitted} bytes omitted ...\n"


class _HeadTailBuffer:
    """Capped stable prefix and latest suffix, as in Codex HeadTailBuffer."""

    def __init__(self, max_bytes: int) -> None:
        if max_bytes < 2:
            raise ValueError("max_bytes must be at least two")
        self._max_bytes = max_bytes
        self._buffer = bytearray()
        self._total_bytes = 0
        self._omitted = 0

    def append(self, value: bytes) -> None:
        if not value:
            return
        self._total_bytes += len(value)
        self._buffer.extend(value)
        overflow = len(self._buffer) - self._max_bytes
        if overflow > 0:
            head_size = self._max_bytes // 2
            del self._buffer[head_size : head_size + overflow]
            self._omitted += overflow

    @property
    def retained_bytes(self) -> int:
        return len(self._buffer)

    def snapshot(self, max_bytes: int) -> AnalysisLogSnapshot:
        max_bytes = max(0, min(self._max_bytes, max_bytes))
        payload = bytes(self._buffer)
        omitted = self._omitted

        if len(payload) > max_bytes:
            head_size = max_bytes // 2
            tail_size = max_bytes - head_size
            omitted += len(payload) - max_bytes
            payload = payload[:head_size] + (payload[-tail_size:] if tail_size else b"")
        if omitted:
            marker = _OMISSION_TEMPLATE.format(omitted=omitted).encode("utf-8")
            midpoint = len(payload) // 2
            payload = payload[:midpoint] + marker + payload[midpoint:]
        return AnalysisLogSnapshot(
            text=payload.decode("utf-8", errors="replace"),
            total_bytes=self._total_bytes,
            omitted_bytes=omitted,
        )


class IncrementalOutputBuffer:
    """Codex OutputBuffers: drain pending output, retain a bounded transcript.

    Both buffers are appended under one lock. Model polling consumes only
    pending bytes; the completion transcript is independent of polling limits.
    """

    def __init__(self, max_bytes: int) -> None:
        self._max_bytes = max_bytes
        self._pending = _HeadTailBuffer(max_bytes)
        self._transcript = _HeadTailBuffer(max_bytes)
        self._lock = threading.Lock()

    def append(self, value: bytes) -> None:
        with self._lock:
            self._pending.append(value)
            self._transcript.append(value)

    @property
    def pending_bytes(self) -> int:
        with self._lock:
            return self._pending.retained_bytes

    def has_pending(self) -> bool:
        return self.pending_bytes > 0

    def drain(self, max_output_tokens: int) -> AnalysisLogSnapshot:
        return self.drain_bytes(max_output_tokens * 4)

    def drain_bytes(self, max_bytes: int) -> AnalysisLogSnapshot:
        with self._lock:
            snapshot = self._pending.snapshot(max_bytes)
            self._pending = _HeadTailBuffer(self._max_bytes)
            return snapshot

    def transcript(self) -> AnalysisLogSnapshot:
        with self._lock:
            return self._transcript.snapshot(self._max_bytes)


__all__ = ["IncrementalOutputBuffer"]
