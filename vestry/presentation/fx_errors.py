"""HTTP helpers for exact FX aggregation failures."""

from __future__ import annotations

from fastapi import HTTPException

from vestry.ledger.repositories.fx import MissingFxRatesError


def missing_fx_http_exception(exc: MissingFxRatesError) -> HTTPException:
    return HTTPException(
        status_code=422,
        detail={
            "code": "missing_fx_rates",
            "missing_fx_rates": exc.missing_fx_rates,
        },
    )
