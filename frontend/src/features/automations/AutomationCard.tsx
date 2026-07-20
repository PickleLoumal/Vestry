import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import {
  CHAT_MODEL_PROVIDERS,
  chatModelReasoningEffort,
  chatReasoningEffortLabel,
  getModelById,
} from '@/pages/ChatPage/chatModelSelection'
import {
  Calendar03Icon,
  Delete02Icon,
  Edit02Icon,
  Globe02Icon,
  PauseIcon,
  PlayIcon,
  RepeatIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { Link } from 'react-router-dom'
import type { Automation, AutomationSchedule, AutomationTriggerNode } from './types'

type AutomationCardProps = {
  automation: Automation
  busyAction: string | null
  onEdit: (automation: Automation) => void
  onRunNow: (automation: Automation) => void
  onPause: (automation: Automation) => void
  onResume: (automation: Automation) => void
  onDelete: (automation: Automation) => void
}

function formatDateTime(value: string | null, timezone: string) {
  if (!value) return 'Not scheduled'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Not scheduled'
  try {
    return new Intl.DateTimeFormat('en-HK', {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      timeZone: timezone,
      timeZoneName: 'short',
    }).format(date)
  } catch {
    return date.toLocaleString()
  }
}

function normalizeCronFields(expression: string) {
  const rawFields = expression.trim().split(/\s+/)
  return rawFields.length === 4 && rawFields[2] === '**'
    ? [rawFields[0], rawFields[1], '*', '*', rawFields[3]]
    : rawFields
}

function cronClock(hour: string, minute: string) {
  if (!/^\d+$/.test(minute) || !/^\d+$/.test(hour)) return null
  return new Intl.DateTimeFormat('en-US', {
    hour: 'numeric',
    minute: '2-digit',
    hour12: true,
    timeZone: 'UTC',
  }).format(new Date(Date.UTC(2026, 0, 1, Number(hour), Number(minute))))
}

function weeklyCronLabel(dayOfWeek: string, clock: string) {
  if (dayOfWeek === '*') return `Daily at ${clock}`
  if (dayOfWeek === '1-5') return `Weekdays at ${clock}`
  if (dayOfWeek === '0,6' || dayOfWeek === '6,0') return `Weekends at ${clock}`
  const weekdays = [
    'Sundays',
    'Mondays',
    'Tuesdays',
    'Wednesdays',
    'Thursdays',
    'Fridays',
    'Saturdays',
  ]
  const days = dayOfWeek
    .split(',')
    .map((day) => weekdays[Number(day) === 7 ? 0 : Number(day)])
    .filter(Boolean)
    .join(', ')
  return days ? `${days} at ${clock}` : null
}

function calendarCronLabel(dayOfMonth: string, month: string, dayOfWeek: string, clock: string) {
  if (!/^\d+$/.test(dayOfMonth) || dayOfWeek !== '*') return null
  if (month === '*') return `Monthly on day ${dayOfMonth} at ${clock}`
  if (!/^\d+$/.test(month)) return null
  const monthName = new Intl.DateTimeFormat('en-US', { month: 'long', timeZone: 'UTC' }).format(
    new Date(Date.UTC(2026, Number(month) - 1, 1))
  )
  return `Yearly on ${monthName} ${dayOfMonth} at ${clock}`
}

function cronLabel(expression: string) {
  const fields = normalizeCronFields(expression)
  if (fields.length !== 5) return `Custom schedule · ${expression}`
  const [minute, hour, dayOfMonth, month, dayOfWeek] = fields

  if (minute.startsWith('*/') && hour === '*' && dayOfMonth === '*' && month === '*') {
    return `Every ${minute.slice(2)} minutes`
  }
  if (hour === '*' && /^\d+$/.test(minute) && dayOfMonth === '*' && month === '*') {
    return `Hourly at :${minute.padStart(2, '0')}`
  }
  const clock = cronClock(hour, minute)
  if (!clock) return `Custom schedule · ${expression}`
  const label =
    dayOfMonth === '*' && month === '*'
      ? weeklyCronLabel(dayOfWeek, clock)
      : calendarCronLabel(dayOfMonth, month, dayOfWeek, clock)
  return label ?? `Custom schedule · ${expression}`
}

export function automationScheduleLabel(automation: Automation, timezone: string) {
  const schedule = automationPrimarySchedule(automation)
  if (!schedule) return 'Event triggered'
  return schedule.kind === 'cron'
    ? cronLabel(schedule.expression)
    : `Once · ${formatDateTime(schedule.run_at, timezone)}`
}

function findSchedule(node: AutomationTriggerNode): AutomationSchedule | null {
  if ('kind' in node) return node.kind === 'schedule' ? node.schedule : null
  for (const child of node.children) {
    const schedule = findSchedule(child)
    if (schedule) return schedule
  }
  return null
}

export function automationPrimarySchedule(automation: Automation): AutomationSchedule | null {
  return findSchedule(automation.triggers.root)
}

function statusMeta(automation: Automation) {
  if (automation.status === 'paused') {
    return { label: 'Paused', dotClass: 'bg-amber-500', textClass: 'text-amber-700' }
  }
  if (automation.status === 'completed') {
    return { label: 'Completed', dotClass: 'bg-zinc-300', textClass: 'text-zinc-500' }
  }
  return { label: 'Active', dotClass: 'bg-emerald-500', textClass: 'text-zinc-600' }
}

function modelLabel(automation: Automation) {
  const mode = automation.execution_config.options.mode
  if (typeof mode === 'string') {
    const selection = getModelById(mode)
    const provider = CHAT_MODEL_PROVIDERS.find(
      (candidate) => candidate.providerModel === selection.providerModel
    )
    if (provider) {
      const effort = chatModelReasoningEffort(selection.id)
      const suffix =
        effort === 'off' || effort === 'none' || effort === 'minimal'
          ? 'Off'
          : chatReasoningEffortLabel(effort)
      return `${provider.label} · ${suffix}`
    }
  }
  return automation.execution_config.model || 'Default model'
}

export function AutomationCard({
  automation,
  busyAction,
  onEdit,
  onRunNow,
  onPause,
  onResume,
  onDelete,
}: AutomationCardProps) {
  const status = statusMeta(automation)
  const schedule = automationPrimarySchedule(automation)
  const timezone = useProfileTimezone()
  const isBusy = busyAction?.startsWith(`${automation.id}:`) ?? false
  const isRunnable = automation.status !== 'completed'

  return (
    <article
      className="group relative rounded-[16px] border border-zinc-200/80 bg-white px-5 py-5 transition-[border-color,box-shadow] hover:border-zinc-300 hover:shadow-[0_10px_30px_rgba(0,0,0,0.035)]"
      data-testid={`automation-card-${automation.id}`}
    >
      <div className="flex items-start justify-between gap-5">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <h2 className="truncate text-[15px] font-semibold tracking-[-0.02em] text-zinc-950">
              {automation.name}
            </h2>
            <span className={cn('inline-flex items-center gap-1.5 text-[11px]', status.textClass)}>
              <span className={cn('size-1.5 rounded-full', status.dotClass)} aria-hidden />
              {status.label}
            </span>
            {automation.consecutive_failures > 0 ? (
              <span className="text-[11px] text-red-600">
                {automation.consecutive_failures} consecutive failure
                {automation.consecutive_failures === 1 ? '' : 's'}
              </span>
            ) : null}
          </div>
          <p className="mt-2 line-clamp-2 max-w-3xl text-[13px] leading-5 text-zinc-500">
            {automation.instruction}
          </p>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={() => onEdit(automation)}
          className="-mt-1 -mr-1 rounded-[9px] text-zinc-400 opacity-70 hover:bg-zinc-100 hover:text-zinc-900 group-hover:opacity-100"
          aria-label={`Edit ${automation.name}`}
        >
          <HugeiconsIcon icon={Edit02Icon} size={15} strokeWidth={1.7} />
        </Button>
      </div>

      <div className="mt-4 grid gap-2 text-[11px] text-zinc-500 sm:grid-cols-2 xl:grid-cols-4">
        <div className="flex min-w-0 items-center gap-2 rounded-[9px] bg-zinc-50 px-2.5 py-2">
          <HugeiconsIcon
            icon={schedule?.kind === 'cron' ? RepeatIcon : Calendar03Icon}
            size={13}
            strokeWidth={1.7}
            className="shrink-0 text-zinc-400"
          />
          <span className="truncate font-medium text-zinc-700">
            {automationScheduleLabel(automation, timezone)}
          </span>
        </div>
        <div className="flex min-w-0 items-center gap-2 rounded-[9px] bg-zinc-50 px-2.5 py-2">
          <span className="size-1.5 shrink-0 rounded-full bg-zinc-300" aria-hidden />
          <span className="truncate">
            Next · {formatDateTime(automation.next_run_at, timezone)}
          </span>
        </div>
        <div className="flex min-w-0 items-center gap-2 rounded-[9px] bg-zinc-50 px-2.5 py-2">
          <span className="size-1.5 shrink-0 rounded-full bg-zinc-300" aria-hidden />
          <span className="truncate">{modelLabel(automation)}</span>
        </div>
        <div className="flex min-w-0 items-center gap-2 rounded-[9px] bg-zinc-50 px-2.5 py-2">
          <HugeiconsIcon
            icon={Globe02Icon}
            size={13}
            strokeWidth={1.7}
            className="shrink-0 text-zinc-400"
          />
          <span className="truncate">
            {automation.execution_config.enabled_tool_names.length} capabilities ·{' '}
            {automation.execution_config.skill_ids.length} skills
            {automation.execution_config.web_search ? ' · Web on' : ' · Web off'}
          </span>
        </div>
      </div>

      {automation.pause_reason ? (
        <p className="mt-3 rounded-[9px] bg-amber-50 px-3 py-2 text-[11px] leading-4 text-amber-800">
          {automation.pause_reason}
        </p>
      ) : null}

      <div className="mt-4 flex flex-wrap items-center gap-1.5 border-t border-zinc-100 pt-3.5">
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => onRunNow(automation)}
          disabled={!isRunnable || isBusy}
          className="rounded-[9px] border-zinc-200 bg-white text-[12px]"
          aria-label={`Run ${automation.name} now`}
        >
          <HugeiconsIcon icon={PlayIcon} size={13} strokeWidth={1.8} />
          {busyAction === `${automation.id}:run` ? 'Queuing…' : 'Run now'}
        </Button>
        {automation.status === 'paused' ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => onResume(automation)}
            disabled={isBusy}
            className="rounded-[9px] text-[12px] text-zinc-600"
          >
            <HugeiconsIcon icon={PlayIcon} size={13} strokeWidth={1.8} />
            {busyAction === `${automation.id}:resume` ? 'Resuming…' : 'Resume'}
          </Button>
        ) : (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => onPause(automation)}
            disabled={!isRunnable || isBusy}
            className="rounded-[9px] text-[12px] text-zinc-600"
          >
            <HugeiconsIcon icon={PauseIcon} size={13} strokeWidth={1.8} />
            {busyAction === `${automation.id}:pause` ? 'Pausing…' : 'Pause'}
          </Button>
        )}
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={() => onDelete(automation)}
          disabled={isBusy}
          className="rounded-[9px] text-zinc-400 hover:bg-red-50 hover:text-red-600"
          aria-label={`Delete ${automation.name}`}
        >
          <HugeiconsIcon icon={Delete02Icon} size={14} strokeWidth={1.7} />
        </Button>
        <Button
          asChild
          variant="ghost"
          size="sm"
          className="ml-auto rounded-[9px] text-[12px] text-zinc-600 hover:text-zinc-950"
        >
          <Link to={`/automations/${encodeURIComponent(automation.id)}`}>
            View details
            <HugeiconsIcon icon={ArrowRight01Icon} size={13} strokeWidth={1.7} />
          </Link>
        </Button>
      </div>
    </article>
  )
}
