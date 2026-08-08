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

    async def _count(_session, *, ledger_id, owner_user_id):
        assert ledger_id == ledger_id_value
        assert owner_user_id == str(auth_user_id)
        return {
            "accounts": 1,
            "transactions": 1,
            "journal_entries": 1,
            "goals": 1,
            "csv_import_sessions": 1,
            "csv_import_rows": 1,
            "csv_import_blobs": 1,
            "csv_import_audit": 1,
            "csv_import_profiles": 1,
            "proposal_groups": 1,
        }

    async def _unexpected_purge(*_args, **_kwargs):
        raise AssertionError("dry run must not open the purge gate")

    monkeypatch.setattr(reset_csv, "initialize_ledger_engine", _initialize)
    monkeypatch.setattr(reset_csv, "session_scope", _session_scope)
    ledger_id_value = ledger_id
    monkeypatch.setattr(reset_csv, "count_ledger_contents", _count)
    monkeypatch.setattr(reset_csv, "purge_ledger_contents", _unexpected_purge)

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
    maintenance_calls: list[tuple[str, object, object]] = []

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
        async def execute(self, statement, _params=None):
            sql = str(statement)
            normalized = " ".join(sql.split())
            statements.append(normalized)
            if "FROM user_profiles" in sql:
                return _Result(rows=[{"auth_user_id": auth_user_id}])
            if "FROM ledgers" in sql and "FOR UPDATE" in sql:
                return _Result(rows=[{"id": ledger_id}])
            if "AS anomaly" in sql:
                return _Result(rows=[])
            raise AssertionError(f"Unexpected SQL during apply: {sql}")

    @asynccontextmanager
    async def _session_scope():
        yield _Session()

    async def _initialize():
        return None

    count_calls = 0

    async def _count(_session, *, ledger_id: object, owner_user_id: object):
        nonlocal count_calls
        count_calls += 1
        maintenance_calls.append(("count", ledger_id, owner_user_id))
        if count_calls == 1:
            return {"transactions": 1, "csv_import_sessions": 1}
        return {"transactions": 0, "csv_import_sessions": 0}

    async def _purge(_session, *, ledger_id: object, owner_user_id: object):
        maintenance_calls.append(("purge", ledger_id, owner_user_id))
        return {"transactions": 1, "csv_import_sessions": 1}

    monkeypatch.setattr(reset_csv, "initialize_ledger_engine", _initialize)
    monkeypatch.setattr(reset_csv, "session_scope", _session_scope)
    monkeypatch.setattr(reset_csv, "count_ledger_contents", _count)
    monkeypatch.setattr(reset_csv, "purge_ledger_contents", _purge)

    result = await reset_csv.reset_csv_account(dry_run=False)

    assert result["dry_run"] is False
    assert result["deleted_counts"]["transactions"] == 1
    assert result["deleted_counts"]["csv_import_sessions"] == 1
    assert [call[0] for call in maintenance_calls] == ["count", "purge", "count"]
    assert all(call[1:] == (ledger_id, str(auth_user_id)) for call in maintenance_calls)
    assert not any(
        sql.lstrip().upper().startswith(("DELETE", "UPDATE")) for sql in statements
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
