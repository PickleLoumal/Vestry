import {
  BUDGET_COMPOSITION_BUFFER_COLOR,
  BudgetCompositionStrip,
  createBudgetCompositionColorMap,
  formatBudgetCompositionShare,
} from '@/components/budgeting/BudgetCompositionStrip'
import { budgetAllocationStatsGroups } from '@/components/budgeting/budgetAllocationStats'
import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/popover'
import { vestrySelectionMenuRadiusClassName } from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import type { BudgetCategoryForecast } from '@/shared/api/generated/model'
import type { BudgetAllocationStatistics } from '@/shared/api/generated/model'
import { currencyMinorUnits } from '@/shared/currencyMoney'
import { InformationCircleIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { BudgetHealthStatus } from './BudgetHealthStatus'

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
  allocationStats?: BudgetAllocationStatistics | null
  forecast?: BudgetCategoryForecast | null
}

type BudgetScopeTableProps = {
  rows: BudgetScopeTableRow[]
  /** Unallocated remainder of the global budget, rendered as a neutral buffer segment. */
  bufferAmount?: number | null
  /** Sub-label shown above the composition strip (e.g. "Category mix"). */
  mixLabel?: string
}

function colorByKey(rows: BudgetScopeTableRow[]): ReadonlyMap<string, string> {
  return createBudgetCompositionColorMap(rows.map((row) => ({ key: row.key, amount: row.budget })))
}

function formatAmount(amount: number, currency: string): string {
  return Math.abs(amount).toLocaleString(undefined, {
    minimumFractionDigits: 0,
    maximumFractionDigits: currencyMinorUnits(currency),
  })
}

function formatPercent(value: number): string {
  return `${value.toFixed(1)}%`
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
      <circle
        cx={8}
        cy={8}
        r={radius}
        fill="none"
        strokeWidth={2}
        className="stroke-progress-track"
      />
      <circle
        cx={8}
        cy={8}
        r={radius}
        fill="none"
        strokeWidth={2}
        strokeLinecap="round"
        className={over ? 'stroke-rose-ink' : 'stroke-foreground'}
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
      {formatAmount(amount, currency)}
    </span>
    <span className="text-[0.78em] font-normal tracking-normal opacity-70">{currency}</span>
  </span>
)

type StatsRow = { label: string; value: ReactNode }
type StatsGroup = { title: string; rows: StatsRow[] }
const isStatsRow = (entry: StatsRow | null): entry is StatsRow => entry !== null

function buildStatsGroups(row: BudgetScopeTableRow, shareTotal: number): StatsGroup[] {
  const share =
    row.allocationPct != null
      ? `${row.allocationPct.toFixed(1)}%`
      : shareTotal > 0
        ? formatBudgetCompositionShare(Math.max(row.budget, 0) / shareTotal)
        : null

  const groups: StatsGroup[] = [
    {
      title: 'Allocation',
      rows: (
        [
          share ? { label: 'Share of budget', value: share } : null,
          { label: 'Target', value: <Money amount={row.budget} currency={row.currency} /> },
        ] as Array<StatsRow | null>
      ).filter(isStatsRow),
    },
    {
      title: 'Pace',
      rows: (
        [
          row.forecast?.pace
            ? { label: 'Status', value: <BudgetHealthStatus health={row.forecast.pace.health} /> }
            : null,
          row.forecast?.projected_month_end_amount != null
            ? {
                label: 'Projected spend',
                value: (
                  <Money amount={row.forecast.projected_month_end_amount} currency={row.currency} />
                ),
              }
            : null,
          row.forecast?.pace?.historical_risk_pct != null
            ? { label: 'Run-out risk', value: formatPercent(row.forecast.pace.historical_risk_pct) }
            : null,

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
        ] as Array<StatsRow | null>
      ).filter(isStatsRow),
    },
    {
      title: 'Activity',
      rows: [
        { label: 'Spent', value: <Money amount={row.spent} currency={row.currency} /> },
        {
          label: 'Remaining',
          value: (
            <span className={row.remaining < 0 ? 'text-rose-ink' : 'text-emerald-ink'}>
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

  const stats = row.allocationStats
  if (stats) {
    groups.push(
      ...budgetAllocationStatsGroups(
        {
          amount: row.budget,
          threeMonthAverage: stats.three_month_average_amount,
          allocationStats: {
            meanAmount: stats.mean_amount,
            standardDeviationAmount: stats.standard_deviation_amount,
            coefficientOfVariation: stats.coefficient_of_variation,
            p75Amount: stats.p75_amount,
            p90Amount: stats.p90_amount,
            p95Amount: stats.p95_amount,
            activeMonths: stats.active_months,
            zeroMonths: stats.zero_months,
          },
        },
        (amount) => <Money amount={amount} currency={row.currency} />
      )
    )
  }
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
    closeTimerRef.current = setTimeout(() => setOpen(false), 120)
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
            'inline-flex size-4 shrink-0 items-center justify-center rounded-full text-disabled',
            'transition-colors hover:text-secondary-text',
            open ? 'text-secondary-text' : null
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
          'w-56 max-h-[min(80vh,var(--radix-popover-content-available-height))] overflow-y-auto bg-background p-0 text-foreground',
          vestrySelectionMenuRadiusClassName,
          'shadow-[0_1px_2px_rgba(0,0,0,calc(0.04*var(--shadow-strength))),0_8px_24px_rgba(0,0,0,calc(0.08*var(--shadow-strength)))]',
          'data-[state=open]:duration-100 data-[state=closed]:duration-0'
        )}
        onPointerEnter={clearCloseTimer}
        onPointerLeave={scheduleClose}
      >
        <div className="flex flex-col px-3 py-2.5">
          <div className="flex items-baseline justify-between gap-3 pb-2 shadow-[inset_0_-1px_0_0_rgb(var(--surface-edge-rgb)/0.06)]">
            <span className="min-w-0 truncate text-[11px] font-medium text-foreground">
              {row.label}
            </span>
          </div>
          <div className="flex flex-col py-1.5">
            {groups.map((group) => (
              <section key={group.title} className="py-1.5">
                <div className="flex items-center gap-2 pb-1">
                  <p className="shrink-0 text-[10px] font-medium tracking-normal text-subtle">
                    {group.title}
                  </p>
                  <div className="h-px min-w-0 flex-1 bg-muted" />
                </div>
                <dl className="flex flex-col">
                  {group.rows.map((entry) => (
                    <div
                      key={entry.label}
                      className="flex items-baseline justify-between gap-3 py-0.5"
                    >
                      <dt className="text-[11px] text-subtle">{entry.label}</dt>
                      <dd className="text-right text-[11px] tabular-nums text-strong">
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
      ? formatBudgetCompositionShare(Math.max(bufferAmount, 0) / shareTotal)
      : highlightedRow && shareTotal > 0
        ? formatBudgetCompositionShare(Math.max(highlightedRow.budget, 0) / shareTotal)
        : '100%'
  const highlightedShareTitle =
    highlightedKey === 'buffer' ? 'Unallocated' : highlightedRow ? highlightedRow.label : undefined

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-[11px] font-medium text-subtle">{mixLabel}</span>
        <span
          className="text-[11px] tabular-nums text-subtle transition-opacity duration-150"
          title={highlightedShareTitle ? `${highlightedShareTitle} share` : undefined}
        >
          {highlightedShareLabel}
        </span>
      </div>

      <BudgetCompositionStrip
        segments={rows.map((row) => ({
          key: row.key,
          label: row.label,
          amount: row.budget,
        }))}
        bufferAmount={bufferAmount}
        colors={colors}
        highlightedKey={highlightedKey}
        onHighlightedKeyChange={setHighlightedKey}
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
          <tr className="text-[11px] font-normal text-subtle">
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
        <tbody>
          {rows.map((row) => {
            const over = row.utilizationPct > 100
            return (
              <tr
                key={row.key}
                className={cn(
                  'transition-colors duration-150 [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px]',
                  highlightedKey === row.key ? 'bg-surface-soft' : null
                )}
                onMouseEnter={() => setHighlightedKey(row.key)}
                onMouseLeave={() => setHighlightedKey(null)}
              >
                <td className="py-2.5 pl-3 pr-3 align-middle text-foreground">
                  <span className="flex min-w-0 items-center gap-2">
                    <span
                      className="size-2.5 shrink-0 rounded-[3px]"
                      style={{
                        backgroundColor: colors.get(row.key) ?? BUDGET_COMPOSITION_BUFFER_COLOR,
                      }}
                    />
                    <span className="truncate">{row.label}</span>
                    <RowStatsPopover row={row} shareTotal={shareTotal} />
                  </span>
                </td>
                <td className="px-3 py-2.5 text-right align-middle">
                  {row.editable && row.onBudgetInputChange ? (
                    <input
                      inputMode="decimal"
                      value={row.budgetInput}
                      onChange={(event) => row.onBudgetInputChange?.(event.target.value)}
                      placeholder="0.00"
                      className="ml-auto box-border h-6 w-32 max-w-full rounded-md bg-transparent px-1.5 py-0 text-right text-[12px] leading-5 tabular-nums text-foreground outline-none transition-[background-color,box-shadow] duration-150 ease-out placeholder:text-disabled hover:bg-background hover:shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.08),0_1px_2px_-1px_rgba(0,0,0,calc(0.06*var(--shadow-strength)))] focus:bg-background focus:shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.12),0_0_0_3px_rgb(var(--surface-edge-rgb)/0.05)]"
                      aria-label={row.inputLabel}
                    />
                  ) : (
                    <span className="tabular-nums text-foreground">
                      <Money amount={row.budget} currency={row.currency} />
                    </span>
                  )}
                </td>
                <td className="px-3 py-2.5 text-right align-middle tabular-nums text-muted-foreground">
                  <Money amount={row.spent} currency={row.currency} />
                </td>
                <td
                  className={cn(
                    'px-3 py-2.5 text-right align-middle tabular-nums',
                    row.remaining < 0 ? 'text-rose-ink' : 'text-emerald-ink'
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
                    <span className="tabular-nums text-strong">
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
