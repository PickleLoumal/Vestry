"""Date header for prompt injection.

Keep this module free of prompt-registry imports to avoid circular imports.
"""

from vestry.ledger.business_date import ledger_business_date


def get_date_header(date_iso: str | None = None) -> str:
    """Label the clock without making it the cutoff of historical queries."""
    return (
        "Current date (resolve relative dates only; an explicit requested cutoff "
        f"controls historical reads): {date_iso or ledger_business_date().isoformat()}"
    )
