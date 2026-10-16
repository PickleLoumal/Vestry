from __future__ import annotations

import asyncio
import json
import struct
from decimal import Decimal
from types import SimpleNamespace

import pytest

from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
from vestry.orchestrator.tools.ledger_execution_evidence import (
    extract_ledger_execution_evidence,
)


class Connection:
    def __init__(self, fail=False):
        self.calls = []
        self.committed = False
        self.closed = False
        self.fail = fail

    def transaction(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, kind, exc, tb):
        self.committed = kind is None

    async def execute(self, sql, *_params):
        self.calls.append(sql)
        if self.fail and sql == "write":
            raise ValueError("write failed")

    async def fetch(self, sql):
        self.calls.append(sql)
        return [
            {
                "transaction_id": str(i),
                "journal_entry_id": f"journal-{i}",
                "description": f"row {i}",
                "amount": Decimal(i),
                "currency": "HKD",
            }
            for i in range(1, 2001)
        ]

    async def prepare(self, sql):
        connection = self

        class Statement:
            def get_attributes(self):
                return [
                    SimpleNamespace(name=name, type=SimpleNamespace(name=kind))
                    for name, kind in {
                        "transaction_id": "text",
                        "journal_entry_id": "text",
                        "description": "text",
                        "amount": "numeric",
                        "currency": "text",
                    }.items()
                ]

            async def fetch(self):
                return await connection.fetch(sql)

        return Statement()

    async def close(self):
        self.closed = True


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", [False, True])
async def test_one_transaction_retains_all_rows_only_after_commit(monkeypatch, fail):
    connection = Connection(fail)

    async def connect(_dsn):
        return connection

    monkeypatch.setattr(
        "vestry.analysis_runtime.ledger_bridge.asyncpg.connect", connect
    )
    bridge = LedgerExecutionBridge({"VESTRY_LEDGER_DSN": "test"})
    # Exercise the actual request handler without requiring a network socket.
    reader = asyncio.StreamReader()
    request = json.dumps(
        {"statements": ["write", "returning"], "include_rows": True}
    ).encode()
    reader.feed_data(struct.pack("!Q", len(request)) + request)
    reader.feed_eof()

    class Writer:
        def __init__(self):
            self.data = b""

        def write(self, data):
            self.data += data

        async def drain(self):
            pass

        def close(self):
            pass

        async def wait_closed(self):
            pass

    writer = Writer()
    await bridge._handle(reader, writer)
    response = json.loads(writer.data[8:])
    assert connection.closed
    if fail:
        assert "error" in response
        assert not connection.committed
        assert bridge.results == []
        assert "returning" not in connection.calls
        return
    assert response["committed"] and connection.committed
    assert response["row_count"] == 2000
    assert response["totals"] == {"HKD": "2001000"}
    assert response["source_revision"] == bridge.results[0]["source_revision"]
    assert len(response["rows"]) == 2000
    assert connection.calls[1:] == ["write", "returning"]
    result = bridge.results[0]
    assert len(result["rows"]) == 2000
    assert result["totals"] == {"HKD": "2001000"}
    assert result["column_types"]["amount"] == "numeric"
    observations = extract_ledger_execution_evidence({"ledger_results": bridge.results})
    amounts = [
        item
        for item in observations
        if item.measure == "amount" and item.aggregation != "sum"
    ]
    assert len(amounts) == 2000
    for index, item in enumerate(amounts, 1):
        assert item.numeric_value == Decimal(index)
        assert item.metadata["source_record_key"] == str(index)
        assert item.metadata["journal_entry_id"] == f"journal-{index}"
        assert item.locator == f"ledger_results.0.rows.{index - 1}.amount"


@pytest.mark.asyncio
async def test_canonical_operations_return_mapping_ids_in_the_committed_receipt():
    async def operation(request):
        assert request["operation"] == "create_categories"
        return {
            "rows": [{"id": "parent", "name": "Shopping", "parent_id": None}],
            "ledger_state": {
                "ledger_id": "ledger",
                "captured_at": "2026-10-14T00:00:00Z",
                "category_count": 1,
            },
        }

    bridge = LedgerExecutionBridge({}, execute_operation=operation)
    reader = asyncio.StreamReader()
    request = json.dumps(
        {"operation": "create_categories", "include_rows": True}
    ).encode()
    reader.feed_data(struct.pack("!Q", len(request)) + request)
    reader.feed_eof()

    class Writer:
        data = b""

        def write(self, data):
            self.data += data

        async def drain(self):
            pass

        def close(self):
            pass

        async def wait_closed(self):
            pass

    writer = Writer()
    await bridge._handle(reader, writer)
    result = json.loads(writer.data[8:])
    assert result["operation"] == "create_categories"
    assert result["row_count"] == 1
    assert result["rows"][0]["id"] == "parent"
    assert bridge.results[0]["committed"] is True


@pytest.mark.asyncio
async def test_describe_client_reads_real_rpc_contract_without_financial_receipt(
    monkeypatch,
):
    from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    from vestry.analysis_runtime import ledger_client
    from vestry.application.services.ledger_execution import LedgerExecutionService
    from vestry.presentation.dependencies.providers import _ledger_execution_row_models

    def forbidden():
        raise AssertionError("Discovery must not open the database")

    monkeypatch.setattr(
        "vestry.application.services.ledger_execution.session_scope", forbidden
    )
    service = LedgerExecutionService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        row_models=_ledger_execution_row_models(),
    )
    bridge = LedgerExecutionBridge({}, execute_operation=service.execute)
    port = await bridge.start()
    monkeypatch.setenv("VESTRY_LEDGER_PORT", port)
    try:
        contract = await asyncio.to_thread(ledger_client.describe, "correct_balances")
        assert set(contract["operations"]) == {"correct_balances"}
        assert (
            "difference_amount"
            in contract["operations"]["correct_balances"]["properties"]
        )
        assert bridge.results == []
    finally:
        await bridge.close()


def test_sql_record_projection_preserves_literal_types_and_exact_field_identity():
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolEvidenceSpec
    from vestry.orchestrator.tool_evidence_runtime import attach_tool_evidence
    from vestry.orchestrator.tools.ledger_execution_evidence import (
        project_ledger_execution_results,
    )
    from vestry.runtime.loop.execution import _compile_answer_for_delivery

    payload = {
        "ledger_results": [
            {
                "source_revision": "revision",
                "row_count": 1,
                "include_rows": True,
                "column_types": {
                    "name": "text",
                    "next_charge_date": "date",
                    "remaining": "int4",
                    "active": "bool",
                    "notes": "text",
                },
                "rows": [
                    {
                        "name": "Service",
                        "amount": "100",
                        "currency": "HKD",
                        "next_charge_date": "2026-11-01",
                        "remaining": 12,
                        "active": True,
                        "account_name": "Card",
                        "notes": "first\nsecond",
                    }
                ],
            }
        ]
    }
    output = attach_tool_evidence(
        "analysis_exec",
        payload,
        ToolEvidenceSpec(
            extractors=(extract_ledger_execution_evidence,), requires_evidence=True
        ),
    )
    run = AttributionRun.open(run_id="r", session_id="s")
    from vestry.attribution.contracts import EvidenceDraft
    from vestry.attribution.references import ModelEvidenceReferenceIndex
    from vestry.attribution.tool_evidence import MaterializedToolEvidence

    run.ingest_tool_result(
        call_id="sql",
        tool_name="analysis_exec",
        drafts=tuple(
            EvidenceDraft.model_validate_json(json.dumps(d)) for d in output["evidence"]
        ),
    )
    snapshot = run.freeze()
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    output["evidence"] = [
        MaterializedToolEvidence(
            model_ref=refs.reference_for_evidence_id(item.evidence_id),
            handle=handle,
            item=item,
        ).model_dump(mode="json")
        for item, handle in zip(snapshot.evidence, snapshot.handles, strict=True)
    ]
    row = project_ledger_execution_results(output, max_bytes=8000)[0]["rows"][0]
    assert "value:v" in row["next_charge_date"]
    assert "value:v" in row["remaining"]
    assert row["notes"]["text"] == "first\nsecond"
    answer, _ = _compile_answer_for_delivery(
        draft=f"Service {row['amount']} on Card, next 2026-11-01.",
        snapshot=snapshot,
        visibility="user",
    )
    bound = {b.evidence_id for edge in answer.attribution.edges for b in edge.bindings}
    assert {
        item.evidence_id
        for item in snapshot.evidence
        if item.locator.endswith(
            (".name", ".amount", ".account_name", ".next_charge_date")
        )
    } <= bound


def test_compact_receipt_keeps_private_rows_without_expanding_the_evidence_graph():
    result = {
        "source_revision": "large-batch",
        "row_count": 2000,
        "include_rows": False,
        "rows": [
            {"transaction_id": str(i), "amount": "1", "currency": "HKD"}
            for i in range(2000)
        ],
        "totals": {"HKD": "2000"},
        "ledger_state": {
            "ledger_id": "ledger",
            "captured_at": "2026-10-14T00:00:00Z",
            "transaction_count": 2000,
            "system_account_count": 18,
        },
    }
    observations = extract_ledger_execution_evidence({"ledger_results": [result]})
    assert len(observations) == 4
    assert not any(".rows." in o.locator for o in observations)
    assert {o.measure for o in observations} == {
        "returned_records",
        "amount",
        "transaction_count",
        "system_account_count",
    }
    assert all(o.unit == "count" for o in observations if o.measure.endswith("_count"))
    result["include_rows"] = True
    assert len(extract_ledger_execution_evidence({"ledger_results": [result]})) > 2000


def test_model_rows_and_receipts_share_output_budget_without_truncating_sources():
    from vestry.orchestrator.tools.analysis_workspace import _model_projection

    rows = [
        {"id": str(i), "description": f"source row {i}", "amount": "10.00"}
        for i in range(773)
    ]
    payload = {
        "status": "succeeded",
        "max_output_tokens": 2000,
        "ledger_results": [
            {
                "operation": "sql",
                "row_count": len(rows),
                "include_rows": True,
                "source_revision": "immutable",
                "rows": rows,
            }
        ],
        "evidence": [
            {
                "model_ref": "v1",
                "item": {
                    "locator": "ledger_results.0.row_count",
                    "display_value": "773",
                    "quantity": {"dimension": "count", "canonical_unit": "count"},
                },
            }
        ],
        "stdout": {
            "text": "diagnostic" * 10000,
            "total_bytes": 100000,
            "omitted_bytes": 0,
        },
    }
    projected = _model_projection(payload)
    assert len(json.dumps(projected, ensure_ascii=False).encode()) <= 8000
    assert projected["ledger_results"][0]["rows_truncated"] is True
    assert len(projected["ledger_results"][0]["rows"]) < len(rows)
    assert len(payload["ledger_results"][0]["rows"]) == 773
    assert "source_revision" not in projected["ledger_results"][0]
    payload["ledger_results"] *= 1000
    projected = _model_projection(payload)
    assert projected["ledger_results_truncated"] is True
    assert len(json.dumps(projected, ensure_ascii=False).encode()) <= 8000


def test_committed_count_semantics_bind_classifiers_and_reject_wrong_values():
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolEvidenceSpec
    from vestry.orchestrator.tool_evidence_runtime import attach_tool_evidence
    from vestry.runtime.loop.execution import _compile_answer_for_delivery

    payload = {
        "ledger_results": [
            {
                "source_revision": "committed-state",
                "row_count": 0,
                "rows": [],
                "ledger_state": {
                    "ledger_id": "ledger",
                    "captured_at": "2026-10-14T00:00:00Z",
                    "transaction_count": 727,
                    "category_count": 28,
                    "system_account_count": 18,
                },
            }
        ]
    }
    output = attach_tool_evidence(
        "analysis_exec",
        payload,
        ToolEvidenceSpec(extractors=(extract_ledger_execution_evidence,)),
    )
    run = AttributionRun.open(run_id="count-state", session_id="session")
    from vestry.attribution.contracts import EvidenceDraft

    run.ingest_tool_result(
        tool_name="analysis_exec",
        call_id="state",
        drafts=tuple(
            EvidenceDraft.model_validate_json(json.dumps(item))
            for item in output["evidence"]
        ),
    )
    snapshot = run.freeze()
    refs = {
        item.quantity.measure: run.reference_for_evidence_id(item.evidence_id)
        for item in snapshot.evidence
    }
    for metric, label in [
        ("transaction_count", "727 笔"),
        ("category_count", "28 个"),
        ("system_account_count", "18 个"),
    ]:
        answer = _compile_answer_for_delivery(
            draft=f"数量: [{label}](value:{refs[metric]}).",
            snapshot=snapshot,
            visibility="user",
        )[0]
        assert not any(
            i.code == "VALUE_LABEL_MISMATCH" for i in answer.attribution.issues
        )
    wrong = _compile_answer_for_delivery(
        draft=f"数量: [4 个](value:{refs['system_account_count']}).",
        snapshot=snapshot,
        visibility="user",
    )[0]
    assert any(i.code == "VALUE_LABEL_MISMATCH" for i in wrong.attribution.issues)
