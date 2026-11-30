"""Attach operation and record identifiers to the original exception."""

from typing import Any


def annotate_failure(
    exc: Exception, *, operation: str, identity: dict[str, Any]
) -> None:
    failure = getattr(exc, "vestry_failure", None)
    if failure is None:
        exc.vestry_failure = {  # type: ignore[attr-defined]
            "operation": operation,
            "identity": identity,
        }
    else:
        # Keep the innermost operation. Outer storage/request identities
        # are authoritative even when the failed payload contains wrong IDs.
        for key, value in identity.items():
            if value is not None:
                failure["identity"][key] = value
