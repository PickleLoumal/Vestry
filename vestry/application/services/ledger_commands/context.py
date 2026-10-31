"""Request identity and the caller-owned command transaction."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class CommandRequestContext:
    session_id: str
    actor: str


@dataclass(frozen=True, slots=True)
class CommandExecutionContext:
    actor: str
    session: Any | None


_request: ContextVar[CommandRequestContext | None] = ContextVar(
    "ledger_command_request", default=None
)
_execution: ContextVar[CommandExecutionContext | None] = ContextVar(
    "ledger_command_execution", default=None
)


@contextmanager
def command_request_scope(*, session_id: str, actor: str):
    token = _request.set(CommandRequestContext(session_id=session_id, actor=actor))
    try:
        yield
    finally:
        _request.reset(token)


def current_command_request() -> CommandRequestContext:
    context = _request.get()
    if context is None:
        raise RuntimeError("Ledger command request context is unavailable")
    return context


@contextmanager
def command_execution_scope(context: CommandExecutionContext):
    token = _execution.set(context)
    try:
        yield
    finally:
        _execution.reset(token)


def require_command_execution() -> CommandExecutionContext:
    context = _execution.get()
    if context is None:
        raise RuntimeError("Ledger command requires a caller-owned unit of work")
    return context
