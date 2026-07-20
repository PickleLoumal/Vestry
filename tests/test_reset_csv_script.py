from __future__ import annotations

from contextlib import asynccontextmanager
from uuid import uuid4

import pytest

from scripts import reset_csv


@pytest.mark.asyncio
async def test_reset_csv_refuses_ambiguous_profile_match(monkeypatch) -> None:
    class _Result:
        def mappings(self):
            return self

        def all(self):
            return [
                {"auth_user_id": uuid4()},
                {"auth_user_id": uuid4()},
            ]

    class _Session:
        async def execute(self, statement, params=None):
            assert "FROM user_profiles" in str(statement)
            assert params == {
                "target_auth_user_id": reset_csv.TARGET_AUTH_USER_ID,
            }
            return _Result()

    @asynccontextmanager
    async def _session_scope():
        yield _Session()

    async def _initialize():
        return None

    monkeypatch.setattr(reset_csv, "initialize_ledger_engine", _initialize)
    monkeypatch.setattr(reset_csv, "session_scope", _session_scope)

    with pytest.raises(RuntimeError, match="exactly one user profile"):
        await reset_csv.reset_csv_account(dry_run=True)


@pytest.mark.asyncio
async def test_reset_csv_dry_run_reports_full_scope_without_writes(monkeypatch) -> None:
    auth_user_id = reset_csv.TARGET_AUTH_USER_ID
    ledger_id = uuid4()
    statements: list[str] = []

    class _Result:
        def __init__(self, *, rows=None, scalar=None) -> None:
            self._rows = rows or []
            self._scalar = scalar

        def mappings(self):
            return self

        def all(self):
            return self._rows

        def scalar_one(self):
            return self._scalar

    class _Session:
        async def execute(self, statement, params=None):
            sql = str(statement)
            statements.append(sql)
            if "FROM user_profiles" in sql:
                return _Result(rows=[{"auth_user_id": auth_user_id}])
            if "FROM ledgers" in sql and "FOR UPDATE" in sql:
                assert params == {"owner_user_id": str(auth_user_id)}
                return _Result(rows=[{"id": ledger_id}])
            if "AS anomaly" in sql:
                return _Result(rows=[])
            if "COUNT(*)" in sql:
                return _Result(scalar=0)
            raise AssertionError(f"Unexpected SQL during dry run: {sql}")

    @asynccontextmanager
    async def _session_scope():
        yield _Session()

    async def _initialize():
        return None

    monkeypatch.setattr(reset_csv, "initialize_ledger_engine", _initialize)
    monkeypatch.setattr(reset_csv, "session_scope", _session_scope)

    result = await reset_csv.reset_csv_account(dry_run=True)

    assert result["dry_run"] is True
    assert result["target_email"] == reset_csv.TARGET_EMAIL
    assert result["owner_user_id"] == str(auth_user_id)
    assert result["ledger_id"] == str(ledger_id)
    assert {
        "accounts",
        "transactions",
        "journal_entries",
        "goals",
        "csv_import_sessions",
        "csv_import_rows",
        "csv_import_blobs",
        "csv_import_audit",
        "csv_import_profiles",
        "proposal_groups",
    } <= result["deleted_counts"].keys()
    assert not any(
        sql.lstrip().upper().startswith(("DELETE", "UPDATE")) for sql in statements
    )


@pytest.mark.asyncio
async def test_reset_csv_apply_deletes_only_scoped_rows_and_keeps_shell(
    monkeypatch,
) -> None:
    auth_user_id = reset_csv.TARGET_AUTH_USER_ID
    ledger_id = uuid4()
    statements: list[str] = []
    writes_started = False

    class _Result:
        def __init__(self, *, rows=None, scalar=None, rowcount=0) -> None:
            self._rows = rows or []
            self._scalar = scalar
            self.rowcount = rowcount

        def mappings(self):
            return self

        def all(self):
            return self._rows

        def scalar_one(self):
            return self._scalar

    class _Session:
        async def execute(self, statement, params=None):
            nonlocal writes_started
            sql = str(statement)
            normalized = " ".join(sql.split())
            statements.append(normalized)
            if "FROM user_profiles" in sql:
                return _Result(rows=[{"auth_user_id": auth_user_id}])
            if "FROM ledgers" in sql and "FOR UPDATE" in sql:
                return _Result(rows=[{"id": ledger_id}])
            if "AS anomaly" in sql:
                return _Result(rows=[])
            if normalized.upper().startswith(("DELETE", "UPDATE")):
                writes_started = True
                assert params == {
                    "owner_user_id": str(auth_user_id),
                    "ledger_id": ledger_id,
                }
                return _Result(rowcount=1)
            if "COUNT(*)" in sql:
                return _Result(scalar=0 if writes_started else 1)
            raise AssertionError(f"Unexpected SQL during apply: {sql}")

    @asynccontextmanager
    async def _session_scope():
        yield _Session()

    async def _initialize():
        return None

    monkeypatch.setattr(reset_csv, "initialize_ledger_engine", _initialize)
    monkeypatch.setattr(reset_csv, "session_scope", _session_scope)

    result = await reset_csv.reset_csv_account(dry_run=False)

    assert result["dry_run"] is False
    assert result["deleted_counts"]["transactions"] == 1
    assert result["deleted_counts"]["csv_import_sessions"] == 1
    assert any(
        sql.startswith("UPDATE accounts SET linked_account_id = NULL")
        for sql in statements
    )
    assert any(
        sql.startswith(
            "UPDATE categories SET name = '__csv_reset__' || id::text, parent_id = NULL"
        )
        for sql in statements
    )
    delete_statements = [sql for sql in statements if sql.startswith("DELETE")]
    assert delete_statements
    assert not any(sql.startswith("DELETE FROM ledgers") for sql in delete_statements)
    assert not any(
        sql.startswith("DELETE FROM user_profiles") for sql in delete_statements
    )
    assert all(
        ":ledger_id" in sql or ":owner_user_id" in sql for sql in delete_statements
    )


@pytest.mark.asyncio
async def test_reset_csv_refuses_cross_scope_dependency_anomalies(monkeypatch) -> None:
    auth_user_id = reset_csv.TARGET_AUTH_USER_ID
    ledger_id = uuid4()
    statements: list[str] = []

    class _Result:
        def __init__(self, rows) -> None:
            self._rows = rows

        def mappings(self):
            return self

        def all(self):
            return self._rows

    class _Session:
        async def execute(self, statement, _params=None):
            sql = str(statement)
            statements.append(sql)
            if "FROM user_profiles" in sql:
                return _Result([{"auth_user_id": auth_user_id}])
            if "FROM ledgers" in sql:
                return _Result([{"id": ledger_id}])
            if "AS anomaly" in sql:
                return _Result([{"anomaly": "csv_import_owner_mismatch"}])
            raise AssertionError("An anomaly must stop before counts or writes")

    @asynccontextmanager
    async def _session_scope():
        yield _Session()

    async def _initialize():
        return None

    monkeypatch.setattr(reset_csv, "initialize_ledger_engine", _initialize)
    monkeypatch.setattr(reset_csv, "session_scope", _session_scope)

    with pytest.raises(RuntimeError, match="csv_import_owner_mismatch"):
        await reset_csv.reset_csv_account(dry_run=False)

    assert not any(
        sql.lstrip().upper().startswith(("DELETE", "UPDATE")) for sql in statements
    )
