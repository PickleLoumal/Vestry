"""
Shared runtime helpers for Vestry CLI commands.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any, Awaitable, NoReturn

import click
import typer

from vestry.ledger.db import initialize_ledger_engine


# ---------------------------------------------------------------------------
# Custom Click ParamType for datetime.date
# Root-cause fix: Typer doesn't natively map datetime.date → Click type.
# By registering a proper ParamType, all CLI commands keep `date` in their
# signatures and get free validation + error messages from Click.
# ---------------------------------------------------------------------------
class _DateParamType(click.ParamType):
    """Click parameter type that parses ISO-8601 date strings (YYYY-MM-DD)."""

    name = "DATE"

    def convert(
        self,
        value: Any,
        param: click.Parameter | None,
        ctx: click.Context | None,
    ) -> date | None:
        if value is None:
            return None
        if isinstance(value, date):
            return value
        try:
            return date.fromisoformat(value)
        except (ValueError, TypeError):
            self.fail(
                f"'{value}' is not a valid date. Use YYYY-MM-DD format.",
                param,
                ctx,
            )


DATE_TYPE = _DateParamType()
"""Singleton – import and pass as ``click_type=DATE_TYPE`` on any
``typer.Option`` / ``typer.Argument`` whose Python type is ``date``."""


def run(coro: Awaitable[Any]) -> Any:
    """Run an async repository call from a sync Typer command."""

    async def _wrapped() -> Any:
        await initialize_ledger_engine()
        return await coro

    return asyncio.run(_wrapped())


def to_jsonable(value: Any) -> Any:
    """Convert domain objects to JSON-serializable values."""
    if dataclasses.is_dataclass(value):
        return {
            key: to_jsonable(item)
            for key, item in dataclasses.asdict(value).items()
        }
    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(item) for item in value]
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    return value


def echo_json(payload: Any) -> None:
    """Emit CLI output as formatted JSON."""
    typer.echo(json.dumps(to_jsonable(payload), indent=2, ensure_ascii=False))


def fail(message: str, *, details: Any | None = None, code: int = 1) -> NoReturn:
    """Emit a JSON error and exit with non-zero code."""
    payload: dict[str, Any] = {"error": message}
    if details is not None:
        payload["details"] = to_jsonable(details)
    typer.echo(json.dumps(payload, ensure_ascii=False), err=True)
    raise typer.Exit(code=code)


def parse_decimal(value: str | None, *, field_name: str) -> Decimal | None:
    """Parse a finite Decimal, failing fast for invalid monetary values."""
    if value is None:
        return None
    try:
        parsed = Decimal(value)
    except (InvalidOperation, ValueError):
        fail(f"Invalid decimal value for {field_name}: {value}")
    if not parsed.is_finite():
        fail(f"Invalid decimal value for {field_name}: {value}")
    return parsed


def require_confirmation(*, yes: bool, action: str) -> None:
    """Require interactive confirmation when --yes is not provided."""
    if yes:
        return
    if not typer.confirm(f"{action}. Continue?"):
        fail("Operation cancelled.")
