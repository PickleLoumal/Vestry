from __future__ import annotations

import hashlib
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.application.services import mobile_reference
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.desktop.mobile_access import (
    MobileListenerBoundary,
    authenticate_device,
    device_token_allowed,
    issue_pairing,
    main,
    write_pairing_qr,
)
from vestry.desktop.serve import install_desktop_startup_guard
from vestry.presentation.dependencies import auth
from vestry.presentation.routers import mobile_sync


@pytest.fixture
def pairing(tmp_path, monkeypatch):
    monkeypatch.setenv("VESTRY_DATA_HOME", str(tmp_path))
    result = issue_pairing(
        tmp_path / "mobile-access",
        actor=str(uuid4()),
        name="Test phone",
        url="https://localhost:18643",
        port=18643,
    )
    return result, tmp_path


@pytest.mark.parametrize("actor", [None, "not-a-uuid"])
def test_pairing_cli_requires_explicit_valid_actor(tmp_path, monkeypatch, actor):
    argv = [
        "mobile_access",
        "--home",
        str(tmp_path),
        "--url",
        "https://localhost:18643",
        "--output",
        str(tmp_path / "pairing.json"),
    ]
    if actor is not None:
        argv.extend(["--owner-user-id", actor])
    monkeypatch.setattr("sys.argv", argv)
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert not (tmp_path / "mobile-access").exists()


def test_pairing_cli_binds_each_explicit_actor_and_preserves_prior_grants(
    tmp_path,
    monkeypatch,
):
    actors = [str(uuid4()), str(uuid4())]
    for index, actor in enumerate(actors):
        monkeypatch.setattr(
            "sys.argv",
            [
                "mobile_access",
                "--home",
                str(tmp_path),
                "--url",
                "https://localhost:18643",
                "--output",
                str(tmp_path / f"pairing-{index}.json"),
                "--owner-user-id",
                actor,
            ],
        )
        main()
    monkeypatch.setenv("VESTRY_DATA_HOME", str(tmp_path))
    for index, actor in enumerate(actors):
        grant = json.loads((tmp_path / f"pairing-{index}.json").read_text())
        assert grant["actor"] == actor
        record = authenticate_device("Bearer " + grant["access_token"])
        assert record["actor"] == actor


def test_pairing_persists_hash_and_supports_revocation(pairing):
    info, home = pairing
    header = "Bearer " + info["access_token"]
    record = authenticate_device(header)
    assert record["actor"] == info["actor"]
    path = home / "mobile-access" / "devices" / (info["device_id"] + ".json")
    assert info["access_token"] not in path.read_text()
    assert (
        record["token_hash"]
        == hashlib.sha256(info["access_token"].encode()).hexdigest()
    )
    assert path.stat().st_mode & 0o777 == 0o600
    assert authenticate_device(header + "invalid") is None
    path.unlink()
    assert authenticate_device(header) is None


def test_expired_pairing_is_rejected(pairing):
    info, home = pairing
    path = home / "mobile-access" / "devices" / (info["device_id"] + ".json")
    record = json.loads(path.read_text())
    record["expires_at"] = 0
    path.write_text(json.dumps(record))
    assert authenticate_device("Bearer " + info["access_token"]) is None


def test_pairing_qr_is_private_and_does_not_issue_another_grant(pairing):
    from PIL import Image

    info, home = pairing
    devices = list((home / "mobile-access" / "devices").iterdir())
    output = home / "pairing.png"
    write_pairing_qr(info, output)
    assert output.stat().st_mode & 0o777 == 0o600
    with Image.open(output) as image:
        assert image.format == "PNG"
        assert image.width == image.height
        assert image.getpixel((0, 0)) != 0  # Quiet zone is white.
    assert list((home / "mobile-access" / "devices").iterdir()) == devices
    assert authenticate_device("Bearer " + info["access_token"])
    original = output.read_bytes()
    with pytest.raises(FileExistsError):
        write_pairing_qr(info, output)
    assert output.read_bytes() == original


@pytest.mark.parametrize(
    "method,path,allowed",
    [
        ("GET", "/sync/reference", True),
        ("POST", "/transactions", True),
        ("PUT", "/transactions/" + str(uuid4()), True),
        ("DELETE", "/transactions/" + str(uuid4()), True),
        ("POST", "/transactions/parse", False),
        ("GET", "/auth/me", False),
        ("GET", "/admin", False),
        ("POST", "/categories", False),
    ],
)
def test_device_scope(method, path, allowed):
    assert device_token_allowed(method, path) is allowed


def _paired_app(monkeypatch, info):
    monkeypatch.setenv("VESTRY_DESKTOP_STARTUP_TOKEN", "desktop-test-secret")
    profile = SimpleNamespace(
        auth_user_id=info["actor"],
        username="owner",
        display_name=None,
        avatar_url=None,
        is_active=True,
        timezone="Asia/Hong_Kong",
        starter_experts_initialized=True,
    )
    monkeypatch.setattr(
        auth.ProfileService, "get_by_auth_user_id", AsyncMock(return_value=profile)
    )
    snapshot = {"ledger_id": str(uuid4()), "revision": 3, "unchanged": True}
    monkeypatch.setattr(
        mobile_sync.MobileReferenceService, "snapshot", AsyncMock(return_value=snapshot)
    )
    app = FastAPI()
    app.include_router(mobile_sync.router, prefix="/sync")
    install_desktop_startup_guard(app)
    return app, snapshot


def test_pairing_crosses_desktop_guard_without_exposing_electron_cookie(
    pairing, monkeypatch
):
    info, _ = pairing
    app, expected = _paired_app(monkeypatch, info)
    client = TestClient(MobileListenerBoundary(app))
    assert client.get("/sync/reference").status_code == 401
    response = client.get(
        "/sync/reference", headers={"Authorization": "Bearer " + info["access_token"]}
    )
    assert response.status_code == 200
    assert response.json() == expected
    assert (
        client.get(
            "/auth/me", headers={"Authorization": "Bearer " + info["access_token"]}
        ).status_code
        == 403
    )
    assert (
        TestClient(app)
        .get("/sync/reference", headers={"Authorization": "Bearer dev-token"})
        .status_code
        == 403
    )


def test_mobile_boundary_ignores_cookies(pairing, monkeypatch):
    info, _ = pairing
    app, _ = _paired_app(monkeypatch, info)
    client = TestClient(MobileListenerBoundary(app))
    assert (
        client.get(
            "/sync/reference",
            headers={"Cookie": "vestry_desktop_startup=desktop-test-secret"},
        ).status_code
        == 401
    )


@pytest.mark.asyncio
async def test_reference_snapshot_retries_changes_and_includes_all_tag_kinds(
    monkeypatch,
):
    ledger_id = str(uuid4())
    ledger = {"id": ledger_id, "name": "Test ledger", "reporting_currency": "HKD"}
    ledgers = SimpleNamespace(
        list_ledgers=AsyncMock(return_value=[ledger]),
        get_ledger=AsyncMock(return_value=ledger),
    )
    monkeypatch.setattr(mobile_reference, "LedgerRepository", lambda **_: ledgers)
    account_repo = SimpleNamespace(
        list_accounts=AsyncMock(
            side_effect=lambda **kwargs: [
                {"id": "archived" if kwargs.get("archived") else "active"}
            ]
        ),
        _coerce_uuid=lambda x: x,
    )
    monkeypatch.setattr(
        mobile_reference, "LedgerAccountRepository", lambda *_, **__: account_repo
    )
    categories = [
        {"id": "parent", "parent_id": None},
        {"id": "leaf", "parent_id": "parent"},
    ]
    monkeypatch.setattr(
        mobile_reference,
        "LedgerCategoryRepository",
        lambda *_, **__: SimpleNamespace(
            list_categories=AsyncMock(return_value=categories)
        ),
    )
    revisions = AsyncMock(side_effect=[1, 2, 2, 2])
    monkeypatch.setattr(
        mobile_reference,
        "LedgerRevisionService",
        lambda: SimpleNamespace(current=revisions),
    )

    @asynccontextmanager
    async def scope():
        yield SimpleNamespace(
            scalars=AsyncMock(
                return_value=[["Daily Expenses", "Client A"], ["Client B"]]
            )
        )

    monkeypatch.setattr(mobile_reference, "session_scope", scope)
    response = await mobile_reference.MobileReferenceService(
        actor="owner", timezone="Asia/Hong_Kong"
    ).snapshot()
    assert response["revision"] == 2
    assert response["categories"] == categories
    assert {a["id"] for a in response["accounts"]} == {"active", "archived"}
    assert {t["id"] for t in response["tags"]} == {
        "Fixed Expenses",
        "Daily Expenses",
        "Unexpected Expenses",
        "Client A",
        "Client B",
    }
    assert (
        next(c for c in response["currencies"] if c["code"] == "KWD")["minor_units"]
        == 3
    )
    assert account_repo.list_accounts.await_count == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["revise", "void"])
async def test_stale_device_write_conflicts_under_aggregate_lock(
    operation, monkeypatch
):
    ledger_id, transaction_id, journal_id = uuid4(), uuid4(), uuid4()
    session = SimpleNamespace(
        get=AsyncMock(
            return_value=SimpleNamespace(id=transaction_id, ledger_id=ledger_id)
        )
    )
    module = LedgerTransactionModule(str(ledger_id), owner_user_id="owner")
    monkeypatch.setattr(
        module,
        "_load_current_transaction",
        AsyncMock(return_value=SimpleNamespace(journal_entry_id=journal_id)),
    )
    expected = str(uuid4())
    with pytest.raises(ValueError, match="Transaction revision conflict"):
        if operation == "revise":
            await module.revise(
                str(transaction_id),
                {"expected_journal_entry_id": expected},
                session=session,
                ledger_id=ledger_id,
            )
        else:
            await module.void(
                str(transaction_id),
                expected_journal_entry_id=expected,
                session=session,
                ledger_id=ledger_id,
            )
    assert session.get.call_args.kwargs["with_for_update"] is True


def test_paired_mutations_require_compare_revision(pairing, monkeypatch):
    from vestry.presentation.routers import transactions

    info, _ = pairing
    app, _ = _paired_app(monkeypatch, info)
    app.include_router(transactions.router, prefix="/transactions")
    client = TestClient(MobileListenerBoundary(app))
    headers = {"Authorization": "Bearer " + info["access_token"]}
    path = "/transactions/" + str(uuid4())
    assert (
        client.put(
            path, headers=headers, json={"description": "mobile edit"}
        ).status_code
        == 428
    )
    assert client.delete(path, headers=headers).status_code == 428
