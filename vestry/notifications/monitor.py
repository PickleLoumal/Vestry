"""Recover published Memory changes and evaluate canonical account/budget readings."""

import asyncio
import subprocess
from datetime import UTC, datetime
from functools import partial
from urllib.parse import quote

from vestry.application.services.budget_plan import BudgetPlanService
from vestry.domain.fx import MissingFxRatesError
from vestry.infrastructure.ai_usage import load_ai_token_totals
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.memories.publication import _git, revision
from vestry.memories.wiki import decode_page
from vestry.notifications.store import NotificationEvent, insert_event


def threshold_level(used: float, limit: float, levels=(80, 100)) -> int:
    if limit <= 0:
        return 0
    return max((level for level in levels if used / limit * 100 >= level), default=0)


async def publish_threshold(runtime, user_id, *, source, level, event):
    if not level:
        return
    async with runtime._connection() as conn, conn.transaction():
        await conn.execute(
            """INSERT INTO memory.notification_source_cursors(user_id,source,cursor)
            VALUES ($1,$2,'0') ON CONFLICT DO NOTHING""",
            user_id,
            source,
        )
        previous = await conn.fetchval(
            """SELECT cursor FROM memory.notification_source_cursors
            WHERE user_id=$1 AND source=$2 FOR UPDATE""",
            user_id,
            source,
        )
        if int(previous) >= level:
            return
        await insert_event(conn, user_id, event)
        await conn.execute(
            """UPDATE memory.notification_source_cursors SET cursor=$3
            WHERE user_id=$1 AND source=$2""",
            user_id,
            source,
            str(level),
        )


async def sync_usage(runtime, user_id):
    from vestry.config import get_settings

    today = ledger_business_date()
    month = today.strftime("%Y-%m")
    totals = await load_ai_token_totals(
        user_id=user_id, start_date=today.replace(day=1), end_date=today
    )
    limit = get_settings().account_monthly_token_limit
    level = threshold_level(totals["total_tokens"], limit, (80, 90, 100))
    source = f"usage:{month}:{limit}"
    await publish_threshold(
        runtime,
        user_id,
        source=source,
        level=level,
        event=NotificationEvent(
            event_key=f"{source}:{level}",
            category="usage",
            severity="warning",
            title="Monthly AI allowance reached"
            if level >= 100
            else "AI allowance running low",
            body=f"{totals['total_tokens']:,} of {limit:,} tokens used in {month}.",
            href="/settings/plan-usage",
            occurred_at=datetime.now(UTC),
        ),
    )


async def sync_budget(runtime, user_id, market):
    today = ledger_business_date()
    try:
        plan = await BudgetPlanService(
            LedgerBudgetRepository(market_data_provider=market)
        ).get_plan(month=today.strftime("%Y-%m"), as_of_date=today)
    except MissingFxRatesError:
        # An incomplete cross-currency total cannot establish a threshold.
        return
    if plan.availability != "available" or plan.source_type == "assumed":
        return
    level = threshold_level(plan.spent, plan.total_amount)
    source = f"budget:{plan.ledger_id}:{plan.month}"
    await publish_threshold(
        runtime,
        user_id,
        source=source,
        level=level,
        event=NotificationEvent(
            event_key=f"{source}:{level}",
            category="budget",
            severity="warning",
            title="Monthly budget reached"
            if level >= 100
            else "Monthly budget nearing its limit",
            body=(
                f"{plan.currency} {plan.spent:,.2f} spent of "
                f"{plan.total_amount:,.2f} for {plan.month}."
            ),
            href="/budgeting",
            occurred_at=datetime.now(UTC),
        ),
    )

    for kind, rows in (("category", plan.categories), ("tag", plan.tags)):
        for row in rows:
            identity = row.category_id if kind == "category" else row.tag
            label = row.category_name if kind == "category" else row.tag
            level = threshold_level(row.spent, row.allocated_amount)
            source = f"budget:{plan.ledger_id}:{plan.month}:{kind}:{identity}"
            await publish_threshold(
                runtime,
                user_id,
                source=source,
                level=level,
                event=NotificationEvent(
                    event_key=f"{source}:{level}",
                    category="budget",
                    severity="warning",
                    title=f"{label} budget",
                    body=(
                        f"{plan.currency} {row.spent:,.2f} spent of "
                        f"{row.allocated_amount:,.2f} · {plan.month}"
                    ),
                    href="/budgeting",
                    occurred_at=datetime.now(UTC),
                ),
            )


def memory_batch(root, cursor, *, history=False):
    if not (root / ".git").exists():
        return "empty", []
    head = revision(root)
    if cursor is None and not history:
        return (
            head,
            [],
        )  # Start at installation; never replay the entire old wiki as new.
    commits = (
        _git(
            root,
            "rev-list",
            "--reverse",
            head if cursor in (None, "empty") else f"{cursor}..{head}",
        )
        .decode()
        .splitlines()[:100]
    )
    events = []
    for commit in commits:
        paths = (
            _git(
                root,
                "diff-tree",
                "--root",
                "--no-commit-id",
                "--name-only",
                "-r",
                commit,
            )
            .decode()
            .splitlines()
        )
        changed = [path for path in paths if path.startswith("knowledge/")]
        if changed:
            titles = []
            for path in changed:
                # Read revision metadata, never today's possibly renamed topic.
                try:
                    document = _git(root, "show", f"{commit}:{path}").decode()
                except subprocess.CalledProcessError:
                    document = _git(root, "show", f"{commit}^:{path}").decode()
                meta, _ = decode_page(document)
                titles.append(meta.title)
            timestamp = int(_git(root, "show", "-s", "--format=%ct", commit).strip())
            events.append(
                NotificationEvent(
                    event_key=f"memory:{commit}",
                    category="memory",
                    title=" · ".join(dict.fromkeys(titles)),
                    source_id=commit,
                    body="\n".join(
                        path.removeprefix("knowledge/").removesuffix(".md")
                        for path in changed
                    ),
                    href=(
                        "/memory?topic="
                        + quote(
                            changed[0].removeprefix("knowledge/").removesuffix(".md"),
                            safe="",
                        )
                        if len(changed) == 1 and (root / changed[0]).exists()
                        else "/memory"
                    ),
                    occurred_at=datetime.fromtimestamp(timestamp, UTC),
                )
            )
    return (commits[-1] if commits else head), events


async def sync_memory(runtime, user_id, memories):
    root = memories.home(user_id) / "memories"
    async with runtime._connection() as conn, conn.transaction():
        # Serialize cursor advancement without holding the ledger or publication lock.
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1,0))",
            f"notification-memory:{user_id}",
        )
        cursor = await conn.fetchval(
            """SELECT cursor FROM memory.notification_source_cursors
            WHERE user_id=$1 AND source='memory' """,
            user_id,
        )
        next_cursor, events = await asyncio.to_thread(memory_batch, root, cursor)
        if next_cursor is None or (next_cursor == cursor and not events):
            return
        for event in events:
            await insert_event(conn, user_id, event)
        await conn.execute(
            """INSERT INTO memory.notification_source_cursors(user_id,source,cursor)
            VALUES ($1,'memory',$2) ON CONFLICT (user_id,source)
            DO UPDATE SET cursor=EXCLUDED.cursor""",
            user_id,
            next_cursor,
        )


async def refresh_notifications():
    from vestry.application.services.profiles import ProfileService
    from vestry.config import get_settings
    from vestry.ledger.business_date import actor_timezone_scope
    from vestry.ledger.tenancy import ledger_owner_scope
    from vestry.logging import get_logger
    from vestry.presentation.dependencies.providers import (
        get_app_update_bus,
        get_market_data_engine,
        get_memories,
        get_runtime_store,
    )

    logger = get_logger(__name__)
    try:
        profiles = ProfileService()
        config = get_settings()
        owners = (
            get_app_update_bus().authenticated_user_ids()
            if config.runtime_mode == "local_app"
            else await profiles.list_active_ledger_owner_ids()
            if config.supabase_url
            else [config.default_user_id]
        )
        for user_id in owners:
            try:
                timezone = await profiles.get_timezone(user_id)
                with (
                    ledger_owner_scope(
                        user_id
                        if config.supabase_url or config.runtime_mode == "local_app"
                        else None
                    ),
                    actor_timezone_scope(timezone),
                ):
                    runtime = get_runtime_store()
                    for source, operation in (
                        (
                            "memory",
                            partial(sync_memory, runtime, user_id, get_memories()),
                        ),
                        (
                            "history",
                            partial(sync_history, runtime, user_id, get_memories()),
                        ),
                        ("usage", partial(sync_usage, runtime, user_id)),
                        (
                            "budget",
                            partial(
                                sync_budget, runtime, user_id, get_market_data_engine()
                            ),
                        ),
                    ):
                        try:
                            await operation()
                        except Exception:
                            logger.exception(
                                "notification_source_failed",
                                source=source,
                                user_id=user_id,
                            )
            except Exception:
                logger.exception("notification_owner_failed", user_id=user_id)
    except Exception:
        logger.exception("notification_monitor_failed")


async def sync_history(runtime, user_id, memories):
    """Replay persisted sources in bounded batches into the same inbox.

    Historical records start read; retries never change existing inbox state.
    Each source checkpoints atomically with its inserts. No financial writes.
    """
    from sqlalchemy import text

    from vestry.ledger.db import session_scope
    from vestry.ledger.tenancy import get_ledger_owner_user_id

    for source in ("automation", "recurring", "memory"):
        key = (
            f"history-v2:{source}"
            if source in ("memory", "recurring")
            else f"history-v1:{source}"
        )
        async with runtime._connection() as conn, conn.transaction():
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended($1,0))",
                f"{user_id}:{key}",
            )
            cursor = await conn.fetchval(
                "SELECT cursor FROM memory.notification_source_cursors "
                "WHERE user_id=$1 AND source=$2",
                user_id,
                key,
            )
            if cursor == "done":
                continue
            events = []
            if source == "automation":
                rows = await conn.fetch(
                    """SELECT r.id, r.status, r.automation_id, r.completed_at,
                        COALESCE(a.name,'Automation') AS name
                    FROM memory.automation_runs r
                    LEFT JOIN memory.automations a ON a.id=r.automation_id
                    WHERE r.user_id=$1 AND a.kind='user' AND r.status IN ('succeeded','failed')
                        AND r.completed_at IS NOT NULL AND r.id::text > $2
                    ORDER BY r.id::text LIMIT 100""",
                    user_id,
                    cursor or "",
                )
                for row in rows:
                    events.append(
                        NotificationEvent(
                            event_key=f"automation:{row['id']}:{row['status']}",
                            category="automation",
                            severity="info"
                            if row["status"] == "succeeded"
                            else "error",
                            title=row["name"],
                            body=row["name"],
                            href=f"/automations/{row['automation_id']}",
                            occurred_at=row["completed_at"],
                        )
                    )
                next_cursor = str(rows[-1]["id"]) if len(rows) == 100 else "done"
            elif source == "recurring":
                async with session_scope() as session:
                    rows = (
                        (
                            await session.execute(
                                text("""
                        SELECT t.id, t.source_type AS category, t.source_id,
                            t.description, t.created_at, t.date,
                            COALESCE(fx.original_amount,t.amount) AS payment_amount,
                            COALESCE(fx.original_currency,t.currency)
                                AS payment_currency
                        FROM current_transactions t JOIN ledgers l ON l.id=t.ledger_id
                        LEFT JOIN fx_execution_contexts fx
                            ON fx.journal_entry_id=t.journal_entry_id
                            AND fx.ledger_id=t.ledger_id
                        WHERE l.owner_user_id IS NOT DISTINCT FROM :owner
                            AND t.id::text > :cursor
                            -- Outbox-owned occurrences are live notifications. A
                            -- concurrent history pass must not mark them read.
                            AND NOT EXISTS (
                                SELECT 1 FROM automation_event_outbox o
                                WHERE o.ledger_id=t.ledger_id
                                    AND o.user_id=:user_id
                                    AND o.event_type='notification.recurring_posted'
                                    AND o.source_ref=t.id::text
                            )
                            AND ((t.source_type='subscription'
                                AND t.entry_kind='subscription_charge')
                                OR (t.source_type='installment'
                                AND t.entry_kind='installment_charge'
                                    AND EXISTS (SELECT 1
                                    FROM installment_payment_requests p
                                        WHERE p.transaction_id=t.id
                                    AND p.idempotency_key
                                        LIKE 'auto:installment:%')))
                        ORDER BY t.id::text LIMIT 100
                    """),
                                {
                                    "owner": get_ledger_owner_user_id(),
                                    "user_id": user_id,
                                    "cursor": cursor or "",
                                },
                            )
                        )
                        .mappings()
                        .all()
                    )
                for row in rows:
                    events.append(
                        NotificationEvent(
                            event_key=f"{row['category']}:posted:{row['id']}",
                            category=row["category"],
                            source_id=row["source_id"],
                            title=row["description"]
                            if row["category"] == "subscription"
                            else f"{row['category'].title()} payment posted",
                            payment_amount=row["payment_amount"]
                            if row["category"] == "subscription"
                            else None,
                            payment_currency=row["payment_currency"]
                            if row["category"] == "subscription"
                            else None,
                            payment_date=row["date"]
                            if row["category"] == "subscription"
                            else None,
                            body=row["description"],
                            href=f"/transactions?transaction_id={row['id']}",
                            occurred_at=row["created_at"],
                        )
                    )
                next_cursor = str(rows[-1]["id"]) if len(rows) == 100 else "done"
            else:
                root = memories.home(user_id) / "memories"
                next_cursor, events = await asyncio.to_thread(
                    memory_batch, root, cursor, history=True
                )
                if next_cursor == cursor or next_cursor == "empty":
                    next_cursor = "done"
            for event in events:
                await insert_event(conn, user_id, event, historical=True)
            await conn.execute(
                """INSERT INTO memory.notification_source_cursors(user_id,source,cursor)
                VALUES ($1,$2,$3) ON CONFLICT(user_id,source)
                DO UPDATE SET cursor=EXCLUDED.cursor""",
                user_id,
                key,
                next_cursor,
            )
