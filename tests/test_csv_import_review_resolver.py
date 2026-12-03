from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from vestry.imports.analysis import CsvImportAnalysisContext
from vestry.imports.contracts import (
    MAX_CSV_REVIEW_RESOLUTION_ROWS,
    CsvImportRow,
    CsvReviewResolutionItem,
    CsvReviewResolutionItemStatus,
)
from vestry.imports.matching import (
    ExistingAccount,
    ExistingCategory,
    ExistingTransaction,
)
from vestry.imports.review_actions import (
    ClassifyRowAction,
    ConfirmEntitiesAction,
    DecideDuplicateAction,
    PendingAccountReference,
    ReviewRecurringAction,
    SetCurrencyAction,
    SetSettlementAction,
    UpdateMappingAction,
)
from vestry.imports.review_capabilities import (
    CSV_REVIEW_CAPABILITY_REGISTRY,
    ReviewCapabilityId,
    ReviewToolFamily,
)
from vestry.imports.review_resolver import (
    ReviewResolutionCapacityError,
    resolve_selected_review_rows,
)

RuntimeScript = Callable[[Any, dict[str, Any]], Awaitable[None]]


class CapturingRuntime:
    provider = "qwen"
    model = "Qwen3.6-27B"
    mode = "direct"

    def __init__(self, script: RuntimeScript | None = None) -> None:
        self.script = script
        self.requests = 0
        self.payloads: list[dict[str, Any]] = []

    async def resolve(self, *, rows, catalogs, transfer_groups, submit, metadata):
        """Exercise the canonical validator with code-owned proposals."""
        del metadata
        self.requests += 1
        payload = {
            "rows": [{"row": alias, **row} for alias, row in rows.items()],
            "catalogs": catalogs,
            "transfer_groups": transfer_groups,
        }
        self.payloads.append(payload)
        families = {
            "expense": ReviewToolFamily.TRANSACTION_RESOLUTION,
            "income": ReviewToolFamily.TRANSACTION_RESOLUTION,
            "transfer": ReviewToolFamily.TRANSACTION_RESOLUTION,
            "entity_confirmation": ReviewToolFamily.ENTITY_CONFIRMATION,
            "disposition": ReviewToolFamily.DISPOSITION,
            "duplicate_decision": ReviewToolFamily.DUPLICATE_DECISION,
            "recurring_review": ReviewToolFamily.RECURRING_REVIEW,
            "mapping_resolution": ReviewToolFamily.MAPPING_RESOLUTION,
            "transfer_group": ReviewToolFamily.TRANSFER_GROUP,
            "needs_user": ReviewToolFamily.NEEDS_USER_OUTCOME,
        }

        def handler(kind):
            async def send(arguments, *, call_id):
                del call_id
                proposal = dict(arguments)
                if kind in {"expense", "income", "transfer"}:
                    proposal["transaction_type"] = kind
                if kind == "mapping_resolution":
                    proposal["mapping"] = {"fields": proposal.pop("fields")}
                    if "direction" in proposal:
                        proposal["mapping"]["direction"] = proposal.pop("direction")
                if kind == "needs_user":
                    proposal["required_input"] = {
                        key: proposal.pop(key)
                        for key in ("reason_code", "fields", "prompt")
                    }
                if kind == "transfer_group":
                    proposals = tuple(
                        {
                            **member,
                            "transaction_type": "transfer",
                            "transfer_group": proposal["group"],
                            "confidence": proposal["confidence"],
                            "evidence": proposal["evidence"],
                        }
                        for member in proposal["members"]
                    )
                else:
                    proposals = (proposal,)
                return await submit(families[kind], proposals)

            return send

        registry = SimpleNamespace(
            handlers={"propose_csv_" + key: handler(key) for key in families}
        )
        if self.script is not None:
            await self.script(registry, payload)
        return {}, []


def _context(
    *,
    with_transaction: bool = False,
    second_account_currency: str = "USD",
) -> CsvImportAnalysisContext:
    transactions = (
        (
            ExistingTransaction(
                transaction_id="transaction-1",
                account_id="account-1",
                booked_on=date(2026, 7, 1),
                amount=Decimal("12.50"),
                currency="HKD",
                description="Merchant 1",
                category_id="category-expense",
                transaction_type="expense",
            ),
        )
        if with_transaction
        else ()
    )
    return CsvImportAnalysisContext(
        accounts=(
            ExistingAccount("account-1", "Card", "HKD"),
            ExistingAccount(
                "account-2",
                "Savings",
                second_account_currency,
            ),
        ),
        categories=(
            ExistingCategory("category-expense", "Dining", "expense"),
            ExistingCategory("category-income", "Salary", "income"),
        ),
        transactions=transactions,
    )


def _row(
    number: int,
    *,
    transaction_type: str | None = "expense",
    issues: tuple[dict[str, Any], ...] = (),
    account: dict[str, Any] | None = None,
    category: dict[str, Any] | None = None,
    counter_account: dict[str, Any] | None = None,
    duplicate: dict[str, Any] | None = None,
    relationship: dict[str, Any] | None = None,
    normalized_patch: Mapping[str, Any] | None = None,
    raw_data: dict[str, Any] | None = None,
) -> CsvImportRow:
    normalized: dict[str, Any] = {
        "tags": ["Daily Expenses"],
        "date": "2026-07-01",
        "description": f"Merchant {number}",
        "amount": "12.50",
        "currency": "HKD",
        "account": account or {"id": "account-1", "name": "Card", "currency": "HKD"},
        "category": category
        or {
            "id": "category-expense",
            "name": "Dining",
            "type": "expense",
        },
    }
    if transaction_type is not None:
        normalized["transaction_type"] = transaction_type
    if counter_account is not None:
        normalized["counter_account"] = counter_account
    if normalized_patch:
        normalized.update(normalized_patch)
    return CsvImportRow(
        id=UUID(int=10_000 + number),
        row_number=number,
        raw_data=raw_data or {"Description": f"Merchant {number}"},
        normalized_data=normalized,
        confidence=0.9,
        decision="include",
        issues=issues,
        duplicate=duplicate,
        relationship=relationship,
        fingerprint=f"fingerprint-{number}",
        transaction_id=None,
    )


async def _resolve(
    *,
    rows: tuple[CsvImportRow, ...],
    runtime: CapturingRuntime,
    context: CsvImportAnalysisContext | None = None,
    mapping: Mapping[str, Any] | None = None,
    account_matches: tuple[Mapping[str, Any], ...] = (),
    category_matches: tuple[Mapping[str, Any], ...] = (),
    dependency_rows: tuple[CsvImportRow, ...] = (),
    sink: Callable[..., Awaitable[None]] | None = None,
):
    return await resolve_selected_review_rows(
        run_id=UUID("10000000-0000-0000-0000-000000000001"),
        session_id=UUID("20000000-0000-0000-0000-000000000002"),
        session_version=17,
        rows=rows,
        context=context or _context(),
        runtime=runtime,
        account_matches=account_matches,
        category_matches=category_matches,
        mapping=mapping or {},
        dependency_rows=dependency_rows,
        min_confidence=0.8,
        on_resolution_result=sink,
    )


async def test_deterministic_resolution_emits_before_any_provider_request() -> None:
    runtime = CapturingRuntime()
    events: list[dict[str, Any]] = []

    async def sink(**event: Any) -> None:
        events.append(event)

    row = _row(
        1,
        issues=(
            {
                "code": "currency_confirmation_required",
                "field": "currency",
            },
        ),
        normalized_patch={"currency": "CNY"},
    )

    result = await _resolve(rows=(row,), runtime=runtime, sink=sink)

    assert runtime.requests == 0
    assert len(events) == 1
    assert events[0]["affected_row_ids"] == (row.id,)
    assert events[0]["row_statuses"] == {str(row.id): "ready"}
    assert len(result.items) == 1
    item = result.items[0]
    assert item.status is CsvReviewResolutionItemStatus.RESOLVED
    assert item.scope.kind == "row"
    assert item.scope.row_ids == (row.id,)
    assert isinstance(item.action, SetCurrencyAction)
    assert item.action.currency == "HKD"
    assert item.required_input is None


async def test_entity_confirmation_can_propose_a_typed_pending_account() -> None:
    async def script(registry: Any, payload: dict[str, Any]) -> None:
        pending = next(
            account
            for account in payload["catalogs"]["accounts"]
            if account["reference_kind"] == "pending_account"
        )
        await registry.handlers["propose_csv_entity_confirmation"](
            {
                "entity_kind": "account",
                "assignments": [
                    {
                        "row": "r0",
                        "field": "account",
                        "source_value": "零钱",
                        "entity": pending["alias"],
                    }
                ],
                "confidence": 0.99,
                "evidence": "The pending account exactly matches the source value.",
            },
            call_id="pending-account",
        )

    row = _row(
        1,
        account={
            "proposal_key": "account-wallet",
            "name": "零钱",
            "currency": "CNY",
        },
        issues=({"code": "unapproved_account", "field": "account"},),
        raw_data={"Account": "零钱", "Description": "Merchant 1"},
    )
    account_match = {
        "source_value": "零钱",
        "entity_id": None,
        "entity_name": "零钱",
        "resolution": "create",
        "currency": "CNY",
        "account_type": "asset",
        "proposal_key": "account-wallet",
    }

    result = await _resolve(
        rows=(row,),
        runtime=CapturingRuntime(script),
        mapping={
            "account": {
                "column": "Account",
                "source_columns": ["Account"],
                "strategy": "identity",
            }
        },
        account_matches=(account_match,),
    )

    assert len(result.items) == 1
    action = result.items[0].action
    assert isinstance(action, ConfirmEntitiesAction)
    assert isinstance(action.assignments[0].entity, PendingAccountReference)
    assert action.assignments[0].entity.proposal_key == "account-wallet"
    assert result.row_statuses == {str(row.id): "ready"}


async def test_transfer_can_confirm_a_pending_counter_account_in_one_action() -> None:
    async def script(registry: Any, payload: dict[str, Any]) -> None:
        assert "propose_csv_entity_confirmation" in registry.handlers
        pending = next(
            account
            for account in payload["catalogs"]["accounts"]
            if account["reference_kind"] == "pending_account"
        )
        await registry.handlers["propose_csv_entity_confirmation"](
            {
                "entity_kind": "account",
                "assignments": [
                    {
                        "row": "r0",
                        "field": "counter_account",
                        "source_value": "新储蓄账户",
                        "entity": pending["alias"],
                    }
                ],
                "confidence": 0.99,
                "evidence": "The pending destination exactly matches the source.",
            },
            call_id="pending-counter-account",
        )

    row = _row(
        1,
        transaction_type="transfer",
        category={},
        counter_account={
            "proposal_key": "account-new-savings",
            "name": "新储蓄账户",
            "currency": "HKD",
            "source_value": "新储蓄账户",
        },
        issues=(
            {"code": "unapproved_counter_account", "field": "counter_account"},
            {
                "code": "ledger_rejected",
                "field": "counter_account",
                "reason_code": "destination_account_required",
                "owner": "transfer_relationship",
            },
        ),
        raw_data={
            "Destination Account": "新储蓄账户",
            "Description": "Internal transfer",
        },
        normalized_patch={
            "settled_amount": "12.50",
            "settled_currency": "HKD",
            "settlement_confirmed": True,
        },
    )
    account_match = {
        "source_value": "新储蓄账户",
        "entity_id": None,
        "entity_name": "新储蓄账户",
        "resolution": "create",
        "currency": "HKD",
        "account_type": "asset",
        "proposal_key": "account-new-savings",
    }

    result = await _resolve(
        rows=(row,),
        runtime=CapturingRuntime(script),
        mapping={
            "counter_account": {
                "column": "Destination Account",
                "source_columns": ["Destination Account"],
                "strategy": "identity",
            }
        },
        account_matches=(account_match,),
    )

    assert len(result.items) == 1
    item = result.items[0]
    assert item.capability_id == ReviewCapabilityId.TRANSFER_RELATIONSHIP.value
    assert item.scope.kind == "row"
    action = item.action
    assert isinstance(action, ConfirmEntitiesAction)
    assert len(action.assignments) == 1
    assignment = action.assignments[0]
    assert assignment.field == "counter_account"
    assert isinstance(assignment.entity, PendingAccountReference)
    assert assignment.entity.proposal_key == "account-new-savings"
    assert result.row_statuses == {str(row.id): "ready"}


async def test_fifty_semantic_rows_validate_and_emit_incrementally() -> None:
    emitted: list[tuple[UUID, ...]] = []
    observed_emission_counts: list[int] = []

    async def sink(**event: Any) -> None:
        emitted.append(event["affected_row_ids"])

    async def script(registry: Any, payload: dict[str, Any]) -> None:
        assert len(payload["rows"]) == 50
        for index, request in enumerate(payload["rows"]):
            await registry.handlers["propose_csv_expense"](
                {
                    "row": request["row"],
                    "confidence": 0.99,
                    "evidence": "Merchant evidence supports an expense.",
                },
                call_id=f"semantic-{index}",
            )
            observed_emission_counts.append(len(emitted))

    runtime = CapturingRuntime(script)
    rows = tuple(
        _row(
            number,
            issues=(
                {
                    "code": "semantic_confirmation_required",
                    "field": "transaction_type",
                },
            ),
        )
        for number in range(1, 51)
    )

    result = await _resolve(rows=rows, runtime=runtime, sink=sink)

    assert runtime.requests == 1
    assert observed_emission_counts == list(range(1, 51))
    assert emitted == [(row.id,) for row in rows]
    assert len(result.items) == 50
    assert all(isinstance(item.action, ClassifyRowAction) for item in result.items)
    assert set(result.row_statuses.values()) == {"ready"}


async def test_category_frontier_drops_repeated_source_account_field() -> None:
    async def script(registry: Any, _payload: dict[str, Any]) -> None:
        await registry.handlers["propose_csv_expense"](
            {
                "row": "r0",
                "source_account": "a0",
                "category": "c0",
                "confidence": 0.99,
                "evidence": "The merchant is a restaurant.",
            },
            call_id="category-with-repeated-account",
        )

    row = _row(
        1,
        issues=({"code": "missing_category", "field": "category"},),
        normalized_patch={"category": {}},
    )

    result = await _resolve(rows=(row,), runtime=CapturingRuntime(script))

    assert len(result.items) == 1
    item = result.items[0]
    assert item.capability_id == ReviewCapabilityId.CATEGORY.value
    assert isinstance(item.action, ClassifyRowAction)
    assert item.action.category is not None
    assert item.action.source_account is None
    assert item.action.destination_account is None


async def test_low_confidence_proposal_becomes_terminal_needs_user() -> None:
    async def script(registry: Any, _payload: dict[str, Any]) -> None:
        await registry.handlers["propose_csv_expense"](
            {
                "row": "r0",
                "confidence": 0.4,
                "evidence": "The merchant text is ambiguous.",
            },
            call_id="low-confidence",
        )

    row = _row(
        1,
        issues=(
            {
                "code": "semantic_confirmation_required",
                "field": "transaction_type",
            },
        ),
    )

    result = await _resolve(rows=(row,), runtime=CapturingRuntime(script))

    assert len(result.items) == 1
    item = result.items[0]
    assert item.action is None
    assert item.required_input is not None
    assert item.required_input.reason_code == "confidence_below_threshold"
    assert result.row_statuses == {str(row.id): "needs_user"}


async def test_model_request_projects_every_issue_and_readiness_blocker_signal() -> (
    None
):
    all_issues = [
        {"code": code, "field": "transaction_type"}
        for code in sorted(CSV_REVIEW_CAPABILITY_REGISTRY.supported_issue_codes)
        if code != "unresolved_account"
    ]
    all_issues.extend(
        (
            {"code": "unresolved_account", "field": "account"},
            {"code": "unresolved_account", "field": "counter_account"},
        )
    )
    missing_core = _row(
        1,
        transaction_type=None,
        issues=tuple(all_issues),
        category={},
        normalized_patch={
            "date": None,
            "amount": None,
            "currency": "",
            "account": {},
            "category": {},
        },
        raw_data={
            "Transaction Date": "2026-07-01",
            "Amount": "12.50",
            "Currency": "HKD",
            "Direction": "expense",
        },
    )
    missing_destination = _row(
        2,
        transaction_type="transfer",
        counter_account={},
        issues=(
            {
                "code": "semantic_confirmation_required",
                "field": "transaction_type",
            },
        ),
    )
    same_transfer = _row(
        3,
        transaction_type="transfer",
        counter_account={"id": "account-1", "name": "Card", "currency": "HKD"},
        issues=(
            {
                "code": "semantic_confirmation_required",
                "field": "transaction_type",
            },
        ),
    )
    category_mismatch = _row(
        4,
        category={"id": "category-income", "name": "Salary", "type": "income"},
        issues=(
            {
                "code": "semantic_confirmation_required",
                "field": "transaction_type",
            },
        ),
    )
    runtime = CapturingRuntime()

    await _resolve(
        rows=(
            missing_core,
            missing_destination,
            same_transfer,
            category_mismatch,
        ),
        runtime=runtime,
    )

    assert runtime.requests == 1
    request_signals = [
        signal
        for request in runtime.payloads[0]["rows"]
        for signal in request["review_signals"]
    ]
    projected_issue_codes = {
        signal["code"] for signal in request_signals if signal["kind"] == "issue"
    }
    projected_blocker_codes = {
        signal["code"] for signal in request_signals if signal["kind"] == "blocker"
    }
    assert projected_issue_codes == (
        CSV_REVIEW_CAPABILITY_REGISTRY.supported_issue_codes
    )
    assert projected_blocker_codes == (
        CSV_REVIEW_CAPABILITY_REGISTRY.supported_blocker_codes
    )
    assert {
        (signal["code"], signal.get("field"), signal["capability_id"])
        for signal in request_signals
        if signal["code"] == "unresolved_account"
    } >= {
        ("unresolved_account", "account", "source_account_currency"),
        ("unresolved_account", "counter_account", "transfer_relationship"),
    }


async def test_transfer_classification_needs_no_category_and_accepts_destination() -> (
    None
):
    async def script(registry: Any, _payload: dict[str, Any]) -> None:
        await registry.handlers["propose_csv_transfer"](
            {
                "row": "r0",
                "source_account": "a0",
                "destination_account": "a1",
                "confidence": 0.99,
                "evidence": "The counterparty is the user's linked savings account.",
            },
            call_id="transfer-row",
        )

    row = _row(
        1,
        issues=(
            {
                "code": "semantic_confirmation_required",
                "field": "transaction_type",
            },
            {"code": "withdrawal_account_unresolved", "field": "counter_account"},
        ),
        normalized_patch={
            "settled_amount": "12.50",
            "settled_currency": "HKD",
            "settlement_confirmed": True,
        },
    )
    result = await _resolve(
        rows=(row,),
        runtime=CapturingRuntime(script),
        context=_context(second_account_currency="HKD"),
    )

    assert len(result.items) == 1
    action = result.items[0].action
    assert isinstance(action, ClassifyRowAction)
    assert action.transaction_type == "transfer"
    assert action.category is None
    assert action.destination_account is not None
    assert action.destination_account.id == "account-2"
    assert {
        entity["id"]
        for entity in result.items[0].basis.snapshot["ledger_entities"]["accounts"]
    } == {"account-1", "account-2"}
    assert result.row_statuses == {str(row.id): "ready"}


async def test_missing_exact_fx_facts_returns_needs_user_without_model_or_value() -> (
    None
):
    runtime = CapturingRuntime()
    row = _row(
        1,
        transaction_type="transfer",
        category={},
        counter_account={
            "id": "account-2",
            "name": "Savings",
            "currency": "USD",
        },
        issues=(
            {
                "code": "cross_currency_transfer_missing_settlement",
                "field": "settled_amount",
            },
            {"code": "missing_historical_fx_rate", "field": "executed_fx_rate"},
        ),
    )

    result = await _resolve(rows=(row,), runtime=runtime)

    assert runtime.requests == 0
    assert len(result.items) == 1
    item = result.items[0]
    assert item.action is None
    assert item.required_input is not None
    assert item.required_input.reason_code == "exact_settlement_required"
    assert item.required_input.fields == ("settled_amount", "settled_currency")
    assert "settled_amount" not in row.normalized_data
    assert "executed_fx_rate" not in row.normalized_data
    assert result.row_statuses == {str(row.id): "needs_user"}


async def test_ledger_fx_with_exact_linked_counter_leg_can_enter_model() -> None:
    async def script(registry: Any, payload: dict[str, Any]) -> None:
        request = payload["rows"][0]
        assert request["required_capability_ids"] == ["fx_settlement"]
        assert request["exact_settlement_candidates"] == [
            {"amount": "12.75", "currency": "USD"}
        ]
        assert request["read_only_dependencies"] == [
            {
                "row_number": 2,
                "date": "2026-07-01",
                "description": "Merchant 2",
                "amount": "12.75",
                "currency": "USD",
                "transaction_type": "income",
                "account": {
                    "id": "account-2",
                    "name": "Savings",
                    "currency": "USD",
                },
                "relationship": {
                    "status": "mirrored_row_excluded",
                    "classification": "exclude",
                    "related_row_numbers": [1],
                },
            }
        ]
        rejected = await registry.handlers["propose_csv_transfer"](
            {
                "row": "r0",
                "settled_amount": "100.00",
                "settled_currency": "HKD",
                "settlement_confirmed": True,
                "confidence": 0.99,
                "evidence": "The source leg is not the received settlement.",
            },
            call_id="reject-source-leg-as-settlement",
        )
        assert rejected["ok"] is False
        assert rejected["errors"][0]["code"] == "settlement_not_in_evidence"
        await registry.handlers["propose_csv_transfer"](
            {
                "row": "r0",
                "settled_amount": "12.75",
                "settled_currency": "USD",
                "settlement_confirmed": True,
                "confidence": 0.99,
                "evidence": (
                    "The linked counter leg supplies the exact received amount."
                ),
            },
            call_id="exact-linked-settlement",
        )

    row = _row(
        1,
        transaction_type="transfer",
        category={},
        counter_account={
            "id": "account-2",
            "name": "Savings",
            "currency": "USD",
        },
        issues=(
            {
                "code": "ledger_rejected",
                "field": "settled_amount",
                "reason_code": "exact_settlement_required",
                "owner": "fx_settlement",
            },
        ),
        relationship={
            "status": "auto_resolved",
            "classification": "transfer",
            "related_row_numbers": [2],
        },
        normalized_patch={"amount": "100.00", "currency": "HKD"},
    )
    counter_leg = _row(
        2,
        transaction_type="income",
        account={"id": "account-2", "name": "Savings", "currency": "USD"},
        category={
            "id": "category-income",
            "name": "Salary",
            "type": "income",
        },
        relationship={
            "status": "mirrored_row_excluded",
            "classification": "exclude",
            "related_row_numbers": [1],
        },
        normalized_patch={"amount": "12.75", "currency": "USD"},
    )

    runtime = CapturingRuntime(script)
    result = await _resolve(
        rows=(row,),
        dependency_rows=(counter_leg,),
        runtime=runtime,
    )

    assert runtime.requests == 1
    assert len(result.items) == 1
    item = result.items[0]
    assert item.capability_id == ReviewCapabilityId.FX_SETTLEMENT.value
    assert isinstance(item.action, SetSettlementAction)
    assert item.action.settled_amount == Decimal("12.75")
    assert item.action.settled_currency == "USD"
    assert result.row_statuses == {str(row.id): "ready"}


async def test_same_currency_amount_mismatch_is_resolved_deterministically() -> None:
    runtime = CapturingRuntime()
    row = _row(
        1,
        transaction_type="transfer",
        category={},
        counter_account={
            "id": "account-2",
            "name": "Savings",
            "currency": "HKD",
        },
        issues=(
            {
                "code": "same_currency_transfer_amount_mismatch",
                "field": "settled_amount",
            },
        ),
        normalized_patch={
            "amount": "42.50",
            "currency": "HKD",
            "settled_amount": "41.00",
            "settled_currency": "HKD",
            "settlement_confirmed": True,
        },
    )

    result = await _resolve(rows=(row,), runtime=runtime)

    assert runtime.requests == 0
    assert len(result.items) == 1
    assert isinstance(result.items[0].action, SetSettlementAction)
    assert result.items[0].action.settled_amount == Decimal("42.50")
    assert result.row_statuses == {str(row.id): "ready"}


async def test_duplicate_match_decision_is_a_typed_terminal_action() -> None:
    async def script(registry: Any, payload: dict[str, Any]) -> None:
        candidate = payload["rows"][0]["duplicate_candidates"][0]
        await registry.handlers["propose_csv_duplicate_decision"](
            {
                "row": "r0",
                "match": candidate["alias"],
                "decision": "not_duplicate",
                "confidence": 0.99,
                "evidence": "The source references are distinct.",
            },
            call_id="duplicate",
        )

    row = _row(
        1,
        issues=({"code": "possible_duplicate", "field": "duplicate"},),
        duplicate={
            "status": "possible",
            "matches": [
                {
                    "transaction_id": "transaction-1",
                    "kind": "fuzzy",
                    "confidence": 0.91,
                    "decision": "none",
                }
            ],
        },
    )

    result = await _resolve(
        rows=(row,),
        runtime=CapturingRuntime(script),
        context=_context(with_transaction=True),
    )

    assert len(result.items) == 1
    item = result.items[0]
    assert item.scope.kind == "duplicate_match"
    assert item.scope.target_id == "transaction-1"
    assert isinstance(item.action, DecideDuplicateAction)
    assert item.action.match_transaction_id == "transaction-1"
    assert item.action.decision == "not_duplicate"
    candidate_snapshot = item.basis.snapshot["target"]["duplicate_candidate"]
    assert candidate_snapshot == {
        "alias": "d:r0:0",
        "transaction_id": "transaction-1",
        "kind": "fuzzy",
        "confidence": 0.91,
        "decision": "none",
        "date": "2026-07-01",
        "amount": "12.50",
        "currency": "HKD",
        "description": "Merchant 1",
        "account_id": "account-1",
        "category_id": "category-expense",
        "transaction_type": "expense",
    }
    assert result.row_statuses == {str(row.id): "ready"}


async def test_recurring_semantics_use_grounded_model_action_otherwise_needs_user() -> (
    None
):
    async def script(registry: Any, payload: dict[str, Any]) -> None:
        recurring = payload["rows"][0]["recurring_candidate"]
        evidenced = next(
            review
            for review in recurring["evidenced_reviews"]
            if review["classification"] == "subscription"
        )
        await registry.handlers["propose_csv_recurring_review"](
            {
                "row": "r0",
                "candidate": recurring["alias"],
                "classification": evidenced["classification"],
                "details": evidenced["details"],
                "confirmed_fields": evidenced["confirmed_fields"],
                "confidence": 0.99,
                "evidence": "The occurrence series supports this subscription.",
            },
            call_id="recurring",
        )

    subscription = {
        "merchant": "Cloud storage",
        "cadence": "monthly",
        "amount": "19.99",
        "currency": "HKD",
        "row_indexes": [0],
        "evidence": {
            "occurrences": 4,
            "first_import_date": "2026-04-01",
        },
    }
    installment = {
        "merchant": "Laptop plan",
        "cadence": "monthly",
        "payment_amount": "1000",
        "currency": "HKD",
        "row_indexes": [1],
        "evidence": {"occurrences": 3, "first_date": "2026-05-01"},
    }
    mapping = {
        "candidate_proposals": {
            "subscriptions": [subscription],
            "installments": [installment],
        }
    }
    runtime = CapturingRuntime(script)
    first = _row(1)
    second = _row(2)

    result = await _resolve(
        rows=(first, second),
        runtime=runtime,
        mapping=mapping,
    )

    assert runtime.requests == 1
    assert len(runtime.payloads[0]["rows"]) == 1
    by_row = {item.row_id: item for item in result.items}
    confirmed = by_row[first.id]
    assert isinstance(confirmed.action, ReviewRecurringAction)
    assert confirmed.scope.kind == "recurring_candidate"
    assert {"recurring_type", "schedule"} <= set(confirmed.action.confirmed_fields)
    needs_user = by_row[second.id]
    assert needs_user.action is None
    assert needs_user.required_input is not None
    assert needs_user.required_input.reason_code == "recurring_facts_required"
    assert {"fee_basis", "installments_total", "installments_paid"} <= set(
        needs_user.required_input.fields
    )
    assert result.row_statuses == {
        str(first.id): "ready",
        str(second.id): "needs_user",
    }


async def test_recurring_model_cannot_invent_values_outside_candidate_evidence() -> (
    None
):
    validation_errors: list[dict[str, Any]] = []

    async def script(registry: Any, payload: dict[str, Any]) -> None:
        recurring = payload["rows"][0]["recurring_candidate"]
        evidenced = next(
            review
            for review in recurring["evidenced_reviews"]
            if review["classification"] == "subscription"
        )
        invented_details = {**evidenced["details"], "amount": "999.99"}
        rejected = await registry.handlers["propose_csv_recurring_review"](
            {
                "row": "r0",
                "candidate": recurring["alias"],
                "classification": evidenced["classification"],
                "details": invented_details,
                "confirmed_fields": evidenced["confirmed_fields"],
                "confidence": 0.99,
                "evidence": "An unsupported amount was proposed.",
            },
            call_id="recurring-invented",
        )
        validation_errors.extend(rejected["errors"])
        await registry.handlers["propose_csv_needs_user"](
            {
                "rows": ["r0"],
                "reason_code": "recurring_facts_required",
                "fields": ["recurring_amount"],
                "prompt": "Confirm the recurring amount.",
                "evidence": "The proposed amount is absent from the source evidence.",
            },
            call_id="recurring-needs-user",
        )

    mapping = {
        "candidate_proposals": {
            "subscriptions": [
                {
                    "merchant": "Cloud storage",
                    "cadence": "monthly",
                    "amount": "19.99",
                    "currency": "HKD",
                    "row_indexes": [0],
                    "evidence": {
                        "occurrences": 4,
                        "first_import_date": "2026-04-01",
                    },
                }
            ],
            "installments": [],
        }
    }
    row = _row(1)

    result = await _resolve(
        rows=(row,),
        runtime=CapturingRuntime(script),
        mapping=mapping,
    )

    assert validation_errors[0]["code"] == "recurring_review_not_grounded"
    assert result.row_statuses == {str(row.id): "needs_user"}
    assert result.items[0].action is None


async def test_mapping_action_is_one_session_barrier_outcome() -> None:
    async def script(registry: Any, _payload: dict[str, Any]) -> None:
        await registry.handlers["propose_csv_mapping_resolution"](
            {
                "rows": ["r0", "r1"],
                "fields": [
                    {
                        "canonical_field": "date",
                        "source_columns": ["Transaction Date"],
                        "strategy": "identity",
                    }
                ],
                "confidence": 0.99,
                "evidence": "The source header explicitly names transaction date.",
            },
            call_id="mapping",
        )

    rows = tuple(
        _row(
            number,
            issues=({"code": "invalid_date", "field": "date"},),
            raw_data={"Transaction Date": f"2026-07-{number:02d}"},
        )
        for number in (1, 2)
    )

    result = await _resolve(rows=rows, runtime=CapturingRuntime(script))

    assert len(result.items) == 1
    item = result.items[0]
    assert item.row_id is None
    assert item.scope.kind == "session"
    assert item.atomic_group_id is None
    assert isinstance(item.action, UpdateMappingAction)
    assert item.action.reanalyze is True
    assert set(result.row_statuses.values()) == {"ready"}


async def test_model_multirow_needs_user_is_persisted_per_row() -> None:
    async def script(registry: Any, payload: dict[str, Any]) -> None:
        assert [row["row_ref"] for row in payload["rows"]] == [
            {"model_alias": "r0", "csv_row_number": 41},
            {"model_alias": "r1", "csv_row_number": 87},
        ]
        await registry.handlers["propose_csv_needs_user"](
            {
                "rows": ["r0", "r1"],
                "reason_code": "mapping_source_required",
                "fields": ["date"],
                "prompt": "Choose the source date column.",
                "evidence": "No source column can be proven as the date.",
            },
            call_id="mapping-needs-user",
        )

    rows = tuple(
        _row(
            number,
            issues=({"code": "invalid_date", "field": "date"},),
            raw_data={"Transaction Date": f"2026-07-{number:02d}"},
        )
        for number in (41, 87)
    )

    result = await _resolve(rows=rows, runtime=CapturingRuntime(script))

    assert len(result.items) == 2
    assert {item.scope.kind for item in result.items} == {"row"}
    assert {item.scope.row_ids for item in result.items} == {
        (rows[0].id,),
        (rows[1].id,),
    }
    assert {
        item.required_input.prompt
        for item in result.items
        if item.required_input is not None
    } == {
        "CSV row 41 needs exact values for: date. Enter the correct values or "
        "exclude this row.",
        "CSV row 87 needs exact values for: date. Enter the correct values or "
        "exclude this row.",
    }
    assert set(result.row_statuses.values()) == {"needs_user"}


async def test_mapping_with_empty_required_source_is_immediate_needs_user() -> None:
    runtime = CapturingRuntime()
    rows = tuple(
        _row(
            number,
            issues=({"code": "invalid_date", "field": "date"},),
            raw_data={"Transaction Date": "", "Description": f"Merchant {number}"},
        )
        for number in (1, 2)
    )

    result = await _resolve(rows=rows, runtime=runtime)

    assert runtime.requests == 0
    assert len(result.items) == 2
    assert {item.scope.kind for item in result.items} == {"row"}
    assert {item.scope.row_ids for item in result.items} == {
        (rows[0].id,),
        (rows[1].id,),
    }
    required_inputs = [item.required_input for item in result.items]
    assert all(required is not None for required in required_inputs)
    assert {
        required.reason_code for required in required_inputs if required is not None
    } == {"mapping_source_required"}
    assert {
        required.fields for required in required_inputs if required is not None
    } == {("date",)}
    assert {
        required.prompt for required in required_inputs if required is not None
    } == {
        "CSV row 1 needs exact values for: date. Enter the correct values or exclude "
        "this row.",
        "CSV row 2 needs exact values for: date. Enter the correct values or exclude "
        "this row.",
    }
    assert set(result.row_statuses.values()) == {"needs_user"}


async def test_invalid_source_row_does_not_block_resolvable_batch_peers() -> None:
    invalid = _row(
        1181,
        issues=({"code": "invalid_amount", "field": "amount"},),
        normalized_patch={"amount": None},
        raw_data={"Amount": "0.00", "Description": "MyLink My Zone"},
    )
    resolvable = _row(
        1201,
        issues=({"code": "currency_confirmation_required", "field": "currency"},),
        normalized_patch={"currency": "CNY"},
        raw_data={"Amount": "250.00", "Description": "Transfer"},
    )
    runtime = CapturingRuntime()

    result = await _resolve(
        rows=(invalid, resolvable),
        runtime=runtime,
        mapping={"amount": {"column": "Amount", "confirmed": True}},
    )

    assert runtime.requests == 0
    assert result.row_statuses == {
        str(invalid.id): "needs_user",
        str(resolvable.id): "ready",
    }
    by_row = {item.scope.row_ids[0]: item for item in result.items}
    invalid_item = by_row[invalid.id]
    assert invalid_item.required_input is not None
    assert invalid_item.required_input.fields == ("amount",)
    assert invalid_item.required_input.prompt.startswith("CSV row 1181 ")
    resolvable_item = by_row[resolvable.id]
    assert isinstance(resolvable_item.action, SetCurrencyAction)


async def test_unknown_future_signal_fails_closed_with_exact_capability_id() -> None:
    runtime = CapturingRuntime()
    row = _row(
        1,
        issues=({"code": "future_review_flag", "field": "future_fact"},),
    )

    result = await _resolve(rows=(row,), runtime=runtime)

    assert runtime.requests == 0
    assert len(result.items) == 1
    item = result.items[0]
    assert item.capability_id == "unsupported_review_capability"
    assert item.action is None
    assert item.required_input is not None
    assert item.required_input.reason_code == "unsupported_review_capability"
    assert result.row_statuses == {str(row.id): "needs_user"}


async def test_real_transfer_group_shares_atomic_id_with_per_row_scopes() -> None:
    async def script(registry: Any, _payload: dict[str, Any]) -> None:
        await registry.handlers["propose_csv_transfer_group"](
            {
                "group": "tg0",
                "members": [
                    {
                        "row": "r0",
                        "source_account": "a0",
                        "destination_account": "a1",
                    },
                    {
                        "row": "r1",
                        "source_account": "a1",
                        "destination_account": "a0",
                    },
                ],
                "confidence": 0.99,
                "evidence": "The two rows form a mutually linked transfer.",
            },
            call_id="transfer-group",
        )

    first = _row(
        1,
        transaction_type="transfer",
        category={},
        counter_account={
            "id": "account-2",
            "name": "Savings",
            "currency": "USD",
        },
        issues=({"code": "withdrawal_account_unresolved", "field": "counter_account"},),
        relationship={"related_row_numbers": [2]},
        normalized_patch={
            "settled_amount": "12.50",
            "settled_currency": "HKD",
            "settlement_confirmed": True,
        },
    )
    second = _row(
        2,
        transaction_type="transfer",
        account={"id": "account-2", "name": "Savings", "currency": "USD"},
        category={},
        counter_account={"id": "account-1", "name": "Card", "currency": "HKD"},
        issues=({"code": "withdrawal_account_unresolved", "field": "counter_account"},),
        relationship={"related_row_numbers": [1]},
        normalized_patch={
            "settled_amount": "12.50",
            "settled_currency": "HKD",
            "settlement_confirmed": True,
        },
    )

    result = await _resolve(
        rows=(first, second),
        runtime=CapturingRuntime(script),
        context=_context(second_account_currency="HKD"),
    )

    assert len(result.items) == 2
    assert {item.scope.kind for item in result.items} == {"row"}
    assert {item.scope.row_ids for item in result.items} == {
        (first.id,),
        (second.id,),
    }
    atomic_ids = {item.atomic_group_id for item in result.items}
    assert len(atomic_ids) == 1
    assert None not in atomic_ids
    assert all(isinstance(item.action, ClassifyRowAction) for item in result.items)
    assert result.row_statuses == {
        str(first.id): "ready",
        str(second.id): "ready",
    }


async def test_provider_incomplete_row_has_explicit_failed_terminal() -> None:
    runtime = CapturingRuntime()
    events: list[dict[str, Any]] = []

    async def sink(**event: Any) -> None:
        events.append(event)

    row = _row(
        1,
        issues=(
            {
                "code": "semantic_confirmation_required",
                "field": "transaction_type",
            },
        ),
    )

    result = await _resolve(rows=(row,), runtime=runtime, sink=sink)

    assert runtime.requests == 1
    assert result.items == ()
    assert result.row_statuses == {str(row.id): "failed"}
    assert events[-1]["row_statuses"] == {str(row.id): "failed"}
    assert result.trajectory[-1] == {
        "kind": "provider_incomplete",
        "row": "r0",
        "prompt_version": result.prompt_version,
    }


async def test_public_capacity_accepts_500_and_rejects_501() -> None:
    runtime = CapturingRuntime()
    semantic_issue = (
        {
            "code": "semantic_confirmation_required",
            "field": "transaction_type",
        },
    )
    allowed = tuple(
        _row(number, issues=semantic_issue)
        for number in range(1, MAX_CSV_REVIEW_RESOLUTION_ROWS + 1)
    )

    result = await _resolve(rows=allowed, runtime=runtime)

    assert runtime.requests == 1
    assert len(result.row_statuses) == MAX_CSV_REVIEW_RESOLUTION_ROWS
    assert set(result.row_statuses.values()) == {"failed"}

    rejected = (
        *allowed,
        _row(MAX_CSV_REVIEW_RESOLUTION_ROWS + 1, issues=semantic_issue),
    )
    with pytest.raises(ReviewResolutionCapacityError, match="at most 500"):
        await _resolve(rows=rejected, runtime=CapturingRuntime())


def test_resolution_items_use_only_v1_typed_contract_fields() -> None:
    fields = set(CsvReviewResolutionItem.__dataclass_fields__)
    assert {"capability_id", "scope", "action", "required_input", "basis"} <= fields
    assert not ({"field", "proposed_value", "original_value"} & fields)
