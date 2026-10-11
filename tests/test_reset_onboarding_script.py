from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

from scripts import reset_onboarding
from vestry.application.admin import reset_account

OWNER = "c119c043-2f16-45a2-886c-4d8d6cf48f6d"
PROFILE_ID = UUID("10a81ac7-f75e-4a3c-99c0-696678d7b1be")
LEDGER_ID = UUID("88abadb1-7b64-48b3-a705-4ee50459f859")
AUTOMATION_ID = UUID("2b89478a-4ad0-4c85-998e-516e917d2d45")


def _target() -> reset_onboarding.ResetTarget:
    return reset_onboarding.ResetTarget(
        owner_user_id=OWNER,
        profile_id=PROFILE_ID,
        ledger_id=LEDGER_ID,
        username=reset_onboarding.TARGET_USERNAME,
        avatar_url=f"/uploads/avatars/{OWNER}.png?v=cache",
    )


def test_reset_target_is_fixed_and_has_no_user_id_argument(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert reset_onboarding.TARGET_EMAIL == (
        "onboarding-test-20260713011523@example.com"
    )
    assert str(reset_onboarding.TARGET_AUTH_USER_ID) == OWNER

    monkeypatch.setattr(
        "sys.argv", ["reset_onboarding.py", "--user-id", "someone-else"]
    )
    with pytest.raises(SystemExit):
        reset_onboarding.parse_args()


@pytest.mark.asyncio
async def test_dry_run_inventories_both_databases_without_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _target()
    inventory = reset_onboarding.RagInventory(
        session_ids=("session-complete", "session-in-progress"),
        automation_ids=(AUTOMATION_ID,),
        owned_counts={"public.rag_session_meta.user_id": 2},
    )
    calls: list[str] = []

    async def initialize(_dsn: str) -> None:
        calls.append("initialize")

    async def inspect_ledger() -> tuple[
        reset_onboarding.ResetTarget, dict[str, int], dict[str, int]
    ]:
        calls.append("inspect-ledger")
        return target, {"accounts": 2}, {"user_onboarding": 1}

    async def inspect_rag(
        _dsn: str, owner_user_id: str
    ) -> reset_onboarding.RagInventory:
        assert owner_user_id == OWNER
        calls.append("inspect-rag")
        return inventory

    async def unexpected(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("dry-run must not mutate")

    monkeypatch.setattr(reset_onboarding, "initialize_ledger_engine", initialize)
    monkeypatch.setattr(reset_onboarding, "inspect_ledger", inspect_ledger)
    monkeypatch.setattr(reset_onboarding, "inspect_rag", inspect_rag)
    monkeypatch.setattr(reset_onboarding, "reset_rag", unexpected)
    monkeypatch.setattr(reset_onboarding, "reset_ledger", unexpected)

    result = await reset_onboarding.reset_onboarding_account(
        home=tmp_path,
        ledger_dsn="ledger",
        runtime_dsn="rag",
        dry_run=True,
    )

    assert calls == ["initialize", "inspect-ledger", "inspect-rag"]
    assert result["session_count"] == 2
    assert result["automation_count"] == 1
    assert result["dry_run"] is True


class _Transaction(AbstractAsyncContextManager[None]):
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_args: object) -> None:
        return None


class _RagConnection:
    def __init__(self) -> None:
        self.closed = False

    def transaction(self) -> _Transaction:
        return _Transaction()

    async def execute(self, *_args: object) -> str:
        return "DELETE 0"

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_reset_rag_deletes_every_owned_session_through_canonical_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inventory = reset_onboarding.RagInventory(
        session_ids=("finished-session", "unfinished-session"),
        automation_ids=(),
        owned_counts={},
    )
    deleted_sessions: list[tuple[str, str]] = []
    connection = _RagConnection()

    class Memory:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        async def delete_session(self, session_id: str, *, user_id: str) -> int:
            deleted_sessions.append((session_id, user_id))
            return 1

        async def close(self) -> None:
            pass

    async def connect(*_args: object, **_kwargs: object) -> _RagConnection:
        return connection

    async def delete_projection(
        _connection: _RagConnection, session_ids: tuple[str, ...]
    ) -> None:
        assert session_ids == inventory.session_ids

    async def delete_owned(
        _connection: _RagConnection,
        owner_user_id: str,
        *_tables: tuple[str, str, str],
    ) -> dict[str, int]:
        assert owner_user_id == OWNER
        return {}

    async def no_remaining(
        _connection: _RagConnection, owner_user_id: str
    ) -> dict[str, int]:
        assert owner_user_id == OWNER
        return {}

    monkeypatch.setattr(reset_account, "RuntimeStore", Memory)
    monkeypatch.setattr(reset_account.asyncpg, "connect", connect)
    monkeypatch.setattr(
        reset_account, "_delete_session_projection_rows", delete_projection
    )
    monkeypatch.setattr(reset_account, "_delete_owned", delete_owned)
    monkeypatch.setattr(reset_account, "_runtime_owned_counts", no_remaining)

    result = await reset_onboarding.reset_rag("rag", OWNER, inventory)

    assert deleted_sessions == [
        ("finished-session", OWNER),
        ("unfinished-session", OWNER),
    ]
    assert result["canonical_session_rows"] == 2
    assert connection.closed is True


def test_remove_local_artifacts_deletes_only_exact_owned_paths(tmp_path: Path) -> None:
    avatar_dir = tmp_path / "uploads" / "avatars"
    avatar_dir.mkdir(parents=True)
    owned_avatar = avatar_dir / f"{OWNER}.png"
    other_avatar = avatar_dir / "other-user.png"
    owned_avatar.write_bytes(b"owned")
    other_avatar.write_bytes(b"other")

    automation_root = tmp_path / "automations"
    owned_memory = automation_root / str(AUTOMATION_ID) / "memory.md"
    archived_memory = (
        automation_root
        / ".archive"
        / "deleted"
        / str(AUTOMATION_ID)
        / "old"
        / "memory.md"
    )
    other_memory = automation_root / "other-automation" / "memory.md"
    lock = automation_root / ".locks" / f"{AUTOMATION_ID}.lock"
    for path in (owned_memory, archived_memory, other_memory, lock):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("data", encoding="utf-8")

    removed = reset_onboarding.remove_local_artifacts(
        tmp_path, _target(), (AUTOMATION_ID,)
    )

    assert not owned_avatar.exists()
    assert not owned_memory.exists()
    assert not archived_memory.exists()
    assert not lock.exists()
    assert other_avatar.exists()
    assert other_memory.exists()
    assert removed == tuple(sorted(removed))


def test_explicit_database_dsns_must_be_supplied_as_a_pair() -> None:
    args = SimpleNamespace(
        ledger_dsn="postgresql://ledger",
        runtime_dsn=None,
        home=Path("/tmp/vestry-reset-test"),
        pg_port=5842,
    )
    with pytest.raises(RuntimeError, match="must be supplied together"):
        reset_onboarding._database_runtime(args)
