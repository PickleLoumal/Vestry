"""Inbox persistence. Event identity is independent of delivery/read state."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

Category = Literal[
    "memory", "subscription", "installment", "budget", "usage", "automation"
]


class NotificationEvent(BaseModel):
    event_key: str = Field(min_length=1, max_length=255)
    category: Category
    severity: Literal["info", "warning", "error"] = "info"
    title: str
    body: str
    href: str = Field(pattern=r"^/[^/]")
    occurred_at: datetime
    source_id: str | None = None
    payment_amount: float | None = None
    payment_currency: str | None = None
    payment_date: date | None = None


class Notification(NotificationEvent):
    id: int
    read_at: datetime | None
    favorite: bool = False
    snoozed_until: datetime | None = None


class NotificationPage(BaseModel):
    items: list[Notification]
    next_cursor: int | None
    unread_count: int
    next_snooze_seconds: float | None = None


async def insert_event(
    conn, user_id: str, event: NotificationEvent, *, historical: bool = False
) -> None:
    await conn.execute(
        """
        INSERT INTO memory.notifications
            (user_id, event_key, category, severity, title, body, href,
             occurred_at, source_id, read_at,
             payment_amount, payment_currency, payment_date)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,
            CASE WHEN $10 THEN NOW() ELSE NULL END,$11,$12,$13)
        ON CONFLICT (user_id, event_key) DO UPDATE SET
            title=EXCLUDED.title, body=EXCLUDED.body, source_id=EXCLUDED.source_id,
            payment_amount=EXCLUDED.payment_amount,
            payment_currency=EXCLUDED.payment_currency,
            payment_date=EXCLUDED.payment_date
        WHERE notifications.category='memory' OR
            (notifications.category='subscription'
                AND notifications.payment_date IS NULL
                AND EXCLUDED.payment_date IS NOT NULL)
    """,
        user_id,
        event.event_key,
        event.category,
        event.severity,
        event.title,
        event.body,
        event.href,
        event.occurred_at,
        event.source_id,
        historical,
        event.payment_amount,
        event.payment_currency,
        event.payment_date,
    )


class NotificationStore:
    def __init__(self, runtime):
        self.runtime = runtime

    @staticmethod
    async def _unread_count(conn, user_id: str) -> int:
        return await conn.fetchval(
            "SELECT COUNT(*) FROM memory.notifications "
            "WHERE user_id=$1 AND read_at IS NULL AND deleted_at IS NULL "
            "AND NOT (category='automation' AND EXISTS ("
            "SELECT 1 FROM memory.automation_runs ir JOIN memory.automations ia "
            "ON ia.id=ir.automation_id WHERE ir.user_id=$1 AND ia.kind='system' "
            "AND ir.id::text=split_part(event_key, ':', 2))) "
            "AND (snoozed_until IS NULL OR snoozed_until <= NOW())",
            user_id,
        )

    async def publish(self, user_id: str, event: NotificationEvent) -> None:
        async with self.runtime._connection() as conn:
            await insert_event(conn, user_id, event)

    async def list_page(
        self,
        user_id: str,
        *,
        category: list[Category] | None = None,
        unread: bool = False,
        favorite: bool = False,
        show_snoozed: bool = False,
        before: int | None = None,
        limit: int = 50,
    ) -> NotificationPage:
        async with (
            self.runtime._connection() as conn,
            conn.transaction(),
        ):
            rows = await conn.fetch(
                """
                SELECT id, event_key, category, severity, title, body,
                    href, occurred_at, read_at, favorite, snoozed_until, source_id,
                    payment_amount, payment_currency, payment_date
                FROM memory.notifications WHERE user_id=$1 AND deleted_at IS NULL
                    AND NOT (category='automation' AND EXISTS (
                    SELECT 1 FROM memory.automation_runs ir
                    JOIN memory.automations ia ON ia.id=ir.automation_id
                    WHERE ir.user_id=$1 AND ia.kind='system'
                        AND ir.id::text=split_part(event_key, ':', 2)))
                    AND ($6::boolean OR snoozed_until IS NULL OR snoozed_until <= NOW())
                    AND (NOT $7::boolean OR favorite)
                    AND (cardinality($2::text[]) = 0 OR category=ANY($2::text[]))
                    AND (NOT $3::boolean OR read_at IS NULL)
                    AND ($4::bigint IS NULL OR (occurred_at,id) < (
                        SELECT occurred_at,id FROM memory.notifications
                        WHERE user_id=$1 AND id=$4))
                ORDER BY occurred_at DESC, id DESC LIMIT $5
            """,
                user_id,
                category or [],
                unread,
                before,
                limit + 1,
                show_snoozed,
                favorite,
            )
            rows = [dict(row) for row in rows]
            run_keys = [
                row["event_key"].split(":")[1] for row in rows
                if row["category"] == "automation"
                and len(row["event_key"].split(":")) == 3
            ]
            if run_keys:
                runs = await conn.fetch(
                    """SELECT r.id::text AS id, r.automation_id::text AS automation_id,
                        r.result, r.error, a.name
                    FROM memory.automation_runs r
                    LEFT JOIN memory.automations a
                        ON a.id=r.automation_id AND a.user_id=r.user_id
                    WHERE r.user_id=$1 AND r.id::text=ANY($2::text[])""",
                    user_id, run_keys,
                )
                from vestry.automation.postgres import _automation_run_result

                by_id = {run["id"]: run for run in runs}
                for row in rows:
                    if row["category"] != "automation":
                        continue
                    run = by_id.get(row["event_key"].split(":")[1])
                    if run is None:
                        continue
                    result = _automation_run_result(run["result"])
                    row["title"] = (
                        result.title if result and result.title else
                        run["name"] or row["body"] or row["title"]
                    )
                    row["body"] = (
                        result.summary if result and result.summary else
                        run["error"] or run["name"] or ""
                    )
                    row["source_id"] = run["automation_id"]
            count = await self._unread_count(conn, user_id)
            next_snooze_seconds = await conn.fetchval(
                """SELECT EXTRACT(EPOCH FROM MIN(snoozed_until) - NOW())::float8
                FROM memory.notifications WHERE user_id=$1 AND deleted_at IS NULL
                    AND snoozed_until > NOW()""",
                user_id,
            )
        return NotificationPage(
            items=[Notification(**dict(row)) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
            unread_count=count,
            next_snooze_seconds=next_snooze_seconds,
        )

    async def mark_read(
        self, user_id: str, ids: list[int], *, read: bool = True
    ) -> int:
        # Explicit IDs acknowledge the snapshot, never concurrent arrivals.
        async with self.runtime._connection() as conn, conn.transaction():
            await conn.execute(
                """UPDATE memory.notifications
                SET read_at = CASE WHEN $3 THEN COALESCE(read_at, NOW()) ELSE NULL END
                WHERE user_id=$1 AND id=ANY($2::bigint[])""",
                user_id,
                ids,
                read,
            )
            return await self._unread_count(conn, user_id)

    async def update_state(self, user_id: str, ids: list[int], changes: dict) -> int:
        # Keep tombstones: delivery retries must never resurrect deleted notices.
        assignments, values = [], [user_id, ids]
        for field in ("favorite", "snoozed_until", "deleted_at"):
            if field in changes:
                values.append(changes[field])
                assignments.append(f"{field}=${len(values)}")
        if "snoozed_until" in changes:
            assignments.append("read_at=NULL")
        async with self.runtime._connection() as conn, conn.transaction():
            if assignments:
                await conn.execute(
                    "UPDATE memory.notifications SET "
                    + ", ".join(assignments)
                    + " WHERE user_id=$1 AND id=ANY($2::bigint[]) "
                    "AND deleted_at IS NULL",
                    *values,
                )
            return await self._unread_count(conn, user_id)

    async def source(self, user_id: str, notification_id: int):
        async with self.runtime._connection() as conn:
            return await conn.fetchrow(
                "SELECT category,source_id FROM memory.notifications "
                "WHERE user_id=$1 AND id=$2 AND deleted_at IS NULL",
                user_id,
                notification_id,
            )
