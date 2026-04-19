"""Per-request runtime identity carried via ``contextvars``.

The orchestrator's tool dispatch path
(``vestry.orchestrator.responses_loop.ResponsesAgentLoop``) calls handlers
with only the LLM-supplied ``arguments`` dict — there is no slot for
request-scoped identity (``user_id``, ``session_id``).

For PR3's ``remember`` tool the identity matters: a write must be scoped
to the right user. Rather than rebuild every existing tool signature, we
park identity on two ``ContextVar``s set by the chat service for the
duration of a graph run, and read by handlers that need it.

Design constraints (intentional):

- Two separate ``ContextVar``s, not a single dict, so ``copy_context``
  semantics are obvious and a missing/None value can't shadow the other.
- ``set_runtime_identity`` is a context manager that uses the
  ``ContextVar.reset(token)`` pattern so a graph-node exception still
  restores the prior value (no leak between requests in the same
  worker).
- All readers tolerate a missing value (return ``None``) — tools must
  fail gracefully when called outside a chat-service scope (e.g. unit
  tests that exercise the registry directly).
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Iterator

_USER_ID_CV: ContextVar[str | None] = ContextVar(
    "vestry_runtime_user_id", default=None
)
_SESSION_ID_CV: ContextVar[str | None] = ContextVar(
    "vestry_runtime_session_id", default=None
)


def get_runtime_user_id() -> str | None:
    """Return the active user_id, or None if no scope is installed."""
    return _USER_ID_CV.get()


def get_runtime_session_id() -> str | None:
    """Return the active session_id, or None if no scope is installed."""
    return _SESSION_ID_CV.get()


@contextmanager
def set_runtime_identity(
    *,
    user_id: str | None,
    session_id: str | None,
) -> Iterator[None]:
    """Install identity for the duration of the ``with`` block.

    Both tokens are reset in a ``finally`` so an exception inside the
    block (e.g. graph node failure) restores the prior values rather
    than leaking the new ones into the next request that shares this
    asyncio task.
    """
    user_token: Token[str | None] = _USER_ID_CV.set(user_id)
    session_token: Token[str | None] = _SESSION_ID_CV.set(session_id)
    try:
        yield
    finally:
        _SESSION_ID_CV.reset(session_token)
        _USER_ID_CV.reset(user_token)


__all__ = [
    "get_runtime_user_id",
    "get_runtime_session_id",
    "set_runtime_identity",
]
