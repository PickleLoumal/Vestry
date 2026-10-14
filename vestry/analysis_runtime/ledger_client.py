"""Standard-library client for the execution-owned ledger connection.

Import with ``from ledger_client import execute`` inside analysis_exec.
The host captures committed results; callers never construct evidence bindings.
"""

import json
import os
import socket
import struct


def execute(statements, *, include_rows=False):
    """Execute ordered SQL statements atomically; capture the last result set.

    Return a compact receipt to the program. The complete result and its evidence
    are returned by analysis_exec itself, without printing rows into stdout.
    """
    return _request({"statements": statements, "include_rows": include_rows})


def create_transactions(ledger_id, rows, *, include_rows=False):
    """Create any size batch through the canonical Journal writer."""
    return _request(
        {
            "operation": "create_transactions",
            "ledger_id": ledger_id,
            "rows": list(rows),
            "include_rows": include_rows,
        }
    )


def create_accounts(ledger_id, rows):
    """Create accounts atomically; rows use canonical create_account arguments.

    Returns rows with id, name, currency and balance for subsequent writes.
    """
    return _request(
        {
            "operation": "create_accounts",
            "ledger_id": ledger_id,
            "rows": list(rows),
            "include_rows": True,
        }
    )


def create_categories(ledger_id, rows):
    """Create categories atomically using name, category_type and parent_id.

    Parent categories remain valid transaction targets. Create roots first and
    reuse their returned IDs for children; an absent child requires no new row.
    """
    return _request(
        {
            "operation": "create_categories",
            "ledger_id": ledger_id,
            "rows": list(rows),
            "include_rows": True,
        }
    )


def reconcile_balances(ledger_id, rows):
    """Post dated target-balance corrections atomically, preserving history.

    Each row requires account_id, target_balance, currency, idempotency_key;
    date and notes are optional. The host reads/locks current balances itself.
    Repeating a key reuses its original correction.
    """
    return _request(
        {
            "operation": "reconcile_balances",
            "ledger_id": ledger_id,
            "rows": list(rows),
            "include_rows": True,
        }
    )


def correct_balances(ledger_id, rows):
    """Post signed dated balance changes through the existing reconciliation owner.

    Rows use account_id, difference_amount, currency, date, idempotency_key and
    optional import_source. System contra accounts are created by the host.
    """
    return _request(
        {
            "operation": "correct_balances",
            "ledger_id": ledger_id,
            "rows": list(rows),
            "include_rows": True,
        }
    )


def _request(request):
    payload = json.dumps(request).encode()
    with socket.create_connection(
        ("127.0.0.1", int(os.environ["VESTRY_LEDGER_PORT"]))
    ) as conn:
        conn.sendall(struct.pack("!Q", len(payload)) + payload)
        stream = conn.makefile("rb")
        size = struct.unpack("!Q", stream.read(8))[0]
        result = json.loads(stream.read(size))
    if "error" in result:
        raise RuntimeError(result["error"])
    return result


def describe(operation=None):
    """Read executable row schemas and ledger conventions without database I/O."""
    return _request({"operation": "describe", "name": operation})
