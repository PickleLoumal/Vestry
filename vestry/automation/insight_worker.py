"""Lightweight system Automations over the ordinary durable run/attempt queue."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from pydantic_core import to_jsonable_python

from vestry.agents.quant.reports import build_flow_report_parts
from vestry.application.services.budget_plan import BudgetPlanService
from vestry.automation.models import AutomationInsightResult
from vestry.automation.scheduler import AutomationDispatchRequest
from vestry.automation.service import AutomationService
from vestry.domain.financial_metrics import SavingsRate
from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.ledger.analysis_scope import FinancialAnalysisScope
from vestry.ledger.business_date import actor_timezone_scope, ledger_business_date
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode
from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.memories.service import Memories
from vestry.runtime.provider_credentials import (
    load_actor_provider_credentials,
    provider_credentials_scope,
)

logger = get_logger(__name__)


async def read_financial_context(
    repo: LedgerAnalyticsRepository, day: date
) -> dict[str, Any]:
    scope = FinancialAnalysisScope.create(
        ledger_id=await repo.resolved_ledger_id(),
        reporting_currency=await repo.get_reporting_currency(),
        window=CashFlowWindow.resolve(
            months=3, mode=CashFlowWindowMode.COMPLETE_MONTHS, as_of=day
        ),
    )
    flows, payments = await asyncio.gather(
        repo.get_monthly_cashflow(scope=scope),
        repo.get_resilience_floor_inputs(as_of=day),
    )
    currency = payments["currency"]
    payments["total_due"] = float(
        Decimal(str(payments["upcoming_deterministic_payments_30d"]))
        + Decimal(str(payments["minimum_debt_service_30d"]))
    )
    parts = build_flow_report_parts(cash_flow=flows, reporting_currency=currency)
    position = await repo.get_net_worth(
        avg_monthly_expense=parts.average_expense, as_of=day
    )
    return {
        "as_of": day.isoformat(),
        "currency": currency,
        "completed_month_cash_flow": {
            "months": [row["period"] for row in flows],
            "transaction_count": sum(row["transaction_count"] for row in flows),
            "average_monthly_income": str(
                quantize_currency_amount(parts.average_income, currency)
            ),
            "average_monthly_expense": str(
                quantize_currency_amount(parts.average_expense, currency)
            ),
            **SavingsRate.from_flows(
                net=parts.average_income - parts.average_expense,
                income=parts.average_income,
            ).rounded(),
        },
        "net_worth": position["net_worth"],
        "total_liabilities": position["total_liabilities"],
        **position["financial_structure"],
        "upcoming_payments": payments,
    }


async def read_insight_snapshot(
    request: AutomationDispatchRequest, market_data: Any, memories: Memories
) -> dict[str, Any]:
    scope = request.input_scope or {}
    day = date.fromisoformat(scope["date"])
    repo = LedgerAnalyticsRepository(
        owner_user_id=request.user_id, market_data_provider=market_data
    )
    facts, financial_context, language_memory, recent = await asyncio.gather(
        read_insight_facts(request, market_data, repo, day),
        read_financial_context(repo, day),
        asyncio.to_thread(memories.language_context, request.user_id),
        LedgerTransactionRepository(
            owner_user_id=request.user_id, market_data_provider=market_data
        ).get_all(limit=40, max_pages=1, as_of=ledger_business_date()),
    )
    return {
        **facts,
        "financial_context": financial_context,
        "language_context": {
            "memory": language_memory,
            "recent_transaction_descriptions": [tx.description for tx in recent],
        },
    }


async def read_insight_facts(
    request: AutomationDispatchRequest,
    market_data: Any,
    repo: LedgerAnalyticsRepository,
    day: date,
) -> dict[str, Any]:
    scope = request.input_scope or {}
    if scope["kind"] == "budget":
        plan = await BudgetPlanService(
            LedgerBudgetRepository(
                owner_user_id=request.user_id,
                market_data_provider=market_data,
            )
        ).get_plan(month=scope["month"], as_of_date=day)
        return plan.model_dump(
            mode="json",
            include={
                "availability": True,
                "unavailable_reason": True,
                "month": True,
                "as_of_date": True,
                "currency": True,
                "total_amount": True,
                "spent": True,
                "remaining": True,
                "remaining_day_count": True,
                "pace": {
                    "status",
                    "health",
                    "actual_pct",
                    "expected_pct",
                    "expected_amount",
                    "projected_month_end_amount",
                    "eta_date",
                },
                "categories": {
                    "__all__": {
                        "category_name": True,
                        "allocated_amount": True,
                        "spent": True,
                        "remaining": True,
                        "forecast": {
                            "status",
                            "projected_month_end_amount",
                            "pending_amount",
                            "committed_amount",
                            "exhaustion_date",
                        },
                    }
                },
            },
        )
    prior_start = day - timedelta(days=7)
    prior_end = day - timedelta(days=1)
    rows, flows = await asyncio.gather(
        LedgerTransactionRepository(
            owner_user_id=request.user_id, market_data_provider=market_data
        ).get_by_date_range(day, day),
        repo.get_cashflow_period(
            start_date=prior_start,
            end_date=day,
            buckets=((prior_start, prior_end), (day, day)),
        ),
    )
    previous, current = flows["buckets"]
    daily_average = Decimal(str(previous["expense"])) / 7
    included, excluded = [], []
    for tx in rows:
        target = (
            included
            if tx.transaction_type.value in {"income", "expense"}
            and not tx.exclude_from_ei
            else excluded
        )
        target.append(
            {
                "type": tx.transaction_type.value,
                "amount": str(tx.amount),
                "currency": tx.currency,
                "description": tx.description,
                "category": tx.category_path or tx.category_name or tx.category,
                "tags": tx.tags,
                "entry_kind": tx.entry_kind,
                "source_account_type": tx.source_account_type,
                "destination_account_type": tx.destination_account_type,
            }
        )
    return {
        "date": day.isoformat(),
        "day_complete": day < ledger_business_date(),
        "reporting_currency": flows["reporting_currency"],
        "day_totals": {
            "income": str(current["income"]),
            "expense": str(current["expense"]),
        },
        "prior_seven_days": {
            "start": prior_start.isoformat(),
            "end": prior_end.isoformat(),
            "income": str(previous["income"]),
            "expense": str(previous["expense"]),
            "average_daily_expense": str(
                quantize_currency_amount(daily_average, flows["reporting_currency"])
            ),
        },
        "transactions_in_day_totals": included,
        "account_activity_excluded_from_day_totals": excluded,
    }


async def generate_insight(
    request: AutomationDispatchRequest, snapshot: dict[str, Any]
) -> AutomationInsightResult:
    # The scheduler resolves the model. This small writing task uses its direct
    # output mode; ledger readers already supply the financial calculations.
    client = AsyncLLMClient(
        provider=request.provider,
        model=request.model,
        provider_options={**request.options, "thinking": False},
        timeout=60,
    )
    try:
        output = await client.chat(
            messages=[
                {
                    "role": "system",
                    "content": request.instruction
                    + "\nReturn JSON with title and text.",
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        to_jsonable_python(snapshot),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                },
            ],
            max_tokens=4096,
            json_mode=True,
        )
        from vestry.prompts.receipts import record_usage

        record_usage(request.user_id, request.prompt_revision)
        return AutomationInsightResult.model_validate_json(output)
    finally:
        await client.close()


class AutomationInsightWorker:
    """Both insight kinds share queue recovery, retries and this bounded executor."""

    def __init__(
        self,
        *,
        service: AutomationService,
        market_data: Any,
        memories: Memories,
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        self.service = service
        self.market_data = market_data
        self.memories = memories
        self.tasks: set[asyncio.Task] = set()
        # A cold Overview has one budget and seven independent daily summaries.
        self.slots = asyncio.Semaphore(8)
        self.on_finished = on_finished
        self._closed = False

    async def dispatch(self, request: AutomationDispatchRequest) -> bool:
        if self._closed:
            return False
        # Backpressure the scheduler before accepting another leased run. Its
        # serial dispatcher can wait for at most one execution (90s), below the
        # five-minute lease, without accumulating tasks or spending their timer.
        await self.slots.acquire()
        if self._closed:
            self.slots.release()
            return False
        execution = self._execute(request)
        try:
            task = asyncio.create_task(
                execution, name=f"automation-insight:{request.automation_run_id}"
            )
        except BaseException:
            execution.close()
            self.slots.release()
            raise
        self.tasks.add(task)
        task.add_done_callback(self._finished)
        return True

    def _finished(self, task: asyncio.Task) -> None:
        # A done callback also runs if cancellation precedes the coroutine's
        # first instruction; a coroutine finally block cannot cover that case.
        self.tasks.discard(task)
        self.slots.release()
        if self.on_finished is not None:
            self.on_finished()

    async def _execute(self, request: AutomationDispatchRequest) -> None:
        with ledger_owner_scope(request.user_id):
            try:
                # Reads, provider and publication stay below the scheduler lease.
                async with asyncio.timeout(90):
                    credentials = await load_actor_provider_credentials(request.user_id)
                    scope = request.input_scope or {}
                    with (
                        actor_timezone_scope(scope["timezone"]),
                        provider_credentials_scope(credentials),
                        ai_usage_scope(
                            user_id=request.user_id,
                            scenario="automations",
                            run_id=request.chat_run_id,
                        ),
                    ):
                        snapshot = await read_insight_snapshot(
                            request, self.market_data, self.memories
                        )
                        content = await generate_insight(request, snapshot)
                    await self.service.complete_insight(
                        chat_run_id=request.chat_run_id,
                        result=content,
                    )
                    logger.info(
                        "automation_insight_completed",
                        run_id=str(request.automation_run_id),
                        kind=scope["kind"],
                        date=scope["date"],
                    )
            except asyncio.CancelledError:
                # Interrupted workers use the persisted Automation lease.
                raise
            except Exception as exc:
                logger.warning(
                    "automation_insight_failed",
                    run_id=str(request.automation_run_id),
                    error_type=type(exc).__name__,
                )
                await self.service.fail_attempt(
                    chat_run_id=request.chat_run_id, error=str(exc)
                )

    async def close(self) -> None:
        self._closed = True
        pending = tuple(self.tasks)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
