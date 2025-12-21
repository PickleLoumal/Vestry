"""
OpenTelemetry Tracing Utilities.

Provides convenient helpers for creating spans in async contexts.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

try:
    from opentelemetry import trace

    OTEL_AVAILABLE = True
except ImportError:
    OTEL_AVAILABLE = False
    trace = None


def get_tracer(name: str) -> Any:
    """
    Get an OpenTelemetry tracer instance.
    
    Args:
        name: Tracer name (typically __name__)
    
    Returns:
        Tracer instance, or None if OpenTelemetry is not available
    """
    if not OTEL_AVAILABLE or trace is None:
        return None
    
    return trace.get_tracer(name)


@asynccontextmanager
async def trace_span(
    name: str,
    tracer: Any | None = None,
    attributes: dict[str, Any] | None = None,
):
    """
    Async context manager for creating OpenTelemetry spans.
    
    Usage:
        tracer = get_tracer(__name__)
        async with trace_span("operation_name", tracer, {"key": "value"}):
            # Your code here
            pass
    
    Args:
        name: Span name
        tracer: Tracer instance (from get_tracer())
        attributes: Optional span attributes
    
    Yields:
        Span context
    """
    if not OTEL_AVAILABLE or trace is None or tracer is None:
        # If OpenTelemetry is not available, yield a no-op context
        yield None
        return
    
    with tracer.start_as_current_span(name) as span:
        if attributes and span:
            for key, value in attributes.items():
                # Convert value to appropriate type for OpenTelemetry
                if isinstance(value, (str, int, float, bool)):
                    span.set_attribute(key, value)
                elif isinstance(value, (list, tuple)):
                    # OpenTelemetry supports arrays
                    span.set_attribute(key, list(value))
                else:
                    # Convert to string for other types
                    span.set_attribute(key, str(value))
        
        yield span


def set_span_attribute(span: Any, key: str, value: Any) -> None:
    """
    Safely set a span attribute.
    
    Args:
        span: OpenTelemetry span (can be None)
        key: Attribute key
        value: Attribute value
    """
    if span is None or not OTEL_AVAILABLE:
        return
    
    try:
        if isinstance(value, (str, int, float, bool)):
            span.set_attribute(key, value)
        elif isinstance(value, (list, tuple)):
            span.set_attribute(key, list(value))
        else:
            span.set_attribute(key, str(value))
    except Exception:
        # Silently fail if attribute setting fails
        pass


def set_span_status(span: Any, status_code: str, description: str | None = None) -> None:
    """
    Set span status (OK, ERROR, etc.).
    
    Args:
        span: OpenTelemetry span (can be None)
        status_code: Status code ("OK", "ERROR", "UNSET")
        description: Optional status description
    """
    if span is None or not OTEL_AVAILABLE or trace is None:
        return
    
    try:
        from opentelemetry.trace import Status, StatusCode
        
        status_map = {
            "OK": StatusCode.OK,
            "ERROR": StatusCode.ERROR,
            "UNSET": StatusCode.UNSET,
        }
        
        code = status_map.get(status_code.upper(), StatusCode.UNSET)
        span.set_status(Status(code, description))
    except Exception:
        pass

