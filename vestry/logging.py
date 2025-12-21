"""
Structured Logging Configuration.

This module configures structlog to output JSON logs for production
and pretty-printed logs for development.

Key Features:
- JSON output: Machine-readable, ready for log aggregation (ELK, Datadog).
- Contextual logging: Automatically include timestamp, log level, and correlation ID.
- OpenTelemetry integration: Automatically includes trace_id and span_id when available.
- Stdlib interception: Captures logs from third-party libraries (e.g., uvicorn, httpx).
"""

import logging
import sys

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


def _add_trace_context(logger, method_name, event_dict):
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
        structlog.processors.format_exc_info,  # Format exceptions
        structlog.processors.TimeStamper(fmt="iso"),  # ISO 8601 timestamps
    ]

    # Development: Pretty printing
    # Production: JSON
    if settings.debug:
        # In debug mode, use ConsoleRenderer for human-readable logs
        renderer = structlog.dev.ConsoleRenderer()
    else:
        # In production, use JSONRenderer for machine-readable logs
        renderer = structlog.processors.JSONRenderer()

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    # Configure standard library logging to use structlog
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.addHandler(handler)
    root_logger.setLevel(settings.log_level)

    # Silence noisy libraries
    logging.getLogger(
        "uvicorn.access"
    ).propagate = False  # Handle access logs separately if needed
    logging.getLogger("httpx").setLevel(logging.WARNING)


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """
    Get a structured logger instance.

    Usage:
        from vestry.logging import get_logger
        logger = get_logger(__name__)
        logger.info("event_name", key="value")
    """
    return structlog.get_logger(name)
