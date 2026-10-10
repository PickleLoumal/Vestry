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
import { Link } from 'react-router'
import type { Automation } from './types'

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

function statusMeta(automation: Automation) {
  if (automation.status === 'paused') {
    return { label: 'Paused', dotClass: 'bg-amber-500', textClass: 'text-amber-ink' }
  }
  if (automation.status === 'completed') {
    return { label: 'Completed', dotClass: 'bg-surface-strong', textClass: 'text-muted-foreground' }
  }
  return { label: 'Active', dotClass: 'bg-emerald-500', textClass: 'text-secondary-text' }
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
      const suffix = chatReasoningEffortLabel(effort)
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
  const root = automation.triggers.root
  const schedule = 'kind' in root && root.kind === 'schedule' ? root.schedule : null
  const timezone = useProfileTimezone()
  const isBusy = busyAction?.startsWith(`${automation.id}:`) ?? false
  const isRunnable = automation.status !== 'completed'

  return (
    <article
      className="group relative rounded-[16px] border border-border/80 bg-background px-5 py-5 transition-[border-color,box-shadow] hover:border-border-strong hover:shadow-[0_10px_30px_rgba(0,0,0,calc(0.035*var(--shadow-strength)))]"
      data-testid={`automation-card-${automation.id}`}
    >
      <div className="flex items-start justify-between gap-5">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <h2 className="truncate text-[15px] font-semibold tracking-[-0.02em] text-foreground">
              {automation.name}
            </h2>
            <span className={cn('inline-flex items-center gap-1.5 text-[11px]', status.textClass)}>
              <span className={cn('size-1.5 rounded-full', status.dotClass)} aria-hidden />
              {status.label}
            </span>
            {automation.consecutive_failures > 0 ? (
              <span className="text-[11px] text-red-ink">
                {automation.consecutive_failures} consecutive failure
                {automation.consecutive_failures === 1 ? '' : 's'}
              </span>
            ) : null}
          </div>
          <p className="mt-2 line-clamp-2 max-w-3xl text-[13px] leading-5 text-muted-foreground">
            {automation.instruction}
          </p>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={() => onEdit(automation)}
          className="-mt-1 -mr-1 rounded-[9px] supports-[corner-shape:squircle]:rounded-[calc(9px*1.8)] text-subtle opacity-70 hover:bg-muted hover:text-foreground group-hover:opacity-100"
          aria-label={`Edit ${automation.name}`}
        >
          <HugeiconsIcon icon={Edit02Icon} size={15} strokeWidth={1.7} />
        </Button>
      </div>

      <div className="mt-4 grid gap-2 text-[11px] text-muted-foreground sm:grid-cols-2 xl:grid-cols-4">
        <div className="flex min-w-0 items-center gap-2 rounded-[9px] bg-surface-soft px-2.5 py-2">
          <HugeiconsIcon
            icon={schedule?.kind === 'once' ? Calendar03Icon : RepeatIcon}
            size={13}
            strokeWidth={1.7}
            className="shrink-0 text-subtle"
          />
          <span className="truncate font-medium text-strong">{automation.trigger_summary}</span>
        </div>
        <div className="flex min-w-0 items-center gap-2 rounded-[9px] bg-surface-soft px-2.5 py-2">
          <span className="size-1.5 shrink-0 rounded-full bg-surface-strong" aria-hidden />
          <span className="truncate">
            Next · {formatDateTime(automation.next_run_at, timezone)}
          </span>
        </div>
        <div className="flex min-w-0 items-center gap-2 rounded-[9px] bg-surface-soft px-2.5 py-2">
          <span className="size-1.5 shrink-0 rounded-full bg-surface-strong" aria-hidden />
          <span className="truncate">{modelLabel(automation)}</span>
        </div>
        <div className="flex min-w-0 items-center gap-2 rounded-[9px] bg-surface-soft px-2.5 py-2">
          <HugeiconsIcon
            icon={Globe02Icon}
            size={13}
            strokeWidth={1.7}
            className="shrink-0 text-subtle"
          />
          <span className="truncate">
            {automation.execution_config.enabled_tool_names.length} capabilities ·{' '}
            {automation.execution_config.skill_ids.length} skills
            {automation.execution_config.web_search ? ' · Web on' : ' · Web off'}
          </span>
        </div>
      </div>

      {automation.pause_reason ? (
        <p className="mt-3 rounded-[9px] bg-amber-soft px-3 py-2 text-[11px] leading-4 text-amber-ink">
          {automation.pause_reason}
        </p>
      ) : null}

      <div className="mt-4 flex flex-wrap items-center gap-1.5 border-t border-border-soft pt-3.5">
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => onRunNow(automation)}
          disabled={!isRunnable || isBusy}
          className="rounded-[9px] supports-[corner-shape:squircle]:rounded-[calc(9px*1.8)] border-border bg-background text-[12px]"
          aria-label={`Run ${automation.name} now`}
        >
          <HugeiconsIcon icon={PlayIcon} size={13} strokeWidth={1.8} />
          Run now
        </Button>
        {automation.status === 'paused' ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => onResume(automation)}
            disabled={isBusy}
            className="rounded-[9px] supports-[corner-shape:squircle]:rounded-[calc(9px*1.8)] text-[12px] text-secondary-text"
          >
            <HugeiconsIcon icon={PlayIcon} size={13} strokeWidth={1.8} />
            Resume
          </Button>
        ) : (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => onPause(automation)}
            disabled={!isRunnable || isBusy}
            className="rounded-[9px] supports-[corner-shape:squircle]:rounded-[calc(9px*1.8)] text-[12px] text-secondary-text"
          >
            <HugeiconsIcon icon={PauseIcon} size={13} strokeWidth={1.8} />
            Pause
          </Button>
        )}
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={() => onDelete(automation)}
          disabled={isBusy}
          className="rounded-[9px] supports-[corner-shape:squircle]:rounded-[calc(9px*1.8)] text-subtle hover:bg-red-soft hover:text-red-ink"
          aria-label={`Delete ${automation.name}`}
        >
          <HugeiconsIcon icon={Delete02Icon} size={14} strokeWidth={1.7} />
        </Button>
        <Button
          asChild
          variant="ghost"
          size="sm"
          className="ml-auto rounded-[9px] supports-[corner-shape:squircle]:rounded-[calc(9px*1.8)] text-[12px] text-secondary-text hover:text-foreground"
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
