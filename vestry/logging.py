"""
Structured Logging Configuration.

This module configures structlog to output JSON logs for production
and pretty-printed logs for development.

Key Features:
- JSON output: Machine-readable, ready for log aggregation (ELK, Datadog).
- Contextual logging: Automatically include timestamp, log level, and correlation ID.
- Stdlib interception: Captures logs from third-party libraries (e.g., uvicorn, httpx).
"""

import logging
import sys
from typing import Any

import structlog
from structlog.types import Processor

from vestry.config import settings


def configure_logging() -> None:
    """
    Configure structured logging for the application.
    Call this once at application startup.
    """
    
    # Shared processors for both structlog and stdlib logging
    shared_processors: list[Processor] = [
        structlog.contextvars.merge_contextvars,  # Merge context (e.g. request_id)
        structlog.stdlib.add_logger_name,         # Add logger name
        structlog.stdlib.add_log_level,           # Add log level
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,     # Format exceptions
        structlog.processors.TimeStamper(fmt="iso"), # ISO 8601 timestamps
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
    logging.getLogger("uvicorn.access").propagate = False # Handle access logs separately if needed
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

