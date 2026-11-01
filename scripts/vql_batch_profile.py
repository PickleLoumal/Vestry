"""Measure native set writes and PostgreSQL functions in the isolated ledger."""

import argparse
import asyncio
import json
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

from vql_acceptance import configure


async def main(output, count):
    configure("setup-batch.json")

    from sqlalchemy import event, text

    from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    from tests.test_credit_card_payment_postgres_integration import _delete_test_ledger
    from vestry.application.services.transaction_write import LedgerTransactionModule
    from vestry.ledger.db import (
        close_ledger_engine,
        initialize_ledger_engine,
        session_scope,
    )
    from vestry.ledger.repositories.account import LedgerAccountRepository
    from vestry.ledger.repositories.ledger import LedgerRepository
    from vestry.ledger.tenancy import ledger_owner_scope

    with ledger_owner_scope(str(uuid4())):
        ledger_id = await LedgerRepository().ensure_primary_ledger()
        provider = CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
        account = await LedgerAccountRepository(
            market_data_provider=provider
        ).create_account(name="Batch profile", currency_code="HKD")
        writer = LedgerTransactionModule(str(ledger_id), market_data_provider=provider)
        rows = [
            {
                "type": "expense",
                "amount": "1.23",
                "currency": "HKD",
                "date": "2026-10-01",
                "source_account_id": account["id"],
                "description": f"Profile {i}",
                "sources": [{"provider": "profile", "external_id": str(i)}],
            }
            for i in range(count)
        ]
        statements = []

        def observed(_conn, _cursor, statement, _parameters, _context, _many):
            statements.append(statement.split()[0])

        engine = await initialize_ledger_engine()
        event.listen(engine.sync_engine, "before_cursor_execute", observed)
        try:
            start = time.perf_counter()
            async with session_scope() as session:
                await session.execute(text("SET LOCAL track_functions = 'all'"))
                result = await writer.create_many(
                    rows, session=session, ledger_id=ledger_id
                )
                await session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
                functions = [
                    dict(r)
                    for r in (
                        await session.execute(
                            text(
                                "SELECT funcname, calls, total_time, self_time "
                                "FROM pg_stat_xact_user_functions "
                                "ORDER BY total_time DESC"
                            )
                        )
                    ).mappings()
                ]
            report = {
                "rows": len(result.rows),
                "commit_ms": (time.perf_counter() - start) * 1000,
                "sql": dict(Counter(statements)),
                "functions": functions,
            }
            output.write_text(json.dumps(report, indent=2))
            print(json.dumps(report, indent=2))
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", observed)
            await _delete_test_ledger(ledger_id)
            await close_ledger_engine()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rows", type=int, default=2000)
    args = parser.parse_args()
    asyncio.run(main(args.output, args.rows))
