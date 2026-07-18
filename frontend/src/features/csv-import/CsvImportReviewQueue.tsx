import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowLeftRightIcon } from '@/components/common/sharpArrowIcons'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { CategorySelectionCheckbox } from '@/features/categories/CategorySelectionCheckbox'
import { cn } from '@/lib/utils'
import {
  Alert02Icon,
  CheckmarkCircle02Icon,
  CircleIcon,
  GitMergeIcon,
  GitPullRequestClosedIcon,
  GitPullRequestCreateArrow,
  MinusSignIcon,
  RepeatIcon,
  Tick02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { LoaderCircle } from 'lucide-react'
import {
  memo,
  type MutableRefObject,
  type ReactNode,
  useCallback,
  useMemo,
  useRef,
  useState,
} from 'react'
import { RowStatusRing } from './RowStatusRing'
import type {
  CsvImportLedgerAccount,
  CsvImportRow,
  CsvImportRowDecision,
  CsvImportRowEntity,
  CsvImportRowsResponse,
} from './types'

export const CSV_IMPORT_REVIEW_QUEUE_GRID =
  'grid-cols-[40px_28px_minmax(240px,1.35fr)_minmax(300px,1.1fr)_minmax(120px,160px)_88px_56px]'
const CSV_IMPORT_RECURRING_QUEUE_GRID =
  'grid-cols-[40px_28px_minmax(240px,1.35fr)_minmax(300px,1.1fr)_minmax(120px,160px)_96px_64px]'

const QueueAmountCell = memo(function QueueAmountCell({
  amount,
  currency,
}: {
  amount?: number | null
  currency?: string | null
}) {
  return (
    <div
      role="cell"
      className="relative z-[1] min-w-0 truncate whitespace-nowrap text-zinc-900"
    >
      {amount !== null && amount !== undefined && currency ? (
        <MoneyParts
          amount={amount}
          currency={currency}
          options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
          className="text-zinc-900"
        />
      ) : (
        '—'
      )}
    </div>
  )
})

const MemoRowStatusRing = memo(RowStatusRing)

function rowTitle(row: CsvImportRow): string {
  return row.description?.trim() || `Row ${row.row_number}`
}

function QueueAccountPill({
  entity,
  accountsById,
  accountsByName,
}: {
  entity?: CsvImportRowEntity | null
  accountsById: Map<string, CsvImportLedgerAccount>
  accountsByName: Map<string, CsvImportLedgerAccount>
}) {
  const accountName = entity?.name?.trim()
  if (!accountName) return null
  const account =
    (entity?.id ? accountsById.get(entity.id) : undefined) ??
    accountsByName.get(accountName.toLocaleLowerCase())

  return (
    <AccountCardPill
      value={accountName}
      accountName={accountName}
      cardLast4={account?.card_last4}
      network={account?.card_network}
      variant="account"
      size="sm"
      className="max-w-full"
      textClassName="max-w-[8rem]"
    />
  )
}

const QueueAccountCell = memo(function QueueAccountCell({
  row,
  accountsById,
  accountsByName,
}: {
  row: CsvImportRow
  accountsById: Map<string, CsvImportLedgerAccount>
  accountsByName: Map<string, CsvImportLedgerAccount>
}) {
  const isTransfer = row.transaction_type === 'transfer'
  if (isTransfer) {
    const hasSource = Boolean(row.account?.name?.trim())
    const hasDestination = Boolean(row.counter_account?.name?.trim())
    if (!hasSource && !hasDestination) {
      return <span className="text-zinc-300">—</span>
    }
    return (
      <span className="inline-flex min-w-0 max-w-full items-center gap-1">
        <QueueAccountPill
          entity={row.account}
          accountsById={accountsById}
          accountsByName={accountsByName}
        />
        {hasSource && hasDestination ? (
          <HugeiconsIcon
            icon={ArrowLeftRightIcon}
            size={10}
            strokeWidth={1.8}
            className="shrink-0 text-zinc-400"
            aria-hidden
          />
        ) : null}
        <QueueAccountPill
          entity={row.counter_account}
          accountsById={accountsById}
          accountsByName={accountsByName}
        />
      </span>
    )
  }

  return row.account?.name?.trim() ? (
    <QueueAccountPill
      entity={row.account}
      accountsById={accountsById}
      accountsByName={accountsByName}
    />
  ) : (
    <span className="text-zinc-300">—</span>
  )
})

/** Include/exclude action — not row readiness status. */
const QueueIncludeGate = memo(function QueueIncludeGate({
  decision,
}: {
  decision: CsvImportRowDecision
}) {
  if (decision === 'include') {
    return (
      <span
        className="inline-flex items-center text-zinc-700"
        aria-label="Included"
        title="Included"
      >
        <HugeiconsIcon icon={Tick02Icon} size={14} strokeWidth={2} aria-hidden />
      </span>
    )
  }
  return (
    <span
      className="inline-flex items-center text-zinc-300"
      aria-label="Excluded"
      title="Excluded"
    >
      <HugeiconsIcon icon={MinusSignIcon} size={14} strokeWidth={2} aria-hidden />
    </span>
  )
})

function QueueAiStatusTooltip({
  label,
  tooltip,
  className,
  children,
}: {
  label: string
  tooltip: string
  className?: string
  children: ReactNode
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          tabIndex={0}
          className={cn(
            'inline-flex items-center justify-center outline-none',
            className
          )}
          aria-label={label}
        >
          {children}
        </span>
      </TooltipTrigger>
      <TooltipContent
        side="right"
        className="w-max max-w-none px-2 py-1 text-[11px] leading-4"
      >
        {tooltip}
      </TooltipContent>
    </Tooltip>
  )
}

const QUEUE_AI_STATUS_COPY: Record<
  NonNullable<CsvImportRow['ai_resolution_status']>,
  { label: string; tooltip: string }
> = {
  queued: {
    label: 'AI resolution queued',
    tooltip: 'Resolve queued for this row.',
  },
  working: {
    label: 'AI resolution in progress',
    tooltip: 'Resolve is working on this row.',
  },
  ready: {
    label: 'AI resolution ready',
    tooltip: 'AI fixes ready to review or accept.',
  },
  needs_user: {
    label: 'AI needs your input',
    tooltip: 'AI could not resolve this. Needs your input.',
  },
  accepted: {
    label: 'AI fixes applied',
    tooltip: 'AI fixes applied to this row.',
  },
  stale: {
    label: 'AI resolution outdated',
    tooltip: 'Row changed after resolve. Run again if needed.',
  },
  failed: {
    label: 'AI failed',
    tooltip: 'Resolve failed. Retry or fix manually.',
  },
}

const QueueAiStatus = memo(function QueueAiStatus({ row }: { row: CsvImportRow }) {
  const status = row.ai_resolution_status
  if (!status) {
    return (
      <QueueAiStatusTooltip
        label="AI unprocessed"
        tooltip="Not yet run through Intelligence Resolve."
        className="text-zinc-400"
      >
        <HugeiconsIcon icon={CircleIcon} size={12} strokeWidth={1.8} aria-hidden />
      </QueueAiStatusTooltip>
    )
  }
  const copy = QUEUE_AI_STATUS_COPY[status] ?? {
    label: status,
    tooltip: status,
  }
  if (status === 'failed') {
    return (
      <QueueAiStatusTooltip
        label={copy.label}
        tooltip={copy.tooltip}
        className="text-red-500"
      >
        <HugeiconsIcon icon={Alert02Icon} size={13} strokeWidth={1.8} aria-hidden />
      </QueueAiStatusTooltip>
    )
  }
  if (status === 'queued' || status === 'working') {
    return (
      <QueueAiStatusTooltip
        label={copy.label}
        tooltip={copy.tooltip}
        className="text-zinc-500"
      >
        <LoaderCircle className="size-3 animate-spin" aria-hidden />
      </QueueAiStatusTooltip>
    )
  }
  if (status === 'ready') {
    return (
      <QueueAiStatusTooltip
        label={copy.label}
        tooltip={copy.tooltip}
        className="text-emerald-500"
      >
        <HugeiconsIcon
          icon={GitPullRequestCreateArrow}
          size={15}
          strokeWidth={1.8}
          aria-hidden
        />
      </QueueAiStatusTooltip>
    )
  }
  if (status === 'needs_user') {
    return (
      <QueueAiStatusTooltip
        label={copy.label}
        tooltip={copy.tooltip}
        className="text-amber-500"
      >
        <HugeiconsIcon
          icon={GitPullRequestClosedIcon}
          size={14}
          strokeWidth={1.8}
          aria-hidden
        />
      </QueueAiStatusTooltip>
    )
  }
  if (status === 'accepted') {
    return (
      <QueueAiStatusTooltip
        label={copy.label}
        tooltip={copy.tooltip}
        className="text-violet-500"
      >
        <HugeiconsIcon icon={GitMergeIcon} size={15} strokeWidth={1.8} aria-hidden />
      </QueueAiStatusTooltip>
    )
  }
  if (status === 'stale') {
    return (
      <QueueAiStatusTooltip
        label={copy.label}
        tooltip={copy.tooltip}
        className="text-[11px] text-zinc-500"
      >
        Changed
      </QueueAiStatusTooltip>
    )
  }
  return (
    <QueueAiStatusTooltip label={copy.label} tooltip={copy.tooltip} className="text-[11px] text-zinc-500">
      {status}
    </QueueAiStatusTooltip>
  )
})

function recurringCadenceLabel(cadence?: string | null): string {
  const value = cadence?.trim()
  return value ? `${value.charAt(0).toUpperCase()}${value.slice(1)}` : 'Recurring'
}

const RecurringQueueRow = memo(function RecurringQueueRow({
  row,
  active,
  disabled,
  accountsById,
  accountsByName,
  onActivate,
  buttonRefs,
}: {
  row: CsvImportRow
  active: boolean
  disabled: boolean
  accountsById: Map<string, CsvImportLedgerAccount>
  accountsByName: Map<string, CsvImportLedgerAccount>
  onActivate: (rowId: string) => void
  buttonRefs: MutableRefObject<Map<string, HTMLButtonElement>>
}) {
  const recurring = row.recurring
  const title = recurring?.merchant?.trim() || rowTitle(row)
  const amount = recurring?.amount ?? row.amount
  const currency = recurring?.currency ?? row.currency

  return (
    <div
      role="row"
      data-csv-recurring-series
      onClick={() => {
        if (!disabled) onActivate(row.id)
      }}
      className={cn(
        'group relative isolate grid h-11 cursor-pointer items-center gap-2 rounded-[10px] py-2 text-[13px]',
        CSV_IMPORT_RECURRING_QUEUE_GRID
      )}
    >
      <span
        aria-hidden
        className={cn(
          'pointer-events-none absolute inset-y-0 -left-4 -right-4 z-0 rounded-[10px] transition-colors',
          active ? 'bg-zinc-100' : 'group-hover:bg-zinc-100/80'
        )}
      />
      <div
        role="cell"
        aria-label={`${recurring?.occurrences ?? 1} recurring occurrences`}
        className="relative z-[1] inline-flex items-center gap-1 tabular-nums text-zinc-600"
      >
        <span>{recurring?.occurrences ?? 1}</span>
        <HugeiconsIcon
          icon={RepeatIcon}
          size={12}
          strokeWidth={1.6}
          className="text-zinc-400"
          aria-hidden
        />
      </div>
      <div role="cell" className="relative z-[1] flex items-center justify-center">
        <QueueAiStatus row={row} />
      </div>
      <div role="cell" className="relative z-[1] min-w-0">
        <button
          ref={(node) => {
            if (node) buttonRefs.current.set(row.id, node)
            else buttonRefs.current.delete(row.id)
          }}
          type="button"
          disabled={disabled}
          aria-current={active ? 'true' : undefined}
          aria-label={`Review recurring series: ${title}`}
          onClick={(event) => {
            event.stopPropagation()
            onActivate(row.id)
          }}
          className="relative z-[2] -ml-1.5 block h-6 max-w-full rounded-md bg-transparent px-1.5 text-left text-[13px] font-medium leading-5 text-zinc-900 outline-none transition-[background-color,box-shadow] duration-150 ease-out hover:bg-white hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.06)] focus:bg-white focus:shadow-[0_0_0_1px_rgba(0,0,0,0.12),0_0_0_3px_rgba(0,0,0,0.05)]"
        >
          <span className="block truncate">{title}</span>
        </button>
      </div>
      <div role="cell" className="relative z-[1] min-w-0">
        <QueueAccountCell
          row={row}
          accountsById={accountsById}
          accountsByName={accountsByName}
        />
      </div>
      <QueueAmountCell amount={amount} currency={currency} />
      <div role="cell" className="relative z-[1] text-right text-zinc-600">
        {recurringCadenceLabel(recurring?.cadence)}
      </div>
      <div
        role="cell"
        className={cn(
          'relative z-[1] flex justify-end',
          recurring?.review_status === 'confirmed' ? 'text-emerald-500' : 'text-amber-500'
        )}
        aria-label={
          recurring?.review_status === 'confirmed'
            ? `Confirmed as ${recurring.classification?.replace('_', ' ') ?? 'recurring'}`
            : 'Needs recurring review'
        }
        title={recurring?.review_status === 'confirmed' ? 'Confirmed' : 'Needs review'}
      >
        <HugeiconsIcon
          icon={recurring?.review_status === 'confirmed' ? Tick02Icon : CircleIcon}
          size={13}
          strokeWidth={recurring?.review_status === 'confirmed' ? 2.2 : 1.8}
          aria-hidden
        />
      </div>
    </div>
  )
})

const QueueDescriptionCell = memo(function QueueDescriptionCell({
  row,
  active,
  disabled,
  onActivate,
  onUpdateDescription,
  buttonRefs,
}: {
  row: CsvImportRow
  active: boolean
  disabled: boolean
  onActivate: (rowId: string) => void
  onUpdateDescription: (rowId: string, description: string) => Promise<boolean>
  buttonRefs: MutableRefObject<Map<string, HTMLButtonElement>>
}) {
  const title = rowTitle(row)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(row.description ?? '')
  const saveInFlightRef = useRef(false)

  const saveDescription = async () => {
    if (saveInFlightRef.current) return
    const description = draft.trim()
    if (!description || description === row.description?.trim()) {
      setDraft(row.description ?? '')
      setEditing(false)
      return
    }
    saveInFlightRef.current = true
    try {
      if (await onUpdateDescription(row.id, description)) {
        setEditing(false)
      }
    } finally {
      saveInFlightRef.current = false
    }
  }

  return (
    <div role="cell" className="relative z-[1] min-w-0">
      {editing ? (
        <input
          autoFocus
          aria-label={`Edit description for row ${row.row_number}`}
          value={draft}
          maxLength={500}
          disabled={disabled}
          onClick={(event) => event.stopPropagation()}
          onChange={(event) => setDraft(event.target.value)}
          onBlur={() => void saveDescription()}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault()
              void saveDescription()
            } else if (event.key === 'Escape') {
              event.preventDefault()
              setDraft(row.description ?? '')
              setEditing(false)
            }
          }}
          className="relative z-[2] -ml-1.5 block h-6 w-full max-w-full rounded-md border-0 bg-white px-1.5 text-[13px] font-medium leading-5 text-zinc-900 shadow-[0_0_0_1px_rgba(0,0,0,0.12),0_0_0_3px_rgba(0,0,0,0.05)] outline-none"
        />
      ) : (
        <button
          ref={(node) => {
            if (node) buttonRefs.current.set(row.id, node)
            else buttonRefs.current.delete(row.id)
          }}
          type="button"
          disabled={disabled}
          aria-current={active ? 'true' : undefined}
          aria-label={`Review row ${row.row_number}: ${title}`}
          onClick={() => {
            onActivate(row.id)
            setDraft(row.description ?? '')
            setEditing(true)
          }}
          className="relative z-[2] -ml-1.5 box-border block h-6 max-w-full rounded-md bg-transparent px-1.5 text-left text-[13px] font-medium leading-5 text-zinc-900 outline-none transition-[background-color,box-shadow] duration-150 ease-out hover:bg-white hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.06)] focus:bg-white focus:shadow-[0_0_0_1px_rgba(0,0,0,0.12),0_0_0_3px_rgba(0,0,0,0.05)]"
        >
          <span className="block truncate">{title}</span>
        </button>
      )}
    </div>
  )
})

const ReviewQueueRow = memo(function ReviewQueueRow({
  row,
  active,
  selected,
  selectedAbove,
  selectedBelow,
  dimmed,
  disabled,
  accountsById,
  accountsByName,
  onActivate,
  onUpdateDescription,
  onToggleSelect,
  buttonRefs,
}: {
  row: CsvImportRow
  active: boolean
  selected: boolean
  selectedAbove: boolean
  selectedBelow: boolean
  /** Selected but no longer in the active server filter — keep visible, mute copy. */
  dimmed: boolean
  disabled: boolean
  accountsById: Map<string, CsvImportLedgerAccount>
  accountsByName: Map<string, CsvImportLedgerAccount>
  onActivate: (rowId: string) => void
  onUpdateDescription: (rowId: string, description: string) => Promise<boolean>
  onToggleSelect: (rowId: string) => void
  buttonRefs: MutableRefObject<Map<string, HTMLButtonElement>>
}) {
  const title = rowTitle(row)

  return (
    <div
      role="row"
      data-csv-review-row
      data-csv-review-row-dimmed={dimmed ? 'true' : undefined}
      onClick={(event) => {
        if (disabled) return
        const target = event.target as HTMLElement
        if (target.closest('button, input, [role="checkbox"]')) return
        onActivate(row.id)
      }}
      className={cn(
        'group relative isolate grid h-11 cursor-pointer items-center gap-2 rounded-[10px] py-2 text-[13px]',
        CSV_IMPORT_REVIEW_QUEUE_GRID,
        dimmed &&
          'text-zinc-400 [&_[role=cell]]:text-zinc-400 [&_button]:!text-zinc-400 [&_.text-zinc-900]:!text-zinc-400 [&_.text-zinc-700]:!text-zinc-400 [&_.text-zinc-600]:!text-zinc-400 [&_span]:!text-zinc-400'
      )}
    >
      <span
        aria-hidden
        data-csv-review-row-background
        className={cn(
          'pointer-events-auto absolute inset-y-0 -left-11 -right-4 z-0 transition-colors',
          selected
            ? [
                'bg-zinc-100 group-hover:bg-zinc-100',
                selectedAbove ? 'rounded-t-none' : 'rounded-t-[10px]',
                selectedBelow ? 'rounded-b-none' : 'rounded-b-[10px]',
              ]
            : 'rounded-[10px] group-hover:bg-zinc-100/80'
        )}
      />

      <div role="cell" className="relative z-[1] tabular-nums text-zinc-600">
        <CategorySelectionCheckbox
          checked={selected}
          onCheckedChange={() => onToggleSelect(row.id)}
          label={`Select row ${row.row_number}: ${title}`}
          className={cn(
            'absolute -left-8 top-1/2 z-[3] -translate-y-1/2 opacity-0 group-hover:opacity-100 focus-visible:opacity-100',
            selected && 'opacity-100'
          )}
        />
        {row.row_number}
      </div>

      <div role="cell" className="relative z-[1] flex items-center justify-center">
        <QueueAiStatus row={row} />
      </div>

      <QueueDescriptionCell
        row={row}
        active={active}
        disabled={disabled}
        onActivate={onActivate}
        onUpdateDescription={onUpdateDescription}
        buttonRefs={buttonRefs}
      />

      <div role="cell" className="relative z-[1] min-w-0">
        <QueueAccountCell
          row={row}
          accountsById={accountsById}
          accountsByName={accountsByName}
        />
      </div>

      <QueueAmountCell amount={row.amount} currency={row.currency} />

      <div role="cell" className="relative z-[1] flex justify-end text-zinc-500">
        <MemoRowStatusRing row={row} />
      </div>
      <div role="cell" className="relative z-[1] flex justify-end text-zinc-500">
        <QueueIncludeGate decision={row.decision} />
      </div>
    </div>
  )
})

export function CsvImportReviewQueue({
  data,
  accounts = null,
  recurringGrouped = false,
  activeRowId,
  selectedIds,
  dimmedRowIds,
  refreshing,
  onActivate,
  onUpdateDescription,
  onToggleSelect,
  onToggleSelectAll,
  buttonRefs,
}: {
  data: CsvImportRowsResponse
  /** Ledger metadata for Account Detail-style identity pills. */
  accounts?: CsvImportLedgerAccount[] | null
  recurringGrouped?: boolean
  activeRowId: string | null
  selectedIds: Set<string>
  /** Rows pinned in the queue after leaving the active filter (still selected). */
  dimmedRowIds?: Set<string>
  refreshing: boolean
  onActivate: (rowId: string) => void
  onUpdateDescription: (rowId: string, description: string) => Promise<boolean>
  onToggleSelect: (rowId: string) => void
  onToggleSelectAll: (ids: string[]) => void
  buttonRefs: MutableRefObject<Map<string, HTMLButtonElement>>
}) {
  const accountsById = useMemo(() => {
    const map = new Map<string, CsvImportLedgerAccount>()
    for (const account of accounts ?? []) map.set(account.id, account)
    return map
  }, [accounts])
  const accountsByName = useMemo(() => {
    const map = new Map<string, CsvImportLedgerAccount>()
    for (const account of accounts ?? []) map.set(account.name.toLocaleLowerCase(), account)
    return map
  }, [accounts])
  const onActivateRef = useRef(onActivate)
  const onUpdateDescriptionRef = useRef(onUpdateDescription)
  onActivateRef.current = onActivate
  onUpdateDescriptionRef.current = onUpdateDescription
  const activateRow = useCallback((rowId: string) => onActivateRef.current(rowId), [])
  const updateDescription = useCallback(
    (rowId: string, description: string) =>
      onUpdateDescriptionRef.current(rowId, description),
    []
  )
  const rowCacheRef = useRef(new Map<string, { signature: string; row: CsvImportRow }>())
  const stableItems = useMemo(() => {
    const cache = rowCacheRef.current
    const visible = new Set<string>()
    const items = data.items.map((row) => {
      visible.add(row.id)
      const signature = JSON.stringify(row)
      const cached = cache.get(row.id)
      if (cached?.signature === signature) return cached.row
      cache.set(row.id, { signature, row })
      return row
    })
    if (cache.size > 1_000) {
      for (const rowId of cache.keys()) {
        if (cache.size <= 1_000) break
        if (!visible.has(rowId)) cache.delete(rowId)
      }
    }
    return items
  }, [data.items])
  const visibleIds = useMemo(() => stableItems.map((row) => row.id), [stableItems])
  const allSelected = visibleIds.length > 0 && visibleIds.every((id) => selectedIds.has(id))
  const someSelected = visibleIds.some((id) => selectedIds.has(id))
  const selectedAdjacency = useMemo(() => {
    const adjacency = new Map<string, { above: boolean; below: boolean }>()
    visibleIds.forEach((id, index) => {
      if (!selectedIds.has(id)) return
      adjacency.set(id, {
        above: index > 0 && selectedIds.has(visibleIds[index - 1]),
        below: index < visibleIds.length - 1 && selectedIds.has(visibleIds[index + 1]),
      })
    })
    return adjacency
  }, [selectedIds, visibleIds])

  if (data.items.length === 0) {
    return (
      <div className="flex min-h-64 flex-col items-center justify-center px-6 text-center">
        <HugeiconsIcon
          icon={CheckmarkCircle02Icon}
          size={22}
          strokeWidth={1.5}
          className="text-zinc-400"
          aria-hidden
        />
        <p className="mt-3 text-sm font-medium text-zinc-800">
          {recurringGrouped ? 'No recurring series match this filter' : 'No rows match this filter'}
        </p>
      </div>
    )
  }

  if (recurringGrouped) {
    return (
      <div
        className="scrollbar-hide h-full w-full min-w-0 overflow-auto pb-28 pl-6 pr-6 pt-1 lg:pr-8"
        aria-busy={refreshing}
      >
        <div
          role="table"
          aria-label="Recurring series"
          className="w-full min-w-[1100px] overflow-visible bg-white pl-10"
          data-csv-recurring-queue
        >
          <div
            role="row"
            className={cn(
              'grid items-center gap-2 py-3 text-[11px] font-medium text-zinc-500',
              CSV_IMPORT_RECURRING_QUEUE_GRID
            )}
          >
            <div role="columnheader">Runs</div>
            <div role="columnheader" aria-label="AI" />
            <div role="columnheader">Recurring item</div>
            <div role="columnheader">Account</div>
            <div role="columnheader">Typical amount</div>
            <div role="columnheader" className="text-right">
              Cadence
            </div>
            <div role="columnheader" className="text-right">
              Review
            </div>
          </div>
          <div role="rowgroup">
            {stableItems.map((row) => (
              <RecurringQueueRow
                key={row.id}
                row={row}
                active={row.id === activeRowId}
                disabled={refreshing}
                accountsById={accountsById}
                accountsByName={accountsByName}
                onActivate={activateRow}
                buttonRefs={buttonRefs}
              />
            ))}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div
      className="scrollbar-hide h-full w-full min-w-0 overflow-auto pb-28 pl-6 pr-6 pt-1 lg:pr-8"
      aria-busy={refreshing}
    >
      <div
        role="table"
        aria-label="CSV rows awaiting review"
        className="w-full min-w-[1100px] overflow-visible bg-white pl-10"
        data-csv-review-queue
      >
        <div
          role="row"
          className={cn(
            'grid items-center gap-2 py-3 text-[11px] font-medium text-zinc-500',
            CSV_IMPORT_REVIEW_QUEUE_GRID
          )}
        >
          <div role="columnheader" className="group/header relative">
            <CategorySelectionCheckbox
              checked={allSelected ? true : someSelected ? 'indeterminate' : false}
              onCheckedChange={() => onToggleSelectAll(visibleIds)}
              label="Select all visible rows"
              className={cn(
                'absolute -left-8 top-1/2 -translate-y-1/2 focus-visible:opacity-100',
                someSelected ? 'opacity-100' : 'opacity-0 group-hover/header:opacity-100'
              )}
            />
            Row
          </div>
          <div role="columnheader" aria-label="AI" />
          <div role="columnheader">Transaction</div>
          <div role="columnheader">Account</div>
          <div role="columnheader">Amount</div>
          <div role="columnheader" className="text-right">
            Status
          </div>
          <div role="columnheader" className="text-right">
            Include
          </div>
        </div>

        <div role="rowgroup">
          {stableItems.map((row) => (
            <ReviewQueueRow
              key={row.id}
              row={row}
              active={row.id === activeRowId}
              selected={selectedIds.has(row.id)}
              selectedAbove={selectedAdjacency.get(row.id)?.above ?? false}
              selectedBelow={selectedAdjacency.get(row.id)?.below ?? false}
              dimmed={dimmedRowIds?.has(row.id) ?? false}
              disabled={refreshing}
              accountsById={accountsById}
              accountsByName={accountsByName}
              onActivate={activateRow}
              onUpdateDescription={updateDescription}
              onToggleSelect={onToggleSelect}
              buttonRefs={buttonRefs}
            />
          ))}
        </div>
      </div>
    </div>
  )
}
