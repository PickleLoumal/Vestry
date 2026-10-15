from __future__ import annotations

import json
import re
from copy import deepcopy
from dataclasses import replace
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
    construction_only_proposal_service,
)
from vestry.agents.guardian.agent import GuardianAgent
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.application.services.ledger_transaction_query_contract import (
    LedgerTransactionQueryArgumentError,
    decode_ledger_transaction_cursor,
    ledger_transaction_query_materialized_output_schema,
    ledger_transaction_query_output_schema,
    validate_ledger_transaction_query_materialized_result,
    validate_ledger_transaction_query_result,
)
from vestry.attribution.anchors import value_anchor
from vestry.attribution.authoring import EvidenceAuthoringResolver
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import EvidenceDraft
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.references import EvidenceRecordIndex
from vestry.attribution.run import AttributionRun
from vestry.attribution.scope import scope_fingerprint
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.attribution.tool_evidence import MaterializedToolEvidence
from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.ledger.transaction_query import (
    LedgerTransactionAccountIdentity,
    LedgerTransactionQueryPage,
    select_transaction_query_page,
    transaction_source_revision,
    validate_selected_transaction_snapshot,
)
from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
from vestry.orchestrator.tools.evidence import _attach_evidence
from vestry.orchestrator.tools.model_projection import (
    project_transactions_query_for_model,
)
from vestry.orchestrator.tools.registry import create_tool_registry
from vestry.runtime.loop.evidence_catalog import format_evidence_catalog


def _transaction(
    transaction_id: str,
    *,
    transaction_date: date,
    description: str,
    amount: str,
    category_id: str,
    category_name: str,
    tags: list[str] | None = None,
    subscription_id: str | None = None,
    subscription_name: str | None = None,
) -> Transaction:
    return Transaction(
        id=transaction_id,
        amount=Decimal(amount),
        currency="HKD",
        transaction_type=TransactionType.EXPENSE,
        date=transaction_date,
        description=description,
        journal_entry_id=f"journal-{transaction_id}",
        entry_kind="expense",
        source_account_id="card-1",
        source_account="HSBC",
        category_id=category_id,
        category_name=category_name,
        tags=tags or ["Daily Expenses"],
        subscription_id=subscription_id,
        subscription_name=subscription_name,
    )


def test_transaction_source_revision_binds_current_journal_identity() -> None:
    first = _transaction(
        "tx-1",
        transaction_date=date(2026, 8, 1),
        description="Kyoto installment",
        amount="1184.57",
        category_id="travel",
        category_name="旅行",
    )
    superseded = replace(
        first,
        journal_entry_id="journal-tx-1-revision-2",
        entry_kind="installment_charge",
    )

    assert transaction_source_revision([first]) != transaction_source_revision(
        [superseded]
    )


def _projected_transaction_row(item: dict[str, Any]) -> str:
    fields = {field["field_id"]: field for field in item["record"]["fields"]}
    transaction_date = fields["transaction_date"]
    description = fields["description"]
    amount = fields["amount"]
    return (
        f"| {transaction_date['value_marker']} "
        f"| {description['value_marker']} "
        f"| {amount['value_marker']} |"
    )


class _TransactionRepository:
    def __init__(self, rows: list[Transaction]) -> None:
        self.rows = rows
        self.calls: list[dict[str, Any]] = []
        self.query_calls: list[Any] = []

    async def get_by_date_range(self, **kwargs: Any) -> list[Transaction]:
        self.calls.append(kwargs)
        return [
            row
            for row in self.rows
            if kwargs["start_date"] <= row.date <= kwargs["end_date"]
        ]

    async def resolved_ledger_id(self) -> str:
        return "ledger-test"

    async def query_transactions(self, request: Any) -> LedgerTransactionQueryPage:
        self.query_calls.append(request)
        selection = select_transaction_query_page(self.rows, request)
        row_by_id = {row.id: row for row in self.rows}
        return LedgerTransactionQueryPage(
            ledger_id="ledger-test",
            account_identities=(
                LedgerTransactionAccountIdentity("card-1", "HSBC", "visa", "1234"),
            ),
            rows=tuple(
                row_by_id[record_key] for record_key in selection.selected_record_keys
            ),
            reporting_currency="HKD",
            reporting_amounts=tuple(
                row_by_id[key].amount for key in selection.selected_record_keys
            ),
            record_keys=selection.record_keys,
            record_dates=selection.record_dates,
            source_revision=selection.source_revision,
            start_index=selection.start_index,
            next_record_id=selection.next_record_id,
        )


class _AccountRepository:
    async def list_accounts(
        self,
        account_type: str | None = None,
        *,
        balance_as_of: date | None = None,
    ):
        del account_type, balance_as_of
        return [
            {
                "id": "card-1",
                "name": "HSBC",
                "type": "credit_card",
                "card_network": "visa",
                "card_last4": "1234",
            }
        ]


class _CanonicalTransactionRepository:
    def __init__(self, rows: list[Transaction]) -> None:
        self.rows = rows
        self.query_calls: list[Any] = []

    async def query_transactions(self, request: Any) -> Any:
        self.query_calls.append(request)
        return SimpleNamespace(
            ledger_id="ledger-test",
            account_identities=(
                LedgerTransactionAccountIdentity("card-1", "HSBC", "visa", "1234"),
            ),
            rows=tuple(self.rows[: request.limit]),
            reporting_currency="HKD",
            reporting_amounts=tuple(row.amount for row in self.rows[: request.limit]),
            record_keys=tuple(row.id for row in self.rows),
            record_dates=tuple(row.date.isoformat() for row in self.rows),
            source_revision="a" * 64,
            start_index=0,
            next_record_id=(
                self.rows[request.limit - 1].id
                if request.limit is not None and len(self.rows) > request.limit
                else None
            ),
        )

    async def get_by_date_range(self, **_kwargs: Any) -> list[Transaction]:
        raise AssertionError("canonical transaction query must not use date-range scan")

    async def resolved_ledger_id(self) -> str:
        return "ledger-test"


@pytest.mark.asyncio
async def test_transaction_query_finds_person_across_categories_and_binds_scope() -> (
    None
):
    rows = [
        _transaction(
            "social",
            transaction_date=date(2026, 7, 20),
            description="和Lydia Emily在Twist聚餐",
            amount="267.00",
            category_id="cat-social",
            category_name="社交",
        ),
        _transaction(
            "brunch",
            transaction_date=date(2026, 7, 17),
            description="和Lydia Brunch",
            amount="160.00",
            category_id="cat-social",
            category_name="社交",
        ),
        _transaction(
            "transport",
            transaction_date=date(2026, 7, 9),
            description="Uber打车送Lydia",
            amount="275.63",
            category_id="cat-transport",
            category_name="交通",
        ),
        _transaction(
            "dining",
            transaction_date=date(2026, 7, 7),
            description="Lydia Brunch 午餐",
            amount="118.00",
            category_id="cat-dining",
            category_name="餐饮",
        ),
        _transaction(
            "other",
            transaction_date=date(2026, 7, 5),
            description="和Kiona在Gokan喝酒",
            amount="750.00",
            category_id="cat-social",
            category_name="社交",
        ),
    ]
    service = LedgerReadService(
        transaction_repo=_TransactionRepository(rows),
        account_repo=_AccountRepository(),
        today_provider=lambda: date(2026, 7, 25),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    output = await service.query_transactions(
        as_of=date(2026, 7, 25),
        include_reporting_amount=True,
        start_date=date(2026, 2, 1),
        end_date=date(2026, 7, 25),
        transaction_types=["expense"],
        text_query="Lydia",
        text_match="contains",
        sort_by="transaction_date",
        sort_direction="desc",
    )

    incomplete = deepcopy(output)
    incomplete.pop("returned_period_totals")
    with pytest.raises(ValueError, match="returned_period_totals"):
        validate_ledger_transaction_query_result(incomplete)

    assert output["matched_count"] == 4
    assert output["returned_count"] == 4
    assert output["returned_date_totals"] == [
        {
            "transaction_date": "2026-07-07",
            "currency": "HKD",
            "amount": "118.00",
            "reporting_amount": {"amount": "118.00", "currency": "HKD"},
            "count": 1,
        },
        {
            "transaction_date": "2026-07-09",
            "currency": "HKD",
            "amount": "275.63",
            "reporting_amount": {"amount": "275.63", "currency": "HKD"},
            "count": 1,
        },
        {
            "transaction_date": "2026-07-17",
            "currency": "HKD",
            "amount": "160.00",
            "reporting_amount": {"amount": "160.00", "currency": "HKD"},
            "count": 1,
        },
        {
            "transaction_date": "2026-07-20",
            "currency": "HKD",
            "amount": "267.00",
            "reporting_amount": {"amount": "267.00", "currency": "HKD"},
            "count": 1,
        },
    ]
    assert [item["transaction_id"] for item in output["items"]] == [
        "social",
        "brunch",
        "transport",
        "dining",
    ]
    assert output["items"][2]["journal_entry_id"] == "journal-transport"
    assert output["items"][2]["entry_kind"] == "expense"
    assert output["match_frontier"]["algorithm"] == ("ledger-transaction-frontier-v2")
    historical_v1 = deepcopy(output)
    historical_v1["match_frontier"]["algorithm"] = "ledger-transaction-frontier-v1"
    for item in historical_v1["items"]:
        item.pop("journal_entry_id")
        item.pop("entry_kind")
    normalized_v1 = validate_ledger_transaction_query_result(historical_v1)
    assert normalized_v1["match_frontier"]["algorithm"] == (
        "ledger-transaction-frontier-v1"
    )
    assert normalized_v1["items"][0]["journal_entry_id"] is None
    invalid_v2 = deepcopy(output)
    invalid_v2["items"][0].pop("journal_entry_id")
    with pytest.raises(ValueError, match="require current journal identity"):
        validate_ledger_transaction_query_result(invalid_v2)
    assert {item["category"] for item in output["items"]} == {
        "社交",
        "交通",
        "餐饮",
    }
    assert output["query_scope"]["category_ids_any"] == []
    assert output["scope_fingerprint"] == scope_fingerprint(
        {
            key: value
            for key, value in output["query_scope"].items()
            if key != "scope_fingerprint"
        }
    )

    enriched = _attach_evidence("ledger_transactions_query", output)
    producer_schema = ledger_transaction_query_output_schema()
    materialized_schema = ledger_transaction_query_materialized_output_schema()
    assert "tool_name" not in producer_schema["properties"]
    assert "evidence" not in producer_schema["properties"]
    assert materialized_schema["properties"]["tool_name"]["const"] == (
        "ledger_transactions_query"
    )
    with pytest.raises(ValueError, match="Extra inputs are not permitted"):
        validate_ledger_transaction_query_result(enriched)
    materialized = validate_ledger_transaction_query_materialized_result(enriched)
    assert materialized["tool_name"] == "ledger_transactions_query"
    assert materialized["evidence"]

    count = next(
        item for item in enriched["evidence"] if item["locator"] == "matched_count"
    )
    transport = next(
        item for item in enriched["evidence"] if item["locator"] == "items.2.amount"
    )
    transport_description = next(
        item
        for item in enriched["evidence"]
        if item["locator"] == "items.2.description"
    )
    transport_date = next(
        item
        for item in enriched["evidence"]
        if item["locator"] == "items.2.transaction_date"
    )
    assert count["quantity"]["decimal_value"] == "4"
    assert count["metadata"]["scope_fingerprint"] == output["scope_fingerprint"]
    assert transport["metadata"]["source_record_key"] == "transport"
    assert transport["metadata"]["journal_entry_id"] == "journal-transport"
    assert transport["metadata"]["entry_kind"] == "expense"
    assert transport["metadata"]["raw_fields"] == output["items"][2]
    assert transport["metadata"]["raw_fields_binding"] == "source_record"
    assert transport["metadata"]["authoring_record"]["schema_id"] == (
        "ledger.transaction.v2"
    )
    assert transport["quantity"]["temporal_scope"] == "2026-07-09"
    assert transport_description["literal"]["lexical_value"] == "Uber打车送Lydia"
    assert transport_description["literal"]["datatype"] == "string"
    assert transport_description["literal"]["semantic_key"]["field_id"] == "description"
    assert transport_date["literal"]["lexical_value"] == "2026-07-09"
    assert transport_date["literal"]["datatype"] == "date"
    total = next(
        item
        for item in enriched["evidence"]
        if item["locator"] == "returned_period_totals.0.amount"
    )
    assert total["quantity"]["measure"] == "cash_flow_amount"
    assert transport["quantity"]["measure"] == "cash_flow_amount"
    assert transport["quantity"]["semantic_key"]["metric_id"] == "transaction_amount"
    assert total["quantity"]["semantic_key"]["metric_id"] == (
        "transaction_amount_total"
    )
    date_total = next(
        item
        for item in enriched["evidence"]
        if item["locator"] == "returned_date_totals.0.amount"
    )
    assert date_total["quantity"]["semantic_key"]["metric_id"] == (
        "transaction_date_amount_total"
    )

    run = AttributionRun.open(
        run_id="run-transaction-total",
        session_id="session-transaction-total",
    )
    handles = run.ingest_tool_result(
        call_id="call-transaction-total",
        tool_name="ledger_transactions_query",
        drafts=tuple(
            EvidenceDraft.model_validate_json(json.dumps(item))
            for item in enriched["evidence"]
        ),
    )
    total_handle = next(
        handle
        for handle in handles
        if next(
            item
            for item in run.freeze().evidence
            if item.evidence_id == handle.evidence_id
        ).locator
        == "returned_period_totals.0.amount"
    )
    authored_value_1 = value_anchor(total_handle.alias, total_handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"匹配交易总额为 {authored_value_1}。",
        evidence=run.freeze(),
    )

    report = GuardianAgent().validate(answer)

    assert report.is_valid is True, report.issues


@pytest.mark.asyncio
async def test_transaction_query_proves_activity_dates_without_meeting_claims() -> None:
    service = LedgerReadService(
        transaction_repo=_TransactionRepository(
            [
                _transaction(
                    transaction_id,
                    transaction_date=date(2026, 7, day),
                    description=f"Kiona activity {transaction_id}",
                    amount="10.00",
                    category_id="cat-social",
                    category_name="社交",
                )
                for transaction_id, day in (
                    ("dinner", 5),
                    ("drinks", 5),
                    ("movie", 12),
                )
            ]
        ),
        account_repo=_AccountRepository(),
        today_provider=lambda: date(2026, 7, 25),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    payload = await service.query_transactions(
        as_of=date(2026, 7, 25),
        text_query="Kiona",
    )
    attached = _attach_evidence("ledger_transactions_query", payload)
    activity_count = next(
        item
        for item in attached["evidence"]
        if item["locator"] == "distinct_transaction_date_count"
    )

    assert payload["distinct_transaction_dates"] == [
        "2026-07-05",
        "2026-07-12",
    ]
    assert payload["distinct_transaction_date_count"] == 2
    assert activity_count["metadata"]["count_source_aggregation"] == "distinct"
    draft = EvidenceDraft.model_validate_json(json.dumps(activity_count))
    run = AttributionRun.open(
        run_id="run-activity-days",
        session_id="session-activity-days",
    )
    handle = run.ingest_tool_result(
        call_id="call-activity-days",
        tool_name="ledger_transactions_query",
        drafts=(draft,),
    )[0]
    authored_value_1 = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"账本中有 {authored_value_1} 个交易活动日期。",
        evidence=run.freeze(),
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id="run-activity-days",
        user_id="user-activity-days",
        session_id="session-activity-days",
        run_id="run-activity-days",
        call_id="call-activity-days",
        tool_name="ledger_transactions_query",
        arguments={"as_of": "2026-07-25", "text_query": "Kiona"},
        payload=payload,
        ledger_id="ledger-test",
    )

    verified = verify_answer_snapshot(
        answer,
        interaction_id="run-activity-days",
        source_snapshots=(snapshot,),
    )

    assert verified.status == "passed"
    assert "COUNT_SOURCE_RECOMPUTED" in {
        check.code for check in verified.evidence[0].checks
    }


@pytest.mark.asyncio
async def test_transaction_query_uses_source_owned_repository_page_contract() -> None:
    repository = _CanonicalTransactionRepository(
        [
            _transaction(
                "tx-1",
                transaction_date=date(2026, 7, 20),
                description="Lydia dinner",
                amount="267.00",
                category_id="cat-social",
                category_name="社交",
            )
        ]
    )
    service = LedgerReadService(
        transaction_repo=repository,
        account_repo=_AccountRepository(),
        today_provider=lambda: date(2026, 7, 25),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    output = await service.query_transactions(
        as_of=date(2026, 7, 25),
        text_query="Lydia",
    )

    assert [item["transaction_id"] for item in output["items"]] == ["tx-1"]
    assert repository.query_calls
    request = repository.query_calls[0]
    assert request.text_query == "Lydia"
    assert request.text_match == "contains"
    assert request.limit is None


def test_registry_exposes_one_transaction_detail_query_without_quant_overlap() -> None:
    from types import SimpleNamespace

    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    names = {tool_def.name for tool_def in registry.tool_defs}

    assert "ledger_transactions_query" in names
    assert sum(name == "ledger_transactions_query" for name in names) == 1
    detail = registry.get_tool_def("ledger_transactions_query")
    aggregate = registry.get_tool_def("quant_get_expenses")
    assert detail is not None
    assert aggregate is not None
    assert detail.display.capability_kind == "read"
    assert detail.results.model_view == "evidence_only"
    assert detail.results.validate_output is not None
    assert (
        "spending totals, category breakdowns and comparisons"
        in aggregate.render_description()
    )


@pytest.mark.asyncio
async def test_transaction_query_sorts_and_paginates_without_losing_match_count() -> (
    None
):
    service = LedgerReadService(
        transaction_repo=_TransactionRepository(
            [
                _transaction(
                    "large",
                    transaction_date=date(2026, 7, 20),
                    description="Lydia dinner",
                    amount="267.00",
                    category_id="cat-social",
                    category_name="社交",
                ),
                _transaction(
                    "small",
                    transaction_date=date(2026, 7, 7),
                    description="Lydia brunch",
                    amount="118.00",
                    category_id="cat-dining",
                    category_name="餐饮",
                ),
                _transaction(
                    "largest",
                    transaction_date=date(2026, 7, 9),
                    description="Lydia taxi",
                    amount="275.63",
                    category_id="cat-transport",
                    category_name="交通",
                ),
            ]
        ),
        account_repo=_AccountRepository(),
        today_provider=lambda: date(2026, 7, 25),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    arguments = {
        "as_of": date(2026, 7, 25),
        "start_date": date(2026, 2, 1),
        "transaction_types": ["expense"],
        "text_query": "Lydia",
        "currencies_any": ["HKD"],
        "amount_min": Decimal("100"),
        "amount_max": Decimal("300"),
        "sort_by": "amount",
        "sort_direction": "asc",
        "limit": 2,
    }

    first = await service.query_transactions(**arguments)
    second = await service.query_transactions(**arguments, cursor=first["next_cursor"])

    assert first["matched_count"] == second["matched_count"] == 3
    assert [item["transaction_id"] for item in first["items"]] == [
        "small",
        "large",
    ]
    assert first["has_more"] is True
    cursor = decode_ledger_transaction_cursor(first["next_cursor"])
    assert cursor.after_transaction_id == "large"
    assert cursor.query_fingerprint == first["query_scope"]["query_fingerprint"]
    assert cursor.source_revision == first["source_revision"]
    assert [item["transaction_id"] for item in second["items"]] == ["largest"]
    assert second["has_more"] is False
    assert second["next_cursor"] is None

    with pytest.raises(
        ValueError,
        match="cursor does not belong to this transaction query",
    ):
        await service.query_transactions(
            **{**arguments, "text_query": "Kiona"},
            cursor=first["next_cursor"],
        )

    with pytest.raises(
        LedgerTransactionQueryArgumentError,
        match="amount filtering or sorting requires exactly one currency",
    ) as exc_info:
        await service.query_transactions(
            as_of=date(2026, 7, 25),
            sort_by="amount",
        )
    assert exc_info.value.to_detail() == {
        "code": "single_currency_required_for_amount_semantics",
        "message": "amount filtering or sorting requires exactly one currency",
        "field": "currencies_any",
        "correction": {
            "cross_currency_query": {
                "sort_by": "transaction_date",
                "omit": ["amount_min", "amount_max"],
            },
            "single_currency_query": {"currencies_any": ["<ISO-4217 currency code>"]},
        },
    }


@pytest.mark.asyncio
async def test_query_rejects_cursor_after_matching_frontier_changes() -> None:
    repository = _TransactionRepository(
        [
            _transaction(
                "third",
                transaction_date=date(2026, 7, 3),
                description="Lydia third",
                amount="30.00",
                category_id="cat-social",
                category_name="社交",
            ),
            _transaction(
                "second",
                transaction_date=date(2026, 7, 2),
                description="Lydia second",
                amount="20.00",
                category_id="cat-social",
                category_name="社交",
            ),
            _transaction(
                "first",
                transaction_date=date(2026, 7, 1),
                description="Lydia first",
                amount="10.00",
                category_id="cat-social",
                category_name="社交",
            ),
        ]
    )
    service = LedgerReadService(
        transaction_repo=repository,
        account_repo=_AccountRepository(),
        today_provider=lambda: date(2026, 7, 25),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    arguments = {
        "as_of": date(2026, 7, 25),
        "text_query": "Lydia",
        "limit": 2,
    }

    first_page = await service.query_transactions(**arguments)
    repository.rows.append(
        _transaction(
            "newest",
            transaction_date=date(2026, 7, 4),
            description="Lydia newest",
            amount="40.00",
            category_id="cat-social",
            category_name="社交",
        )
    )

    with pytest.raises(ValueError, match="source snapshot changed"):
        await service.query_transactions(
            **arguments,
            cursor=first_page["next_cursor"],
        )


@pytest.mark.asyncio
async def test_query_rejects_retired_business_tags_in_read_projection() -> None:
    service = LedgerReadService(
        transaction_repo=_TransactionRepository(
            [
                _transaction(
                    "legacy-daily",
                    transaction_date=date(2026, 7, 1),
                    description="Lunch",
                    amount="42.00",
                    category_id="cat-dining",
                    category_name="餐饮",
                    tags=["日常"],
                ),
                _transaction(
                    "unexpected",
                    transaction_date=date(2026, 7, 2),
                    description="Repair",
                    amount="88.00",
                    category_id="cat-home",
                    category_name="居家",
                    tags=["Unexpected Expenses"],
                ),
            ]
        ),
        account_repo=_AccountRepository(),
        today_provider=lambda: date(2026, 7, 25),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    with pytest.raises(ValueError, match="Retired transaction tag"):
        await service.query_transactions(
            as_of=date(2026, 7, 25),
            tags_any=["Daily Expenses"],
        )


@pytest.mark.asyncio
async def test_transaction_query_exact_match_preserves_numeric_identity() -> None:
    service = LedgerReadService(
        transaction_repo=_TransactionRepository(
            [
                _transaction(
                    "invoice-123",
                    transaction_date=date(2026, 7, 1),
                    description="Invoice 123",
                    amount="42.00",
                    category_id="cat-work",
                    category_name="工作",
                ),
                _transaction(
                    "invoice-456",
                    transaction_date=date(2026, 7, 2),
                    description="Invoice 456",
                    amount="42.00",
                    category_id="cat-work",
                    category_name="工作",
                ),
            ]
        ),
        account_repo=_AccountRepository(),
        today_provider=lambda: date(2026, 7, 25),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    output = await service.query_transactions(
        as_of=date(2026, 7, 25),
        text_query="Invoice 123",
        text_match="exact",
    )

    assert [item["transaction_id"] for item in output["items"]] == ["invoice-123"]


@pytest.mark.asyncio
async def test_transaction_query_requires_fuzzy_matching_for_relevance_sort() -> None:
    service = LedgerReadService(
        transaction_repo=_TransactionRepository([]),
        account_repo=_AccountRepository(),
        today_provider=lambda: date(2026, 7, 25),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    with pytest.raises(
        ValueError,
        match="sort_by='relevance' requires text_match='fuzzy'",
    ):
        await service.query_transactions(
            as_of=date(2026, 7, 25),
            text_query="Lydia",
            text_match="contains",
            sort_by="relevance",
        )


def test_selected_transaction_page_rejects_mixed_source_snapshots() -> None:
    original = _transaction(
        "tx-1",
        transaction_date=date(2026, 7, 25),
        description="Lydia brunch",
        amount="118.00",
        category_id="cat-social",
        category_name="社交",
    )
    changed = _transaction(
        "tx-1",
        transaction_date=date(2026, 7, 25),
        description="Lydia brunch corrected",
        amount="128.00",
        category_id="cat-social",
        category_name="社交",
    )

    with pytest.raises(ValueError, match="source snapshot changed"):
        validate_selected_transaction_snapshot(
            candidates=[original],
            selected_rows=[changed],
            selected_record_keys=("tx-1",),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("field_id", ["amount", "account_name"])
async def test_transaction_field_replays_against_immutable_source_record(
    field_id: str,
) -> None:
    service = LedgerReadService(
        transaction_repo=_TransactionRepository(
            [
                _transaction(
                    "transport",
                    transaction_date=date(2026, 7, 9),
                    description="Uber打车送Lydia",
                    amount="275.63",
                    category_id="cat-transport",
                    category_name="交通",
                ),
            ]
        ),
        account_repo=_AccountRepository(),
        today_provider=lambda: date(2026, 7, 25),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    payload = await service.query_transactions(
        as_of=date(2026, 7, 25),
        start_date=date(2026, 2, 1),
        text_query="Lydia",
        transaction_types=["expense"],
    )
    attached = _attach_evidence("ledger_transactions_query", payload)
    field_draft = next(
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in attached["evidence"]
        if item["locator"] == f"items.0.{field_id}"
    )
    if field_id == "account_name":
        assert field_draft.literal is not None
        assert field_draft.literal.lexical_value == payload["items"][0]["account_name"]
        assert field_draft.literal.semantic_key.field_id == "account_name"
        assert field_draft.literal.semantic_key.entity_id == "transaction:transport"
        assert field_draft.metadata["raw_fields_binding"] == "source_record"
        assert field_draft.metadata["source_record_key"] == "transport"
        assert "authoring_record" not in field_draft.metadata
    run = AttributionRun.open(run_id="run-query", session_id="session-query")
    handle = run.ingest_tool_result(
        call_id="call-query",
        tool_name="ledger_transactions_query",
        drafts=(field_draft,),
    )[0]
    authored_value_1 = (
        value_anchor(handle.alias, handle.display_value)
        if field_id == "amount"
        else f"{handle.display_value}[cite:{handle.alias}]"
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"Transaction {field_id}: {authored_value_1}.",
        evidence=run.freeze(),
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id="run-query",
        user_id="user-query",
        session_id="session-query",
        run_id="run-query",
        call_id="call-query",
        tool_name="ledger_transactions_query",
        arguments={
            "as_of": "2026-07-25",
            "start_date": "2026-02-01",
            "text_query": "Lydia",
            "transaction_types": ["expense"],
        },
        payload=payload,
        ledger_id="ledger-test",
    )

    result = verify_answer_snapshot(
        answer,
        interaction_id="run-query",
        source_snapshots=(snapshot,),
    )

    assert result.status == "passed", result.model_dump(mode="json")
    check_codes = {check.code for check in result.evidence[0].checks}
    assert "SOURCE_RECORD_KEY_BOUND" in check_codes
    assert "RAW_FIELDS_RECOMPUTED" in check_codes
    assert "QUERY_SCOPE_RECOMPUTED" in check_codes
    assert (
        "SOURCE_VALUE_RECOMPUTED"
        if field_id == "account_name"
        else "SOURCE_QUANTITY_RECOMPUTED"
    ) in check_codes
    if field_id == "account_name":
        corrupted_payload = deepcopy(payload)
        corrupted_payload["items"][0]["account_name"] = "Different account"
        corrupted_snapshot = ToolResultSnapshot.capture(
            interaction_id="run-query",
            user_id="user-query",
            session_id="session-query",
            run_id="run-query",
            call_id="call-query",
            tool_name="ledger_transactions_query",
            arguments=snapshot.canonical_arguments,
            payload=corrupted_payload,
            ledger_id="ledger-test",
        )
        rejected = verify_answer_snapshot(
            answer,
            interaction_id="run-query",
            source_snapshots=(corrupted_snapshot,),
        )
        assert rejected.status == "failed"
        assert "SOURCE_VALUE_MISMATCH" in {
            check.code for check in rejected.evidence[0].checks
        }


@pytest.mark.asyncio
async def test_transaction_match_count_replays_from_complete_record_frontier() -> None:
    service = LedgerReadService(
        transaction_repo=_TransactionRepository(
            [
                _transaction(
                    transaction_id,
                    transaction_date=date(2026, 7, day),
                    description=f"Lydia item {transaction_id}",
                    amount="10.00",
                    category_id="cat-social",
                    category_name="社交",
                )
                for transaction_id, day in (("one", 1), ("two", 2), ("three", 3))
            ]
        ),
        account_repo=_AccountRepository(),
        today_provider=lambda: date(2026, 7, 25),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    payload = await service.query_transactions(
        as_of=date(2026, 7, 25),
        text_query="Lydia",
        limit=2,
    )

    assert payload["match_frontier"]["record_keys"] == ["three", "two", "one"]
    attached = _attach_evidence("ledger_transactions_query", payload)
    count_draft = next(
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in attached["evidence"]
        if item["locator"] == "matched_count"
    )
    run = AttributionRun.open(run_id="run-count", session_id="session-count")
    handle = run.ingest_tool_result(
        call_id="call-count",
        tool_name="ledger_transactions_query",
        drafts=(count_draft,),
    )[0]
    authored_value_1 = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"共找到 {authored_value_1} 笔。",
        evidence=run.freeze(),
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id="run-count",
        user_id="user-count",
        session_id="session-count",
        run_id="run-count",
        call_id="call-count",
        tool_name="ledger_transactions_query",
        arguments={"as_of": "2026-07-25", "text_query": "Lydia", "limit": 2},
        payload=payload,
        ledger_id="ledger-test",
    )

    verified = verify_answer_snapshot(
        answer,
        interaction_id="run-count",
        source_snapshots=(snapshot,),
    )

    assert verified.status == "passed", verified.model_dump(mode="json")
    assert "COUNT_SOURCE_RECOMPUTED" in {
        check.code for check in verified.evidence[0].checks
    }

    revision_draft = count_draft.model_copy(
        update={
            "metadata": {
                **count_draft.metadata,
                "source_revision": "b" * 64,
            }
        }
    )
    revision_run = AttributionRun.open(
        run_id="run-count-revision",
        session_id="session-count-revision",
    )
    revision_handle = revision_run.ingest_tool_result(
        call_id="call-count-revision",
        tool_name="ledger_transactions_query",
        drafts=(revision_draft,),
    )[0]
    authored_value_2 = value_anchor(
        revision_handle.alias, revision_handle.display_value
    )
    revision_answer = AnswerAttributor.compile(
        raw_markdown=f"共找到 {authored_value_2} 笔。",
        evidence=revision_run.freeze(),
    )
    revision_snapshot = ToolResultSnapshot.capture(
        interaction_id="run-count-revision",
        user_id="user-count",
        session_id="session-count-revision",
        run_id="run-count-revision",
        call_id="call-count-revision",
        tool_name="ledger_transactions_query",
        arguments={"as_of": "2026-07-25", "text_query": "Lydia", "limit": 2},
        payload=payload,
        ledger_id="ledger-test",
    )

    revision_rejected = verify_answer_snapshot(
        revision_answer,
        interaction_id="run-count-revision",
        source_snapshots=(revision_snapshot,),
    )

    assert revision_rejected.status == "failed"
    assert "COUNT_SOURCE_REVISION_MISMATCH" in {
        check.code for check in revision_rejected.evidence[0].checks
    }

    corrupted_payload = deepcopy(payload)
    corrupted_payload["match_frontier"]["record_keys"].pop()
    corrupted_attached = _attach_evidence(
        "ledger_transactions_query",
        corrupted_payload,
    )
    corrupted_draft = next(
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in corrupted_attached["evidence"]
        if item["locator"] == "matched_count"
    )
    corrupted_run = AttributionRun.open(
        run_id="run-count-corrupt",
        session_id="session-count-corrupt",
    )
    corrupted_handle = corrupted_run.ingest_tool_result(
        call_id="call-count-corrupt",
        tool_name="ledger_transactions_query",
        drafts=(corrupted_draft,),
    )[0]
    authored_value_3 = value_anchor(
        corrupted_handle.alias, corrupted_handle.display_value
    )
    corrupted_answer = AnswerAttributor.compile(
        raw_markdown=f"共找到 {authored_value_3} 笔。",
        evidence=corrupted_run.freeze(),
    )
    corrupted_snapshot = ToolResultSnapshot.capture(
        interaction_id="run-count-corrupt",
        user_id="user-count",
        session_id="session-count-corrupt",
        run_id="run-count-corrupt",
        call_id="call-count-corrupt",
        tool_name="ledger_transactions_query",
        arguments={"as_of": "2026-07-25", "text_query": "Lydia", "limit": 2},
        payload=corrupted_payload,
        ledger_id="ledger-test",
    )

    rejected = verify_answer_snapshot(
        corrupted_answer,
        interaction_id="run-count-corrupt",
        source_snapshots=(corrupted_snapshot,),
    )

    assert rejected.status == "failed"
    assert "COUNT_SOURCE_MISMATCH" in {
        check.code for check in rejected.evidence[0].checks
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("include_account_name", [True, False])
async def test_transaction_model_view_keeps_refs_beside_row_identity(
    include_account_name: bool,
) -> None:
    service = LedgerReadService(
        transaction_repo=_TransactionRepository(
            [
                _transaction(
                    "transport",
                    transaction_date=date(2026, 7, 9),
                    description="Uber打车送Lydia",
                    amount="275.63",
                    category_id="cat-transport",
                    category_name="交通",
                    subscription_id="sub-transport",
                    subscription_name="Transport plan",
                ),
                _transaction(
                    "dining",
                    transaction_date=date(2026, 7, 9),
                    description="Lydia Brunch",
                    amount="118.00",
                    category_id="cat-dining",
                    category_name="餐饮",
                ),
            ]
        ),
        account_repo=_AccountRepository(),
        today_provider=lambda: date(2026, 7, 25),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    payload = await service.query_transactions(
        as_of=date(2026, 7, 25),
        start_date=date(2026, 2, 1),
        text_query="Lydia",
        transaction_types=["expense"],
    )
    if not include_account_name:
        for item in payload["items"]:
            item.pop("account_name")
    attached = _attach_evidence("ledger_transactions_query", payload)
    drafts = tuple(
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in attached["evidence"]
    )
    run = AttributionRun.open(run_id="run-model", session_id="session-model")
    handles = run.ingest_tool_result(
        call_id="call-model",
        tool_name="ledger_transactions_query",
        drafts=drafts,
    )
    snapshot = run.freeze()
    evidence_by_id = {item.evidence_id: item for item in snapshot.evidence}
    refs = {
        handle.evidence_id: f"v{position}"
        for position, handle in enumerate(snapshot.handles, start=1)
    }
    record_index = EvidenceRecordIndex.from_snapshot(snapshot)
    materialized = {
        **attached,
        "evidence": [
            {
                **MaterializedToolEvidence(
                    model_ref=refs[handle.evidence_id],
                    handle=handle,
                    item=evidence_by_id[handle.evidence_id],
                ).model_dump(mode="json"),
            }
            for handle in handles
        ],
    }

    captured_before = deepcopy(materialized)
    projected = project_transactions_query_for_model(materialized)
    assert materialized == captured_before

    summary = project_transactions_query_for_model(
        {**materialized, "include_items": False}
    )
    assert "items" not in summary
    assert summary["matched_count"] == projected["matched_count"]
    assert summary["period_totals"] == projected["period_totals"]
    assert summary["pagination"] == projected["pagination"]
    assert materialized == captured_before

    projected_by_id = {item["transaction_id"]: item for item in projected["items"]}
    assert set(projected_by_id) == {"transport", "dining"}
    assert projected_by_id["transport"]["subscription_id"] == "sub-transport"
    assert projected_by_id["transport"]["subscription_name"] == "Transport plan"
    assert projected_by_id["dining"]["subscription_id"] is None
    for item in projected_by_id.values():
        if include_account_name:
            account = item["account_name"]
            assert account["value_marker"] == value_anchor(account["ref"], "HSBC")
            assert account["citation_marker"] == f"[cite:{account['ref']}]"
            assert account["ref"] in refs.values()
        else:
            assert item["account_name"] is None
    fields = projected_by_id["transport"]["record"]["fields"]
    assert [
        {
            "field_id": field["field_id"],
            "label": field["label"],
            "content": field["value_marker"],
        }
        for field in fields
    ] == [
        {
            "field_id": "transaction_date",
            "label": "Date",
            "content": value_anchor(fields[0]["ref"], "2026-07-09"),
        },
        {
            "field_id": "description",
            "label": "Description",
            "content": value_anchor(fields[1]["ref"], "Uber打车送Lydia"),
        },
        {
            "field_id": "amount",
            "label": "Amount",
            "content": value_anchor(fields[2]["ref"], "275.63 HKD"),
        },
    ]
    assert all(field["ref"].startswith("v") for field in fields)
    assert fields[2]["value_marker"] == value_anchor(fields[2]["ref"], "275.63 HKD")
    assert "formula_ref" not in fields[2]
    assert "ledger_id" not in fields[2]
    assert "entity_scope" not in fields[2]
    assert "exclude_from_ei" not in fields[2]
    assert "citation_marker" not in fields[2]
    assert fields[1]["citation_marker"] == f"[cite:{fields[1]['ref']}]"
    assert "amount" not in projected_by_id["transport"]
    assert "description" not in projected_by_id["transport"]
    assert "transaction_date" not in projected_by_id["transport"]
    assert projected["matched_count"]["ref"].startswith("v")
    assert projected["matched_count"]["value_marker"] == value_anchor(
        projected["matched_count"]["ref"], "2"
    )
    assert re.search(r"\be_[a-f0-9]{20}\b", json.dumps(projected)) is None
    assert '"amount": "275.63"' not in json.dumps(projected)
    catalog = format_evidence_catalog(snapshot)
    assert "- producer_record" in catalog
    assert f"Date: {fields[0]['value_marker']}" in catalog
    assert f"Description: {fields[1]['value_marker']}" in catalog
    for evidence_id in record_index.grouped_evidence_ids:
        assert refs[evidence_id] in catalog

    model_draft = (
        "| 日期 | 描述 | 金额 |\n"
        "| --- | --- | --- |\n"
        f"{_projected_transaction_row(projected_by_id['transport'])}\n"
        f"{_projected_transaction_row(projected_by_id['dining'])}"
    )
    authored = EvidenceAuthoringResolver.from_snapshot(snapshot).normalize_draft(
        model_draft
    )
    assert "](value:e_" in authored.markdown
    assert authored.issues == ()
    answer = AnswerAttributor.compile(
        raw_markdown=authored.markdown,
        evidence=snapshot,
    )
    bound_ids = {
        binding.evidence_id
        for edge in answer.attribution.edges
        for binding in edge.bindings
    }
    assert record_index.grouped_evidence_ids <= bound_ids
    assert "BARE_QUANTITY" not in {issue.code for issue in answer.attribution.issues}


def test_transaction_query_projection_keeps_only_ref_owned_quantities() -> None:
    projected = project_transactions_query_for_model(
        {
            "tool_name": "ledger_transactions_query",
            "matched_count": 4,
            "distinct_transaction_dates": ["2026-07-07"],
            "distinct_transaction_date_count": 1,
            "returned_count": 4,
            "query_scope": {"text_query": "Lydia", "cursor_offset": 0},
            "items": [
                {
                    "transaction_id": "tx-lydia",
                    "exclude_from_ei": False,
                    "exclude_from_budget": False,
                    "journal_entry_id": "journal-tx-lydia",
                    "entry_kind": "expense",
                    "description": "Lydia Brunch",
                    "transaction_date": "2026-07-07",
                    "amount": 118.0,
                    "currency": "HKD",
                    "reporting_amount": {"amount": "118.00", "currency": "HKD"},
                }
            ],
            "evidence": [
                {
                    "model_ref": "v1",
                    "handle": {
                        "alias": "e_count",
                        "display_value": "4",
                    },
                    "item": {
                        "display_value": "4",
                        "locator": "matched_count",
                        "quantity": {"dimension": "count"},
                    },
                },
                {
                    "model_ref": "v2",
                    "handle": {
                        "alias": "e_amount",
                        "display_value": "HKD 118.00",
                    },
                    "item": {
                        "display_value": "HKD 118.00",
                        "locator": "items.0.amount",
                        "quantity": {"dimension": "currency"},
                    },
                },
                {
                    "model_ref": "v3",
                    "handle": {
                        "alias": "e_activity_days",
                        "display_value": "1",
                    },
                    "item": {
                        "display_value": "1",
                        "locator": "distinct_transaction_date_count",
                        "quantity": {"dimension": "count"},
                    },
                },
                {
                    "model_ref": "v4",
                    "handle": {
                        "alias": "e_description",
                        "display_value": "Lydia Brunch",
                    },
                    "item": {
                        "display_value": "Lydia Brunch",
                        "locator": "items.0.description",
                        "literal": {"datatype": "string"},
                    },
                },
                {
                    "model_ref": "v5",
                    "handle": {
                        "alias": "e_date",
                        "display_value": "2026-07-07",
                    },
                    "item": {
                        "display_value": "2026-07-07",
                        "locator": "items.0.transaction_date",
                        "literal": {"datatype": "date"},
                    },
                },
                {
                    "model_ref": "v6",
                    "handle": {
                        "alias": "e_activity_date",
                        "display_value": "2026-07-07",
                    },
                    "item": {
                        "display_value": "2026-07-07",
                        "locator": "distinct_transaction_dates.0",
                        "literal": {"datatype": "date"},
                    },
                },
            ],
        }
    )

    assert projected["matched_count"] == {
        "ref": "v1",
        "dimension": "count",
        "value_marker": value_anchor("v1", "4"),
    }
    assert projected["pagination"]["continuation_tool"] == ("ledger_transactions_query")
    assert projected["items"][0]["amount"] == {
        "ref": "v2",
        "dimension": "currency",
        "value_marker": value_anchor("v2", "HKD 118.00"),
    }
    assert projected["activity_dates"]["count"] == {
        "ref": "v3",
        "dimension": "count",
        "value_marker": value_anchor("v3", "1"),
    }
    assert projected["activity_dates"]["dates"] == [
        {
            "ref": "v6",
            "value_marker": value_anchor("v6", "2026-07-07"),
            "datatype": "date",
            "citation_marker": "[cite:v6]",
        }
    ]
    assert projected["items"][0]["description"] == {
        "ref": "v4",
        "value_marker": value_anchor("v4", "Lydia Brunch"),
        "datatype": "string",
        "citation_marker": "[cite:v4]",
    }
    assert projected["items"][0]["transaction_date"] == {
        "ref": "v5",
        "value_marker": value_anchor("v5", "2026-07-07"),
        "datatype": "date",
        "citation_marker": "[cite:v5]",
    }
    assert projected["items"][0]["journal_entry_id"] == "journal-tx-lydia"
    assert projected["items"][0]["entry_kind"] == "expense"
    assert "returned_count" not in projected


@pytest.mark.asyncio
async def test_transaction_query_binds_multiple_unique_amounts_and_date_total() -> None:
    service = LedgerReadService(
        transaction_repo=_TransactionRepository(
            [
                _transaction(
                    "gokan",
                    transaction_date=date(2026, 7, 5),
                    description="Kiona Gokan 喝酒",
                    amount="750.00",
                    category_id="cat-social",
                    category_name="社交",
                ),
                _transaction(
                    "birdie",
                    transaction_date=date(2026, 7, 5),
                    description="Kiona Birdie 晚餐",
                    amount="1000.00",
                    category_id="cat-dining",
                    category_name="餐饮",
                ),
            ]
        ),
        account_repo=_AccountRepository(),
        today_provider=lambda: date(2026, 7, 30),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    payload = await service.query_transactions(
        as_of=date(2026, 7, 30),
        text_query="Kiona",
    )
    attached = _attach_evidence("ledger_transactions_query", payload)
    drafts = tuple(
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in attached["evidence"]
    )
    run = AttributionRun.open(
        run_id="run-kiona-combined-row",
        session_id="session-kiona-combined-row",
    )
    handles = run.ingest_tool_result(
        call_id="call-kiona",
        tool_name="ledger_transactions_query",
        drafts=drafts,
    )
    snapshot = run.freeze()
    evidence_by_id = {item.evidence_id: item for item in snapshot.evidence}
    refs = {
        evidence_by_id[handle.evidence_id].locator: f"v{position}"
        for position, handle in enumerate(handles, start=1)
    }
    materialized = {
        **attached,
        "evidence": [
            {
                **MaterializedToolEvidence(
                    model_ref=f"v{position}",
                    handle=handle,
                    item=evidence_by_id[handle.evidence_id],
                ).model_dump(mode="json"),
            }
            for position, handle in enumerate(handles, start=1)
        ],
    }
    projected = project_transactions_query_for_model(materialized)

    assert projected["date_totals"][0]["amount"]["value_marker"] == value_anchor(
        refs["returned_date_totals.0.amount"], "1,750.00 HKD"
    )

    projected_by_id = {item["transaction_id"]: item for item in projected["items"]}
    model_draft = (
        "| 日期 | 活动 | 金额 |\n"
        "| --- | --- | --- |\n"
        f"{_projected_transaction_row(projected_by_id['gokan'])}\n"
        f"{_projected_transaction_row(projected_by_id['birdie'])}"
    )
    authored = EvidenceAuthoringResolver.from_snapshot(snapshot).normalize_draft(
        model_draft
    )
    assert "](value:e_" in authored.markdown
    assert authored.issues == ()
    answer = AnswerAttributor.compile(
        raw_markdown=authored.markdown,
        evidence=snapshot,
    )

    assert not [
        issue for issue in answer.attribution.issues if issue.code == "BARE_QUANTITY"
    ]


@pytest.mark.asyncio
async def test_last_query_page_totals_stay_incomplete() -> None:
    rows = [
        _transaction(
            f"tx-{index}",
            transaction_date=date(2026, 7, 9),
            description="same day, different page",
            amount=amount,
            category_id="dining",
            category_name="Dining",
        )
        for index, amount in enumerate(("10.00", "20.00", "30.00"))
    ]
    service = LedgerReadService(
        transaction_repo=_TransactionRepository(rows),
        account_repo=_AccountRepository(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    arguments = {"as_of": date(2026, 7, 25), "limit": 2}
    first = await service.query_transactions(**arguments)
    last = await service.query_transactions(**arguments, cursor=first["next_cursor"])
    whole = await service.query_transactions(**{**arguments, "limit": 100})

    assert last["has_more"] is False
    assert last["returned_count"] == 1
    assert last["matched_count"] == 3
    for payload, complete in ((first, False), (last, False), (whole, True)):
        attached = _attach_evidence("ledger_transactions_query", payload)
        run = AttributionRun.open(run_id="page-count", session_id="page-count")
        handles = run.ingest_tool_result(
            call_id="page-query",
            tool_name="ledger_transactions_query",
            drafts=tuple(
                EvidenceDraft.model_validate_json(json.dumps(item))
                for item in attached["evidence"]
            ),
        )
        snapshot = run.freeze()
        by_id = {item.evidence_id: item for item in snapshot.evidence}
        materialized = {
            **attached,
            "evidence": [
                MaterializedToolEvidence(
                    model_ref=f"v{index}", handle=handle, item=by_id[handle.evidence_id]
                ).model_dump(mode="json")
                for index, handle in enumerate(handles, start=1)
            ],
        }
        projected = project_transactions_query_for_model(materialized)
        expected = "complete_match_set" if complete else "returned_page_only"
        assert {item["completeness"] for item in projected["period_totals"]} == {
            expected
        }
        assert {item["completeness"] for item in projected["date_totals"]} == {expected}
        assert (
            projected["pagination"]["cursor_offset"]
            == payload["query_scope"]["cursor_offset"]
        )
        returned = projected["pagination"]["returned_count"]
        assert returned["value_marker"] == value_anchor(
            returned["ref"], str(payload["returned_count"])
        )
        page_count = next(
            item for item in snapshot.evidence if item.locator == "returned_count"
        )
        assert page_count.quantity.dimension == "count"
        assert (
            page_count.quantity.semantic_key.metric_id == "transaction_returned_count"
        )
        assert page_count.metadata["completeness"] == "returned_page_only"
        authored = EvidenceAuthoringResolver.from_snapshot(snapshot).normalize_draft(
            "Returned " + returned["value_marker"] + " transactions."
        )
        answer = AnswerAttributor.compile(
            raw_markdown=authored.markdown, evidence=snapshot
        )
        source = ToolResultSnapshot.capture(
            interaction_id="page-count",
            user_id="user",
            session_id="page-count",
            run_id="page-count",
            call_id="page-query",
            tool_name="ledger_transactions_query",
            arguments={"as_of": "2026-07-25"},
            payload=payload,
            ledger_id="ledger-test",
        )
        verified = verify_answer_snapshot(
            answer, interaction_id="page-count", source_snapshots=(source,)
        )
        assert verified.status == "passed", verified
        assert "SOURCE_QUANTITY_RECOMPUTED" in {
            check.code for result in verified.evidence for check in result.checks
        }
        aggregate_evidence = [
            item
            for item in attached["evidence"]
            if item["locator"].startswith(
                ("returned_period_totals.", "returned_date_totals.")
            )
        ]
        assert aggregate_evidence
        assert all(
            item["metadata"]["match_set_complete"] is complete
            and "returned_page_complete" not in item["metadata"]
            for item in aggregate_evidence
        )
    assert sum(
        Decimal(page["returned_period_totals"][0]["amount"]) for page in (first, last)
    ) == Decimal(whole["returned_period_totals"][0]["amount"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("filters", "expected_ids"),
    [
        ({}, {"neither", "ei", "budget", "both"}),
        ({"exclude_from_ei": False}, {"neither", "budget"}),
        ({"exclude_from_ei": True}, {"ei", "both"}),
        ({"exclude_from_budget": False}, {"neither", "ei"}),
        ({"exclude_from_budget": True}, {"budget", "both"}),
        (
            {"exclude_from_ei": False, "exclude_from_budget": False},
            {"neither"},
        ),
    ],
)
async def test_query_exclusion_filters_preserve_exact_record_flags_and_scope(
    filters: dict[str, bool], expected_ids: set[str]
) -> None:
    rows = [
        replace(
            _transaction(
                key,
                transaction_date=date(2026, 7, 9),
                description="Installment payment",
                amount="100.00",
                category_id="shopping",
                category_name="Shopping",
            ),
            entry_kind="installment_charge",
            exclude_from_ei=ei,
            exclude_from_budget=budget,
        )
        for key, ei, budget in (
            ("neither", False, False),
            ("ei", True, False),
            ("budget", False, True),
            ("both", True, True),
        )
    ]
    service = LedgerReadService(
        transaction_repo=_TransactionRepository(rows),
        account_repo=_AccountRepository(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    payload = await service.query_transactions(as_of=date(2026, 7, 25), **filters)
    assert {item["transaction_id"] for item in payload["items"]} == expected_ids
    assert payload["matched_count"] == len(expected_ids)
    assert Decimal(payload["returned_period_totals"][0]["amount"]) == 100 * len(
        expected_ids
    )
    attached = _attach_evidence("ledger_transactions_query", payload)
    projected = project_transactions_query_for_model(attached)
    by_id = {row.id: row for row in rows}
    for field in ("exclude_from_ei", "exclude_from_budget"):
        assert payload["query_scope"][field] is filters.get(field)
        assert projected["filters"][field] is filters.get(field)
        for item in projected["items"]:
            assert item[field] is getattr(by_id[item["transaction_id"]], field)
        for evidence in attached["evidence"]:
            if evidence["locator"].endswith(".amount") and evidence[
                "locator"
            ].startswith("items."):
                source = payload["items"][int(evidence["locator"].split(".")[1])]
                assert evidence["metadata"]["raw_fields"][field] is source[field]
                assert evidence["metadata"][field] is source[field]


@pytest.mark.asyncio
async def test_query_cursor_binds_exclusion_policy_and_source_record_flags() -> None:
    row = _transaction(
        "first",
        transaction_date=date(2026, 7, 9),
        description="Included",
        amount="100.00",
        category_id="shopping",
        category_name="Shopping",
    )
    repository = _TransactionRepository([row, replace(row, id="second")])
    service = LedgerReadService(
        transaction_repo=repository,
        account_repo=_AccountRepository(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    arguments = {"as_of": date(2026, 7, 25), "limit": 1}
    first_page = await service.query_transactions(**arguments)
    for field in ("exclude_from_ei", "exclude_from_budget"):
        with pytest.raises(ValueError, match="cursor does not belong"):
            await service.query_transactions(
                **arguments, **{field: False}, cursor=first_page["next_cursor"]
            )
    revision = first_page["source_revision"]
    repository.rows[0] = replace(row, exclude_from_ei=True)
    assert transaction_source_revision(repository.rows) != revision
    with pytest.raises(ValueError, match="source snapshot changed"):
        await service.query_transactions(**arguments, cursor=first_page["next_cursor"])


@pytest.mark.asyncio
async def test_currency_exclusion_covers_unenumerated_currencies_and_keeps_paging():
    currencies = ["HKD", "EUR", "BRL", "CHF", "BRL"]
    rows = [
        replace(
            _transaction(
                f"tx-{index}",
                transaction_date=date(2026, 7, 9),
                description="Same kind of purchase",
                amount="100",
                category_id="shopping",
                category_name="Shopping",
            ),
            currency=currency,
        )
        for index, currency in enumerate(currencies)
    ]
    service = LedgerReadService(
        transaction_repo=_TransactionRepository(rows),
        account_repo=_AccountRepository(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    arguments = {
        "as_of": date(2026, 7, 25),
        "currencies_exclude": ["hkd"],
        "limit": 2,
    }
    first = await service.query_transactions(**arguments)
    last = await service.query_transactions(**arguments, cursor=first["next_cursor"])
    assert first["matched_count"] == last["matched_count"] == 4
    assert first["returned_count"] == last["returned_count"] == 2
    assert last["has_more"] is False
    assert {
        row["transaction_id"] for page in (first, last) for row in page["items"]
    } == {"tx-1", "tx-2", "tx-3", "tx-4"}
    for page in (first, last):
        assert page["query_scope"]["currencies_exclude"] == ["HKD"]
        assert page["query_scope"]["currencies_any"] == []
        attached = _attach_evidence("ledger_transactions_query", page)
        projected = project_transactions_query_for_model(attached)
        assert projected["filters"]["currencies_exclude"] == ["HKD"]
        assert {r["completeness"] for r in projected["period_totals"]} == {
            "returned_page_only"
        }
    with pytest.raises(ValueError, match="cursor does not belong"):
        await service.query_transactions(
            **{**arguments, "currencies_exclude": ["HKD", "JPY"]},
            cursor=first["next_cursor"],
        )
    selected = await service.query_transactions(
        as_of=date(2026, 7, 25),
        currencies_any=["EUR", "BRL"],
        currencies_exclude=["EUR"],
    )
    assert {item["currency"] for item in selected["items"]} == {"BRL"}
    empty = await service.query_transactions(
        as_of=date(2026, 7, 25),
        currencies_any=["HKD"],
        currencies_exclude=["HKD"],
    )
    assert empty["matched_count"] == 0
    assert empty["items"] == []


@pytest.mark.asyncio
async def test_original_currency_query_skips_account_summaries_and_reporting():
    class UnusedAccounts:
        async def list_accounts(self, *_args, **_kwargs):
            raise AssertionError(
                "transaction details must not read balances or card summaries"
            )

    repository = _TransactionRepository(
        [
            replace(
                _transaction(
                    "original",
                    transaction_date=date(2026, 7, 5),
                    description="原币记录",
                    amount="100",
                    category_id="app",
                    category_name="App",
                ),
                currency="CNY",
            ),
        ]
    )
    service = LedgerReadService(
        transaction_repo=repository,
        account_repo=UnusedAccounts(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    payload = await service.query_transactions(as_of=date(2026, 7, 31))
    assert repository.query_calls[0].include_reporting_amount is False
    assert payload["items"][0]["reporting_amount"] is None
    assert payload["returned_period_totals"][0]["reporting_amount"] is None
    assert payload["items"][0]["card_last4"] == "1234"
    attached = _attach_evidence("ledger_transactions_query", payload)
    assert not any(
        "reporting_amount" in entry["locator"] for entry in attached["evidence"]
    )
    assert payload["returned_period_totals"][0]["amount"] == "100"


@pytest.mark.asyncio
async def test_reporting_totals_reuse_each_transaction_fx_and_prove_the_sum():
    class FxRepository(_TransactionRepository):
        async def query_transactions(self, request):
            page = await super().query_transactions(request)
            amounts = {"cny-a": Decimal("110"), "cny-b": Decimal("240")}
            return replace(
                page,
                reporting_amounts=tuple(
                    amounts.get(row.id, row.amount) for row in page.rows
                ),
            )

    rows = [
        replace(
            _transaction(
                name,
                transaction_date=day,
                description=name,
                amount=amount,
                category_id="app",
                category_name="App",
            ),
            currency=currency,
        )
        for name, day, amount, currency in [
            ("cny-a", date(2026, 7, 5), "100", "CNY"),
            ("cny-b", date(2026, 7, 12), "200", "CNY"),
            ("hkd", date(2026, 7, 12), "80", "HKD"),
        ]
    ]
    service = LedgerReadService(
        transaction_repo=FxRepository(rows),
        account_repo=_AccountRepository(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    payload = await service.query_transactions(
        as_of=date(2026, 7, 31), include_reporting_amount=True
    )
    total = payload["returned_period_totals"][0]
    assert (total["currency"], total["amount"], total["reporting_amount"]) == (
        "CNY",
        "300",
        {"amount": "350", "currency": "HKD"},
    )
    attached = _attach_evidence("ledger_transactions_query", payload)
    run = AttributionRun.open(run_id="fx-totals", session_id="fx-totals")
    handles = run.ingest_tool_result(
        call_id="fx-read",
        tool_name="ledger_transactions_query",
        drafts=tuple(
            EvidenceDraft.model_validate_json(json.dumps(e))
            for e in attached["evidence"]
        ),
    )
    snapshot = run.freeze()
    selected = next(
        e
        for e in snapshot.evidence
        if e.locator == "returned_period_totals.0.reporting_amount.amount"
    )
    handle = next(h for h in handles if h.evidence_id == selected.evidence_id)
    formula = next(
        f for f in snapshot.formulas if f.output_evidence_id == selected.evidence_id
    )
    sources = {e.evidence_id: e for e in snapshot.evidence}
    assert {sources[i].quantity.decimal_value for i in formula.input_evidence_ids} == {
        Decimal(110),
        Decimal(240),
    }
    anchor = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"人民币交易的港币合计为 {anchor}。",
        evidence=snapshot,
    )
    source = ToolResultSnapshot.capture(
        interaction_id="fx-totals",
        user_id="user",
        session_id="fx-totals",
        run_id="fx-totals",
        call_id="fx-read",
        tool_name="ledger_transactions_query",
        arguments={"as_of": "2026-07-31"},
        payload=payload,
        ledger_id="ledger-test",
    )
    verified = verify_answer_snapshot(
        answer, interaction_id="fx-totals", source_snapshots=(source,)
    )
    assert verified.status == "passed", verified
    broken = deepcopy(payload)
    broken["returned_period_totals"][0]["reporting_amount"]["amount"] = "330"
    with pytest.raises(ValueError, match="totals mismatch"):
        validate_ledger_transaction_query_result(broken)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["charge", "fee", "adjustment", None])
async def test_installment_metadata_survives_query_evidence_and_suggestion_facts(kind):
    from vestry.application.services.suggestion_facts import research_facts

    base = _transaction(
        "kyoto-payment",
        transaction_date=date(2026, 8, 16),
        description="Kyoto/2026",
        amount="1148.06",
        category_id="travel",
        category_name="Travel",
    )
    transaction = replace(
        base,
        entry_kind="installment_charge" if kind else "expense",
        installment_kind=kind,
        installment_plan_id="plan-kyoto" if kind else None,
        installment_source_plan_ids=[] if kind else ["plan-kyoto"],
        installment_payment_number=4 if kind in {"charge", "fee"} else None,
        installment_payments_total=12 if kind in {"charge", "fee"} else None,
    )
    expected = {
        "installment_kind": kind,
        "installment_plan_id": transaction.installment_plan_id,
        "installment_source_plan_ids": transaction.installment_source_plan_ids,
        "installment_payment_number": transaction.installment_payment_number,
        "installment_payments_total": transaction.installment_payments_total,
    }
    service = LedgerReadService(
        transaction_repo=_TransactionRepository([transaction]),
        account_repo=_AccountRepository(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    payload = await service.query_transactions(as_of=date(2026, 10, 10))
    for key, value in expected.items():
        assert payload["items"][0][key] == value
    validate_ledger_transaction_query_result(payload)
    attached = _attach_evidence("ledger_transactions_query", payload)
    run = AttributionRun.open(run_id="installment-test", session_id="installment-test")
    handles = run.ingest_tool_result(
        call_id="query-installment",
        tool_name="ledger_transactions_query",
        drafts=tuple(
            EvidenceDraft.model_validate_json(json.dumps(item))
            for item in attached["evidence"]
        ),
    )
    snapshot = run.freeze()
    evidence_by_id = {item.evidence_id: item for item in snapshot.evidence}
    materialized = {
        **attached,
        "evidence": [
            MaterializedToolEvidence(
                model_ref=f"v{index}",
                handle=handle,
                item=evidence_by_id[handle.evidence_id],
            ).model_dump(mode="json")
            for index, handle in enumerate(handles, start=1)
        ],
    }
    projected = project_transactions_query_for_model(materialized)
    count_fields = {"installment_payment_number", "installment_payments_total"}
    count_markers = []
    for key, value in expected.items():
        cell = projected["items"][0][key]
        if key in count_fields and value is not None:
            assert cell["value_marker"] == value_anchor(cell["ref"], str(value))
            count_markers.append(cell["value_marker"])
            item = next(e for e in snapshot.evidence if e.locator == f"items.0.{key}")
            assert item.quantity.dimension == "count"
            assert item.quantity.semantic_key.entity_id == "installment:plan-kyoto"
            assert item.metadata["raw_fields_binding"] == "source_record"
            assert item.metadata["source_record_key"] == transaction.id
            assert "authoring_record" not in item.metadata
        else:
            assert cell == value
    if count_markers:
        authored = EvidenceAuthoringResolver.from_snapshot(snapshot).normalize_draft(
            "Payment " + " / ".join(count_markers)
        )
        answer = AnswerAttributor.compile(
            raw_markdown=authored.markdown, evidence=snapshot
        )
        source = ToolResultSnapshot.capture(
            interaction_id="installment-test",
            user_id="user",
            session_id="installment-test",
            run_id="installment-test",
            call_id="query-installment",
            tool_name="ledger_transactions_query",
            arguments={"as_of": "2026-10-10"},
            payload=payload,
            ledger_id="ledger-test",
        )
        verified = verify_answer_snapshot(
            answer, interaction_id="installment-test", source_snapshots=(source,)
        )
        assert verified.status == "passed", verified
        assert all(
            {
                "SOURCE_QUANTITY_RECOMPUTED",
                "SOURCE_RECORD_KEY_BOUND",
                "RAW_FIELDS_RECOMPUTED",
            }
            <= {check.code for check in result.checks}
            for result in verified.evidence
        )
    facts = research_facts(SimpleNamespace(attribution=snapshot))
    record = next(
        fact["record"]
        for fact in facts
        if fact.get("record", {}).get("transaction_id") == transaction.id
    )
    assert record["description"] == "Kyoto/2026"
    assert record["transaction_date"] == "2026-08-16"
    for key, value in expected.items():
        if value is None:
            assert key not in record
        else:
            assert record[key] == value
    if kind:
        assert transaction_source_revision(
            [transaction]
        ) != transaction_source_revision([base])
        # A correction to payment progress also invalidates the source revision.
        corrected = replace(transaction, installment_payment_number=5)
        assert transaction_source_revision([corrected]) != transaction_source_revision(
            [transaction]
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("returned_count", [0, None])
async def test_returned_page_count_zero_and_legacy_null_are_not_match_count(
    returned_count,
):
    service = LedgerReadService(
        transaction_repo=_TransactionRepository([]),
        account_repo=_AccountRepository(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    payload = await service.query_transactions(as_of=date(2026, 10, 10))
    payload["returned_count"] = returned_count
    attached = _attach_evidence("ledger_transactions_query", payload)
    fields = [e for e in attached["evidence"] if e["locator"] == "returned_count"]
    if returned_count is None:
        assert fields == []
        projected = project_transactions_query_for_model(attached)
        assert projected["pagination"]["returned_count"] is None
    else:
        assert len(fields) == 1
        draft = EvidenceDraft.model_validate_json(json.dumps(fields[0]))
        assert draft.quantity.decimal_value == Decimal("0")
        assert draft.quantity.dimension == "count"
        assert draft.quantity.semantic_key.metric_id == "transaction_returned_count"
        assert draft.metadata["completeness"] == "returned_page_only"
        assert "matched_count" not in draft.locator
        run = AttributionRun.open(run_id="empty-page", session_id="empty-page")
        (handle,) = run.ingest_tool_result(
            call_id="empty-query",
            tool_name="ledger_transactions_query",
            drafts=(draft,),
        )
        snapshot = run.freeze()
        materialized = {
            **attached,
            "evidence": [
                MaterializedToolEvidence(
                    model_ref="v1", handle=handle, item=snapshot.evidence[0]
                ).model_dump(mode="json")
            ],
        }
        projected = project_transactions_query_for_model(materialized)
        assert (
            projected["pagination"]["returned_count"]["value_marker"] == "[0](value:v1)"
        )
        answer = AnswerAttributor.compile(
            raw_markdown=f"Returned {value_anchor(handle.alias, '0')} transactions.",
            evidence=snapshot,
        )
        source = ToolResultSnapshot.capture(
            interaction_id="empty-page",
            user_id="user",
            session_id="empty-page",
            run_id="empty-page",
            call_id="empty-query",
            tool_name="ledger_transactions_query",
            arguments={"as_of": "2026-10-10"},
            payload=payload,
            ledger_id="ledger-test",
        )
        verified = verify_answer_snapshot(
            answer, interaction_id="empty-page", source_snapshots=(source,)
        )
        assert verified.status == "passed", verified


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "limit, expected_count", [(None, 2000), (2000, 2000), (1200, 1200)]
)
async def test_transaction_query_has_no_row_cap_and_preserves_each_source(
    limit, expected_count
):
    rows = [
        _transaction(
            f"tx-{index:04d}",
            transaction_date=date(2026, 10, 14),
            description=f"Batch {index:04d}",
            amount=str(index),
            category_id="dining",
            category_name="Dining",
        )
        for index in range(1, 2001)
    ]
    service = LedgerReadService(
        transaction_repo=_TransactionRepository(rows),
        account_repo=_AccountRepository(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    output = await service.query_transactions(
        as_of=date(2026, 10, 14),
        limit=limit,
        sort_by="description",
        sort_direction="asc",
        include_items=True,
    )
    assert output["returned_count"] == expected_count
    assert output["matched_count"] == 2000
    assert output["has_more"] is (expected_count < 2000)
    assert output["query_scope"]["limit"] == limit
    attached = _attach_evidence("ledger_transactions_query", output)
    amounts = [
        e
        for e in attached["evidence"]
        if re.fullmatch(r"items\.\d+\.amount", e["locator"])
    ]
    assert len(amounts) == expected_count
    for index, evidence in enumerate(amounts, 1):
        assert Decimal(evidence["quantity"]["decimal_value"]) == index
        assert evidence["metadata"]["source_record_key"] == f"tx-{index:04d}"
        assert evidence["metadata"]["journal_entry_id"] == f"journal-tx-{index:04d}"
