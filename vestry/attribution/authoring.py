"""Resolve native evidence coordinates against one immutable run snapshot."""

from dataclasses import dataclass

from vestry.attribution.contracts import (
    AttributionRunSnapshot,
    EvidenceHandle,
    EvidenceItem,
)
from vestry.attribution.references import ModelEvidenceReferenceIndex


@dataclass(frozen=True, slots=True)
class EvidenceAuthoringResolver:
    snapshot: AttributionRunSnapshot
    references: ModelEvidenceReferenceIndex

    @classmethod
    def from_snapshot(
        cls, snapshot: AttributionRunSnapshot
    ) -> "EvidenceAuthoringResolver":
        return cls(
            snapshot=snapshot,
            references=ModelEvidenceReferenceIndex.from_snapshot(snapshot),
        )

    def reference_for_evidence_id(self, evidence_id: str) -> str | None:
        return self.references.reference_for_evidence_id(evidence_id)

    def evidence_for_reference(self, reference: str) -> EvidenceItem | None:
        return self.references.evidence_for_authoring_reference(reference)

    def handle_for_reference(self, reference: str) -> EvidenceHandle | None:
        return self.references.handle_for_authoring_reference(reference)

    def canonical_alias_for_reference(self, reference: str) -> str | None:
        return self.references.canonical_alias_for_authoring_reference(reference)

    def display_for_reference(self, reference: str) -> str | None:
        return self.references.display_for_authoring_reference(reference)
