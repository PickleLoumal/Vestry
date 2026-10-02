"""
Structured Logging Configuration.

This module configures structlog to output JSON logs for production
and pretty-printed logs for development.

Key Features:
- JSON output: Machine-readable, ready for log aggregation (ELK, Datadog).
- Contextual logging: Automatically include timestamp, log level, and correlation ID.
- OpenTelemetry integration: Automatically includes trace_id and span_id when available.
- Stdlib interception: Captures logs from third-party libraries (e.g., uvicorn, httpx).
- Clean dev output: Minimal noise in development, full context in production.
"""

import logging
import sys
from typing import Any

import structlog
from structlog.types import Processor

from vestry.config import settings

# Try to import OpenTelemetry for trace context
try:
    from opentelemetry import trace

    OTEL_AVAILABLE = True
except ImportError:
    OTEL_AVAILABLE = False
    trace = None


# Fields to hide in development mode (still present in production JSON logs)
_DEV_HIDDEN_FIELDS = frozenset({
    # OpenTelemetry context (visible in Jaeger, not needed in terminal)
    "trace_id",
    "span_id",
    "trace_flags",
    # HTTP request context (redundant in dev, visible in event name)
    "client_ip",
    "method",
    "path",
    "request_id",
})


class _UvicornAccessFilter(logging.Filter):
    """Suppress only known noisy read-only access-log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) != 5:
            return True

        _, method, full_path, _, _ = args
        if method != "GET" or not isinstance(full_path, str):
            return True

        path = full_path.partition("?")[0]
        session_path = path.removeprefix("/agents/sessions/")
        is_session_history = (
            session_path != path
            and session_path.count("/") == 1
            and session_path.endswith("/history")
        )
        return not (
            path == "/health"
            or path == "/agents/sessions"
            or is_session_history
        )


def _add_trace_context(logger: Any, method_name: str, event_dict: dict) -> dict:
    """
    Add OpenTelemetry trace context to log events.
    
    This processor extracts trace_id and span_id from the current OpenTelemetry span
    and adds them to the log event dictionary, enabling correlation between logs and traces.
    """
    if OTEL_AVAILABLE and trace:
        try:
            span = trace.get_current_span()
            if span:
                span_ctx = span.get_span_context()
                if span_ctx.is_valid:
                    # Format trace_id as 32-character hex string (W3C Trace Context format)
                    event_dict["trace_id"] = format(span_ctx.trace_id, "032x")
                    # Format span_id as 16-character hex string
                    event_dict["span_id"] = format(span_ctx.span_id, "016x")
                    # Add trace flags if available
                    if span_ctx.trace_flags:
                        event_dict["trace_flags"] = format(span_ctx.trace_flags, "02x")
        except Exception:
            # Silently fail if trace context is unavailable
            # This ensures logging works even if OpenTelemetry is not configured
            pass
    return event_dict


def _filter_dev_fields(logger: Any, method_name: str, event_dict: dict) -> dict:
    """
    Remove noisy fields from log output in development mode.
    
    These fields are still captured and sent to production logging backends (JSON),
    but are hidden from console output for readability.
    """
    return {k: v for k, v in event_dict.items() if k not in _DEV_HIDDEN_FIELDS}


def _shorten_logger_name(logger: Any, method_name: str, event_dict: dict) -> dict:
    """
    Shorten logger names for cleaner console output.
    
    Examples:
        vestry.ledger.repositories.transaction -> transaction
        vestry.orchestrator.intent_classifier -> intent_classifier
        vestry.agents.quant.agent -> quant.agent
    """
    if "logger" in event_dict:
        name = event_dict["logger"]
        parts = name.split(".")
        if len(parts) >= 2:
            # Keep last 1-2 parts for context
            if parts[-1] == "agent" and len(parts) >= 3:
                event_dict["logger"] = f"{parts[-2]}.{parts[-1]}"
            else:
                event_dict["logger"] = parts[-1]
    return event_dict


def _wrap_for_formatter(logger: Any, method_name: str, event_dict: dict) -> tuple:
    try:
        from vestry.infrastructure.sentry_telemetry import emit_diagnostic_log

        emit_diagnostic_log(method_name, event_dict)
    except Exception as exc:
        # Diagnostics must not abort the operation being diagnosed. Preserve the
        # failure in the original local record without recursively logging it.
        event_dict["sentry_log_error"] = f"{type(exc).__name__}: {exc}"
    # Pass the original exception to stdlib/Sentry before the console formatter
    # turns it into text. Keep the event dict for existing JSON/pretty output.
    if (
        "exc_info" not in event_dict
        and method_name in {"warning", "warn", "error", "critical", "exception"}
        and sys.exc_info()[0] is not None
    ):
        # Recovered failures commonly log only error=str(exc). Preserve the
        # active chain at this shared boundary; respect explicit exc_info=False.
        event_dict["exc_info"] = sys.exc_info()
    args, kwargs = structlog.stdlib.ProcessorFormatter.wrap_for_formatter(
        logger, method_name, event_dict
    )
    if event_dict.get("exc_info"):
        kwargs["exc_info"] = event_dict["exc_info"]
    return args, kwargs


def configure_logging() -> None:
    """
    Configure structured logging for the application.
    Call this once at application startup.
    """

    # Shared processors for both structlog and stdlib logging
    shared_processors: list[Processor] = [
        _add_trace_context,  # Add OpenTelemetry trace context (must be first)
        structlog.contextvars.merge_contextvars,  # Merge context (e.g. request_id)
        structlog.stdlib.add_logger_name,  # Add logger name
        structlog.stdlib.add_log_level,  # Add log level
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.TimeStamper(fmt="iso"),  # ISO 8601 timestamps
    ]

    # Development: Pretty printing with filtered fields
    # Production: JSON with full context
    log_format = settings.log_format.lower() if hasattr(settings, "log_format") else "json"
    is_dev_mode = settings.debug or log_format in ("pretty", "console")
    
    if is_dev_mode:
        # Development: Clean, human-readable output
        colors = sys.stdout.isatty()
        # Add dev-specific processors to clean up output
        dev_processors: list[Processor] = [
            _shorten_logger_name,  # Shorten logger names
            _filter_dev_fields,    # Remove noisy fields
        ]
        renderer = structlog.dev.ConsoleRenderer(
            colors=colors,
            exception_formatter=structlog.dev.plain_traceback,
        )
    else:
        # Production: Full JSON with all context
        dev_processors = []
        renderer = structlog.processors.JSONRenderer()

    structlog.configure(
        processors=[
            *shared_processors,
            _wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    # Configure standard library logging to use structlog
    # In dev mode, add filtering processors before rendering
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.format_exc_info,
            *dev_processors,  # Dev-specific filtering (empty list in production)
            renderer,
        ],
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.addHandler(handler)
    root_logger.setLevel(settings.log_level)

    # Silence noisy libraries
    logging.getLogger("httpx").setLevel(logging.WARNING)

    # Filter routine read-only polling while retaining mutations and unrelated URLs.
    uvicorn_access = logging.getLogger("uvicorn.access")
    uvicorn_access.addFilter(_UvicornAccessFilter())


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """
    Get a structured logger instance.

    Usage:
        from vestry.logging import get_logger
        logger = get_logger(__name__)
        logger.info("event_name", key="value")
    """
    return structlog.get_logger(name)
