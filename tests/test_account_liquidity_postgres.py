"""Liquidity persistence and rule ablation against rollback-only PostgreSQL data."""

from __future__ import annotations

import ast
import json
import os
import subprocess
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import MethodType
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

import vestry.ledger.repositories.analytics as analytics_module
from vestry.ledger.db import ledger_unit_of_work_scope
from vestry.ledger.models import AccountModel, LedgerModel
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Requires a local PostgreSQL test DSN",
)
BASELINE = "0f5429396"
DAY = date(2026, 9, 14)


def _old_rule(*, remove_names=False, remove_type=False):
    source = subprocess.check_output(
        ["git", "show", f"{BASELINE}:vestry/ledger/repositories/analytics.py"],
        text=True,
    )
    owner = next(
        n
        for n in ast.parse(source).body
        if isinstance(n, ast.ClassDef) and n.name == "LedgerAnalyticsRepository"
    )
    method = next(
        n
        for n in owner.body
        if isinstance(n, ast.AsyncFunctionDef) and n.name == "get_net_worth"
    )

    class RemoveRule(ast.NodeTransformer):
        def visit_Assign(self, node):
            if remove_names and any(
                isinstance(t, ast.Name) and t.id == "illiquid_keywords"
                for t in node.targets
            ):
                node.value = ast.Tuple(elts=[], ctx=ast.Load())
            return self.generic_visit(node)

        def visit_If(self, node):
            if (
                remove_type
                and ast.unparse(node.test)
                == "account_type == 'asset' and (not is_illiquid)"
            ):
                node.test = ast.UnaryOp(
                    op=ast.Not(), operand=ast.Name(id="is_illiquid", ctx=ast.Load())
                )
            return self.generic_visit(node)

    tree = ast.fix_missing_locations(
        RemoveRule().visit(ast.Module(body=[method], type_ignores=[]))
    )
    scope = vars(analytics_module).copy()
    exec(compile(tree, "<liquidity-rule-ablation>", "exec"), scope)
    return scope["get_net_worth"]


@pytest.mark.asyncio
async def test_persisted_liquidity_survives_rename_and_replaces_both_old_rules():
    engine = create_async_engine(os.environ["VESTRY_TEST_POSTGRES_DSN"])
    evidence = []
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                async with AsyncSession(
                    bind=connection, expire_on_commit=False
                ) as session:
                    with ledger_unit_of_work_scope(session):
                        owner = f"liquidity-ablation-{uuid4().hex}"
                        ledger = LedgerModel(
                            name="Liquidity ablation",
                            owner_user_id=owner,
                            reporting_currency="HKD",
                        )
                        session.add(ledger)
                        await session.flush()
                        accounts = [
                            AccountModel(
                                ledger_id=ledger.id,
                                name=name,
                                type=kind,
                                currency="HKD",
                                opening_balance=Decimal(amount),
                                opening_balance_as_of=DAY,
                                created_at=datetime(2026, 1, 1, tzinfo=UTC),
                                is_liquid=flag,
                                include_in_net_worth=included,
                            )
                            for name, kind, amount, flag, included in [
                                ("香港滙豐定期存款", "asset", "31000", False, True),
                                ("OKX", "asset", "1000", True, True),
                                ("Card surplus", "credit_card", "500", True, True),
                                ("Debt", "credit_card", "-100", None, True),
                                ("Excluded", "asset", "250", None, False),
                                ("Empty", "asset", "0", None, True),
                            ]
                        ]
                        session.add_all(accounts)
                        await session.flush()
                        repo = LedgerAnalyticsRepository(
                            ledger_id=str(ledger.id), owner_user_id=owner
                        )
                        writes = LedgerAccountRepository(
                            ledger_id=str(ledger.id), owner_user_id=owner
                        )

                        async def capture(label, method=None):
                            result = await (method or repo.get_net_worth)(
                                as_of=DAY, exact=True
                            )
                            evidence.append(
                                {
                                    "case": label,
                                    "assets": str(result["total_assets"]),
                                    "liquid": str(
                                        result["financial_structure"]["liquid_assets"]
                                    ),
                                }
                            )
                            assert result["total_assets"] == Decimal("32500")
                            assert result["total_liabilities"] == Decimal("100")
                            return result

                        for label, names, types, expected in [
                            ("baseline", False, False, "32000"),
                            ("remove_name_rule_only", True, False, "32000"),
                            ("remove_type_rule_only", False, True, "32500"),
                            ("remove_both_without_field", True, True, "32500"),
                        ]:
                            result = await capture(
                                label,
                                MethodType(
                                    _old_rule(remove_names=names, remove_type=types),
                                    repo,
                                ),
                            )
                            assert result["financial_structure"][
                                "liquid_assets"
                            ] == Decimal(expected)

                        for name in (
                            "香港滙豐定期存款",
                            "HSBC time deposit",
                            "Unlocked savings",
                        ):
                            await writes.update_account(str(accounts[0].id), name=name)
                            result = await capture(f"stable_field:{name}")
                            assert result["financial_structure"][
                                "liquid_assets"
                            ] == Decimal("1500")
                            assert sum(
                                Decimal(str(row["value"]))
                                for row in result["assets_breakdown"]
                                if row["is_liquid"] is True
                            ) == Decimal("1500")
                            assert all(
                                row["account_id"] for row in result["assets_breakdown"]
                            )
                            goal = await repo.get_goal_assessment_basis(
                                position_dates=[DAY],
                                flow_start_date=None,
                                flow_end_date=None,
                                flow_buckets=(),
                            )
                            assert goal["positions"][DAY]["financial_structure"][
                                "liquid_assets"
                            ] == Decimal("1500")

                        await writes.update_account(str(accounts[0].id), is_liquid=None)
                        result = await capture("classification_cleared")
                        assert result["financial_structure"]["liquid_assets"] is None
                        goal = await repo.get_goal_assessment_basis(
                            position_dates=[DAY],
                            flow_start_date=None,
                            flow_end_date=None,
                            flow_buckets=(),
                        )
                        assert (
                            goal["positions"][DAY]["financial_structure"][
                                "liquid_assets"
                            ]
                            is None
                        )
                        assert (
                            result["financial_structure"]["liquidity_coverage"]["state"]
                            == "unavailable"
                        )
                        await writes.update_account(
                            str(accounts[0].id), name="Renamed only"
                        )
                        assert (await writes.get_account_by_id(str(accounts[0].id)))[
                            "is_liquid"
                        ] is None
                        await writes.update_account(
                            str(accounts[0].id), is_liquid=False
                        )
                        assert (await capture("classification_restored"))[
                            "financial_structure"
                        ]["liquid_assets"] == Decimal("1500")

                        # Creation and read-back persist all three values. Zero
                        # balances do not disturb the ablation's asset totals.
                        for flag in (True, False, None):
                            created = await writes.create_account(
                                name=f"Created {flag}",
                                currency_code="HKD",
                                is_liquid=flag,
                                business_date=DAY,
                            )
                            assert created["is_liquid"] is flag
                            assert (await writes.get_account_by_id(created["id"]))[
                                "is_liquid"
                            ] is flag

                        # Goal-managed/system accounts need an explicit field too;
                        # classifying them must not unlock their other metadata.
                        accounts[-1].is_system = True
                        await session.flush()
                        system_id = str(accounts[-1].id)
                        assert (
                            await writes.update_account(system_id, is_liquid=False)
                        )["is_liquid"] is False
                        assert (
                            await writes.update_account(
                                system_id, name="Forbidden", is_liquid=True
                            )
                            is None
                        )
                        await session.refresh(accounts[-1])
                        assert accounts[-1].is_liquid is False
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()
    if output := os.getenv("VESTRY_LIQUIDITY_ABLATION_OUTPUT"):
        Path(output).write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2) + "\n"
        )
