"""Production model/tool loop, proposal store and account writers on PostgreSQL.

Only provider output is scripted so every writable field is covered repeatably.
All test rows are rolled back; no application data is changed.
"""

import json
import os
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
)
from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER as PROVIDER,
)
from tests.support.responses import assistant_message_events
from tests.support.vql_commands import command_harness
from vestry.application.services.ledger_commands import service as command_service
from vestry.application.services.ledger_commands.context import command_request_scope
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.ledger.db import ledger_unit_of_work_scope
from vestry.ledger.models import (
    AccountModel,
    AccountReconciliationModel,
    CreditCardProfileModel,
    LedgerModel,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.orchestrator.tool_pool import ToolRegistry, compile_tool_execution_snapshot
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tool_search import CapabilitySearchHandler
from vestry.orchestrator.tools.registry import create_tool_registry
from vestry.orchestrator.tools.spec import _tool_search_def
from vestry.presentation.dependencies.auth import get_current_user
from vestry.presentation.dependencies.ledger import get_account_repository
from vestry.presentation.routers import accounts as accounts_router
from vestry.runtime.json_types import thaw_json_value
from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeToolEnd

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires PostgreSQL"
)


class ScriptedProvider:
    def __init__(self, calls):
        self.calls = calls
        self.turn = 0

    async def create(self, **_kwargs):
        self.turn += 1

        async def stream():
            if self.turn == 1:
                yield ResponseToolCall(
                    call_id="account-search",
                    tool_name="tool_search",
                    arguments=json.dumps({"query": "vql_propose"}),
                )
            elif self.turn == 2:
                for index, (name, args) in enumerate(self.calls):
                    domain, action = name.split(".")
                    yield ResponseToolCall(
                        call_id=f"account-{index}",
                        tool_name="vql_propose",
                        arguments=json.dumps(
                            {
                                "domain": domain,
                                "action": action,
                                "parameters": args,
                            }
                        ),
                    )
            else:
                for event in assistant_message_events("Review the account proposals."):
                    yield event
            yield ResponseCompleted(response_id=f"account-turn-{self.turn}", usage={})

        return stream()


@pytest.fixture
async def chat_case(monkeypatch):
    monkeypatch.setattr(command_service.settings, "proposal_store_backend", "postgres")
    engine = create_async_engine(os.environ["VESTRY_TEST_POSTGRES_DSN"])
    async with engine.connect() as connection:
        transaction = await connection.begin()
        try:
            async with AsyncSession(bind=connection, expire_on_commit=False) as db:
                owner = str(uuid4())
                with (
                    ledger_unit_of_work_scope(db),
                    ledger_owner_scope(owner),
                    command_request_scope(session_id=str(uuid4()), actor=owner),
                ):
                    ledger = LedgerModel(
                        name="Chat runtime test",
                        owner_user_id=owner,
                        reporting_currency="HKD",
                    )
                    db.add(ledger)
                    await db.flush()
                    service = command_service.build_proposal_service(
                        market_data_provider=PROVIDER
                    )
                    full_catalog = create_tool_registry(
                        proposal_service=service,
                        analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
                        market_data_provider=PROVIDER,
                        web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
                    )
                    # This fixture tests account proposals, not sandbox/web
                    # execution. Publish exactly the capabilities it owns.
                    search = CapabilitySearchHandler()
                    catalog = ToolRegistry(
                        tool_defs=(
                            full_catalog.get("vql_propose"),
                            _tool_search_def(handler=search),
                        )
                    )
                    search.bind_registry(catalog)
                    registry = compile_tool_execution_snapshot(catalog)

                    async def run(
                        calls,
                        *,
                        live_query=None,
                        effort=None,
                        provider_client=None,
                        expected_rejections=0,
                    ):
                        runtime_registry = registry.with_runtime_handlers(
                            build_runtime_tool_handlers(
                                custom_tool_handlers=registry.registry.handlers,
                                registry=registry.registry,
                                request_ctx=registry.request,
                                tool_defs=registry.tool_defs,
                                attribution_run=AttributionRun(
                                    run_id=str(uuid4()),
                                    session_id="account-runtime-test",
                                ),
                            )
                        )
                        client = provider_client or ScriptedProvider(calls)
                        model = "account-contract-replay"
                        instructions = None
                        if live_query:
                            from vestry.config import settings
                            from vestry.infrastructure.clients import deepseek_responses
                            from vestry.orchestrator.prompts.system import (
                                build_unified_system_prompt,
                            )

                            client = deepseek_responses.DeepSeekResponsesClient(
                                api_key=settings.deepseek_api_key, timeout=90
                            )
                            model = settings.deepseek_model
                            from vestry.runtime.loop.execution import (
                                _derive_permission_summary,
                            )

                            instructions = build_unified_system_prompt(
                                permissions=_derive_permission_summary(runtime_registry)
                            )
                        events = [
                            event
                            async for event in ModelToolLoop(
                                client=client, tool_registry=runtime_registry
                            ).run(
                                model=model,
                                instructions=instructions,
                                reasoning={"effort": effort} if effort else None,
                                max_tool_calls=15,
                                input=[
                                    {
                                        "role": "user",
                                        "content": live_query or "Change my accounts",
                                    }
                                ],
                                runtime_metadata={
                                    "session_id": "account-runtime-test",
                                    "actor": owner,
                                },
                            )
                        ]
                        if live_query:
                            await client.close()
                        results = [
                            thaw_json_value(event.output)
                            for event in events
                            if isinstance(event, RuntimeToolEnd)
                            and event.tool_name != "tool_search"
                            and (
                                not live_query
                                or "proposal_group" in thaw_json_value(event.output)
                            )
                        ]
                        assert len(results) == len(calls)
                        rejected = [r for r in results if r.get("error")]
                        assert len(rejected) == expected_rejections, rejected
                        for result in rejected:
                            assert result["error_code"] == "tool_input_contract_invalid"
                        results = [r for r in results if not r.get("error")]
                        groups = []
                        for result in results:
                            assert "proposal_group" in result, result
                            group = result["proposal_group"]
                            approved = await service.approve_all(
                                group["group_id"],
                                actor=owner,
                                expected_version=group["version"],
                            )
                            assert approved.status == "approved", approved
                            groups.append(approved)
                        return groups

                    yield (
                        db,
                        owner,
                        run,
                        LedgerAccountRepository(
                            owner_user_id=owner, market_data_provider=PROVIDER
                        ),
                    )
        finally:
            await transaction.rollback()
    await engine.dispose()


@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_LIVE_DEEPSEEK"), reason="Opt-in real provider calls"
)
async def test_live_deepseek_reschedules_selected_subscription(chat_case):
    from vestry.ledger.models import SubscriptionScheduleRevisionModel
    from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository

    db, owner, run, accounts = chat_case
    today = date(2026, 11, 17)
    account = await accounts.create_account(
        name="Fixture account",
        currency_code="HKD",
        opening_balance=Decimal("0"),
        opening_balance_as_of=today,
    )
    repository = LedgerSubscriptionRepository(
        owner_user_id=owner, market_data_provider=PROVIDER
    )
    (plan,) = await repository.apply_changes(
        [
            {
                "action": "create",
                "name": "Sample Monthly",
                "amount": "88.00",
                "currency": "HKD",
                "account_id": account["id"],
                "tags": [],
                "auto_post": False,
                "schedule": {
                    "frequency": "monthly",
                    "subscription_date": date(2026, 11, 18),
                    "timezone": "Asia/Hong_Kong",
                },
            }
        ],
        as_of=today,
    )
    await run(
        [None],
        effort="none",
        live_query=(
            f"今天 2026-11-17。订阅 Sample Monthly 的 ID 已核对为 {plan['id']}。"
            "每月 88.00 HKD。原开始日期 2026-11-18。时区 Asia/Hong_Kong。请将开始日期"
            "改成 2026-12-20。其余都保持原样。"
        ),
    )
    await db.flush()
    revision = (
        await db.scalars(
            select(SubscriptionScheduleRevisionModel).where(
                SubscriptionScheduleRevisionModel.subscription_id
                == UUID(str(plan["id"])),
                SubscriptionScheduleRevisionModel.effective_until.is_(None),
            )
        )
    ).one()
    assert revision.subscription_date == date(2026, 12, 20)
    assert revision.frequency == "monthly"
    assert revision.timezone == "Asia/Hong_Kong"
    result = await repository.get_by_id(
        str(plan["id"]), as_of=revision.subscription_date
    )
    assert result["amount"] == Decimal("88.00")
    assert result["auto_post"] is False


FIELD_CASES = [
    ("name", "Renamed"),
    ("currency_code", "USD"),
    ("account_type", "liability"),
    ("is_liquid", False),
    ("debt_class", "mortgage"),
    ("opening_balance", "1234567890123.45"),
    ("opening_balance_as_of", "2026-01-02"),
    ("display_order", 7),
    ("include_net_worth", False),
    ("notes", "Changed"),
    ("card_network", "mastercard"),
    ("card_last4", "9876"),
    ("credit_card.issuer", "New issuer"),
    ("credit_card.credit_limit", "1234567890123.45"),
    ("credit_card.default_funding_account_id", "funding"),
    ("credit_card.repayment_behavior", "custom"),
    ("credit_card.apr", 18.75),
    ("credit_card.planned_monthly_payment", "100.25"),
]


@pytest.mark.parametrize("field,value", FIELD_CASES)
async def test_runtime_updates_each_writable_field(chat_case, field, value):
    db, _owner, run, repo = chat_case
    kind = (
        "credit_card"
        if field.startswith("credit_card.")
        else "liability"
        if field == "debt_class"
        else "asset"
    )
    current = await repo.create_account(
        name="Original",
        currency_code="HKD",
        account_type=kind,
        opening_balance_as_of=date(2026, 1, 1),
        notes="Keep",
        card_last4="1234",
        **{
            "credit_card": {
                "issuer": "Original issuer",
                "credit_limit": Decimal("10000"),
                "statement_day": 14,
                "payment_due_day": 8,
            }
        }
        if kind == "credit_card"
        else {},
    )
    if value == "funding":
        value = (await repo.create_account(name="Funding", currency_code="HKD"))["id"]
    fields = (
        {"credit_card": {field.split(".")[1]: value}}
        if "." in field
        else {field: value}
    )
    await run(
        [
            (
                "account.change",
                {"action": "update", "account_id": current["id"], "fields": fields},
            )
        ]
    )
    account = await repo.get_account_by_id(current["id"])
    mapped = {"account_type": "type"}
    actual = (
        account["credit_card"][field.split(".")[1]]
        if "." in field
        else getattr(await db.get(AccountModel, UUID(current["id"])), field)
        if field in {"opening_balance", "display_order"}
        else account[mapped.get(field, field)]
    )
    if field in (
        "opening_balance",
        "credit_card.credit_limit",
        "credit_card.planned_monthly_payment",
        "credit_card.apr",
    ):
        stored = await db.get(AccountModel, UUID(current["id"]))
        actual = (
            stored.opening_balance
            if field == "opening_balance"
            else getattr(
                (
                    await db.execute(
                        select(CreditCardProfileModel).where(
                            CreditCardProfileModel.account_id == UUID(current["id"])
                        )
                    )
                ).scalar_one(),
                field.split(".")[1],
            )
        )
        assert actual == Decimal(str(value))
    else:
        assert str(actual) == str(value)
    if field != "notes":
        assert account["notes"] == "Keep"
    if field != "card_last4":
        assert account["card_last4"] == "1234"


async def test_credit_card_http_preserves_unknown_calendar_and_opens_exact_preview(
    chat_case,
):
    _db, owner, _run, repo = chat_case
    app = FastAPI()
    app.include_router(accounts_router.router, prefix="/accounts")
    app.dependency_overrides[get_current_user] = lambda: owner
    app.dependency_overrides[get_account_repository] = lambda: repo
    payload = {
        "name": "HSBC Visa",
        "currency_code": "HKD",
        "account_type": "credit_card",
        "card_network": "visa",
        "card_last4": "1234",
        "opening_balance": "123.45",
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://vestry.test"
    ) as client:
        for index, profile in enumerate(
            (None, {}, {"closing_date": None, "due_date": None})
        ):
            response = await client.post(
                "/accounts/",
                json={
                    **payload,
                    "name": f"Card awaiting calendar {index}",
                    "credit_card": profile,
                },
            )
            assert response.status_code == 200, response.text
            saved = response.json()["account"]
            assert saved["type"] == "credit_card"
            assert saved["current_balance"] == -123.45
            preview = await client.get(f"/accounts/{saved['id']}/preview")
            terms = preview.json()["account"]["credit_card"]
            if profile is not None:
                assert terms["next_statement_amount"] is None
                assert terms["statement_day"] == profile.get("statement_day")
                assert terms["payment_due_day"] == profile.get("payment_due_day")
            else:
                assert terms is None
        response = await client.post(
            "/accounts/",
            json={
                **payload,
                "credit_card": {"closing_date": "2026-01-31", "due_date": "2026-02-15"},
            },
        )
        assert response.status_code == 200, response.text
        account_id = response.json()["account"]["id"]
        preview = await client.get(f"/accounts/{account_id}/preview")
        assert preview.status_code == 200, preview.text
        saved = preview.json()["account"]
        assert saved["id"] == account_id
        assert saved["name"] == "HSBC Visa"
        assert saved["current_balance"] == -123.45
        assert saved["card_last4"] == "1234"
        assert saved["credit_card"]["statement_day"] == 31
        assert saved["credit_card"]["payment_due_day"] == 15
        for field in ("closing_date", "due_date"):
            rejected = await client.put(
                f"/accounts/{account_id}",
                json={"credit_card": {field: "2026-03-15"}},
            )
            assert rejected.status_code == 422, rejected.text
        unchanged = await client.get(f"/accounts/{account_id}/preview")
        assert unchanged.json()["account"]["name"] == "HSBC Visa"
        assert unchanged.json()["account"]["credit_card"]["statement_day"] == 31
        assert unchanged.json()["account"]["credit_card"]["payment_due_day"] == 15


async def test_runtime_multi_card_add_update_delete(chat_case):
    _db, _owner, run, repo = chat_case
    await run(
        [
            (
                "account.change",
                {
                    "action": "create",
                    "fields": {
                        "name": name,
                        "currency_code": "HKD",
                        "account_type": "credit_card",
                        "credit_card": {
                            "closing_date": "2026-09-14",
                            "due_date": "2026-10-08",
                        },
                    },
                },
            )
            for name in ("Card A", "Card B")
        ]
    )
    cards = {a["name"]: a for a in await repo.list_accounts()}
    await run(
        [
            (
                "account.change",
                {
                    "action": "update",
                    "account_id": cards[name]["id"],
                    "fields": {"name": name + " updated", "card_last4": last4},
                },
            )
            for name, last4 in [("Card A", "1111"), ("Card B", "2222")]
        ]
    )
    for name, last4 in [("Card A", "1111"), ("Card B", "2222")]:
        actual = await repo.get_account_by_id(cards[name]["id"])
        assert actual["name"] == name + " updated" and actual["card_last4"] == last4
    await run(
        [("account.change", {"action": "delete", "account_id": cards["Card B"]["id"]})]
    )
    assert await repo.get_account_by_id(cards["Card B"]["id"]) is None


async def test_credit_date_edit_preserves_confirmed_and_reprojects_open_statement(
    chat_case,
):
    db, owner, run, repo = chat_case
    card = await repo.create_account(
        name="Dated card",
        currency_code="HKD",
        account_type="credit_card",
        opening_balance=Decimal("-1000"),
        opening_balance_as_of=date(2026, 9, 1),
        credit_card={"statement_day": 14, "payment_due_day": 8},
    )
    statements = CreditCardStatementRepository(owner_user_id=owner)
    stored = await db.get(AccountModel, UUID(card["id"]))
    stored.created_at = datetime(2026, 9, 1, tzinfo=UTC)
    await db.flush()
    await statements.create_confirmed_statement(
        account_id=card["id"],
        statement_balance=Decimal("1000"),
        minimum_payment_due=Decimal("50"),
        closing_date=date(2026, 9, 14),
        due_date=date(2026, 10, 8),
        as_of=date(2026, 10, 4),
    )
    before = await statements.list_statements(card["id"], as_of=date(2026, 10, 4))
    closed = {s["id"]: s for s in before if s["is_confirmed"]}
    assert closed
    await run(
        [
            (
                "account.change",
                {
                    "action": "update",
                    "account_id": card["id"],
                    "fields": {
                        "credit_card": {
                            "closing_date": "2026-10-19",
                            "due_date": "2026-10-20",
                        }
                    },
                },
            )
        ]
    )
    after = await statements.list_statements(card["id"], as_of=date(2026, 10, 4))
    for previous in closed.values():
        actual = next(s for s in after if s["id"] == previous["id"])
        for key in ("closing_date", "due_date", "statement_balance"):
            assert actual[key] == previous[key]
    upcoming = next(s for s in after if s["is_open"])
    assert upcoming["closing_date"] == "2026-10-19"
    assert upcoming["due_date"] == "2026-10-20"


async def test_runtime_balance_uses_existing_reconciliation_channel(chat_case):
    db, _owner, run, repo = chat_case
    account = await repo.create_account(
        name="Recon card",
        currency_code="HKD",
        opening_balance=Decimal("100.00"),
        opening_balance_as_of=date(2026, 1, 1),
    )
    await run(
        [
            (
                "account.reconcile",
                {
                    "items": [
                        {
                            "account_id": account["id"],
                            "target_balance": "150.25",
                            "date": "2026-10-04",
                        }
                    ]
                },
            )
        ]
    )
    actual = await repo.get_account_by_id(account["id"])
    assert Decimal(str(actual["current_balance"])) == Decimal("150.25")
    stored = await db.get(AccountModel, UUID(account["id"]))
    assert stored.opening_balance == Decimal("100.00")
    reconciliation = (
        await db.execute(
            select(AccountReconciliationModel).where(
                AccountReconciliationModel.account_id == stored.id
            )
        )
    ).scalar_one()
    assert reconciliation.trigger_source == "chat_account_reconciliation"


@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_LIVE_DEEPSEEK"), reason="Opt-in real provider calls"
)
@pytest.mark.parametrize("effort", ["none", "high"])
async def test_live_deepseek_multi_card_and_balance_routing(chat_case, effort):
    _db, _owner, run, repo = chat_case
    account = await repo.create_account(
        name="Live routing account",
        currency_code="HKD",
        opening_balance=Decimal("100.00"),
        opening_balance_as_of=date(2026, 1, 1),
    )
    query = (
        f"Reconcile account {account['id']} (Live routing account) to HKD 150.25 "
        "as of 2026-10-04. "
        "Add two HKD credit cards: Live Card A, Visa ending 1111, limit 5000.25, "
        "closing date 2026-10-14 and due date 2026-11-08; and Live Card B, "
        "Mastercard ending 2222, limit 7000.75, closing date 2026-10-19 "
        "and due date 2026-11-20."
    )
    groups = await run([None] * 3, live_query=query, effort=effort)
    assert sorted(g.kind for g in groups) == [
        "account_change",
        "account_change",
        "account_reconciliation",
    ]
    actual = await repo.get_account_by_id(account["id"])
    assert Decimal(str(actual["current_balance"])) == Decimal("150.25")
    cards = {a["name"]: a for a in await repo.list_accounts()}
    for name, last4, limit, day, due in [
        ("Live Card A", "1111", 5000.25, 14, 8),
        ("Live Card B", "2222", 7000.75, 19, 20),
    ]:
        card = cards[name]
        assert card["card_last4"] == last4
        assert card["credit_card"]["credit_limit"] == limit
        assert card["credit_card"]["statement_day"] == day
        assert card["credit_card"]["payment_due_day"] == due


async def test_runtime_create_card_with_seed_statement(chat_case):
    _db, owner, run, repo = chat_case
    await run(
        [
            (
                "account.change",
                {
                    "action": "create",
                    "fields": {
                        "name": "Seeded card",
                        "currency_code": "HKD",
                        "account_type": "credit_card",
                        "opening_balance": "-1000.25",
                        "opening_balance_as_of": "2026-09-14",
                        "credit_card": {
                            "issuer": "Issuer",
                            "closing_date": "2026-09-14",
                            "due_date": "2026-10-08",
                        },
                        "seed_statement": {
                            "statement_balance": "1000.25",
                            "minimum_due": "50.25",
                            "closing_date": "2026-09-14",
                            "due_date": "2026-10-08",
                        },
                    },
                },
            )
        ]
    )
    card = next(a for a in await repo.list_accounts() if a["name"] == "Seeded card")
    statements = await CreditCardStatementRepository(
        owner_user_id=owner
    ).list_statements(card["id"], as_of=date(2026, 10, 4))
    seeded = next(s for s in statements if s["closing_date"] == "2026-09-14")
    assert seeded["is_confirmed"]
    assert seeded["statement_balance"] == 1000.25
    assert seeded["minimum_payment_due"] == 50.25


async def test_runtime_clears_fields_without_overwriting_omitted_values(chat_case):
    _db, _owner, run, repo = chat_case
    card = await repo.create_account(
        name="Clear card",
        currency_code="HKD",
        account_type="credit_card",
        notes="Remove",
        card_last4="1234",
        credit_card={
            "issuer": "Remove",
            "credit_limit": Decimal("5000"),
            "statement_day": 14,
            "payment_due_day": 8,
        },
    )
    await run(
        [
            (
                "account.change",
                {
                    "action": "update",
                    "account_id": card["id"],
                    "fields": {
                        "notes": None,
                        "card_last4": None,
                        "credit_card": {"issuer": None},
                    },
                },
            )
        ]
    )
    actual = await repo.get_account_by_id(card["id"])
    assert actual["notes"] is None and actual["card_last4"] is None
    assert actual["credit_card"]["issuer"] is None
    assert actual["credit_card"]["credit_limit"] == 5000
    assert actual["credit_card"]["statement_day"] == 14


async def test_credit_card_identity_can_be_approved_before_calendar_is_known(chat_case):
    db, _owner, run, repo = chat_case
    fields = {
        "name": "Card awaiting calendar",
        "account_type": "credit_card",
        "currency_code": "HKD",
    }
    groups = await run([("account.change", {"action": "create", "fields": fields})])
    assert len(groups) == 1 and groups[0].status == "approved"
    cards = [a for a in await repo.list_accounts() if a["name"] == fields["name"]]
    assert len(cards) == 1 and cards[0]["type"] == "credit_card"
    assert cards[0]["credit_card"] is None
    groups = await run(
        [
            (
                "account.change",
                {
                    "action": "update",
                    "account_id": cards[0]["id"],
                    "fields": {
                        "credit_card": {
                            "closing_date": "2026-09-14",
                            "due_date": "2026-10-08",
                        }
                    },
                },
            )
        ]
    )
    assert len(groups) == 1 and groups[0].status == "approved"
    profile = await db.scalar(
        select(CreditCardProfileModel).where(
            CreditCardProfileModel.account_id == UUID(cards[0]["id"])
        )
    )
    assert profile.statement_day == 14 and profile.payment_due_day == 8
    foreign = LedgerAccountRepository(
        owner_user_id=str(uuid4()), market_data_provider=PROVIDER
    )
    assert await foreign.get_account_by_id(cards[0]["id"]) is None


@pytest.mark.parametrize("profile_fields", [None, {}, {"statement_day": 14}])
async def test_read_tools_keep_accounts_with_incomplete_card_calendar(
    chat_case, profile_fields
):
    from vestry.application.services.ledger_read_contract import (
        LedgerAccountsReadResponse,
        LedgerCardStatementReadResponse,
        LedgerCreditCardPaymentOptionsReadResponse,
        LedgerUpcomingPaymentsReadResponse,
    )
    from vestry.application.services.ledger_reads import LedgerReadService

    db, owner, _run, accounts = chat_case
    missing = AccountModel(
        ledger_id=UUID(await accounts.resolved_ledger_id()),
        name="Card awaiting dates",
        type="credit_card",
        currency="HKD",
        opening_balance=Decimal("-123.45"),
        opening_balance_as_of=date(2026, 9, 1),
    )
    db.add(missing)
    await db.flush()
    if profile_fields is not None:
        db.add(CreditCardProfileModel(account_id=missing.id, **profile_fields))
        await db.flush()
    reader = LedgerReadService(market_data_provider=PROVIDER, account_repo=accounts)
    statements = CreditCardStatementRepository(owner_user_id=owner)
    assert await statements.list_statements(str(missing.id)) == []
    summary = await reader.accounts_summary()
    LedgerAccountsReadResponse.model_validate(summary)
    assert Decimal(str(summary["accounts"][0]["current_balance"])) == Decimal("-123.45")
    preview = await reader.card_statement_preview(account_id=str(missing.id))
    LedgerCardStatementReadResponse.model_validate(preview)
    assert preview["cards"][0]["pending_statement"] is None
    payment = await reader.credit_card_payment_options(account_id=str(missing.id))
    LedgerCreditCardPaymentOptionsReadResponse.model_validate(payment)
    assert payment["availability"]["state"] == "unavailable"
    assert payment["cards"][0]["payable_statements"] == []
    scheduled = await accounts.create_account(
        name="Scheduled card",
        account_type="credit_card",
        currency_code="HKD",
        opening_balance=Decimal("-456.78"),
        opening_balance_as_of=date(2026, 9, 1),
        credit_card={"statement_day": 14, "payment_due_day": 8},
    )
    scheduled_row = await db.get(AccountModel, UUID(scheduled["id"]))
    scheduled_row.created_at = datetime(2026, 9, 1, tzinfo=UTC)
    await db.flush()
    upcoming = await reader.upcoming_payments(as_of=date(2026, 10, 4), horizon_days=45)
    LedgerUpcomingPaymentsReadResponse.model_validate(upcoming)
    assert upcoming["availability"]["state"] == "partial"
    assert upcoming["obligations"]
    assert upcoming["availability"]["issues"][0]["source_id"] == str(missing.id)
    assert upcoming["availability"]["issues"][0]["code"] == "missing_card_schedule"
    assert upcoming["source_currency_totals"] == [
        {
            "source_type": "card_statement",
            "currency": "HKD",
            "payment_effect": "cash_payment",
            "amount": Decimal("456.78"),
            "count": 1,
        }
    ]


@pytest.mark.parametrize("setup", ["create", "update", "undated", "legacy"])
async def test_zero_opening_balance_keeps_later_backdated_postings(chat_case, setup):
    from vestry.application.services.transaction_write import LedgerTransactionModule
    from vestry.ledger.services.account_balance import compute_account_balance_series

    db, owner, _run, repo = chat_case
    opening_date = date(2026, 6, 22)
    account = await repo.create_account(
        name="Zero opening regression",
        currency_code="HKD",
        opening_balance=Decimal("0"),
        opening_balance_as_of=opening_date if setup in {"create", "legacy"} else None,
    )
    if setup == "update":
        await repo.update_account(
            account["id"],
            opening_balance=Decimal("0"),
            opening_balance_as_of=opening_date,
        )
    stored = await db.get(AccountModel, UUID(account["id"]))
    if setup == "legacy":
        stored.opening_balance_recorded_at = None
        await db.flush()
    elif setup != "undated":
        assert stored.opening_balance_recorded_at is not None
    module = LedgerTransactionModule(owner_user_id=owner, market_data_provider=PROVIDER)
    for kind, amount, day in [
        ("expense", "303.07", opening_date),
        ("income", "118.87", date(2026, 6, 23)),
    ]:
        await module.create(
            {
                "type": kind,
                "amount": amount,
                "currency": "HKD",
                "date": day,
                "source_account_id": account["id"],
                "description": "Synthetic regression",
            }
        )
    expected = Decimal("118.87") if setup == "legacy" else Decimal("-184.20")
    current = await repo.get_account_by_id(account["id"])
    assert Decimal(str(current["current_balance"])) == expected
    series = await compute_account_balance_series(
        session=db,
        ledger_id=stored.ledger_id,
        accounts=[stored],
        as_of_dates=[date(2026, 6, 23)],
    )
    assert series[date(2026, 6, 23)][stored.id] == expected


@pytest.mark.parametrize("nested", [False, True])
async def test_category_batch_approval_writes_all_reviewed_categories(
    chat_case, nested
):
    from vestry.ledger.repositories.category import LedgerCategoryRepository

    _db, owner, _run, _repo = chat_case
    categories = LedgerCategoryRepository(owner_user_id=owner)
    parent = await categories.create(name="Parent") if nested else None
    service = command_service.build_proposal_service(market_data_provider=PROVIDER)
    _, handlers = command_harness(service, market_data_provider=PROVIDER)
    result = await handlers["category.change"](
        {
            "changes": [
                {
                    "action": "create",
                    "name": name,
                    "parent_id": parent["id"] if parent else None,
                }
                for name in ["Dining", "Travel", "Peer payments"]
            ]
        },
        session_id="batch-regression",
        actor=owner,
    )
    group = result["proposal_group"]
    assert len(await categories.list_categories()) == int(nested)
    approved = await service.approve_all(
        group["group_id"], actor=owner, expected_version=group["version"]
    )
    assert approved.status == "approved", approved
    assert len(approved.items) == 3
    assert len(await categories.list_categories()) == 3 + int(nested)
