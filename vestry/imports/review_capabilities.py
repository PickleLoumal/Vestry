"""Canonical ownership for CSV review issues and readiness signals.

This module maps review state to a small set of domain capabilities.  It does
not define provider tools: tool adapters consume these capability decisions so
new issue codes cannot silently grow one tool per flag.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Final

from vestry.imports.ledger_precheck import classify_ledger_rejection
from vestry.imports.review_actions import (
    CANONICAL_RECURRING_REVIEW_FIELDS,
    CsvReviewActionKind,
)
from vestry.imports.review_signal_contracts import (
    CSV_READINESS_BLOCKER_CODES,
    CSV_RECURRING_REVIEW_SIGNAL_CODES,
    CSV_REVIEW_CAPABILITY_VALUES,
    CSV_REVIEW_ISSUE_CODES,
)


class ReviewCapabilityId(str, Enum):
    MAPPING_PARSER = "mapping_parser"
    SOURCE_ACCOUNT_CURRENCY = "source_account_currency"
    TYPE_SEMANTIC = "type_semantic"
    CATEGORY = "category"
    TRANSFER_RELATIONSHIP = "transfer_relationship"
    FX_SETTLEMENT = "fx_settlement"
    DUPLICATE = "duplicate"
    RECURRING = "recurring"
    LEDGER_PRECISION = "ledger_precision"


class ReviewCapabilityScope(str, Enum):
    ROW = "row"
    ROW_GROUP = "row_group"
    SESSION = "session"
    DUPLICATE_MATCH = "duplicate_match"
    RECURRING_CANDIDATE = "recurring_candidate"


class ReviewToolFamily(str, Enum):
    TRANSACTION_RESOLUTION = "transaction_resolution"
    TRANSFER_GROUP = "transfer_group"
    DISPOSITION = "disposition"
    DUPLICATE_DECISION = "duplicate_decision"
    MAPPING_RESOLUTION = "mapping_resolution"
    ENTITY_CONFIRMATION = "entity_confirmation"
    RECURRING_REVIEW = "recurring_review"
    NEEDS_USER_OUTCOME = "needs_user_outcome"


class ReviewResolutionMode(str, Enum):
    DETERMINISTIC = "deterministic"
    MODEL = "model"
    NEEDS_USER = "needs_user"


class ReviewAtomicity(str, Enum):
    SINGLE = "single"
    CONDITIONAL_GROUP = "conditional_group"
    SESSION_BARRIER = "session_barrier"


class ReviewEvidenceProjectorId(str, Enum):
    MAPPING_PLAN = "mapping_plan"
    ACCOUNT_CURRENCY = "account_currency"
    TRANSACTION_SEMANTICS = "transaction_semantics"
    CATEGORY_CATALOG = "category_catalog"
    TRANSFER_RELATIONSHIP = "transfer_relationship"
    FX_SETTLEMENT_FACTS = "fx_settlement_facts"
    DUPLICATE_MATCHES = "duplicate_matches"
    RECURRING_CANDIDATE = "recurring_candidate"
    LEDGER_REJECTION = "ledger_rejection"


class ReviewValidatorId(str, Enum):
    MAPPING_REANALYSIS = "mapping_reanalysis"
    ACCOUNT_CURRENCY = "account_currency"
    TRANSACTION_CLASSIFICATION = "transaction_classification"
    CATEGORY_ASSIGNMENT = "category_assignment"
    TRANSFER_RELATIONSHIP = "transfer_relationship"
    FX_SETTLEMENT = "fx_settlement"
    DUPLICATE_DECISION = "duplicate_decision"
    RECURRING_REVIEW = "recurring_review"
    LEDGER_REVALIDATION = "ledger_revalidation"


class ReviewApplicatorId(str, Enum):
    SESSION_MAPPING = "session_mapping"
    ROW_TRANSACTION = "row_transaction"
    ROW_SETTLEMENT = "row_settlement"
    DUPLICATE_DECISION = "duplicate_decision"
    RECURRING_REVIEW = "recurring_review"
    NEEDS_USER_ONLY = "needs_user_only"


class ReviewSatisfierId(str, Enum):
    MAPPING_READINESS = "mapping_readiness"
    ACCOUNT_CURRENCY = "account_currency"
    TRANSACTION_SEMANTICS = "transaction_semantics"
    CATEGORY_ASSIGNMENT = "category_assignment"
    TRANSFER_RELATIONSHIP = "transfer_relationship"
    FX_SETTLEMENT = "fx_settlement"
    DUPLICATE_DECISION = "duplicate_decision"
    RECURRING_REVIEW = "recurring_review"
    LEDGER_PRECHECK = "ledger_precheck"


class ReviewRequiredInputContractId(str, Enum):
    MAPPING_SOURCE = "mapping_source"
    ACCOUNT_OR_CURRENCY = "account_or_currency"
    TRANSACTION_CLASSIFICATION = "transaction_classification"
    CATEGORY_SELECTION = "category_selection"
    TRANSFER_RELATIONSHIP = "transfer_relationship"
    EXACT_SETTLEMENT = "exact_settlement"
    DUPLICATE_DECISION = "duplicate_decision"
    RECURRING_FACTS = "recurring_facts"
    LEDGER_CORRECTION = "ledger_correction"


class ReviewSignalKind(str, Enum):
    ISSUE = "issue"
    BLOCKER = "blocker"
    RECURRING_FIELD = "recurring_field"


class ReviewResolutionOutcome(str, Enum):
    RESOLVABLE = "resolvable"
    NEEDS_USER = "needs_user"


@dataclass(frozen=True, slots=True)
class ReviewSignal:
    kind: ReviewSignalKind
    code: str
    field: str | None = None
    owner: str | None = None
    reason_code: str | None = None


@dataclass(frozen=True, slots=True)
class ReviewCapability:
    capability_id: ReviewCapabilityId
    scopes: tuple[ReviewCapabilityScope, ...]
    allowed_actions: tuple[CsvReviewActionKind, ...]
    resolution_modes: tuple[ReviewResolutionMode, ...]
    tool_families: tuple[ReviewToolFamily, ...]
    atomicity: ReviewAtomicity
    evidence_projector: ReviewEvidenceProjectorId
    validator: ReviewValidatorId
    applicator: ReviewApplicatorId
    satisfier: ReviewSatisfierId
    required_input_contract: ReviewRequiredInputContractId
    requires_exact_evidence: bool = True


@dataclass(frozen=True, slots=True)
class ReviewCapabilityResolution:
    signal: ReviewSignal
    capability: ReviewCapability
    outcome: ReviewResolutionOutcome = ReviewResolutionOutcome.RESOLVABLE

    @property
    def capability_id(self) -> ReviewCapabilityId:
        return self.capability.capability_id


@dataclass(frozen=True, slots=True)
class UnsupportedReviewCapability:
    """Fail-closed result for a signal without one unambiguous owner."""

    signal: ReviewSignal
    reason_code: str = "unsupported_review_capability"
    outcome: ReviewResolutionOutcome = ReviewResolutionOutcome.NEEDS_USER


@dataclass(frozen=True, slots=True)
class ReviewCapabilityFrontierGroup:
    capability: ReviewCapability
    signals: tuple[ReviewSignal, ...]


@dataclass(frozen=True, slots=True)
class ReviewCapabilityFrontier:
    groups: tuple[ReviewCapabilityFrontierGroup, ...]
    unsupported: tuple[UnsupportedReviewCapability, ...]

    @property
    def total_signal_count(self) -> int:
        return sum(len(group.signals) for group in self.groups) + len(
            self.unsupported
        )


_ISSUE_CAPABILITY_BY_CODE: Final[Mapping[str, ReviewCapabilityId]] = MappingProxyType(
    {
        "incomplete_schema_plan": ReviewCapabilityId.MAPPING_PARSER,
        "invalid_date": ReviewCapabilityId.MAPPING_PARSER,
        "invalid_amount": ReviewCapabilityId.MAPPING_PARSER,
        "invalid_currency": ReviewCapabilityId.MAPPING_PARSER,
        "unresolved_account_currency": ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,
        "unapproved_account": ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,
        "currency_confirmation_required": ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,
        "unsupported_currency": ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,
        "neutral_transaction": ReviewCapabilityId.TYPE_SEMANTIC,
        "unknown_transaction_direction": ReviewCapabilityId.TYPE_SEMANTIC,
        "excluded_source_direction": ReviewCapabilityId.TYPE_SEMANTIC,
        "semantic_analysis_unresolved": ReviewCapabilityId.TYPE_SEMANTIC,
        "semantic_confirmation_required": ReviewCapabilityId.TYPE_SEMANTIC,
        "missing_category": ReviewCapabilityId.CATEGORY,
        "category_type_mismatch": ReviewCapabilityId.CATEGORY,
        "source_parent_category_requires_leaf": ReviewCapabilityId.CATEGORY,
        "unapproved_counter_account": ReviewCapabilityId.TRANSFER_RELATIONSHIP,
        "same_transfer_account": ReviewCapabilityId.TRANSFER_RELATIONSHIP,
        "withdrawal_account_unresolved": ReviewCapabilityId.TRANSFER_RELATIONSHIP,
        "same_currency_transfer_amount_mismatch": (
            ReviewCapabilityId.TRANSFER_RELATIONSHIP
        ),
        "cross_currency_transfer_missing_settlement": (
            ReviewCapabilityId.FX_SETTLEMENT
        ),
        "missing_historical_fx_rate": ReviewCapabilityId.FX_SETTLEMENT,
        "settled_currency_mismatch": ReviewCapabilityId.FX_SETTLEMENT,
        "invalid_settled_amount": ReviewCapabilityId.FX_SETTLEMENT,
        "invalid_settled_currency": ReviewCapabilityId.FX_SETTLEMENT,
        "invalid_executed_fx_rate": ReviewCapabilityId.FX_SETTLEMENT,
        "settlement_confirmation_required": ReviewCapabilityId.FX_SETTLEMENT,
        "possible_duplicate": ReviewCapabilityId.DUPLICATE,
        "amount_precision": ReviewCapabilityId.LEDGER_PRECISION,
        "ledger_rejected": ReviewCapabilityId.LEDGER_PRECISION,
    }
)

_LEDGER_REJECTION_CAPABILITY_BY_OWNER: Final[
    Mapping[str, ReviewCapabilityId]
] = MappingProxyType(
    {
        ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY.value: (
            ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY
        ),
        ReviewCapabilityId.TYPE_SEMANTIC.value: ReviewCapabilityId.TYPE_SEMANTIC,
        ReviewCapabilityId.CATEGORY.value: ReviewCapabilityId.CATEGORY,
        ReviewCapabilityId.TRANSFER_RELATIONSHIP.value: (
            ReviewCapabilityId.TRANSFER_RELATIONSHIP
        ),
        ReviewCapabilityId.FX_SETTLEMENT.value: ReviewCapabilityId.FX_SETTLEMENT,
        ReviewCapabilityId.LEDGER_PRECISION.value: (
            ReviewCapabilityId.LEDGER_PRECISION
        ),
    }
)

_LEDGER_REJECTION_CAPABILITY_BY_FIELD: Final[
    Mapping[str, ReviewCapabilityId]
] = MappingProxyType(
    {
        "account": ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,
        "currency": ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,
        "counter_account": ReviewCapabilityId.TRANSFER_RELATIONSHIP,
        "category": ReviewCapabilityId.CATEGORY,
        "transaction_type": ReviewCapabilityId.TYPE_SEMANTIC,
        "settlement": ReviewCapabilityId.FX_SETTLEMENT,
        "settled_amount": ReviewCapabilityId.FX_SETTLEMENT,
        "settled_currency": ReviewCapabilityId.FX_SETTLEMENT,
        "executed_fx_rate": ReviewCapabilityId.FX_SETTLEMENT,
    }
)

_BLOCKER_CAPABILITY_BY_CODE: Final[Mapping[str, ReviewCapabilityId]] = (
    MappingProxyType(
        {
            "missing_date": ReviewCapabilityId.MAPPING_PARSER,
            "missing_amount": ReviewCapabilityId.MAPPING_PARSER,
            "missing_currency": ReviewCapabilityId.MAPPING_PARSER,
            "unresolved_account": ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,
            "invalid_transaction_type": ReviewCapabilityId.TYPE_SEMANTIC,
            "unresolved_destination_account": (
                ReviewCapabilityId.TRANSFER_RELATIONSHIP
            ),
            "same_transfer_account": ReviewCapabilityId.TRANSFER_RELATIONSHIP,
            "missing_category": ReviewCapabilityId.CATEGORY,
            "category_type_mismatch": ReviewCapabilityId.CATEGORY,
            "source_parent_category_requires_leaf": ReviewCapabilityId.CATEGORY,
            "fx_settlement": ReviewCapabilityId.FX_SETTLEMENT,
            "ledger_rejected": ReviewCapabilityId.LEDGER_PRECISION,
        }
    )
)

_RECURRING_REVIEW_FIELDS: Final = CSV_RECURRING_REVIEW_SIGNAL_CODES


_VALIDATOR_ACTIONS: Final[
    Mapping[ReviewValidatorId, frozenset[CsvReviewActionKind]]
] = (
    MappingProxyType(
        {
            ReviewValidatorId.MAPPING_REANALYSIS: frozenset(
                {CsvReviewActionKind.UPDATE_MAPPING}
            ),
            ReviewValidatorId.ACCOUNT_CURRENCY: frozenset(
                {
                    CsvReviewActionKind.CLASSIFY_ROW,
                    CsvReviewActionKind.SET_CURRENCY,
                    CsvReviewActionKind.CONFIRM_ENTITIES,
                }
            ),
            ReviewValidatorId.TRANSACTION_CLASSIFICATION: frozenset(
                {
                    CsvReviewActionKind.CLASSIFY_ROW,
                    CsvReviewActionKind.SET_DISPOSITION,
                }
            ),
            ReviewValidatorId.CATEGORY_ASSIGNMENT: frozenset(
                {
                    CsvReviewActionKind.CLASSIFY_ROW,
                    CsvReviewActionKind.CONFIRM_ENTITIES,
                }
            ),
            ReviewValidatorId.TRANSFER_RELATIONSHIP: frozenset(
                {
                    CsvReviewActionKind.CLASSIFY_ROW,
                    CsvReviewActionKind.SET_SETTLEMENT,
                    CsvReviewActionKind.CONFIRM_ENTITIES,
                }
            ),
            ReviewValidatorId.FX_SETTLEMENT: frozenset(
                {
                    CsvReviewActionKind.SET_CURRENCY,
                    CsvReviewActionKind.SET_SETTLEMENT,
                }
            ),
            ReviewValidatorId.DUPLICATE_DECISION: frozenset(
                {CsvReviewActionKind.DECIDE_DUPLICATE}
            ),
            ReviewValidatorId.RECURRING_REVIEW: frozenset(
                {CsvReviewActionKind.REVIEW_RECURRING}
            ),
            ReviewValidatorId.LEDGER_REVALIDATION: frozenset(),
        }
    )
)

_APPLICATOR_ACTIONS: Final[
    Mapping[ReviewApplicatorId, frozenset[CsvReviewActionKind]]
] = MappingProxyType(
    {
        ReviewApplicatorId.SESSION_MAPPING: frozenset(
            {CsvReviewActionKind.UPDATE_MAPPING}
        ),
        ReviewApplicatorId.ROW_TRANSACTION: frozenset(
            {
                CsvReviewActionKind.CLASSIFY_ROW,
                CsvReviewActionKind.SET_DISPOSITION,
                CsvReviewActionKind.SET_CURRENCY,
                CsvReviewActionKind.SET_SETTLEMENT,
                CsvReviewActionKind.CONFIRM_ENTITIES,
            }
        ),
        ReviewApplicatorId.ROW_SETTLEMENT: frozenset(
            {
                CsvReviewActionKind.SET_CURRENCY,
                CsvReviewActionKind.SET_SETTLEMENT,
            }
        ),
        ReviewApplicatorId.DUPLICATE_DECISION: frozenset(
            {CsvReviewActionKind.DECIDE_DUPLICATE}
        ),
        ReviewApplicatorId.RECURRING_REVIEW: frozenset(
            {CsvReviewActionKind.REVIEW_RECURRING}
        ),
        ReviewApplicatorId.NEEDS_USER_ONLY: frozenset(),
    }
)

_SATISFIER_ACTIONS: Final[
    Mapping[ReviewSatisfierId, frozenset[CsvReviewActionKind]]
] = (
    MappingProxyType(
        {
            ReviewSatisfierId.MAPPING_READINESS: frozenset(
                {CsvReviewActionKind.UPDATE_MAPPING}
            ),
            ReviewSatisfierId.ACCOUNT_CURRENCY: frozenset(
                {
                    CsvReviewActionKind.CLASSIFY_ROW,
                    CsvReviewActionKind.SET_CURRENCY,
                    CsvReviewActionKind.CONFIRM_ENTITIES,
                }
            ),
            ReviewSatisfierId.TRANSACTION_SEMANTICS: frozenset(
                {
                    CsvReviewActionKind.CLASSIFY_ROW,
                    CsvReviewActionKind.SET_DISPOSITION,
                }
            ),
            ReviewSatisfierId.CATEGORY_ASSIGNMENT: frozenset(
                {
                    CsvReviewActionKind.CLASSIFY_ROW,
                    CsvReviewActionKind.CONFIRM_ENTITIES,
                }
            ),
            ReviewSatisfierId.TRANSFER_RELATIONSHIP: frozenset(
                {
                    CsvReviewActionKind.CLASSIFY_ROW,
                    CsvReviewActionKind.SET_SETTLEMENT,
                    CsvReviewActionKind.CONFIRM_ENTITIES,
                }
            ),
            ReviewSatisfierId.FX_SETTLEMENT: frozenset(
                {
                    CsvReviewActionKind.SET_CURRENCY,
                    CsvReviewActionKind.SET_SETTLEMENT,
                }
            ),
            ReviewSatisfierId.DUPLICATE_DECISION: frozenset(
                {CsvReviewActionKind.DECIDE_DUPLICATE}
            ),
            ReviewSatisfierId.RECURRING_REVIEW: frozenset(
                {CsvReviewActionKind.REVIEW_RECURRING}
            ),
            ReviewSatisfierId.LEDGER_PRECHECK: frozenset(),
        }
    )
)


_CAPABILITIES: Final[tuple[ReviewCapability, ...]] = (
    ReviewCapability(
        capability_id=ReviewCapabilityId.MAPPING_PARSER,
        scopes=(ReviewCapabilityScope.SESSION, ReviewCapabilityScope.ROW),
        allowed_actions=(CsvReviewActionKind.UPDATE_MAPPING,),
        resolution_modes=(
            ReviewResolutionMode.DETERMINISTIC,
            ReviewResolutionMode.MODEL,
            ReviewResolutionMode.NEEDS_USER,
        ),
        tool_families=(
            ReviewToolFamily.MAPPING_RESOLUTION,
            ReviewToolFamily.NEEDS_USER_OUTCOME,
        ),
        atomicity=ReviewAtomicity.SESSION_BARRIER,
        evidence_projector=ReviewEvidenceProjectorId.MAPPING_PLAN,
        validator=ReviewValidatorId.MAPPING_REANALYSIS,
        applicator=ReviewApplicatorId.SESSION_MAPPING,
        satisfier=ReviewSatisfierId.MAPPING_READINESS,
        required_input_contract=ReviewRequiredInputContractId.MAPPING_SOURCE,
    ),
    ReviewCapability(
        capability_id=ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,
        scopes=(ReviewCapabilityScope.ROW, ReviewCapabilityScope.ROW_GROUP),
        allowed_actions=(
            CsvReviewActionKind.CLASSIFY_ROW,
            CsvReviewActionKind.SET_CURRENCY,
            CsvReviewActionKind.CONFIRM_ENTITIES,
        ),
        resolution_modes=(
            ReviewResolutionMode.DETERMINISTIC,
            ReviewResolutionMode.MODEL,
            ReviewResolutionMode.NEEDS_USER,
        ),
        tool_families=(
            ReviewToolFamily.TRANSACTION_RESOLUTION,
            ReviewToolFamily.ENTITY_CONFIRMATION,
            ReviewToolFamily.NEEDS_USER_OUTCOME,
        ),
        atomicity=ReviewAtomicity.SINGLE,
        evidence_projector=ReviewEvidenceProjectorId.ACCOUNT_CURRENCY,
        validator=ReviewValidatorId.ACCOUNT_CURRENCY,
        applicator=ReviewApplicatorId.ROW_TRANSACTION,
        satisfier=ReviewSatisfierId.ACCOUNT_CURRENCY,
        required_input_contract=ReviewRequiredInputContractId.ACCOUNT_OR_CURRENCY,
    ),
    ReviewCapability(
        capability_id=ReviewCapabilityId.TYPE_SEMANTIC,
        scopes=(ReviewCapabilityScope.ROW,),
        allowed_actions=(
            CsvReviewActionKind.CLASSIFY_ROW,
            CsvReviewActionKind.SET_DISPOSITION,
        ),
        resolution_modes=(
            ReviewResolutionMode.MODEL,
            ReviewResolutionMode.NEEDS_USER,
        ),
        tool_families=(
            ReviewToolFamily.TRANSACTION_RESOLUTION,
            ReviewToolFamily.DISPOSITION,
            ReviewToolFamily.NEEDS_USER_OUTCOME,
        ),
        atomicity=ReviewAtomicity.SINGLE,
        evidence_projector=ReviewEvidenceProjectorId.TRANSACTION_SEMANTICS,
        validator=ReviewValidatorId.TRANSACTION_CLASSIFICATION,
        applicator=ReviewApplicatorId.ROW_TRANSACTION,
        satisfier=ReviewSatisfierId.TRANSACTION_SEMANTICS,
        required_input_contract=(
            ReviewRequiredInputContractId.TRANSACTION_CLASSIFICATION
        ),
    ),
    ReviewCapability(
        capability_id=ReviewCapabilityId.CATEGORY,
        scopes=(ReviewCapabilityScope.ROW, ReviewCapabilityScope.ROW_GROUP),
        allowed_actions=(
            CsvReviewActionKind.CLASSIFY_ROW,
            CsvReviewActionKind.CONFIRM_ENTITIES,
        ),
        resolution_modes=(
            ReviewResolutionMode.DETERMINISTIC,
            ReviewResolutionMode.MODEL,
            ReviewResolutionMode.NEEDS_USER,
        ),
        tool_families=(
            ReviewToolFamily.TRANSACTION_RESOLUTION,
            ReviewToolFamily.ENTITY_CONFIRMATION,
            ReviewToolFamily.NEEDS_USER_OUTCOME,
        ),
        atomicity=ReviewAtomicity.SINGLE,
        evidence_projector=ReviewEvidenceProjectorId.CATEGORY_CATALOG,
        validator=ReviewValidatorId.CATEGORY_ASSIGNMENT,
        applicator=ReviewApplicatorId.ROW_TRANSACTION,
        satisfier=ReviewSatisfierId.CATEGORY_ASSIGNMENT,
        required_input_contract=ReviewRequiredInputContractId.CATEGORY_SELECTION,
    ),
    ReviewCapability(
        capability_id=ReviewCapabilityId.TRANSFER_RELATIONSHIP,
        scopes=(ReviewCapabilityScope.ROW, ReviewCapabilityScope.ROW_GROUP),
        allowed_actions=(
            CsvReviewActionKind.CLASSIFY_ROW,
            CsvReviewActionKind.SET_SETTLEMENT,
            CsvReviewActionKind.CONFIRM_ENTITIES,
        ),
        resolution_modes=(
            ReviewResolutionMode.DETERMINISTIC,
            ReviewResolutionMode.MODEL,
            ReviewResolutionMode.NEEDS_USER,
        ),
        tool_families=(
            ReviewToolFamily.TRANSACTION_RESOLUTION,
            ReviewToolFamily.TRANSFER_GROUP,
            ReviewToolFamily.ENTITY_CONFIRMATION,
            ReviewToolFamily.NEEDS_USER_OUTCOME,
        ),
        atomicity=ReviewAtomicity.CONDITIONAL_GROUP,
        evidence_projector=ReviewEvidenceProjectorId.TRANSFER_RELATIONSHIP,
        validator=ReviewValidatorId.TRANSFER_RELATIONSHIP,
        applicator=ReviewApplicatorId.ROW_TRANSACTION,
        satisfier=ReviewSatisfierId.TRANSFER_RELATIONSHIP,
        required_input_contract=ReviewRequiredInputContractId.TRANSFER_RELATIONSHIP,
    ),
    ReviewCapability(
        capability_id=ReviewCapabilityId.FX_SETTLEMENT,
        scopes=(ReviewCapabilityScope.ROW, ReviewCapabilityScope.ROW_GROUP),
        allowed_actions=(
            CsvReviewActionKind.SET_CURRENCY,
            CsvReviewActionKind.SET_SETTLEMENT,
        ),
        resolution_modes=(
            ReviewResolutionMode.DETERMINISTIC,
            ReviewResolutionMode.MODEL,
            ReviewResolutionMode.NEEDS_USER,
        ),
        tool_families=(
            ReviewToolFamily.TRANSACTION_RESOLUTION,
            ReviewToolFamily.NEEDS_USER_OUTCOME,
        ),
        atomicity=ReviewAtomicity.CONDITIONAL_GROUP,
        evidence_projector=ReviewEvidenceProjectorId.FX_SETTLEMENT_FACTS,
        validator=ReviewValidatorId.FX_SETTLEMENT,
        applicator=ReviewApplicatorId.ROW_SETTLEMENT,
        satisfier=ReviewSatisfierId.FX_SETTLEMENT,
        required_input_contract=ReviewRequiredInputContractId.EXACT_SETTLEMENT,
    ),
    ReviewCapability(
        capability_id=ReviewCapabilityId.DUPLICATE,
        scopes=(ReviewCapabilityScope.DUPLICATE_MATCH,),
        allowed_actions=(CsvReviewActionKind.DECIDE_DUPLICATE,),
        resolution_modes=(
            ReviewResolutionMode.MODEL,
            ReviewResolutionMode.NEEDS_USER,
        ),
        tool_families=(
            ReviewToolFamily.DUPLICATE_DECISION,
            ReviewToolFamily.NEEDS_USER_OUTCOME,
        ),
        atomicity=ReviewAtomicity.SINGLE,
        evidence_projector=ReviewEvidenceProjectorId.DUPLICATE_MATCHES,
        validator=ReviewValidatorId.DUPLICATE_DECISION,
        applicator=ReviewApplicatorId.DUPLICATE_DECISION,
        satisfier=ReviewSatisfierId.DUPLICATE_DECISION,
        required_input_contract=ReviewRequiredInputContractId.DUPLICATE_DECISION,
    ),
    ReviewCapability(
        capability_id=ReviewCapabilityId.RECURRING,
        scopes=(ReviewCapabilityScope.RECURRING_CANDIDATE,),
        allowed_actions=(CsvReviewActionKind.REVIEW_RECURRING,),
        resolution_modes=(
            ReviewResolutionMode.DETERMINISTIC,
            ReviewResolutionMode.MODEL,
            ReviewResolutionMode.NEEDS_USER,
        ),
        tool_families=(
            ReviewToolFamily.RECURRING_REVIEW,
            ReviewToolFamily.NEEDS_USER_OUTCOME,
        ),
        atomicity=ReviewAtomicity.SINGLE,
        evidence_projector=ReviewEvidenceProjectorId.RECURRING_CANDIDATE,
        validator=ReviewValidatorId.RECURRING_REVIEW,
        applicator=ReviewApplicatorId.RECURRING_REVIEW,
        satisfier=ReviewSatisfierId.RECURRING_REVIEW,
        required_input_contract=ReviewRequiredInputContractId.RECURRING_FACTS,
    ),
    ReviewCapability(
        capability_id=ReviewCapabilityId.LEDGER_PRECISION,
        scopes=(ReviewCapabilityScope.ROW,),
        allowed_actions=(),
        resolution_modes=(ReviewResolutionMode.NEEDS_USER,),
        tool_families=(ReviewToolFamily.NEEDS_USER_OUTCOME,),
        atomicity=ReviewAtomicity.SINGLE,
        evidence_projector=ReviewEvidenceProjectorId.LEDGER_REJECTION,
        validator=ReviewValidatorId.LEDGER_REVALIDATION,
        applicator=ReviewApplicatorId.NEEDS_USER_ONLY,
        satisfier=ReviewSatisfierId.LEDGER_PRECHECK,
        required_input_contract=ReviewRequiredInputContractId.LEDGER_CORRECTION,
    ),
)


class ReviewCapabilityRegistry:
    """Immutable routing and tool-adaptation contract for CSV review state."""

    def __init__(self, capabilities: tuple[ReviewCapability, ...]) -> None:
        by_id = {item.capability_id: item for item in capabilities}
        if len(by_id) != len(capabilities):
            raise ValueError("duplicate CSV review capability id")
        if set(by_id) != set(ReviewCapabilityId):
            raise ValueError("CSV review capability registry is incomplete")
        registered_issues = frozenset(
            (*_ISSUE_CAPABILITY_BY_CODE, "unresolved_account")
        )
        if registered_issues != CSV_REVIEW_ISSUE_CODES:
            raise ValueError(
                "CSV review issue registry differs from its public contract"
            )
        if frozenset(_BLOCKER_CAPABILITY_BY_CODE) != CSV_READINESS_BLOCKER_CODES:
            raise ValueError(
                "CSV readiness blocker registry differs from its public contract"
            )
        capability_values = frozenset(
            {item.value for item in ReviewCapabilityId}
            | {"unsupported_review_capability"}
        )
        if capability_values != CSV_REVIEW_CAPABILITY_VALUES:
            raise ValueError(
                "CSV review capability ids differ from their public contract"
            )
        for capability in capabilities:
            allowed = frozenset(capability.allowed_actions)
            if not allowed <= _VALIDATOR_ACTIONS[capability.validator]:
                raise ValueError(
                    f"{capability.capability_id.value} validator cannot validate "
                    "every declared action"
                )
            if not allowed <= _APPLICATOR_ACTIONS[capability.applicator]:
                raise ValueError(
                    f"{capability.capability_id.value} applicator cannot apply "
                    "every declared action"
                )
            if not allowed <= _SATISFIER_ACTIONS[capability.satisfier]:
                raise ValueError(
                    f"{capability.capability_id.value} satisfier cannot verify "
                    "every declared action"
                )
        self._capabilities = capabilities
        self._by_id: Mapping[ReviewCapabilityId, ReviewCapability] = (
            MappingProxyType(by_id)
        )

    @property
    def capabilities(self) -> tuple[ReviewCapability, ...]:
        return self._capabilities

    @property
    def supported_issue_codes(self) -> frozenset[str]:
        return frozenset((*_ISSUE_CAPABILITY_BY_CODE, "unresolved_account"))

    @property
    def supported_blocker_codes(self) -> frozenset[str]:
        return frozenset(_BLOCKER_CAPABILITY_BY_CODE)

    @property
    def recurring_review_fields(self) -> frozenset[str]:
        return _RECURRING_REVIEW_FIELDS

    def issue_codes_for(
        self,
        capability_id: ReviewCapabilityId,
    ) -> frozenset[str]:
        codes = {
            code
            for code, owner in _ISSUE_CAPABILITY_BY_CODE.items()
            if owner is capability_id
        }
        if capability_id in {
            ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,
            ReviewCapabilityId.TRANSFER_RELATIONSHIP,
        }:
            codes.add("unresolved_account")
        return frozenset(codes)

    def blocker_codes_for(
        self,
        capability_id: ReviewCapabilityId,
    ) -> frozenset[str]:
        return frozenset(
            code
            for code, owner in _BLOCKER_CAPABILITY_BY_CODE.items()
            if owner is capability_id
        )

    def get(self, capability_id: ReviewCapabilityId) -> ReviewCapability:
        return self._by_id[capability_id]

    def validate_action_contract(
        self,
        *,
        capability_id: ReviewCapabilityId,
        action_kind: CsvReviewActionKind,
        scope: ReviewCapabilityScope,
    ) -> None:
        """Fail closed when a routed proposal violates its registered contract."""

        capability = self.get(capability_id)
        if action_kind not in capability.allowed_actions:
            raise ValueError(
                f"{action_kind.value} is not allowed for {capability_id.value}"
            )
        if action_kind not in _VALIDATOR_ACTIONS[capability.validator]:
            raise ValueError(
                f"{capability.validator.value} cannot validate {action_kind.value}"
            )
        if action_kind not in _APPLICATOR_ACTIONS[capability.applicator]:
            raise ValueError(
                f"{capability.applicator.value} cannot apply {action_kind.value}"
            )
        if action_kind not in _SATISFIER_ACTIONS[capability.satisfier]:
            raise ValueError(
                f"{capability.satisfier.value} cannot verify {action_kind.value}"
            )
        if scope not in capability.scopes:
            raise ValueError(
                f"{scope.value} scope is not allowed for {capability_id.value}"
            )
        if (
            capability.atomicity is ReviewAtomicity.SESSION_BARRIER
            and scope is not ReviewCapabilityScope.SESSION
        ):
            raise ValueError(
                f"{capability_id.value} must use the session dependency barrier"
            )

    def validate_required_input_contract(
        self,
        *,
        capability_id: ReviewCapabilityId,
        fields: Iterable[str],
    ) -> None:
        """Validate a Needs-you terminal through its registered owner contract."""

        capability = self.get(capability_id)
        normalized = tuple(dict.fromkeys(str(field).strip() for field in fields))
        if not normalized or any(not field for field in normalized):
            raise ValueError(
                f"{capability.required_input_contract.value} requires named fields"
            )
        if (
            capability.required_input_contract
            is ReviewRequiredInputContractId.RECURRING_FACTS
            and not set(normalized)
            <= (
                set(CANONICAL_RECURRING_REVIEW_FIELDS)
                | set(CSV_RECURRING_REVIEW_SIGNAL_CODES)
            )
        ):
            raise ValueError("Recurring Needs-you fields must use canonical signals")

    def supports_mode(
        self,
        capability_id: ReviewCapabilityId,
        mode: ReviewResolutionMode,
    ) -> bool:
        return mode in self.get(capability_id).resolution_modes

    def runtime_contract(
        self,
        capability_id: ReviewCapabilityId,
    ) -> tuple[
        ReviewEvidenceProjectorId,
        ReviewValidatorId,
        ReviewApplicatorId,
        ReviewSatisfierId,
        ReviewRequiredInputContractId,
    ]:
        """Return the runtime dispatch keys for one canonical capability."""

        capability = self.get(capability_id)
        return (
            capability.evidence_projector,
            capability.validator,
            capability.applicator,
            capability.satisfier,
            capability.required_input_contract,
        )

    def resolve(
        self,
        signal: ReviewSignal,
    ) -> ReviewCapabilityResolution | UnsupportedReviewCapability:
        capability_id: ReviewCapabilityId | None = None
        if signal.kind is ReviewSignalKind.ISSUE:
            if signal.code == "unresolved_account":
                if signal.field == "account":
                    capability_id = ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY
                elif signal.field == "counter_account":
                    capability_id = ReviewCapabilityId.TRANSFER_RELATIONSHIP
            elif signal.code == "ledger_rejected":
                capability_id = _LEDGER_REJECTION_CAPABILITY_BY_OWNER.get(
                    str(signal.owner or "")
                ) or _LEDGER_REJECTION_CAPABILITY_BY_FIELD.get(
                    str(signal.field or "")
                )
                if capability_id is None:
                    capability_id = ReviewCapabilityId.LEDGER_PRECISION
            else:
                capability_id = _ISSUE_CAPABILITY_BY_CODE.get(signal.code)
        elif signal.kind is ReviewSignalKind.BLOCKER:
            capability_id = _BLOCKER_CAPABILITY_BY_CODE.get(signal.code)
        elif (
            signal.kind is ReviewSignalKind.RECURRING_FIELD
            and signal.code in _RECURRING_REVIEW_FIELDS
        ):
            capability_id = ReviewCapabilityId.RECURRING

        if capability_id is None:
            return UnsupportedReviewCapability(signal=signal)
        return ReviewCapabilityResolution(
            signal=signal,
            capability=self.get(capability_id),
        )

    def tool_families_for(
        self,
        signals: tuple[ReviewSignal, ...],
    ) -> tuple[ReviewToolFamily, ...]:
        """Return the de-duplicated provider adapter families for a frontier."""

        selected: set[ReviewToolFamily] = set()
        for signal in signals:
            resolution = self.resolve(signal)
            if isinstance(resolution, UnsupportedReviewCapability):
                selected.add(ReviewToolFamily.NEEDS_USER_OUTCOME)
                continue
            selected.update(resolution.capability.tool_families)
        return tuple(family for family in ReviewToolFamily if family in selected)


CSV_REVIEW_CAPABILITY_REGISTRY: Final = ReviewCapabilityRegistry(_CAPABILITIES)


def resolve_review_capability(
    signal: ReviewSignal,
) -> ReviewCapabilityResolution | UnsupportedReviewCapability:
    """Resolve one review signal to its single owning capability."""

    return CSV_REVIEW_CAPABILITY_REGISTRY.resolve(signal)


def _review_signal_from_payload(
    *,
    kind: ReviewSignalKind,
    payload: Mapping[str, object],
) -> ReviewSignal:
    raw_field = payload.get("field")
    raw_owner = payload.get("owner")
    raw_reason_code = payload.get("reason_code")
    if str(payload.get("code") or "") == "ledger_rejected":
        classification = classify_ledger_rejection(str(payload.get("message") or ""))
        if classification.reason_code != "ledger_rejected_unknown":
            raw_field = classification.field
            raw_owner = classification.owner
            raw_reason_code = classification.reason_code
    return ReviewSignal(
        kind=kind,
        code=str(payload.get("code") or ""),
        field=str(raw_field) if raw_field is not None else None,
        owner=str(raw_owner) if raw_owner is not None else None,
        reason_code=(
            str(raw_reason_code) if raw_reason_code is not None else None
        ),
    )


def route_review_frontier(
    *,
    issues: Iterable[Mapping[str, object]],
    blockers: Iterable[Mapping[str, object]],
    recurring_fields: Iterable[str],
) -> ReviewCapabilityFrontier:
    """Route a row's complete review frontier without dropping unknown state."""

    signals = (
        *(
            _review_signal_from_payload(kind=ReviewSignalKind.ISSUE, payload=item)
            for item in issues
        ),
        *(
            _review_signal_from_payload(kind=ReviewSignalKind.BLOCKER, payload=item)
            for item in blockers
        ),
        *(
            ReviewSignal(kind=ReviewSignalKind.RECURRING_FIELD, code=str(field))
            for field in recurring_fields
        ),
    )
    grouped: dict[ReviewCapabilityId, list[ReviewSignal]] = {}
    unsupported: list[UnsupportedReviewCapability] = []
    for signal in signals:
        resolution = CSV_REVIEW_CAPABILITY_REGISTRY.resolve(signal)
        if isinstance(resolution, UnsupportedReviewCapability):
            unsupported.append(resolution)
            continue
        grouped.setdefault(resolution.capability_id, []).append(signal)

    groups = tuple(
        ReviewCapabilityFrontierGroup(
            capability=capability,
            signals=tuple(grouped[capability.capability_id]),
        )
        for capability in CSV_REVIEW_CAPABILITY_REGISTRY.capabilities
        if capability.capability_id in grouped
    )
    return ReviewCapabilityFrontier(
        groups=groups,
        unsupported=tuple(unsupported),
    )
