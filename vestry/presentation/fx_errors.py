"""HTTP helpers for exact FX aggregation failures."""

from __future__ import annotations

from fastapi import HTTPException, status

from vestry.ledger.repositories.fx import MissingFxRatesError


def missing_fx_http_exception(exc: MissingFxRatesError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_424_FAILED_DEPENDENCY,
        detail={
            "code": "missing_fx_rates",
            "missing_fx_rates": exc.missing_fx_rates,
        },
    )
