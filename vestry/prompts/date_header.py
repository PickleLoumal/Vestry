"""Date header for prompt injection.

Keep this module free of prompt-registry imports to avoid circular imports.
"""

from vestry.ledger.business_date import ledger_business_date


def get_date_header() -> str:
    """Return date line for injection at top of prompts. Format: Date: YYYY-MM-DD"""
    return f"Date: {ledger_business_date().isoformat()}"
