"""Code receives source types; answer references still use immutable host data."""

import asyncio
import json
import struct
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from vestry.attribution.anchors import value_anchor
from vestry.vql.results import result_cells
from vestry.vql.sdk import ledger_client


def test_exact_cells_cross_the_same_read_and_write_boundary(monkeypatch):
    values = {
        "money": (
            "decimal",
            "123456789012345678.123456789",
            "123,456,789,012,345,678.12 HKD",
        ),
        "ratio": ("decimal", "0.01234567890123456789", "1.2%"),
        "count": ("decimal", "2000", "2,000"),
        "date": ("date", "2026-10-23", "23 Oct 2026"),
        "instant": ("datetime", "2026-10-23T01:02:03+08:00", "23 Oct"),
        "flag": ("boolean", "false", "false"),
        "missing": ("null", "null", "Unavailable"),
        "name": ("string", " 2030目标 ", " 2030目标 "),
        "record": ("json", {"amount": "0.123456789", "active": False}, "{...}"),
    }
    observations = {}
    for field, (kind, value, display) in values.items():
        observations[field] = {
            "kind": "observation",
            "display_value": display,
            "numeric_value": value if kind == "decimal" else None,
            "literal": {"datatype": kind, "lexical_value": value}
            if kind not in {"decimal", "json"}
            else None,
            "structured": value if kind == "json" else None,
            "semantic_role": "observation",
        }
    item = {
        "meaning": "Exact source values across the native read and write boundary.",
        "default_columns": ["name"],
        "rows": [{"cells": {name: name for name in values}}],
        "row_count": 1,
        "scope": {"as_of": "2026-10-23", "reporting_currency": "HKD"},
    }
    cells = result_cells(
        item,
        observations,
        {f: f"v{n}" for n, f in enumerate(values, 1)},
        {f: {} for f in values},
    )
    cells["row_count"] = {
        "ref": "count",
        "datatype": "decimal",
        "value": "1",
        "unit": "count",
    }
    wire = json.dumps({"protocol": "vql/1", "items": {"selected": cells}}).encode()
    packet = struct.pack("!Q", len(wire)) + wire
    socket_factory = MagicMock()
    connection = socket_factory.return_value.__enter__.return_value
    connection.makefile.side_effect = lambda _mode: BytesIO(packet)
    monkeypatch.setenv("VESTRY_LEDGER_SOCKET", "ledger.sock")
    monkeypatch.setattr(ledger_client.socket, "socket", socket_factory)

    tables = (
        ledger_client.query({})["items"]["selected"],
        ledger_client.read("transaction", limit=2),
        ledger_client.write({})["items"]["selected"],
    )
    for table in tables:
        (row,) = table["rows"]
        assert row["money"].value == Decimal("123456789012345678.123456789")
        assert row["ratio"].value == Decimal("0.01234567890123456789")
        assert row["count"].value == Decimal(2000)
        assert row["date"].value == date(2026, 10, 23)
        assert row["instant"].value == datetime.fromisoformat(values["instant"][1])
        assert row["flag"].value is False
        assert row["missing"].value is None
        assert row["name"].value == " 2030目标 "
        assert row["record"].value == values["record"][1]
        assert all(
            isinstance(cell, ledger_client.RuntimeValueCell) for cell in row.values()
        )
        assert ledger_client.reference(row["money"]).ref == "v1"
        for field, (_, _, display) in values.items():
            assert str(row[field]) == value_anchor(row[field].ref, display)
    requests = [
        json.loads(call.args[0][8:]) for call in connection.sendall.call_args_list
    ]
    assert [request["operation"] for request in requests] == ["vql", "vql", "vql_write"]
    assert requests[1]["program"]["views"] == [
        {"name": "selected", "source": "source", "limit": 2}
    ]


def test_decimal_cell_is_not_reconstructed_from_rounded_presentation():
    result = {
        "items": {
            "x": {
                "row_count": {
                    "ref": "count",
                    "datatype": "decimal",
                    "value": "1",
                    "unit": "count",
                },
                "rows": [
                    {
                        "rate": {
                            "ref": "v1",
                            "datatype": "decimal",
                            "value": "7.8479123456",
                        }
                    }
                ],
            }
        }
    }
    decoded = ledger_client._decode_result(result)
    value = decoded["items"]["x"]["rows"][0]["rate"].value
    assert value * Decimal("200") == Decimal("1569.5824691200")
    assert isinstance(value, Decimal)
    assert ledger_client.reference(decoded["items"]["x"]["rows"][0]["rate"]).ref == "v1"


@pytest.mark.asyncio
async def test_exact_cells_can_be_used_in_following_requests(monkeypatch):
    from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge

    received = []
    wire = {
        "items": {
            "x": {
                "row_count": {
                    "ref": "count",
                    "datatype": "decimal",
                    "value": "1",
                    "unit": "count",
                },
                "rows": [
                    {
                        "amount": {
                            "ref": "v1",
                            "datatype": "decimal",
                            "value": "123456789.0123456789",
                        },
                        "day": {"ref": "v2", "datatype": "date", "value": "2026-10-23"},
                        "instant": {
                            "ref": "v3",
                            "datatype": "datetime",
                            "value": "2026-10-23T01:02:03+08:00",
                        },
                    }
                ],
            }
        }
    }

    async def execute(program):
        received.append(program)
        return SimpleNamespace(result=wire, receipt={"result": {"items": {"x": {}}}})

    bridge = LedgerExecutionBridge(domain_query=execute, domain_write=execute)
    monkeypatch.setenv("VESTRY_LEDGER_SOCKET", await bridge.start())
    try:
        result = await asyncio.to_thread(ledger_client.query, {})
        row = result["items"]["x"]["rows"][0]
        values = {field: cell.value for field, cell in row.items()}
        await asyncio.to_thread(ledger_client.query, values)
        written = await asyncio.to_thread(ledger_client.write, values)
        assert written["items"]["x"]["rows"][0] == row
    finally:
        await bridge.close()
    assert (
        received[1]
        == received[2]
        == {
            "amount": "123456789.0123456789",
            "day": "2026-10-23",
            "instant": "2026-10-23T01:02:03+08:00",
        }
    )
    assert not bridge.errors
