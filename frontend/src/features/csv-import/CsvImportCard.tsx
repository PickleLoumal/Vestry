import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import {
  AlertCircleIcon,
  File02Icon,
  ReceiptTextIcon,
  RefreshIcon,
} from '@hugeicons/core-free-icons'
import {
  ArrowRight01Icon,
} from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'
import { CsvImportJourney } from './CsvImportJourney'
import type { CsvImportSession, CsvImportStatus } from './types'

export interface CsvImportCardProps {
  session: CsvImportSession
  onOpenWorkspace: () => void
  /** Retained for callers while final approval moves into the review workspace. */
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

function aiSummary(session: CsvImportSession): string {
  if (!session.ai_enabled) {
    return 'Deterministic analysis. AI is off for this import.'
  }
  if (session.status === 'failed') {
    return 'AI fallback was enabled for this import.'
  }
  if (session.ai_used) {
    return 'AI helped with uncertain rows.'
  }
  if (
    session.status === 'ready' ||
    session.status === 'needs_input' ||
    session.status === 'committed'
  ) {
    return 'AI was available. No model call was needed.'
  }
  return 'AI fallback is available for uncertain rows.'
}

function rowSummary(session: CsvImportSession): string | null {
  const count = session.row_count ?? session.counts.total
  if (count <= 0) return null
  return `${count.toLocaleString()} ${count === 1 ? 'row' : 'rows'}`
}

function FileHeader({ session }: { session: CsvImportSession }) {
  const metadata = [
    rowSummary(session),
    formatDateRange(session),
    session.currencies?.length ? session.currencies.join(', ') : null,
  ].filter((value): value is string => Boolean(value))

  return (
    <header className="flex items-start gap-2.5">
      <HugeiconsIcon
        icon={File02Icon}
        size={17}
        strokeWidth={1.6}
        className="mt-0.5 shrink-0 text-muted-foreground"
        aria-hidden
      />
      <div className="min-w-0 flex-1">
        <h3 className="truncate text-[13px] font-medium tracking-[-0.01em] text-foreground">
          {session.filename}
        </h3>
        {metadata.length > 0 ? (
          <p className="mt-0.5 text-[10px] leading-4 text-muted-foreground">{metadata.join(' · ')}</p>
        ) : null}
      </div>
    </header>
  )
}

function shouldShowCounts(session: CsvImportSession): boolean {
  return (
    session.counts.total > 0 &&
    ['needs_input', 'ready', 'committing', 'committed', 'failed'].includes(session.status)
  )
}

function ImportCounts({ session }: { session: CsvImportSession }) {
  if (!shouldShowCounts(session)) return null

  const items = [
    { label: 'Included', value: session.counts.included },
    { label: 'Duplicates', value: session.counts.duplicates },
    { label: 'Needs attention', value: session.counts.exceptions },
    { label: 'Excluded', value: session.counts.excluded },
  ]

  return (
    <dl className="mt-4 grid grid-cols-2 border-y border-border-soft py-3 sm:grid-cols-4">
      {items.map((item, index) => (
        <div
          key={item.label}
          className={cn(
            'px-3 first:pl-0 last:pr-0',
            index % 2 !== 0 && 'border-l border-border-soft',
            index >= 2 && 'mt-3 border-t border-border-soft pt-3 sm:mt-0 sm:border-t-0 sm:pt-0',
            index > 0 && 'sm:border-l sm:border-border-soft'
          )}
        >
          <dt className="text-[9px] leading-4 text-muted-foreground">{item.label}</dt>
          <dd className="mt-0.5 text-[14px] font-medium tabular-nums tracking-[-0.02em] text-foreground">
            {item.value.toLocaleString()}
          </dd>
        </div>
      ))}
    </dl>
  )
}

function ImportFailure({ session }: { session: CsvImportSession }) {
  if (session.status !== 'failed' || !session.error) return null

  return (
    <div
      role="alert"
      className="mt-3 flex items-start gap-2 border-l-2 border-red-edge bg-red-soft/60 px-3 py-2 text-[10px] leading-4 text-red-ink"
    >
      <HugeiconsIcon
        icon={AlertCircleIcon}
        size={13}
        strokeWidth={1.7}
        className="mt-px shrink-0"
        aria-hidden
      />
      <span>{session.error}</span>
    </div>
  )
}

function ImportReceipt({ session }: { session: CsvImportSession }) {
  const committed = session.counts.committed
  const hasCommittedCount = typeof committed === 'number'

  return (
    <section
      className="mt-4 border-t border-border-soft pt-4"
      aria-labelledby="csv-import-receipt-title"
    >
      <div className="flex items-start justify-between gap-4">
        <div className="flex min-w-0 items-start gap-2.5">
          <HugeiconsIcon
            icon={ReceiptTextIcon}
            size={15}
            strokeWidth={1.7}
            className="mt-0.5 shrink-0 text-yellow-ink"
            aria-hidden
          />
          <div className="min-w-0">
            <h4 id="csv-import-receipt-title" className="text-[11px] font-medium text-foreground">
              Import receipt
            </h4>
            <p className="mt-0.5 text-[10px] leading-4 text-muted-foreground">
              {hasCommittedCount
                ? `${committed.toLocaleString()} ${committed === 1 ? 'transaction' : 'transactions'} imported`
                : 'Import complete'}
            </p>
          </div>
        </div>
        <Button asChild variant="ghost" size="sm" className="text-strong">
          <a href="/transactions">
            View transactions
            <HugeiconsIcon icon={ArrowRight01Icon} size={13} strokeWidth={1.8} aria-hidden />
          </a>
        </Button>
      </div>

      {session.reconciliation_accounts?.length ? (
        <div className="mt-3 flex items-start gap-2.5 border-t border-border-soft pt-3">
          <HugeiconsIcon
            icon={AlertCircleIcon}
            size={14}
            strokeWidth={1.7}
            className="mt-0.5 shrink-0 text-amber-ink"
            aria-hidden
          />
          <div className="min-w-0">
            <p className="text-[10px] font-medium text-strong">Reconcile the opening balance</p>
            <p className="mt-0.5 text-[9px] leading-4 text-muted-foreground">
              Confirm the current balance for each new account.
            </p>
            <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1">
              {session.reconciliation_accounts.map((account) => (
                <a
                  key={account.account_id}
                  href={`/accounts/${encodeURIComponent(account.account_id)}`}
                  className="rounded-sm text-[10px] font-medium text-amber-ink underline decoration-amber-300 underline-offset-2 hover:text-amber-ink hover:decoration-amber-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-edge/60"
                >
                  Reconcile {account.name}
                </a>
              ))}
            </div>
          </div>
        </div>
      ) : null}
    </section>
  )
}

interface CardActionsProps {
  status: CsvImportStatus
  onOpenWorkspace: () => void
  onRetry?: () => void
  actionPending: boolean
}

function CardActions({ status, onOpenWorkspace, onRetry, actionPending }: CardActionsProps) {
  const showWorkspaceAction = status === 'ready' || status === 'needs_input'
  const showRetry = status === 'failed' && Boolean(onRetry)

  if (!showWorkspaceAction && !showRetry) return null

  return (
    <footer className="flex items-center justify-end gap-1.5 border-t border-border-soft px-5 py-3 sm:px-6">
      {showRetry && onRetry ? (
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
      {showWorkspaceAction ? (
        <Button type="button" size="sm" onClick={onOpenWorkspace} disabled={actionPending}>
          {status === 'ready' ? 'Review and import' : 'Resolve issues'}
          <HugeiconsIcon icon={ArrowRight01Icon} size={13} strokeWidth={1.8} aria-hidden />
        </Button>
      ) : null}
    </footer>
  )
}

export function CsvImportCard({
  session,
  onOpenWorkspace,
  onRetry,
  actionPending = false,
  className,
}: CsvImportCardProps) {
  return (
    <article
      className={cn(
        'overflow-hidden rounded-[18px] border border-border bg-background shadow-[0_8px_30px_rgba(24,24,27,calc(0.045*var(--shadow-strength)))]',
        className
      )}
      aria-label={`CSV import for ${session.filename}`}
    >
      <div className="px-5 py-4 sm:px-6">
        <FileHeader session={session} />
        <CsvImportJourney
          status={session.status}
          entitySetup={session.entity_setup}
          className="mt-4 border-t border-border-soft pt-4"
        />
        <ImportCounts session={session} />
        <p className="mt-3 text-[9px] leading-4 text-subtle">{aiSummary(session)}</p>
        <ImportFailure session={session} />
        {session.status === 'committed' ? <ImportReceipt session={session} /> : null}
      </div>
      <CardActions
        status={session.status}
        onOpenWorkspace={onOpenWorkspace}
        onRetry={onRetry}
        actionPending={actionPending}
      />
    </article>
  )
}
