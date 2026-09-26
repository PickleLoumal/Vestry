"""Thread-safe incremental output capture for analysis processes."""

from __future__ import annotations

import threading

from vestry.analysis_runtime.contracts import AnalysisLogSnapshot

_OMISSION_TEMPLATE = "\n... {omitted} bytes omitted ...\n"


class IncrementalOutputBuffer:
    """Drain recent output once while bounding memory and provider context."""

    def __init__(self, max_bytes: int) -> None:
        if max_bytes < 2:
            raise ValueError("max_bytes must be at least two")
        self._max_bytes = max_bytes
        self._buffer = bytearray()
        self._total_bytes = 0
        self._pending_omitted = 0
        self._lock = threading.Lock()

    def append(self, value: bytes) -> None:
        if not value:
            return
        with self._lock:
            self._total_bytes += len(value)
            self._buffer.extend(value)
            overflow = len(self._buffer) - self._max_bytes
            if overflow > 0:
                head_size = self._max_bytes // 2
                del self._buffer[head_size : head_size + overflow]
                self._pending_omitted += overflow

    def has_pending(self) -> bool:
        with self._lock:
            return bool(self._buffer or self._pending_omitted)

    def drain(self, max_output_tokens: int) -> AnalysisLogSnapshot:
        max_bytes = max(1, min(self._max_bytes, max_output_tokens * 4))
        with self._lock:
            payload = bytes(self._buffer)
            self._buffer.clear()
            omitted = self._pending_omitted
            self._pending_omitted = 0
            total = self._total_bytes

        if len(payload) > max_bytes:
            head_size = max_bytes // 2
            tail_size = max_bytes - head_size
            omitted += len(payload) - max_bytes
            payload = payload[:head_size] + payload[-tail_size:]
        if omitted:
            marker = _OMISSION_TEMPLATE.format(omitted=omitted).encode("utf-8")
            midpoint = len(payload) // 2
            payload = payload[:midpoint] + marker + payload[midpoint:]
        return AnalysisLogSnapshot(
            text=payload.decode("utf-8", errors="replace"),
            total_bytes=total,
            omitted_bytes=omitted,
        )


__all__ = ["IncrementalOutputBuffer"]
