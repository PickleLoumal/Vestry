"""Vestry's composable domain query and evidence-bearing result protocol."""

VQL_DECIMAL_PRECISION = 38


class VqlQueryError(ValueError):
    """The caller can repair this query without changing the ledger."""
