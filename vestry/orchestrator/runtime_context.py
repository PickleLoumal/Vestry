"""Per-request runtime identity carried via ``contextvars``.

The orchestrator's tool dispatch path
(``vestry.runtime.loop.model_loop.ModelToolLoop``) calls handlers
with only the LLM-supplied ``arguments`` dict — there is no slot for
request-scoped identity (``user_id``, ``session_id``).

For PR3's ``remember`` tool the identity matters: a write must be scoped
to the right user. Provider-aware domain tools (including Dream running as
an Automation) also need the model selected for the turn. Rather than rebuild
every existing tool signature, we park those values on request-scoped
``ContextVar``s and read them only from handlers that need them.

Design constraints (intentional):

- Separate ``ContextVar``s, not a single dict, so ``copy_context``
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

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token

_USER_ID_CV: ContextVar[str | None] = ContextVar("vestry_runtime_user_id", default=None)
_SESSION_ID_CV: ContextVar[str | None] = ContextVar(
    "vestry_runtime_session_id", default=None
)
_RUN_ID_CV: ContextVar[str | None] = ContextVar("vestry_runtime_run_id", default=None)
_AUTOMATION_ID_CV: ContextVar[str | None] = ContextVar(
    "vestry_runtime_automation_id", default=None
)
_AUTOMATION_RUN_ID_CV: ContextVar[str | None] = ContextVar(
    "vestry_runtime_automation_run_id", default=None
)
_AUTOMATION_ATTEMPT_ID_CV: ContextVar[str | None] = ContextVar(
    "vestry_runtime_automation_attempt_id", default=None
)
_ACTIVE_LEDGER_ID_CV: ContextVar[str | None] = ContextVar(
    "vestry_runtime_active_ledger_id", default=None
)
_PROVIDER_CV: ContextVar[str | None] = ContextVar(
    "vestry_runtime_provider", default=None
)
_PROVIDER_MODEL_CV: ContextVar[str | None] = ContextVar(
    "vestry_runtime_provider_model", default=None
)
_MODEL_PROFILE_ID_CV: ContextVar[str | None] = ContextVar(
    "vestry_runtime_model_profile_id", default=None
)
_CURRENT_ROUTE_CV: ContextVar[str | None] = ContextVar(
    "vestry_runtime_current_route", default=None
)


_SUGGESTION_SOURCES_CV: ContextVar[frozenset[str] | None] = ContextVar(
    "vestry_suggestion_sources", default=None
)


def get_suggestion_sources() -> frozenset[str] | None:
    return _SUGGESTION_SOURCES_CV.get()


def get_runtime_user_id() -> str | None:
    """Return the active user_id, or None if no scope is installed."""
    return _USER_ID_CV.get()


def get_runtime_session_id() -> str | None:
    """Return the active session_id, or None if no scope is installed."""
    return _SESSION_ID_CV.get()


def get_runtime_run_id() -> str | None:
    return _RUN_ID_CV.get()


def get_runtime_automation_id() -> str | None:
    return _AUTOMATION_ID_CV.get()


def get_runtime_automation_run_id() -> str | None:
    return _AUTOMATION_RUN_ID_CV.get()


def get_runtime_automation_attempt_id() -> str | None:
    return _AUTOMATION_ATTEMPT_ID_CV.get()


def get_runtime_active_ledger_id() -> str | None:
    return _ACTIVE_LEDGER_ID_CV.get()


def get_runtime_provider() -> str | None:
    """Return the active runtime provider for provider-aware domain tools."""
    return _PROVIDER_CV.get()


def get_runtime_provider_model() -> str | None:
    """Return the active runtime model override, if one was selected."""
    return _PROVIDER_MODEL_CV.get()


def get_runtime_model_profile_id() -> str | None:
    """Return the canonical model profile selected for the active turn."""
    return _MODEL_PROFILE_ID_CV.get()


def get_runtime_current_route() -> str | None:
    """Return the authenticated turn's current app route, if one was installed."""

    return _CURRENT_ROUTE_CV.get()


@contextmanager
def set_runtime_identity(
    *,
    user_id: str | None,
    session_id: str | None,
    run_id: str | None = None,
    automation_id: str | None = None,
    automation_run_id: str | None = None,
    automation_attempt_id: str | None = None,
    active_ledger_id: str | None = None,
    provider: str | None = None,
    provider_model: str | None = None,
    model_profile_id: str | None = None,
    current_route: str | None = None,
    suggestion_sources: frozenset[str] | None = None,
) -> Iterator[None]:
    """Install identity for the duration of the ``with`` block.

    Both tokens are reset in a ``finally`` so an exception inside the
    block (e.g. graph node failure) restores the prior values rather
    than leaking the new ones into the next request that shares this
    asyncio task.
    """
    user_token: Token[str | None] = _USER_ID_CV.set(user_id)
    session_token: Token[str | None] = _SESSION_ID_CV.set(session_id)
    run_token: Token[str | None] = _RUN_ID_CV.set(run_id)
    automation_token: Token[str | None] = _AUTOMATION_ID_CV.set(automation_id)
    automation_run_token: Token[str | None] = _AUTOMATION_RUN_ID_CV.set(
        automation_run_id
    )
    attempt_token: Token[str | None] = _AUTOMATION_ATTEMPT_ID_CV.set(
        automation_attempt_id
    )
    active_ledger_token: Token[str | None] = _ACTIVE_LEDGER_ID_CV.set(active_ledger_id)
    provider_token: Token[str | None] = _PROVIDER_CV.set(provider)
    provider_model_token: Token[str | None] = _PROVIDER_MODEL_CV.set(provider_model)
    model_profile_id_token: Token[str | None] = _MODEL_PROFILE_ID_CV.set(
        model_profile_id
    )
    current_route_token: Token[str | None] = _CURRENT_ROUTE_CV.set(current_route)
    sources_token = _SUGGESTION_SOURCES_CV.set(suggestion_sources)
    try:
        yield
    finally:
        _SUGGESTION_SOURCES_CV.reset(sources_token)
        _CURRENT_ROUTE_CV.reset(current_route_token)
        _MODEL_PROFILE_ID_CV.reset(model_profile_id_token)
        _PROVIDER_MODEL_CV.reset(provider_model_token)
        _PROVIDER_CV.reset(provider_token)
        _SESSION_ID_CV.reset(session_token)
        _RUN_ID_CV.reset(run_token)
        _ACTIVE_LEDGER_ID_CV.reset(active_ledger_token)
        _AUTOMATION_ID_CV.reset(automation_token)
        _AUTOMATION_RUN_ID_CV.reset(automation_run_token)
        _AUTOMATION_ATTEMPT_ID_CV.reset(attempt_token)
        _USER_ID_CV.reset(user_token)


__all__ = [
    "get_runtime_active_ledger_id",
    "get_runtime_automation_attempt_id",
    "get_runtime_automation_id",
    "get_runtime_automation_run_id",
    "get_runtime_current_route",
    "get_runtime_model_profile_id",
    "get_runtime_provider",
    "get_runtime_provider_model",
    "get_runtime_run_id",
    "get_runtime_session_id",
    "get_runtime_user_id",
    "set_runtime_identity",
]
