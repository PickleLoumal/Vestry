import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { ConfidenceMeter, type MatchConfidence } from '@/components/common'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { CategorySelectionCheckbox } from '@/features/categories/CategorySelectionCheckbox'
import { cn } from '@/lib/utils'
import { CheckmarkCircle02Icon, MinusSignIcon, Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type MutableRefObject, useMemo, useRef, useState } from 'react'
import { RowStatusRing } from './RowStatusRing'
import type {
  CsvImportEntityMatch,
  CsvImportRow,
  CsvImportRowDecision,
  CsvImportRowEntity,
  CsvImportRowsResponse,
} from './types'

export const CSV_IMPORT_REVIEW_QUEUE_GRID =
  'grid-cols-[40px_28px_minmax(200px,1.2fr)_minmax(140px,1fr)_minmax(140px,1fr)_96px_64px]'

function confidenceLevel(confidence: number): MatchConfidence {
  if (confidence >= 0.9) return 'high'
  if (confidence >= 0.7) return 'medium'
  return 'low'
}

function confidencePercent(confidence: number): number {
  return Math.max(0, Math.min(100, Math.round(confidence * 100)))
}

function rowTitle(row: CsvImportRow): string {
  return row.description?.trim() || `Row ${row.row_number}`
}

function QueueAccountPill({ entity }: { entity?: CsvImportRowEntity | null }) {
  const accountName = entity?.name?.trim()
  if (!accountName) return null

  return (
    <AccountCardPill
      value={accountName}
      accountName={accountName}
      variant="account"
      size="xs"
      className="max-w-full border-transparent bg-zinc-50/80"
      textClassName="max-w-[7rem]"
    />
  )
}

function QueueAccountCell({ row }: { row: CsvImportRow }) {
  const isTransfer = row.transaction_type === 'transfer'
  if (isTransfer) {
    const hasSource = Boolean(row.account?.name?.trim())
    const hasDestination = Boolean(row.counter_account?.name?.trim())
    if (!hasSource && !hasDestination) {
      return <span className="text-zinc-300">—</span>
    }
    return (
      <span className="inline-flex min-w-0 max-w-full items-center gap-1">
        <QueueAccountPill entity={row.account} />
        {hasSource && hasDestination ? (
          <HugeiconsIcon
            icon={ArrowRight01Icon}
            size={10}
            strokeWidth={1.8}
            className="shrink-0 text-zinc-400"
            aria-hidden
          />
        ) : null}
        <QueueAccountPill entity={row.counter_account} />
      </span>
    )
  }

  return row.account?.name?.trim() ? (
    <QueueAccountPill entity={row.account} />
  ) : (
    <span className="text-zinc-300">—</span>
  )
}

/** Include/exclude gate — not row readiness status. */
function QueueIncludeGate({ decision }: { decision: CsvImportRowDecision }) {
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
  if (decision === 'exclude') {
    return (
      <span
        className="inline-flex items-center text-zinc-300"
        aria-label="Excluded"
        title="Excluded"
      >
        <HugeiconsIcon icon={MinusSignIcon} size={14} strokeWidth={2} aria-hidden />
      </span>
    )
  }
  return (
    <span
      className="inline-flex items-center text-zinc-300"
      aria-label="Include unset"
      title="Include unset"
    >
      —
    </span>
  )
}

function ReviewQueueRow({
  row,
  accountMatches,
  active,
  selected,
  selectedAbove,
  selectedBelow,
  disabled,
  onActivate,
  onUpdateDescription,
  onToggleSelect,
  buttonRefs,
}: {
  row: CsvImportRow
  accountMatches: CsvImportEntityMatch[]
  active: boolean
  selected: boolean
  selectedAbove: boolean
  selectedBelow: boolean
  disabled: boolean
  onActivate: (rowId: string) => void
  onUpdateDescription: (rowId: string, description: string) => Promise<boolean>
  onToggleSelect: (rowId: string) => void
  buttonRefs: MutableRefObject<Map<string, HTMLButtonElement>>
}) {
  const percent = confidencePercent(row.confidence)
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
    <div
      role="row"
      data-csv-review-row
      onClick={(event) => {
        if (disabled) return
        const target = event.target as HTMLElement
        if (target.closest('button, input, [role="checkbox"]')) return
        onActivate(row.id)
      }}
      className={cn(
        'group relative isolate grid h-11 cursor-pointer items-center gap-2 rounded-[10px] py-2 text-[13px]',
        CSV_IMPORT_REVIEW_QUEUE_GRID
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

      <div role="cell" className="relative z-[1] flex items-center justify-center text-zinc-500">
        <ConfidenceMeter
          level={confidenceLevel(row.confidence)}
          percent={percent}
          showPercent={false}
          title={`${percent}% confidence`}
          aria-label={`${percent}% confidence`}
        />
      </div>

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

      <div role="cell" className="relative z-[1] min-w-0">
        <QueueAccountCell row={row} />
      </div>

      <div
        role="cell"
        className="relative z-[1] min-w-0 truncate whitespace-nowrap text-zinc-900"
      >
        {row.amount !== null && row.amount !== undefined && row.currency ? (
          <MoneyParts
            amount={row.amount}
            currency={row.currency}
            options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
            className="text-zinc-900"
          />
        ) : (
          '—'
        )}
      </div>

      <div role="cell" className="relative z-[1] flex justify-end text-zinc-500">
        <RowStatusRing row={row} accountMatches={accountMatches} />
      </div>
      <div role="cell" className="relative z-[1] flex justify-end text-zinc-500">
        <QueueIncludeGate decision={row.decision} />
      </div>
    </div>
  )
}

export function CsvImportReviewQueue({
  data,
  accountMatches,
  activeRowId,
  selectedIds,
  refreshing,
  onActivate,
  onUpdateDescription,
  onToggleSelect,
  onToggleSelectAll,
  buttonRefs,
}: {
  data: CsvImportRowsResponse
  accountMatches: CsvImportEntityMatch[]
  activeRowId: string | null
  selectedIds: Set<string>
  refreshing: boolean
  onActivate: (rowId: string) => void
  onUpdateDescription: (rowId: string, description: string) => Promise<boolean>
  onToggleSelect: (rowId: string) => void
  onToggleSelectAll: (ids: string[]) => void
  buttonRefs: MutableRefObject<Map<string, HTMLButtonElement>>
}) {
  const visibleIds = useMemo(() => data.items.map((row) => row.id), [data.items])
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
        <p className="mt-3 text-sm font-medium text-zinc-800">No rows match this filter</p>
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
          <div role="columnheader" aria-label="Confidence" />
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
          {data.items.map((row) => (
            <ReviewQueueRow
              key={row.id}
              row={row}
              accountMatches={accountMatches}
              active={row.id === activeRowId}
              selected={selectedIds.has(row.id)}
              selectedAbove={selectedAdjacency.get(row.id)?.above ?? false}
              selectedBelow={selectedAdjacency.get(row.id)?.below ?? false}
              disabled={refreshing}
              onActivate={onActivate}
              onUpdateDescription={onUpdateDescription}
              onToggleSelect={onToggleSelect}
              buttonRefs={buttonRefs}
            />
          ))}
        </div>
      </div>
    </div>
  )
}
