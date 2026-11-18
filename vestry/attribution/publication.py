"""Immutable ordinal windows into the append-only records published by one run."""

from collections.abc import Sequence
from dataclasses import dataclass

from vestry.attribution.contracts import AttributionRunSnapshot


@dataclass(frozen=True, slots=True)
class RecordPrefix(Sequence):
    _records: list
    ordinals: range

    def __len__(self):
        return len(self.ordinals)

    def __getitem__(self, index):
        position = self.ordinals[index]
        if isinstance(position, range):
            return RecordPrefix(self._records, position)
        return self._records[position]


@dataclass(frozen=True, slots=True)
class PublishedAttribution:
    run_id: str
    session_id: str
    sources: RecordPrefix
    evidence: RecordPrefix
    evidence_spans: RecordPrefix
    handles: RecordPrefix
    formulas: RecordPrefix
    schema_version = AttributionRunSnapshot.model_fields["schema_version"].default
