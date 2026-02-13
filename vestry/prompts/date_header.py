"""Date header for prompt injection. No prompts dependencies to avoid circular imports."""

from datetime import date


def get_date_header() -> str:
    """Return date line for injection at top of prompts. Format: Date: YYYY-MM-DD"""
    return f"Date: {date.today().isoformat()}"
