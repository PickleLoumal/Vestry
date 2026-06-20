import { Input } from '@/components/ui/Input'
import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/popover'
import { cn } from '@/lib/utils'
import { InformationCircleIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ReactNode, useEffect, useRef, useState } from 'react'

export type BudgetScopeTableRow = {
  key: string
  label: string
  budget: number
  budgetInput: string
  spent: number
  remaining: number
  utilizationPct: number
  currency: string
  editable: boolean
  inputLabel: string
  onBudgetInputChange?: (value: string) => void
  /** Saved-plan pace stats (server), surfaced in the per-row stats popover. */
  allocationPct?: number | null
  dailyBudget?: number | null
  periodDailyBudget?: number | null
}

type BudgetScopeTableProps = {
  rows: BudgetScopeTableRow[]
  /** Unallocated remainder of the global budget, rendered as a neutral buffer segment. */
  bufferAmount?: number | null
  /** Sub-label shown above the composition strip (e.g. "Category mix"). */
  mixLabel?: string
}

/** Earth palette — shared visual language with the proposal budget card. */
const ALLOCATION_PALETTE = [
  '#93A4ACCC',
  '#B09580CC',
  '#819C7BCC',
  '#D8D0BECC',
  '#C18E78CC',
  '#D3AA77CC',
  '#969696CC',
  '#9D8BA2CC',
  '#8FA0B8CC',
  '#B8A76ECC',
  '#B98C8CCC',
  '#A5AD91CC',
] as const
const BUFFER_COLOR = '#e4e4e7'

function colorByKey(rows: BudgetScopeTableRow[]): ReadonlyMap<string, string> {
  const sorted = [...rows].sort(
    (a, b) => Number(a.budget === 0) - Number(b.budget === 0) || b.budget - a.budget
  )
  return new Map(
    sorted.map((row, index) => [row.key, ALLOCATION_PALETTE[index % ALLOCATION_PALETTE.length]])
  )
}

function formatAmount(amount: number): string {
  return Math.abs(amount).toLocaleString(undefined, {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  })
}

function formatPercent(value: number): string {
  return `${value.toFixed(1)}%`
}

function formatShare(share: number): string {
  return new Intl.NumberFormat('en', {
    style: 'percent',
    minimumFractionDigits: 0,
    maximumFractionDigits: share > 0 && share < 0.01 ? 1 : 0,
  }).format(share)
}

const UtilizationRing = ({ pct, over }: { pct: number; over: boolean }) => {
  const radius = 6
  const circumference = 2 * Math.PI * radius
  const progress = Math.min(100, Math.max(0, pct)) / 100
  return (
    <svg
      width={16}
      height={16}
      viewBox="0 0 16 16"
      className="shrink-0 -rotate-90"
      aria-hidden
      role="presentation"
    >
      <circle cx={8} cy={8} r={radius} fill="none" strokeWidth={2} className="stroke-zinc-100" />
      <circle
        cx={8}
        cy={8}
        r={radius}
        fill="none"
        strokeWidth={2}
        strokeLinecap="round"
        className={over ? 'stroke-rose-500' : 'stroke-zinc-900'}
        strokeDasharray={circumference}
        strokeDashoffset={circumference * (1 - progress)}
      />
    </svg>
  )
}

const Money = ({
  amount,
  currency,
  sign = '',
}: {
  amount: number
  currency: string
  sign?: string
}) => (
  <span className="inline-flex items-baseline justify-end gap-1 tabular-nums">
    <span>
      {sign}
      {formatAmount(amount)}
    </span>
    <span className="text-[0.78em] font-normal tracking-normal opacity-70">{currency}</span>
  </span>
)

type StripSegment = {
  key: string
  label: string
  amount: number
  color: string
}

const CompositionStrip = ({
  rows,
  bufferAmount,
  colors,
  highlightedKey,
  setHighlightedKey,
  ariaLabel,
}: {
  rows: BudgetScopeTableRow[]
  bufferAmount: number | null
  colors: ReadonlyMap<string, string>
  highlightedKey: string | null
  setHighlightedKey: (key: string | null) => void
  ariaLabel: string
}) => {
  const segments: StripSegment[] = [
    ...rows
      .filter((row) => row.budget > 0)
      .map((row) => ({
        key: row.key,
        label: row.label,
        amount: row.budget,
        color: colors.get(row.key) ?? BUFFER_COLOR,
      })),
    ...(bufferAmount !== null && bufferAmount > 0.005
      ? [{ key: 'buffer', label: 'Unallocated', amount: bufferAmount, color: BUFFER_COLOR }]
      : []),
  ].sort((a, b) => b.amount - a.amount)

  const total = segments.reduce((sum, segment) => sum + segment.amount, 0)
  if (total <= 0) return null

  let startPercent = 0
  const positioned = segments.map((segment, index) => {
    const widthPercent = (segment.amount / total) * 100
    const entry = { ...segment, index, startPercent, widthPercent }
    startPercent += widthPercent
    return entry
  })

  return (
    <div className="relative h-1.5 w-full rounded-full bg-zinc-100" aria-label={ariaLabel}>
      {positioned.map((segment) => {
        const leftGap = segment.index > 0 ? 1 : 0
        const rightGap = segment.index < positioned.length - 1 ? 1 : 0
        const active = highlightedKey === segment.key
        const muted = highlightedKey !== null && !active
        return (
          <span
            key={segment.key}
            className="absolute top-0 h-full rounded-full transition-[filter,opacity,transform] duration-150"
            onMouseEnter={() => setHighlightedKey(segment.key)}
            onMouseLeave={() => setHighlightedKey(null)}
            title={segment.label}
            style={{
              left:
                leftGap > 0
                  ? `calc(${segment.startPercent}% + ${leftGap}px)`
                  : `${segment.startPercent}%`,
              width: `max(2px, calc(${segment.widthPercent}% - ${leftGap + rightGap}px))`,
              backgroundColor: segment.color,
              filter: active ? 'saturate(1.1) brightness(0.94)' : undefined,
              opacity: muted ? 0.42 : 1,
              transform: active ? 'scaleY(1.7)' : undefined,
              zIndex: active ? 1 : undefined,
            }}
          />
        )
      })}
    </div>
  )
}

type StatsRow = { label: string; value: ReactNode }
type StatsGroup = { title: string; rows: StatsRow[] }
const isStatsRow = (entry: StatsRow | null): entry is StatsRow => entry !== null

function buildStatsGroups(row: BudgetScopeTableRow, shareTotal: number): StatsGroup[] {
  const share =
    row.allocationPct != null
      ? `${row.allocationPct.toFixed(1)}%`
      : shareTotal > 0
        ? formatShare(Math.max(row.budget, 0) / shareTotal)
        : null

  const groups: StatsGroup[] = [
    {
      title: 'Allocation',
      rows: ([
        share ? { label: 'Share of budget', value: share } : null,
        { label: 'Target', value: <Money amount={row.budget} currency={row.currency} /> },
      ] as Array<StatsRow | null>).filter(isStatsRow),
    },
    {
      title: 'Pace',
      rows: ([
        row.periodDailyBudget != null
          ? {
              label: 'Period / day',
              value: <Money amount={row.periodDailyBudget} currency={row.currency} />,
            }
          : null,
        row.dailyBudget != null
          ? {
              label: 'Remaining / day',
              value: <Money amount={row.dailyBudget} currency={row.currency} />,
            }
          : null,
      ] as Array<StatsRow | null>).filter(isStatsRow),
    },
    {
      title: 'Activity',
      rows: [
        { label: 'Spent', value: <Money amount={row.spent} currency={row.currency} /> },
        {
          label: 'Remaining',
          value: (
            <span className={row.remaining < 0 ? 'text-rose-600' : 'text-emerald-700'}>
              <Money
                amount={row.remaining}
                currency={row.currency}
                sign={row.remaining < 0 ? '-' : ''}
              />
            </span>
          ),
        },
        { label: 'Utilization', value: formatPercent(row.utilizationPct) },
      ],
    },
  ]

  return groups.filter((group) => group.rows.length > 0)
}

const RowStatsPopover = ({
  row,
  shareTotal,
}: {
  row: BudgetScopeTableRow
  shareTotal: number
}) => {
  const [open, setOpen] = useState(false)
  const closeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const groups = buildStatsGroups(row, shareTotal)

  const clearCloseTimer = () => {
    if (closeTimerRef.current != null) {
      clearTimeout(closeTimerRef.current)
      closeTimerRef.current = null
    }
  }
  const openPanel = () => {
    clearCloseTimer()
    setOpen(true)
  }
  const scheduleClose = () => {
    clearCloseTimer()
    closeTimerRef.current = setTimeout(() => setOpen(false), 0)
  }

  useEffect(
    () => () => {
      if (closeTimerRef.current != null) clearTimeout(closeTimerRef.current)
    },
    []
  )

  if (groups.length === 0) return null

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverAnchor asChild>
        <button
          type="button"
          className={cn(
            'inline-flex size-4 shrink-0 items-center justify-center rounded-full text-zinc-300',
            'transition-colors hover:text-zinc-600',
            open ? 'text-zinc-600' : null
          )}
          onPointerEnter={openPanel}
          onPointerLeave={scheduleClose}
          onClick={() => setOpen((value) => !value)}
          onKeyDown={(event) => {
            if (event.key === 'Escape') setOpen(false)
          }}
          aria-haspopup="dialog"
          aria-expanded={open}
          aria-label={`Budget stats for ${row.label}`}
        >
          <HugeiconsIcon icon={InformationCircleIcon} size={12} strokeWidth={1.7} aria-hidden />
        </button>
      </PopoverAnchor>
      <PopoverContent
        align="start"
        side="top"
        sideOffset={6}
        className={cn(
          'w-56 rounded-md bg-white p-0 text-zinc-900',
          'shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_24px_rgba(0,0,0,0.08)]',
          'data-[state=open]:duration-100 data-[state=closed]:duration-0'
        )}
        onPointerEnter={clearCloseTimer}
        onPointerLeave={scheduleClose}
      >
        <div className="flex flex-col px-3 py-2.5">
          <div className="flex items-baseline justify-between gap-3 pb-2 shadow-[inset_0_-1px_0_0_rgba(0,0,0,0.06)]">
            <span className="min-w-0 truncate text-[11px] font-medium text-zinc-900">
              {row.label}
            </span>
            <span className="shrink-0 text-[10px] text-zinc-400">Details</span>
          </div>
          <div className="flex flex-col py-1.5">
            {groups.map((group) => (
              <section key={group.title} className="py-1.5">
                <div className="flex items-center gap-2 pb-1">
                  <p className="shrink-0 text-[10px] font-medium tracking-normal text-zinc-400">
                    {group.title}
                  </p>
                  <div className="h-px min-w-0 flex-1 bg-zinc-100" />
                </div>
                <dl className="flex flex-col">
                  {group.rows.map((entry) => (
                    <div
                      key={entry.label}
                      className="flex items-baseline justify-between gap-3 py-0.5"
                    >
                      <dt className="text-[11px] text-zinc-400">{entry.label}</dt>
                      <dd className="text-right text-[11px] tabular-nums text-zinc-700">
                        {entry.value}
                      </dd>
                    </div>
                  ))}
                </dl>
              </section>
            ))}
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )
}

export function BudgetScopeTable({
  rows,
  bufferAmount = null,
  mixLabel = 'Allocation mix',
}: BudgetScopeTableProps) {
  const [highlightedKey, setHighlightedKey] = useState<string | null>(null)
  const colors = colorByKey(rows)
  const shareTotal =
    rows.reduce((sum, row) => sum + Math.max(row.budget, 0), 0) + Math.max(bufferAmount ?? 0, 0)
  const highlightedRow =
    highlightedKey === 'buffer'
      ? null
      : highlightedKey
        ? rows.find((row) => row.key === highlightedKey)
        : undefined
  const highlightedShareLabel =
    highlightedKey === 'buffer' && bufferAmount && shareTotal > 0
      ? formatShare(Math.max(bufferAmount, 0) / shareTotal)
      : highlightedRow && shareTotal > 0
        ? formatShare(Math.max(highlightedRow.budget, 0) / shareTotal)
        : '100%'
  const highlightedShareTitle =
    highlightedKey === 'buffer' ? 'Unallocated' : highlightedRow ? highlightedRow.label : undefined

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-[11px] font-medium text-zinc-400">{mixLabel}</span>
        <span
          className="text-[11px] tabular-nums text-zinc-400 transition-opacity duration-150"
          title={highlightedShareTitle ? `${highlightedShareTitle} share` : undefined}
        >
          {highlightedShareLabel}
        </span>
      </div>

      <CompositionStrip
        rows={rows}
        bufferAmount={bufferAmount}
        colors={colors}
        highlightedKey={highlightedKey}
        setHighlightedKey={setHighlightedKey}
        ariaLabel={`${mixLabel} composition`}
      />

      <table className="w-full min-w-[34rem] table-fixed border-collapse text-[12px]">
        <colgroup>
          <col className="w-auto" />
          <col className="w-[8.5rem]" />
          <col className="w-[6rem]" />
          <col className="w-[6rem]" />
          <col className="w-[7rem]" />
        </colgroup>
        <thead>
          <tr className="border-b border-zinc-100 text-[11px] font-normal text-zinc-400">
            <th scope="col" className="py-1.5 pl-3 pr-3 text-left align-middle font-normal">
              Allocation
            </th>
            <th scope="col" className="px-3 py-1.5 text-right align-middle font-normal">
              Budget
            </th>
            <th scope="col" className="px-3 py-1.5 text-right align-middle font-normal">
              Spent
            </th>
            <th scope="col" className="px-3 py-1.5 text-right align-middle font-normal">
              Remaining
            </th>
            <th scope="col" className="px-3 py-1.5 text-right align-middle font-normal">
              Utilization
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-100">
          {rows.map((row) => {
            const over = row.utilizationPct > 100
            return (
              <tr
                key={row.key}
                className={cn(
                  'transition-colors duration-150 [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px]',
                  highlightedKey === row.key ? 'bg-zinc-50' : null
                )}
                onMouseEnter={() => setHighlightedKey(row.key)}
                onMouseLeave={() => setHighlightedKey(null)}
              >
                <td className="py-2.5 pl-3 pr-3 align-middle text-zinc-900">
                  <span className="flex min-w-0 items-center gap-2">
                    <span
                      className="size-2.5 shrink-0 rounded-[3px]"
                      style={{ backgroundColor: colors.get(row.key) ?? BUFFER_COLOR }}
                    />
                    <span className="truncate">{row.label}</span>
                    <RowStatsPopover row={row} shareTotal={shareTotal} />
                  </span>
                </td>
                <td className="px-3 py-2.5 text-right align-middle">
                  {row.editable && row.onBudgetInputChange ? (
                    <Input
                      inputMode="decimal"
                      value={row.budgetInput}
                      onChange={(event) => row.onBudgetInputChange?.(event.target.value)}
                      placeholder="0.00"
                      className="ml-auto h-8 w-full max-w-[8rem] rounded-md text-right text-[12px] tabular-nums"
                      aria-label={row.inputLabel}
                    />
                  ) : (
                    <span className="tabular-nums text-zinc-900">
                      <Money amount={row.budget} currency={row.currency} />
                    </span>
                  )}
                </td>
                <td className="px-3 py-2.5 text-right align-middle tabular-nums text-zinc-500">
                  <Money amount={row.spent} currency={row.currency} />
                </td>
                <td
                  className={cn(
                    'px-3 py-2.5 text-right align-middle tabular-nums',
                    row.remaining < 0 ? 'text-rose-600' : 'text-emerald-700'
                  )}
                >
                  <Money
                    amount={row.remaining}
                    currency={row.currency}
                    sign={row.remaining < 0 ? '-' : ''}
                  />
                </td>
                <td className="px-3 py-2.5 align-middle">
                  <div className="flex items-center justify-end gap-2">
                    <UtilizationRing pct={row.utilizationPct} over={over} />
                    <span className="tabular-nums text-zinc-700">
                      {formatPercent(row.utilizationPct)}
                    </span>
                  </div>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
