"""Built-in Overview insights: ordinary durable Automations, read-only projections."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from vestry.automation.models import (
    AutomationInsightResult,
    AutomationRun,
    AutomationRunStatus,
    AutomationRunTrigger,
)
from vestry.automation.triggers import EVENT_TYPES

InsightKind = Literal["budget", "daily_transactions"]
_NAMESPACE = UUID("2dcc33fc-416f-4489-91f7-fc508e573659")


@dataclass(frozen=True)
class InsightDefinition:
    key: InsightKind
    name: str
    instruction: str

    def automation_id(self, user_id: str) -> UUID:
        return uuid5(_NAMESPACE, f"{user_id}:{self.key}")

    def triggers(self, timezone: str) -> dict[str, Any]:
        return {
            "version": 1,
            "root": {
                "op": "or",
                "children": [
                    {
                        "kind": "schedule",
                        "schedule": {
                            "kind": "cron",
                            "expression": "0 0 * * *",
                            "timezone": timezone,
                        },
                    },
                    *[
                        {
                            "kind": "event",
                            "event_type": event,
                            "coalesce_seconds": 30,
                            "condition": {
                                "op": "compare",
                                "field": "transaction_type",
                                "operator": "in",
                                "value": [
                                    "expense",
                                    "income",
                                    "transfer",
                                    "investment",
                                ],
                            },
                        }
                        for event in sorted(EVENT_TYPES)
                    ],
                ],
            },
        }

    def execution_config(self) -> dict[str, Any]:
        return {
            "options": {"mode": "deepseek-flash-effort-low"},
            "web_search": False,
            "skill_ids": [],
            "enabled_tool_names": [],
            "executor": "insight-v1",
        }


_LENGTH = (
    "Title: a short conclusion, at most 32 characters. Text: 2-3 concise sentences."
)
_LANGUAGE = (
    " Write both title and text in the user's preferred language "
    "from language_context.memory. "
    "Use recent transaction descriptions as supporting language context; "
    "when Memory has no explicit preference, use their predominant natural language."
)
INSIGHT_DEFINITIONS = (
    InsightDefinition(
        "budget",
        "Monthly budget insight",
        "Explain the most important implication of this month's budget for the user. "
        "Connect the spending forecast and category pressure with their cash buffer, "
        "savings rate and upcoming payments. "
        "Anchor the conclusion in the decisive figures "
        "and give one useful next step. " + _LENGTH + _LANGUAGE,
    ),
    InsightDefinition(
        "daily_transactions",
        "Daily transaction summary",
        "Explain what stands out about this day's financial activity. "
        "For an incomplete day, describe activity so far. "
        "Use the recent spending baseline and financial context to identify "
        "the main driver and its practical significance for the user. "
        "Lead with that insight, supported by the decisive figures. "
        + _LENGTH + _LANGUAGE,
    ),
)


def insight_definition(user_id: str, automation_id: UUID) -> InsightDefinition | None:
    return next(
        (d for d in INSIGHT_DEFINITIONS if d.automation_id(user_id) == automation_id),
        None,
    )


def bind_insight_scope(run: AutomationRun, *, timezone: str) -> AutomationRun:
    """Freeze the calendar scope in the durable occurrence, before any provider work."""
    definition = insight_definition(run.user_id, run.automation_id)
    if definition is None:
        return run
    anchor = (
        run.scheduled_for
        if run.trigger == AutomationRunTrigger.SCHEDULED
        and run.scheduled_for is not None
        else run.created_at or run.available_at
    )
    day = anchor.astimezone(ZoneInfo(timezone)).date().isoformat()
    requested = run.config_snapshot.get("insight_scope", {})
    day = requested.get("date", day)
    scope = {
        "kind": definition.key,
        "date": day,
        "month": day[:7],
        "timezone": timezone,
    }
    return replace(
        run,
        config_snapshot={**run.config_snapshot, "insight_scope": scope},
        instruction_snapshot=run.instruction_snapshot
        + f"\n\nCalendar date: {day}. Month: {day[:7]}. Timezone: {timezone}.",
    )


class InsightItem(BaseModel):
    date: str
    title: str | None = None
    text: str | None = None
    generated_at: datetime | None = None
    run_id: UUID | None = None
    status: Literal["ready", "refreshing", "failed", "empty"] = "empty"
    stale: bool = False


class InsightFeed(BaseModel):
    automation_id: UUID
    automation_status: str | None = None
    items: list[InsightItem]


class OverviewInsights(BaseModel):
    timezone: str
    budget: InsightFeed
    daily_transactions: InsightFeed


def project_insight_feed(
    *,
    user_id: str,
    kind: InsightKind,
    runs: list[AutomationRun],
    timezone: str,
    now: datetime,
    automation_status: str | None,
) -> InsightFeed:
    definition = next(d for d in INSIGHT_DEFINITIONS if d.key == kind)
    zone = ZoneInfo(timezone)
    today = now.astimezone(zone).date()
    dates = [
        (today - timedelta(days=n)).isoformat()
        for n in range(7 if kind == "daily_transactions" else 1)
    ]
    items = []
    for day in dates:
        relevant = [
            r
            for r in runs
            if r.automation_id == definition.automation_id(user_id)
            and r.config_snapshot.get("insight_scope", {}).get("timezone") == timezone
            and r.config_snapshot.get("insight_scope", {}).get("date") == day
        ]
        relevant.sort(
            key=lambda r: (r.created_at or datetime.min.replace(tzinfo=UTC), str(r.id)),
            reverse=True,
        )
        latest = relevant[0] if relevant else None
        # An older slow worker must not overwrite a newer occurrence's published result.
        published = next(
            (
                r
                for r in relevant
                if r.status == AutomationRunStatus.SUCCEEDED
                and r.result
                and isinstance(r.result, AutomationInsightResult)
            ),
            None,
        )
        if latest is None:
            items.append(InsightItem(date=day))
            continue
        pending = latest.status in {
            AutomationRunStatus.QUEUED,
            AutomationRunStatus.RUNNING,
            AutomationRunStatus.NEEDS_APPROVAL,
        }
        ready = published is not None and latest.id == published.id
        items.append(
            InsightItem(
                date=day,
                title=published.result.title if published else None,
                text=published.result.text if published else None,
                generated_at=published.completed_at if published else None,
                run_id=published.id if published else latest.id,
                status="ready" if ready else "refreshing" if pending else "failed",
                stale=published is not None and not ready,
            )
        )
    return InsightFeed(
        automation_id=definition.automation_id(user_id),
        automation_status=automation_status,
        items=items,
    )
