"""Claim-to-evidence attribution domain."""

from .authoring import EvidenceAuthoringResolver, EvidenceAuthoringResult
from .compiler import AnswerAttributor, AttributionContractError
from .contracts import (
    AnswerDocument,
    AtomicClaim,
    AttributedAnswer,
    AttributionGraphSnapshot,
    CanonicalLiteral,
    CanonicalQuantity,
    ClaimEvidenceEdge,
    EvidenceAuthorityClass,
    EvidenceDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
    EvidenceIdentity,
    EvidenceItem,
    FormulaRecord,
    LiteralSemanticKey,
    QuantityPresentationTransform,
    QuantitySemanticKey,
    QuantitySemanticRole,
    SentenceCitationGroup,
    SentenceSpan,
    TerminalCitationInline,
)
from .observability import (
    AttributionEvaluationAccumulator,
    AttributionEvaluationAggregate,
    AttributionEvaluationPage,
    AttributionEvaluationRecord,
    AttributionMetricReading,
    aggregate_evaluation_observability,
)
from .posthoc_verification import (
    PostHocVerificationRecord,
    PostHocVerificationResult,
    required_tool_result_proof_refs,
    verify_answer_snapshot,
)
from .references import EvidenceRecordIndex, ModelEvidenceReferenceIndex
from .run import AttributionRun, DerivationResolutionError
from .source_snapshot import ToolResultProofRef, ToolResultSnapshot
from .tool_evidence import EvidenceObservation
from .user_evidence import user_quantity_evidence
from .validation import AttributionValidationReport, validate_attribution

__all__ = [
    "AnswerAttributor",
    "AnswerDocument",
    "AtomicClaim",
    "AttributedAnswer",
    "AttributionContractError",
    "AttributionEvaluationAccumulator",
    "AttributionEvaluationAggregate",
    "AttributionEvaluationPage",
    "AttributionEvaluationRecord",
    "AttributionGraphSnapshot",
    "AttributionMetricReading",
    "AttributionRun",
    "AttributionValidationReport",
    "CanonicalLiteral",
    "CanonicalQuantity",
    "ClaimEvidenceEdge",
    "DerivationResolutionError",
    "EvidenceAuthoringResolver",
    "EvidenceAuthoringResult",
    "EvidenceAuthorityClass",
    "EvidenceDerivationDraft",
    "EvidenceDerivationInput",
    "EvidenceDraft",
    "EvidenceIdentity",
    "EvidenceItem",
    "EvidenceObservation",
    "EvidenceRecordIndex",
    "FormulaRecord",
    "LiteralSemanticKey",
    "ModelEvidenceReferenceIndex",
    "PostHocVerificationRecord",
    "PostHocVerificationResult",
    "QuantityPresentationTransform",
    "QuantitySemanticKey",
    "QuantitySemanticRole",
    "SentenceCitationGroup",
    "SentenceSpan",
    "TerminalCitationInline",
    "ToolResultProofRef",
    "ToolResultSnapshot",
    "aggregate_evaluation_observability",
    "required_tool_result_proof_refs",
    "user_quantity_evidence",
    "validate_attribution",
    "verify_answer_snapshot",
]
