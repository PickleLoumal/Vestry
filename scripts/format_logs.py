#!/usr/bin/env python3
"""
Format JSON logs for better readability in terminal.

Usage:
    # Pipe logs through this script
    tail -f app.log | python scripts/format_logs.py
    
    # Or use with justfile
    just logs | just format-logs
"""

import json
import sys
from datetime import datetime
from typing import Any

# ANSI color codes
COLORS = {
    "reset": "\033[0m",
    "bold": "\033[1m",
    "dim": "\033[2m",
    "red": "\033[31m",
    "green": "\033[32m",
    "yellow": "\033[33m",
    "blue": "\033[34m",
    "magenta": "\033[35m",
    "cyan": "\033[36m",
    "white": "\033[37m",
    "gray": "\033[90m",
}

# Log level colors
LEVEL_COLORS = {
    "DEBUG": COLORS["dim"] + COLORS["gray"],
    "INFO": COLORS["green"],
    "WARNING": COLORS["yellow"],
    "ERROR": COLORS["red"],
    "CRITICAL": COLORS["red"] + COLORS["bold"],
}


def colorize(text: str, color: str) -> str:
    """Add color to text if output is a TTY."""
    if sys.stdout.isatty():
        return f"{color}{text}{COLORS['reset']}"
    return text


def format_timestamp(ts: str) -> str:
    """Format ISO timestamp to readable format."""
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.strftime("%H:%M:%S")
    except Exception:
        return ts


def format_value(value: Any, indent: int = 0) -> str:
    """Format a value for display."""
    if isinstance(value, dict):
        if not value:
            return "{}"
        lines = ["{"]
        for key, val in value.items():
            lines.append(f"{'  ' * (indent + 1)}{key}: {format_value(val, indent + 1)}")
        lines.append(f"{'  ' * indent}}}")
        return "\n".join(lines)
    elif isinstance(value, list):
        if not value:
            return "[]"
        if len(value) <= 3:
            return "[" + ", ".join(format_value(v, indent) for v in value) + "]"
        return f"[{len(value)} items]"
    elif isinstance(value, str):
        if len(value) > 100:
            return f'"{value[:97]}..."'
        return f'"{value}"'
    elif isinstance(value, (int, float)):
        return str(value)
    elif isinstance(value, bool):
        return "true" if value else "false"
    elif value is None:
        return "null"
    else:
        return str(value)


def format_log_line(line: str) -> str:
    """Format a single log line."""
    line = line.strip()
    if not line:
        return ""
    
    # Try to parse as JSON
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        # Not JSON, return as-is
        return line
    
    # Extract key fields
    event = data.get("event", "unknown")
    level = data.get("level", "INFO").upper()
    timestamp = format_timestamp(data.get("timestamp", ""))
    logger = data.get("logger", "")
    trace_id = data.get("trace_id", "")
    span_id = data.get("span_id", "")
    request_id = data.get("request_id", "")
    
    # Build formatted output
    parts = []
    
    # Timestamp
    parts.append(colorize(f"[{timestamp}]", COLORS["dim"] + COLORS["gray"]))
    
    # Level
    level_color = LEVEL_COLORS.get(level, COLORS["white"])
    parts.append(colorize(f"{level:7}", level_color))
    
    # Event name
    parts.append(colorize(event, COLORS["cyan"] + COLORS["bold"]))
    
    # Logger (shortened)
    if logger:
        logger_short = logger.split(".")[-1]
        parts.append(colorize(f"({logger_short})", COLORS["dim"] + COLORS["gray"]))
    
    # Key fields
    key_fields = []
    if trace_id:
        key_fields.append(f"trace={trace_id[:8]}...")
    if span_id:
        key_fields.append(f"span={span_id[:8]}...")
    if request_id:
        key_fields.append(f"req={request_id[:8]}...")
    
    if key_fields:
        parts.append(colorize(" | ".join(key_fields), COLORS["dim"] + COLORS["gray"]))
    
    # Important fields (excluding already shown ones)
    exclude_fields = {
        "event", "level", "timestamp", "logger", "trace_id", "span_id", 
        "request_id", "trace_flags", "method", "path", "client_ip"
    }
    
    important_fields = []
    for key in ["error", "status", "duration_ms", "duration_s", "total_ms", "count"]:
        if key in data and key not in exclude_fields:
            important_fields.append(f"{key}={format_value(data[key])}")
    
    if important_fields:
        parts.append(" | " + " | ".join(important_fields))
    
    return " ".join(parts)


def main():
    """Main entry point."""
    try:
        for line in sys.stdin:
            formatted = format_log_line(line)
            if formatted:
                print(formatted)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

