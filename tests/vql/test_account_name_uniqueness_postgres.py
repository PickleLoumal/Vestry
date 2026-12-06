"""One database-owned name identity for scalar, set and concurrent writes."""

import asyncio
import os
from uuid import UUID

import pytest
from sqlalchemy import func, select

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.application.services.vql_commands import build_command_executor
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.parametrize("operation", ["set", "existing", "update", "concurrent"])
async def test_database_uniqueness_and_atomicity(card_case, operation):
    writer = build_command_executor(card_case["transactions"]._market_data_provider)

    async def insert(*names):
        return await writer.execute(
            {
                "commands": [
                    {
                        "domain": "account",
                        "action": "insert",
                        "parameters": {
                            "rows": [{"name": n, "currency_code": "HKD"} for n in names]
                        },
                    }
                ]
            }
        )

    name = "Database owned name"
    if operation == "set":
        with pytest.raises(ValueError, match="Account name already exists"):
            await insert(name, name.upper())
        expected = 0
    elif operation == "existing":
        await insert(name)
        with pytest.raises(ValueError, match="Account name already exists"):
            await insert("Must roll back", "  " + name.upper() + "  ")
        expected = 1
    elif operation == "update":
        await insert(name)
        repo = card_case["accounts"]
        previous = await repo.get_account_by_id(card_case["cash"])
        with pytest.raises(ValueError, match="Account name already exists"):
            await repo.update_account(
                card_case["cash"], name=name.upper(), notes="Must roll back"
            )
        after = await repo.get_account_by_id(card_case["cash"])
        assert (after["name"], after["notes"]) == (previous["name"], previous["notes"])
        expected = 1
    else:
        outcomes = await asyncio.gather(
            insert(name), insert(name.upper()), return_exceptions=True
        )
        assert sum(isinstance(result, dict) for result in outcomes) == 1
        errors = [result for result in outcomes if isinstance(result, Exception)]
        assert len(errors) == 1 and isinstance(errors[0], ValueError)
        assert str(errors[0]) == "Account name already exists"
        expected = 1
    async with session_scope() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(AccountModel)
                .where(
                    AccountModel.ledger_id == UUID(str(card_case["ledger"])),
                    func.lower(AccountModel.name) == name.lower(),
                )
            )
            == expected
        )
        assert (
            await session.scalar(
                select(func.count())
                .select_from(AccountModel)
                .where(AccountModel.name == "Must roll back")
            )
            == 0
        )
