"""Posted charges preserve journal identity through native VQL aggregation."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.vql_database import relational_session
from tests.vql.test_domain_protocol import materialize
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.application.services.vql import build_catalog
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.ledger.transaction_query import (
    LedgerTransactionQueryPage,
    LedgerTransactionQueryParameters,
    select_transaction_query_page,
)
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.planner import compile_plan
from vestry.vql.results import result_observations


@pytest.mark.parametrize(
    "domain,view",
    [
        ("transaction", "default"),
        ("subscription", "charges"),
        ("installment", "charges"),
    ],
)
def test_fresh_catalog_amount_is_numeric_before_any_source_read(domain, view):
    prepared = compile_plan(
        Program.model_validate(
            {
                "queries": [
                    {
                        "name": "charges",
                        "domain": domain,
                        "view": view,
                        "parameters": {"as_of": "2026-10-15"},
                    },
                    {
                        "name": "fx",
                        "domain": "financial",
                        "view": "fx",
                        "parameters": {"as_of": "2026-10-15"},
                    },
                ],
                "views": [
                    {
                        "name": "totals",
                        "source": "charges",
                        "derive": [
                            {
                                "name": "hkd",
                                "op": "expression",
                                "expression": "convert_currency(amount, 'HKD', fx)",
                            }
                        ],
                        "aggregates": [{"name": "amount", "op": "sum", "field": "hkd"}],
                    }
                ],
            }
        ),
        build_catalog(None),
        {},
    )
    assert prepared.schemas["totals"]["amount"]["currency"] == "HKD"


def test_retired_lookup_tools_have_no_registry_entry_or_alias():
    from tests.test_tools_registry_golden import _build_registry

    registry = _build_registry()
    names = {tool.name for tool in registry.tool_defs}
    aliases = {alias for tool in registry.tool_defs for alias in tool.semantics.aliases}
    retired = {
        "subscription_search",
        "bookkeeping_suggest_defaults",
        "ledger_transactions_query",
        "ledger_accounts_read",
    }
    assert not retired & (names | aliases)
    catalog = build_catalog(None)
    assert (
        catalog.resolve("transaction", "defaults").producer
        == catalog.resolve("transaction", "matching_history").producer
    )
    assert catalog.resolve("subscription").keys == ("id",)


class ChargeRepository:
    def __init__(self):
        self.requests = []
        self.rows = [
            Transaction(
                id=f"tx-{i}",
                journal_entry_id=f"journal-{i}",
                entry_kind=kind,
                amount=Decimal("19.00"),
                currency="HKD",
                transaction_type=TransactionType.EXPENSE,
                date=date(2026, 10, 1),
                description="Same label",
                category_id="same-category",
                category_name="App subscription",
            )
            for i, kind in enumerate(
                (
                    "expense",
                    "subscription_charge",
                    "installment_charge",
                    "subscription_charge",
                )
            )
        ]

    async def resolved_ledger_id(self):
        return "isolated-ledger"

    async def query_transactions(self, request, *, selection=None):
        assert selection is None
        self.requests.append(request)
        selection = select_transaction_query_page(self.rows, request)
        rows = {row.id: row for row in self.rows}
        return LedgerTransactionQueryPage(
            ledger_id="isolated-ledger",
            rows=tuple(rows[key] for key in selection.selected_record_keys),
            reporting_currency="HKD",
            reporting_amounts=(),
            record_keys=selection.record_keys,
            record_dates=selection.record_dates,
            source_revision=selection.source_revision,
            start_index=selection.start_index,
            next_record_id=selection.next_record_id,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "domain,total,count", [("subscription", "38.00", 2), ("installment", "19.00", 1)]
)
async def test_native_charge_total_has_exact_members_and_recomputable_source(
    domain, total, count
):
    repository = ChargeRepository()
    reader = LedgerReadService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        transaction_repo=repository,
    )

    async def read(args):
        return await reader.query_transactions(
            LedgerTransactionQueryParameters(
                as_of=args.as_of, entry_kinds_any=[f"{domain}_charge"]
            )
        )

    relation = replace(build_catalog(None).resolve(domain, "charges"), execute=read)
    engine = DomainQueryEngine(Catalog([relation]), session_scope=relational_session)
    bundle = await engine.execute(
        {
            "queries": [
                {
                    "name": "charges",
                    "domain": domain,
                    "view": "charges",
                    "parameters": {"as_of": "2026-10-15"},
                }
            ],
            "views": [
                {
                    "name": "total",
                    "source": "charges",
                    "derive": [
                        {
                            "name": "month",
                            "field": "transaction_date",
                            "unit": "month",
                            "op": "date_bucket",
                        }
                    ],
                    "group_by": ["month", "currency"],
                    "aggregates": [
                        {"name": "amount", "op": "sum", "field": "amount"},
                        {"name": "count", "op": "count"},
                    ],
                }
            ],
        }
    )
    assert repository.requests[0].entry_kinds_any == (f"{domain}_charge",)
    snapshot, model = materialize(bundle)
    result_cells = bundle["items"]["total"]["rows"][0]["cells"]
    amount = next(e for e in snapshot.evidence if e.locator == result_cells["amount"])
    assert amount.quantity.decimal_value == Decimal(total)
    month = next(e for e in snapshot.evidence if e.locator == result_cells["month"])
    assert month.literal.datatype == "date"
    assert month.literal.lexical_value == "2026-10-01"
    members = amount.metadata["scope_payload"]["selection"]["member_keys"]
    assert len(members) == count
    answer = AnswerAttributor.compile_results(
        references=(model["items"]["total"]["ref"],), evidence=snapshot
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=materialize_tool_evidence(
            "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
        ).payload,
    )
    verification = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert verification.status == "passed", verification.model_dump(mode="json")


@pytest.mark.asyncio
async def test_charge_scope_cannot_reuse_all_transactions_cursor():
    repository = ChargeRepository()
    reader = LedgerReadService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        transaction_repo=repository,
    )
    all_rows = await reader.query_transactions(
        LedgerTransactionQueryParameters(as_of=date(2026, 10, 15), limit=1)
    )
    with pytest.raises(ValueError, match="cursor"):
        await reader.query_transactions(
            LedgerTransactionQueryParameters(
                as_of=date(2026, 10, 15),
                limit=1,
                cursor=all_rows["next_cursor"],
                entry_kinds_any=["subscription_charge"],
            )
        )
    assert len(repository.requests) == 1
