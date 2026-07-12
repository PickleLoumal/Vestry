import { cn } from '@/lib/utils'
import {
  AlertCircleIcon,
  ArrowRight01Icon,
  CheckmarkCircle02Icon,
  MessageNotification02Icon,
  ShieldQuestionMarkIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { Automation, AutomationRun } from './types'

type AutomationReviewQueueProps = {
  runs: AutomationRun[]
  automations: Automation[]
  loading: boolean
  openingRunId: string | null
  onOpenRun: (run: AutomationRun) => void
}

function formatRunTime(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Recently'
  return new Intl.DateTimeFormat('en-HK', {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

function runMeta(status: AutomationRun['status']) {
  if (status === 'needs_approval') {
    return {
      label: 'Needs approval',
      icon: ShieldQuestionMarkIcon,
      iconClass: 'text-amber-700 bg-amber-50',
      labelClass: 'text-amber-700',
    }
  }
  if (status === 'failed') {
    return {
      label: 'Failed',
      icon: AlertCircleIcon,
      iconClass: 'text-red-600 bg-red-50',
      labelClass: 'text-red-600',
    }
  }
  if (status === 'succeeded') {
    return {
      label: 'Ready',
      icon: CheckmarkCircle02Icon,
      iconClass: 'text-emerald-700 bg-emerald-50',
      labelClass: 'text-emerald-700',
    }
  }
  return {
    label: status === 'running' ? 'Running' : status === 'queued' ? 'Queued' : 'Cancelled',
    icon: MessageNotification02Icon,
    iconClass: 'text-zinc-600 bg-zinc-100',
    labelClass: 'text-zinc-500',
  }
}

export function AutomationReviewQueue({
  runs,
  automations,
  loading,
  openingRunId,
  onOpenRun,
}: AutomationReviewQueueProps) {
  const names = new Map(automations.map((automation) => [automation.id, automation.name]))

  return (
    <aside
      className="flex min-h-[360px] flex-col overflow-hidden rounded-[18px] bg-[#f4f1ec]"
      aria-labelledby="review-queue-heading"
    >
      <div className="flex items-start justify-between gap-4 px-5 pb-4 pt-5">
        <div>
          <div className="flex items-center gap-2">
            <HugeiconsIcon
              icon={MessageNotification02Icon}
              size={15}
              strokeWidth={1.7}
              className="text-stone-600"
            />
            <h2
              id="review-queue-heading"
              className="text-[13px] font-semibold tracking-[-0.01em] text-zinc-900"
            >
              Review queue
            </h2>
          </div>
          <p className="mt-1.5 text-[11px] leading-4 text-stone-500">
            Finished work and decisions waiting in Chat.
          </p>
        </div>
        {runs.length > 0 ? (
          <span className="flex min-w-6 items-center justify-center rounded-full bg-zinc-900 px-1.5 py-0.5 text-[10px] font-semibold tabular-nums text-white">
            {runs.length > 99 ? '99+' : runs.length}
          </span>
        ) : null}
      </div>

      <div className="mx-5 h-px bg-stone-300/70" />

      <div className="min-h-0 flex-1 px-2.5 py-2.5">
        {loading ? (
          <div className="space-y-2 px-2 py-1">
            {[0, 1, 2].map((item) => (
              <div key={item} className="h-20 animate-pulse rounded-[12px] bg-white/70" />
            ))}
          </div>
        ) : runs.length === 0 ? (
          <div className="flex min-h-64 flex-col items-center justify-center px-6 text-center">
            <span className="flex size-10 items-center justify-center rounded-full border border-stone-300 bg-white/60 text-stone-500">
              <HugeiconsIcon icon={CheckmarkCircle02Icon} size={18} strokeWidth={1.5} />
            </span>
            <p className="mt-3 text-[12px] font-medium text-zinc-800">All caught up</p>
            <p className="mt-1 max-w-[220px] text-[11px] leading-4 text-stone-500">
              New automation results will arrive here without opening another run console.
            </p>
          </div>
        ) : (
          <div className="space-y-1.5">
            {runs.map((run) => {
              const meta = runMeta(run.status)
              const name = run.automation_name || names.get(run.automation_id) || 'Automation'
              const opening = openingRunId === run.id
              return (
                <button
                  key={run.id}
                  type="button"
                  onClick={() => onOpenRun(run)}
                  disabled={opening}
                  className="group flex w-full items-start gap-3 rounded-[13px] bg-white/70 px-3 py-3 text-left transition-[background-color,transform] hover:bg-white active:scale-[0.99] disabled:opacity-60"
                  data-testid={`automation-review-${run.id}`}
                >
                  <span
                    className={cn(
                      'mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full',
                      meta.iconClass
                    )}
                  >
                    <HugeiconsIcon icon={meta.icon} size={14} strokeWidth={1.7} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[12px] font-semibold text-zinc-900">
                      {name}
                    </span>
                    <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[10px]">
                      <span className={meta.labelClass}>{opening ? 'Opening…' : meta.label}</span>
                      <span className="text-stone-300" aria-hidden>
                        ·
                      </span>
                      <span className="text-stone-500">
                        {formatRunTime(run.updated_at || run.created_at)}
                      </span>
                    </span>
                    {run.error ? (
                      <span className="mt-1.5 line-clamp-2 block text-[10px] leading-4 text-red-600">
                        {run.error}
                      </span>
                    ) : null}
                  </span>
                  <HugeiconsIcon
                    icon={ArrowRight01Icon}
                    size={13}
                    strokeWidth={1.7}
                    className="mt-2 shrink-0 text-stone-400 transition-transform group-hover:translate-x-0.5"
                  />
                </button>
              )
            })}
          </div>
        )}
      </div>
    </aside>
  )
}
