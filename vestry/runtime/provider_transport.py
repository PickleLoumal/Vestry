"""Bind a resident chat transport to its currently executing turn.

The actor owns the transport's lifetime. Context propagation supplies that
same owner to the coordinator's producer and sequential compaction loops;
background jobs explicitly run outside this scope.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from vestry.infrastructure.clients.openai_responses import OpenAIResponsesTransport

_transport: ContextVar[OpenAIResponsesTransport | None] = ContextVar(
    "chat_responses_transport", default=None
)


def current_responses_transport() -> OpenAIResponsesTransport | None:
    return _transport.get()


@contextmanager
def responses_transport_scope(
    owner: OpenAIResponsesTransport | None,
) -> Iterator[None]:
    token = _transport.set(owner)
    try:
        yield
    finally:
        _transport.reset(token)
