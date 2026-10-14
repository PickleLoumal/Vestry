from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from vestry.ledger.models import InstallmentModel
from vestry.ledger.repositories import installment_confirmation as repository_module


def _repository_and_session(monkeypatch, ledger_id, installment):
    session = SimpleNamespace(
        get=AsyncMock(return_value=installment),
        add=Mock(),
        flush=AsyncMock(),
    )

    @asynccontextmanager
    async def session_scope():
        yield session

    monkeypatch.setattr(repository_module, "session_scope", session_scope)
    repo = repository_module.LedgerInstallmentConfirmationRepository(
        ledger_id=str(ledger_id), owner_user_id="owner-a"
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    return repo, session


@pytest.mark.parametrize("provided_session", [False, True])
@pytest.mark.parametrize("target", ["missing", "foreign"])
async def test_create_rejects_missing_or_foreign_installment_before_write(
    monkeypatch, provided_session, target
) -> None:
    ledger_id, installment_id = uuid4(), uuid4()
    installment = (
        None
        if target == "missing"
        else InstallmentModel(id=installment_id, ledger_id=uuid4())
    )
    repo, session = _repository_and_session(monkeypatch, ledger_id, installment)

    with pytest.raises(ValueError, match=r"^Installment not found$"):
        await repo.create(
            installment_id=str(installment_id),
            snapshot={"terms": {"currency": "HKD"}},
            session=session if provided_session else None,
        )

    session.add.assert_not_called()
    session.flush.assert_not_awaited()


@pytest.mark.parametrize("provided_session", [False, True])
async def test_create_preserves_snapshot_for_owned_installment(
    monkeypatch, provided_session
) -> None:
    ledger_id, installment_id = uuid4(), uuid4()
    repo, session = _repository_and_session(
        monkeypatch,
        ledger_id,
        InstallmentModel(id=installment_id, ledger_id=ledger_id),
    )
    snapshot = {"terms": {"currency": "HKD", "principal": "123.45"}}

    result = await repo.create(
        installment_id=str(installment_id),
        snapshot=snapshot,
        session=session if provided_session else None,
    )

    session.add.assert_called_once()
    row = session.add.call_args.args[0]
    assert row.ledger_id == ledger_id
    assert row.installment_id == installment_id
    assert row.snapshot == snapshot
    assert result["installment_id"] == str(installment_id)
    assert result["snapshot"] == snapshot
    session.flush.assert_awaited_once()
