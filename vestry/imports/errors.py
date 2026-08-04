"""Stable application errors for CSV import state transitions."""

from __future__ import annotations


class CsvImportNotFoundError(LookupError):
    pass


class CsvImportVersionConflictError(RuntimeError):
    def __init__(self, current_version: int) -> None:
        super().__init__("CSV import version is stale")
        self.current_version = current_version


class CsvImportStateError(RuntimeError):
    pass


class CsvReviewResolutionLeaseConflict(CsvImportStateError):
    """Another physical delivery already owns this logical review run."""
