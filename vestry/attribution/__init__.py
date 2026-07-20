"""Claim-to-evidence attribution domain."""

from .compiler import AnswerAttributor, AttributionContractError
from .contracts import (
    CanonicalQuantity,
    EvidenceDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
    EvidenceIdentity,
)
from .observability import (
    AttributionEvaluationAccumulator,
    AttributionEvaluationAggregate,
    AttributionEvaluationPage,
    AttributionEvaluationRecord,
    AttributionMetricReading,
    aggregate_evaluation_observability,
)
from .run import AttributionRun, DerivationResolutionError
from .tool_evidence import EvidenceObservation
from .validation import AttributionValidationReport, validate_attribution

__all__ = [
    "AnswerAttributor",
    "AttributionContractError",
    "AttributionEvaluationAccumulator",
    "AttributionEvaluationAggregate",
    "AttributionEvaluationPage",
    "AttributionEvaluationRecord",
    "AttributionMetricReading",
    "AttributionRun",
    "AttributionValidationReport",
    "CanonicalQuantity",
    "DerivationResolutionError",
    "EvidenceDerivationDraft",
    "EvidenceDerivationInput",
    "EvidenceDraft",
    "EvidenceIdentity",
    "EvidenceObservation",
    "aggregate_evaluation_observability",
    "validate_attribution",
]
