"""Public behavior of the CSV review capability registry."""

import pytest

from vestry.imports.review_capabilities import (
    CSV_REVIEW_CAPABILITY_REGISTRY,
    CsvReviewActionKind,
    ReviewApplicatorId,
    ReviewCapabilityId,
    ReviewCapabilityScope,
    ReviewEvidenceProjectorId,
    ReviewRequiredInputContractId,
    ReviewResolutionOutcome,
    ReviewSatisfierId,
    ReviewSignal,
    ReviewSignalKind,
    ReviewToolFamily,
    ReviewValidatorId,
    UnsupportedReviewCapability,
    resolve_review_capability,
    route_review_frontier,
)
from vestry.imports.review_signal_contracts import (
    CSV_READINESS_BLOCKER_CODES,
    CSV_RECURRING_REVIEW_SIGNAL_CODES,
    CSV_REVIEW_CAPABILITY_VALUES,
    CSV_REVIEW_ISSUE_CODES,
)
from vestry.imports.row_readiness import (
    FX_ISSUE_CODES,
    READINESS_BLOCKER_CODES,
    REVIEW_ISSUE_CODES,
)
from vestry.presentation.schemas.csv_imports import (
    CsvImportRowIssueResponse,
    CsvImportRowReadinessBlockerResponse,
    CsvReviewResolutionItemResponse,
)


def _schema_string_values(schema: dict[str, object]) -> frozenset[str]:
    values: set[str] = set()
    branches = schema.get("anyOf")
    candidates = branches if isinstance(branches, list) else [schema]
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        enum = candidate.get("enum")
        if isinstance(enum, list):
            values.update(str(value) for value in enum)
        const = candidate.get("const")
        if isinstance(const, str):
            values.add(const)
    return frozenset(values)


def test_invalid_executed_fx_rate_is_owned_by_fx_settlement() -> None:
    resolution = resolve_review_capability(
        ReviewSignal(
            kind=ReviewSignalKind.ISSUE,
            code="invalid_executed_fx_rate",
            field="executed_fx_rate",
        )
    )

    assert resolution.capability_id is ReviewCapabilityId.FX_SETTLEMENT


def test_every_live_issue_has_exactly_one_capability_owner() -> None:
    expected = {
        ("incomplete_schema_plan", "mapping"): ReviewCapabilityId.MAPPING_PARSER,
        ("invalid_date", "date"): ReviewCapabilityId.MAPPING_PARSER,
        ("invalid_amount", "amount"): ReviewCapabilityId.MAPPING_PARSER,
        ("invalid_currency", "currency"): ReviewCapabilityId.MAPPING_PARSER,
        ("unresolved_account", "account"): (
            ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY
        ),
        ("unresolved_account", "counter_account"): (
            ReviewCapabilityId.TRANSFER_RELATIONSHIP
        ),
        ("unresolved_account_currency", "account"): (
            ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY
        ),
        ("unapproved_account", "account"): (
            ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY
        ),
        ("currency_confirmation_required", "currency"): (
            ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY
        ),
        ("unsupported_currency", "currency"): (
            ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY
        ),
        ("neutral_transaction", "transaction_type"): (
            ReviewCapabilityId.TYPE_SEMANTIC
        ),
        ("unknown_transaction_direction", "transaction_type"): (
            ReviewCapabilityId.TYPE_SEMANTIC
        ),
        ("excluded_source_direction", "transaction_type"): (
            ReviewCapabilityId.TYPE_SEMANTIC
        ),
        ("semantic_analysis_unresolved", "transaction_type"): (
            ReviewCapabilityId.TYPE_SEMANTIC
        ),
        ("semantic_confirmation_required", "transaction_type"): (
            ReviewCapabilityId.TYPE_SEMANTIC
        ),
        ("missing_category", "category"): ReviewCapabilityId.CATEGORY,
        ("category_type_mismatch", "category"): ReviewCapabilityId.CATEGORY,
        ("source_parent_category_requires_leaf", "category"): (
            ReviewCapabilityId.CATEGORY
        ),
        ("unapproved_counter_account", "counter_account"): (
            ReviewCapabilityId.TRANSFER_RELATIONSHIP
        ),
        ("same_transfer_account", "counter_account"): (
            ReviewCapabilityId.TRANSFER_RELATIONSHIP
        ),
        ("withdrawal_account_unresolved", "counter_account"): (
            ReviewCapabilityId.TRANSFER_RELATIONSHIP
        ),
        ("same_currency_transfer_amount_mismatch", "amount"): (
            ReviewCapabilityId.TRANSFER_RELATIONSHIP
        ),
        ("cross_currency_transfer_missing_settlement", "settled_amount"): (
            ReviewCapabilityId.FX_SETTLEMENT
        ),
        ("missing_historical_fx_rate", "executed_fx_rate"): (
            ReviewCapabilityId.FX_SETTLEMENT
        ),
        ("settled_currency_mismatch", "settled_currency"): (
            ReviewCapabilityId.FX_SETTLEMENT
        ),
        ("invalid_settled_amount", "settled_amount"): (
            ReviewCapabilityId.FX_SETTLEMENT
        ),
        ("invalid_settled_currency", "settled_currency"): (
            ReviewCapabilityId.FX_SETTLEMENT
        ),
        ("invalid_executed_fx_rate", "executed_fx_rate"): (
            ReviewCapabilityId.FX_SETTLEMENT
        ),
        ("settlement_confirmation_required", "settled_amount"): (
            ReviewCapabilityId.FX_SETTLEMENT
        ),
        ("possible_duplicate", "duplicate"): ReviewCapabilityId.DUPLICATE,
        ("amount_precision", "amount"): ReviewCapabilityId.LEDGER_PRECISION,
        ("ledger_rejected", "commit"): ReviewCapabilityId.LEDGER_PRECISION,
    }

    assert len({code for code, _field in expected}) == 31
    assert CSV_REVIEW_CAPABILITY_REGISTRY.supported_issue_codes == frozenset(
        code for code, _field in expected
    )
    for (code, field), capability_id in expected.items():
        resolution = resolve_review_capability(
            ReviewSignal(kind=ReviewSignalKind.ISSUE, code=code, field=field)
        )
        assert resolution.capability_id is capability_id


def test_every_readiness_blocker_reuses_an_existing_capability_owner() -> None:
    expected = {
        "missing_date": ReviewCapabilityId.MAPPING_PARSER,
        "missing_amount": ReviewCapabilityId.MAPPING_PARSER,
        "missing_currency": ReviewCapabilityId.MAPPING_PARSER,
        "unresolved_account": ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,
        "invalid_transaction_type": ReviewCapabilityId.TYPE_SEMANTIC,
        "unresolved_destination_account": ReviewCapabilityId.TRANSFER_RELATIONSHIP,
        "same_transfer_account": ReviewCapabilityId.TRANSFER_RELATIONSHIP,
        "missing_category": ReviewCapabilityId.CATEGORY,
        "category_type_mismatch": ReviewCapabilityId.CATEGORY,
        "source_parent_category_requires_leaf": ReviewCapabilityId.CATEGORY,
        "fx_settlement": ReviewCapabilityId.FX_SETTLEMENT,
        "ledger_rejected": ReviewCapabilityId.LEDGER_PRECISION,
    }

    assert len(expected) == 12
    assert CSV_REVIEW_CAPABILITY_REGISTRY.supported_blocker_codes == frozenset(
        expected
    )
    for code, capability_id in expected.items():
        resolution = resolve_review_capability(
            ReviewSignal(kind=ReviewSignalKind.BLOCKER, code=code)
        )
        assert resolution.capability_id is capability_id


def test_every_recurring_review_field_uses_the_recurring_capability() -> None:
    fields = {
        "recurring_type",
        "recurring_schedule",
        "recurring_frequency",
        "recurring_amount_basis",
        "recurring_amount",
        "recurring_fee_basis",
        "recurring_fee_amount",
        "recurring_installments_total",
        "recurring_installments_paid",
    }

    assert len(fields) == 9
    assert CSV_REVIEW_CAPABILITY_REGISTRY.recurring_review_fields == frozenset(fields)
    for field in fields:
        resolution = resolve_review_capability(
            ReviewSignal(kind=ReviewSignalKind.RECURRING_FIELD, code=field)
        )
        assert resolution.capability_id is ReviewCapabilityId.RECURRING


def test_unknown_or_unqualified_issue_fails_closed_as_typed_needs_user() -> None:
    for signal in (
        ReviewSignal(kind=ReviewSignalKind.ISSUE, code="new_pipeline_issue"),
        ReviewSignal(kind=ReviewSignalKind.ISSUE, code="unresolved_account"),
        ReviewSignal(
            kind=ReviewSignalKind.ISSUE,
            code="unresolved_account",
            field="merchant_account",
        ),
    ):
        resolution = resolve_review_capability(signal)

        assert isinstance(resolution, UnsupportedReviewCapability)
        assert resolution.outcome is ReviewResolutionOutcome.NEEDS_USER
        assert resolution.reason_code == "unsupported_review_capability"
        assert resolution.signal == signal


def test_registry_projects_many_review_flags_to_shared_tool_families() -> None:
    signals = (
        ReviewSignal(ReviewSignalKind.ISSUE, "missing_category", "category"),
        ReviewSignal(
            ReviewSignalKind.ISSUE,
            "category_type_mismatch",
            "category",
        ),
        ReviewSignal(
            ReviewSignalKind.ISSUE,
            "semantic_confirmation_required",
            "transaction_type",
        ),
        ReviewSignal(ReviewSignalKind.ISSUE, "new_pipeline_issue"),
    )

    assert len(CSV_REVIEW_CAPABILITY_REGISTRY.capabilities) == 9
    assert CSV_REVIEW_CAPABILITY_REGISTRY.tool_families_for(signals) == (
        ReviewToolFamily.TRANSACTION_RESOLUTION,
        ReviewToolFamily.DISPOSITION,
        ReviewToolFamily.ENTITY_CONFIRMATION,
        ReviewToolFamily.NEEDS_USER_OUTCOME,
    )

    category = CSV_REVIEW_CAPABILITY_REGISTRY.get(ReviewCapabilityId.CATEGORY)
    assert category.scopes == (
        ReviewCapabilityScope.ROW,
        ReviewCapabilityScope.ROW_GROUP,
    )
    assert category.allowed_actions == (
        CsvReviewActionKind.CLASSIFY_ROW,
        CsvReviewActionKind.CONFIRM_ENTITIES,
    )


def test_registry_enforces_action_and_scope_contracts() -> None:
    CSV_REVIEW_CAPABILITY_REGISTRY.validate_action_contract(
        capability_id=ReviewCapabilityId.CATEGORY,
        action_kind=CsvReviewActionKind.CONFIRM_ENTITIES,
        scope=ReviewCapabilityScope.ROW_GROUP,
    )

    with pytest.raises(ValueError, match="set_settlement is not allowed"):
        CSV_REVIEW_CAPABILITY_REGISTRY.validate_action_contract(
            capability_id=ReviewCapabilityId.CATEGORY,
            action_kind=CsvReviewActionKind.SET_SETTLEMENT,
            scope=ReviewCapabilityScope.ROW,
        )
    with pytest.raises(ValueError, match="session scope is not allowed"):
        CSV_REVIEW_CAPABILITY_REGISTRY.validate_action_contract(
            capability_id=ReviewCapabilityId.CATEGORY,
            action_kind=CsvReviewActionKind.CLASSIFY_ROW,
            scope=ReviewCapabilityScope.SESSION,
        )


def test_transfer_capability_exposes_entity_confirmation_for_counter_accounts() -> (
    None
):
    transfer = CSV_REVIEW_CAPABILITY_REGISTRY.get(
        ReviewCapabilityId.TRANSFER_RELATIONSHIP
    )

    assert CsvReviewActionKind.CONFIRM_ENTITIES in transfer.allowed_actions
    assert ReviewToolFamily.ENTITY_CONFIRMATION in transfer.tool_families
    CSV_REVIEW_CAPABILITY_REGISTRY.validate_action_contract(
        capability_id=ReviewCapabilityId.TRANSFER_RELATIONSHIP,
        action_kind=CsvReviewActionKind.CONFIRM_ENTITIES,
        scope=ReviewCapabilityScope.ROW,
    )


def test_row_frontier_preserves_and_groups_every_review_signal() -> None:
    frontier = route_review_frontier(
        issues=(
            {"code": "missing_category", "field": "category"},
            {"code": "unresolved_account", "field": "counter_account"},
            {"code": "future_review_code", "field": "source"},
        ),
        blockers=(
            {"code": "missing_category"},
            {"code": "future_blocker"},
        ),
        recurring_fields=("recurring_frequency", "future_recurring_field"),
    )

    assert frontier.total_signal_count == 7
    assert tuple(group.capability.capability_id for group in frontier.groups) == (
        ReviewCapabilityId.CATEGORY,
        ReviewCapabilityId.TRANSFER_RELATIONSHIP,
        ReviewCapabilityId.RECURRING,
    )
    assert tuple(
        (signal.kind, signal.code, signal.field)
        for group in frontier.groups
        for signal in group.signals
    ) == (
        (ReviewSignalKind.ISSUE, "missing_category", "category"),
        (ReviewSignalKind.BLOCKER, "missing_category", None),
        (ReviewSignalKind.ISSUE, "unresolved_account", "counter_account"),
        (ReviewSignalKind.RECURRING_FIELD, "recurring_frequency", None),
    )
    assert tuple(item.signal.code for item in frontier.unsupported) == (
        "future_review_code",
        "future_blocker",
        "future_recurring_field",
    )
    assert all(
        item.reason_code == "unsupported_review_capability"
        and item.outcome is ReviewResolutionOutcome.NEEDS_USER
        for item in frontier.unsupported
    )


def test_each_capability_declares_the_complete_dispatch_contract() -> None:
    for capability in CSV_REVIEW_CAPABILITY_REGISTRY.capabilities:
        assert isinstance(capability.evidence_projector, ReviewEvidenceProjectorId)
        assert isinstance(capability.validator, ReviewValidatorId)
        assert isinstance(capability.applicator, ReviewApplicatorId)
        assert isinstance(capability.satisfier, ReviewSatisfierId)
        assert isinstance(
            capability.required_input_contract,
            ReviewRequiredInputContractId,
        )
        assert CSV_REVIEW_CAPABILITY_REGISTRY.runtime_contract(
            capability.capability_id
        ) == (
            capability.evidence_projector,
            capability.validator,
            capability.applicator,
            capability.satisfier,
            capability.required_input_contract,
        )


def test_production_review_sets_are_the_registry_sets() -> None:
    assert len(REVIEW_ISSUE_CODES) == 31
    assert CSV_REVIEW_CAPABILITY_REGISTRY.supported_issue_codes == REVIEW_ISSUE_CODES
    assert len(READINESS_BLOCKER_CODES) == 12
    assert (
        CSV_REVIEW_CAPABILITY_REGISTRY.supported_blocker_codes
        == READINESS_BLOCKER_CODES
    )
    assert len(CSV_REVIEW_CAPABILITY_REGISTRY.recurring_review_fields) == 9
    assert "invalid_executed_fx_rate" in FX_ISSUE_CODES


def test_api_review_identifiers_are_the_same_closed_domain_contract() -> None:
    issue_schema = CsvImportRowIssueResponse.model_json_schema(
        mode="serialization"
    )["properties"]["code"]
    blocker_schema = CsvImportRowReadinessBlockerResponse.model_json_schema(
        mode="serialization"
    )["properties"]["code"]
    capability_schema = CsvReviewResolutionItemResponse.model_json_schema(
        mode="serialization"
    )["properties"]["capability_id"]

    assert _schema_string_values(issue_schema) == (
        CSV_REVIEW_ISSUE_CODES
        | CSV_RECURRING_REVIEW_SIGNAL_CODES
        | {"unsupported_review_capability"}
    )
    assert _schema_string_values(blocker_schema) == (
        CSV_READINESS_BLOCKER_CODES | CSV_RECURRING_REVIEW_SIGNAL_CODES
    )
    assert _schema_string_values(capability_schema) == CSV_REVIEW_CAPABILITY_VALUES
