import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import {
  AlertCircleIcon,
  ArrowRight01Icon,
  CheckmarkCircle02Icon,
  Clock03Icon,
  File02Icon,
  RefreshIcon,
  Upload02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ComponentProps } from 'react'
import type { CsvImportSession, CsvImportStatus } from './types'

type Icon = ComponentProps<typeof HugeiconsIcon>['icon']

interface StatusPresentation {
  label: string
  icon: Icon
  badgeClass: string
  iconClass: string
}

const STATUS_PRESENTATION: Record<CsvImportStatus, StatusPresentation> = {
  uploaded: {
    label: 'Uploaded',
    icon: Upload02Icon,
    badgeClass: 'border-stone-200 bg-stone-100 text-stone-700',
    iconClass: 'text-stone-600',
  },
  queued: {
    label: 'Queued for analysis',
    icon: Clock03Icon,
    badgeClass: 'border-stone-200 bg-stone-100 text-stone-700',
    iconClass: 'text-stone-600',
  },
  parsing: {
    label: 'Reading transactions',
    icon: RefreshIcon,
    badgeClass: 'border-sky-100 bg-sky-50 text-sky-800',
    iconClass: 'animate-spin text-sky-700',
  },
  analyzing: {
    label: 'Matching your ledger',
    icon: RefreshIcon,
    badgeClass: 'border-sky-100 bg-sky-50 text-sky-800',
    iconClass: 'animate-spin text-sky-700',
  },
  needs_input: {
    label: 'Needs input',
    icon: AlertCircleIcon,
    badgeClass: 'border-amber-100 bg-amber-50 text-amber-900',
    iconClass: 'text-amber-700',
  },
  ready: {
    label: 'Ready to import',
    icon: CheckmarkCircle02Icon,
    badgeClass: 'border-emerald-100 bg-emerald-50 text-emerald-900',
    iconClass: 'text-emerald-700',
  },
  committing: {
    label: 'Posting to ledger',
    icon: RefreshIcon,
    badgeClass: 'border-sky-100 bg-sky-50 text-sky-800',
    iconClass: 'animate-spin text-sky-700',
  },
  committed: {
    label: 'Imported',
    icon: CheckmarkCircle02Icon,
    badgeClass: 'border-emerald-100 bg-emerald-50 text-emerald-900',
    iconClass: 'text-emerald-700',
  },
  failed: {
    label: 'Import failed',
    icon: AlertCircleIcon,
    badgeClass: 'border-red-100 bg-red-50 text-red-800',
    iconClass: 'text-red-600',
  },
}

export interface CsvImportCardProps {
  session: CsvImportSession
  onOpenWorkspace: () => void
  onApprove?: () => void
  onRetry?: () => void
  actionPending?: boolean
  className?: string
}

function formatDateRange(session: CsvImportSession): string | null {
  if (!session.date_range) return null
  const formatter = new Intl.DateTimeFormat('en-HK', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  })
  const start = new Date(`${session.date_range.start.slice(0, 10)}T00:00:00Z`)
  const end = new Date(`${session.date_range.end.slice(0, 10)}T00:00:00Z`)
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return null
  return `${formatter.format(start)} – ${formatter.format(end)}`
}

function clampPercent(value: number): number {
  if (!Number.isFinite(value)) return 0
  return Math.max(0, Math.min(100, value))
}

export function CsvImportCard({
  session,
  onOpenWorkspace,
  onApprove,
  onRetry,
  actionPending = false,
  className,
}: CsvImportCardProps) {
  const status = STATUS_PRESENTATION[session.status]
  const dateRange = formatDateRange(session)
  const currencies = session.currencies ?? []
  const showProgress = ['uploaded', 'queued', 'parsing', 'analyzing', 'committing'].includes(
    session.status
  )
  const progress = clampPercent(
    session.progress?.percent ?? (session.status === 'uploaded' ? 4 : 0)
  )
  const canApprove =
    session.status === 'ready' &&
    session.counts.included > 0 &&
    (!session.allowed_actions || session.allowed_actions.includes('approve'))

  return (
    <article
      className={cn(
        'overflow-hidden rounded-[20px] border border-stone-200/80 bg-[#fbfaf8] shadow-[0_14px_42px_rgba(41,37,32,0.06)]',
        className
      )}
      aria-label={`CSV import for ${session.filename}`}
    >
      <div className="px-5 pb-4 pt-5 sm:px-6">
        <div className="flex items-start gap-3.5">
          <span className="flex size-10 shrink-0 items-center justify-center rounded-[12px] border border-stone-200 bg-white text-stone-700 shadow-[0_4px_14px_rgba(41,37,32,0.05)]">
            <HugeiconsIcon icon={File02Icon} size={18} strokeWidth={1.6} aria-hidden />
          </span>

          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
              <div className="min-w-0">
                <h3 className="truncate text-[14px] font-semibold tracking-[-0.015em] text-zinc-950">
                  {session.filename}
                </h3>
                <p className="mt-1 flex flex-wrap items-center gap-x-1.5 text-[11px] leading-4 text-stone-500">
                  <span>{session.counts.total.toLocaleString()} rows</span>
                  {dateRange ? (
                    <>
                      <span aria-hidden>·</span>
                      <span>{dateRange}</span>
                    </>
                  ) : null}
                  {currencies.length > 0 ? (
                    <>
                      <span aria-hidden>·</span>
                      <span>{currencies.join(', ')}</span>
                    </>
                  ) : null}
                </p>
              </div>

              <output
                className={cn(
                  'inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-1 text-[10px] font-medium',
                  status.badgeClass
                )}
              >
                <HugeiconsIcon
                  icon={status.icon}
                  size={12}
                  strokeWidth={1.8}
                  className={status.iconClass}
                  aria-hidden
                />
                {status.label}
              </output>
            </div>

            {showProgress ? (
              <div className="mt-3.5">
                <div
                  className="h-1.5 overflow-hidden rounded-full bg-stone-200/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-offset-2"
                  role="progressbar"
                  aria-label="Import progress"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={Math.round(progress)}
                  tabIndex={0}
                >
                  <div
                    className="h-full rounded-full bg-zinc-800 transition-[width] duration-500"
                    style={{ width: `${progress}%` }}
                  />
                </div>
                <div className="mt-1.5 flex justify-between gap-3 text-[10px] text-stone-500">
                  <span>{session.progress?.message || status.label}</span>
                  <span className="shrink-0 tabular-nums">{Math.round(progress)}%</span>
                </div>
              </div>
            ) : null}
          </div>
        </div>

        <dl className="mt-5 grid grid-cols-2 overflow-hidden rounded-[14px] border border-stone-200/80 bg-white sm:grid-cols-4">
          {[
            { label: 'Included', value: session.counts.included },
            { label: 'Duplicates', value: session.counts.duplicates },
            { label: 'Needs attention', value: session.counts.exceptions },
            { label: 'Excluded', value: session.counts.excluded },
          ].map((item, index) => (
            <div
              key={item.label}
              className={cn(
                'px-3 py-3',
                index % 2 !== 0 && 'border-l border-stone-100',
                index >= 2 && 'border-t border-stone-100 sm:border-t-0',
                index > 0 && 'sm:border-l sm:border-stone-100'
              )}
            >
              <dt className="text-[10px] leading-4 text-stone-500">{item.label}</dt>
              <dd className="mt-0.5 text-[15px] font-semibold tabular-nums tracking-[-0.02em] text-zinc-900">
                {item.value.toLocaleString()}
              </dd>
            </div>
          ))}
        </dl>

        {session.error ? (
          <p className="mt-3 rounded-[12px] border border-red-100 bg-red-50 px-3 py-2 text-[11px] leading-4 text-red-700">
            {session.error}
          </p>
        ) : null}
        <p className="mt-3 text-[9px] leading-4 text-stone-400">
          When AI mapping is enabled, the filename, source-prefix rows, headers, statistics and a
          bounded structural sample are sent to your configured model provider. No ledger entry is
          posted before approval.
        </p>
        {session.status === 'committed' && session.reconciliation_accounts?.length ? (
          <div className="mt-3 rounded-[12px] border border-amber-100 bg-amber-50 px-3 py-2.5">
            <p className="text-[10px] font-medium text-amber-950">Reconcile the opening balance</p>
            <p className="mt-0.5 text-[9px] leading-4 text-amber-800">
              The new account started at zero. Confirm its current balance to finish setup.
            </p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {session.reconciliation_accounts.map((account) => (
                <a
                  key={account.account_id}
                  href={`/accounts/${encodeURIComponent(account.account_id)}`}
                  className="rounded-full border border-amber-200 bg-white px-2.5 py-1 text-[9px] font-medium text-amber-900 transition-colors hover:border-amber-300 hover:bg-amber-100/50"
                >
                  Reconcile {account.name}
                </a>
              ))}
            </div>
          </div>
        ) : null}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-stone-200/70 bg-white/70 px-5 py-3 sm:px-6">
        <p className="text-[10px] leading-4 text-stone-500">
          {session.questions?.length
            ? `${session.questions.length} ${session.questions.length === 1 ? 'question' : 'questions'} to resolve`
            : session.proposal_groups?.length
              ? `${session.proposal_groups.length} recurring proposal ${session.proposal_groups.length === 1 ? 'card is' : 'cards are'} ready for review.`
              : 'Account, category and duplicate matches are traceable.'}
        </p>
        <div className="flex items-center gap-1.5">
          {session.status === 'failed' && onRetry ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onRetry}
              disabled={actionPending}
            >
              <HugeiconsIcon icon={RefreshIcon} size={13} strokeWidth={1.8} aria-hidden />
              Retry
            </Button>
          ) : null}
          {canApprove && onApprove ? (
            <Button type="button" size="sm" onClick={onApprove} disabled={actionPending}>
              Approve {session.counts.included.toLocaleString()}{' '}
              {session.counts.included === 1 ? 'transaction' : 'transactions'}
            </Button>
          ) : null}
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={onOpenWorkspace}
            aria-label="Open import workspace"
            className="text-zinc-700 hover:bg-stone-100"
          >
            Open workspace
            <HugeiconsIcon icon={ArrowRight01Icon} size={13} strokeWidth={1.8} aria-hidden />
          </Button>
        </div>
      </div>
    </article>
  )
}
