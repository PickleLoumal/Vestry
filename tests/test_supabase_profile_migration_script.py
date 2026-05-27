from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/supabase_migrate_profiles.py"

spec = importlib.util.spec_from_file_location("supabase_migrate_profiles", SCRIPT)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


def _legacy_user(**overrides):
    data = {
        "id": uuid4(),
        "username": "jjj",
        "display_name": "J",
        "avatar_url": None,
        "is_admin": False,
        "is_active": True,
    }
    data.update(overrides)
    return module.LegacyUser(**data)


def test_profile_migration_selects_memory_users_when_runtime_table_has_data() -> None:
    ledger = module.SourceUsers(source="ledger", users=())
    memory_user = _legacy_user()
    memory = module.SourceUsers(source="memory", users=(memory_user,))

    selected = module.choose_source(ledger, memory)

    assert selected.source == "memory"
    assert selected.users == (memory_user,)


def test_profile_migration_rejects_conflicting_ledger_and_memory_users() -> None:
    ledger = module.SourceUsers(
        source="ledger",
        users=(_legacy_user(username="ledger"),),
    )
    memory = module.SourceUsers(
        source="memory",
        users=(_legacy_user(username="memory"),),
    )

    with pytest.raises(RuntimeError, match="both ledger and memory"):
        module.choose_source(ledger, memory)


def test_placeholder_email_is_deterministic_and_non_real_domain() -> None:
    legacy_user = _legacy_user()

    email = module.placeholder_email(legacy_user, "migration.invalid")

    assert email == f"vestry-{str(legacy_user.id).replace('-', '')}@migration.invalid"


@pytest.mark.asyncio
async def test_backfill_null_ledger_owner_requires_explicit_owner() -> None:
    class Conn:
        async def fetchval(self, _query):
            return 1

    with pytest.raises(RuntimeError, match="--ledger-owner-legacy-user-id"):
        await module.backfill_null_ledger_owner(
            Conn(),
            auth_user_ids_by_legacy_id={uuid4(): uuid4(), uuid4(): uuid4()},
            ledger_owner_legacy_user_id=None,
        )


@pytest.mark.asyncio
async def test_backfill_null_ledger_owner_assigns_single_migrated_user() -> None:
    auth_user_id = uuid4()
    executed: list[tuple[str, str]] = []

    class Conn:
        async def fetchval(self, _query):
            return 1

        async def execute(self, query, owner_user_id):
            executed.append((query, owner_user_id))

    await module.backfill_null_ledger_owner(
        Conn(),
        auth_user_ids_by_legacy_id={uuid4(): auth_user_id},
        ledger_owner_legacy_user_id=None,
    )

    assert executed
    assert executed[0][1] == str(auth_user_id)
