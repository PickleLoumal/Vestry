import { Button } from '@/components/ui/Button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/popover'
import { cn } from '@/lib/utils'
import { useGSAP } from '@gsap/react'
import { InformationCircleIcon, Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import gsap from 'gsap'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import type { ProposalItemView } from '../../proposals/types'
import { MoneyParts } from '../shared/MoneyParts'
import { ProposalDecisionButton, ProposalDecisionPills } from '../shared/ProposalDecisionPills'
import { formatCellValue } from '../shared/formatters'
import {
  type BudgetAllocationPaletteName,
  BudgetAllocationSankey,
  budgetAllocationColorByKey,
} from './BudgetAllocationSankey'

export type BudgetPlanScope = '' | 'this_month' | 'from_month'

const DEFAULT_BUDGET_PLAN_ALLOCATION_PALETTE: BudgetAllocationPaletteName = 'earth'
type CategoryAllocationVisualMode = 'sankey' | 'delta_lines' | 'composition_strip'
const CATEGORY_ALLOCATION_VISUAL_MODE = 'composition_strip' as CategoryAllocationVisualMode

gsap.registerPlugin(useGSAP)

const BudgetPlanScopeCheck = () => {
  const ref = useRef<HTMLSpanElement | null>(null)

  useGSAP(
    () => {
      const node = ref.current
      if (!node) return

      const animateIn = (duration = 0.18) => {
        gsap.fromTo(
          node,
          { autoAlpha: 0, x: -3, scale: 0.72 },
          {
            autoAlpha: 1,
            x: 0,
            scale: 1,
            duration,
            ease: 'back.out(1.8)',
            overwrite: 'auto',
          }
        )
      }

      if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
        animateIn()
        return
      }

      const mm = gsap.matchMedia()
      mm.add(
        {
          reduceMotion: '(prefers-reduced-motion: reduce)',
        },
        (context) => {
          if (context.conditions?.reduceMotion) {
            gsap.set(node, { autoAlpha: 1, x: 0, scale: 1 })
            return
          }

          animateIn()
        }
      )

      return () => mm.revert()
    },
    { scope: ref }
  )

  return (
    <span ref={ref} className="inline-flex shrink-0">
      <HugeiconsIcon icon={Tick02Icon} size={12} strokeWidth={1.8} aria-hidden />
    </span>
  )
}

export const budgetPlanScopeLabel = (scope: BudgetPlanScope): string => {
  if (scope === 'this_month') return 'Only this month'
  if (scope === 'from_month') return 'From this month onward'
  return 'Choose scope'
}

const BUDGET_PLAN_SCOPE_CHOICES: Exclude<BudgetPlanScope, ''>[] = ['this_month', 'from_month']

const BudgetPlanScopeDialogIcon = () => (
  <span className="mb-3 flex justify-center" aria-hidden>
    <svg
      className="h-7 w-7 text-zinc-800"
      viewBox="0 0 28 28"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      focusable="false"
    >
      <rect x="6" y="7" width="20" height="4" rx="2" fill="currentColor" fillOpacity="0.18" />
      <rect x="2" y="7" width="4" height="4" rx="2" fill="currentColor" fillOpacity="0.72" />
      <rect x="2" y="14" width="20" height="4" rx="2" fill="currentColor" fillOpacity="0.18" />
      <rect x="22" y="14" width="4" height="4" rx="2" fill="currentColor" fillOpacity="0.72" />
      <rect x="8" y="21" width="18" height="4" rx="2" fill="currentColor" fillOpacity="0.18" />
      <rect x="2" y="21" width="6" height="4" rx="2" fill="currentColor" fillOpacity="0.72" />
    </svg>
  </span>
)

export const formatBudgetPlanMonthLabel = (month: string): string => {
  const match = /^(\d{4})-(\d{2})$/.exec(month)
  if (!match) return month

  const monthIndex = Number(match[2]) - 1
  if (monthIndex < 0 || monthIndex > 11) return month

  const monthName = new Intl.DateTimeFormat('en', { month: 'long' }).format(
    new Date(Date.UTC(Number(match[1]), monthIndex, 1))
  )
  return `${match[1]} ${monthName}`
}

/** Trailing `— 25,000 HKD` baked into scenario titles; drop when the hero amount already shows it. */
const BUDGET_PLAN_TITLE_AMOUNT_SUFFIX =
  /\s*[—–-]\s*([\d,]+(?:\.\d+)?)\s*([A-Za-z]{3})\s*$/u

export const budgetPlanScenarioDisplayTitle = (
  title: string,
  totalAmount: number | null,
  currency: string
): string => {
  const match = BUDGET_PLAN_TITLE_AMOUNT_SUFFIX.exec(title)
  if (!match || totalAmount === null) return title

  const suffixAmount = Number(match[1].replace(/,/g, ''))
  const suffixCurrency = match[2].toUpperCase()
  const normalizedCurrency = currency.trim().toUpperCase()
  if (!Number.isFinite(suffixAmount) || Math.abs(suffixAmount - totalAmount) >= 0.005) {
    return title
  }
  if (normalizedCurrency && suffixCurrency !== normalizedCurrency) return title

  const stripped = title.slice(0, match.index).trim()
  return stripped || title
}

const readNumber = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) ? value : null

const readRecord = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}

const readTrimmedString = (...values: unknown[]): string => {
  for (const value of values) {
    if (typeof value === 'string' && value.trim()) {
      return value.trim()
    }
  }
  return ''
}

export type BudgetPlanAllocationRow = {
  key: string
  label: string
  amount: number
  previousAmount: number | null
  delta: number | null
  threeMonthAverage: number | null
  allocationStats: BudgetPlanAllocationStats | null
}

type BudgetPlanAllocationStats = {
  meanAmount: number | null
  standardDeviationAmount: number | null
  varianceAmount: number | null
  coefficientOfVariation: number | null
  p75Amount: number | null
  p90Amount: number | null
  p95Amount: number | null
  activeMonths: number | null
  zeroMonths: number | null
}

export const budgetPlanAllocationRows = (
  value: unknown,
  key: 'category_id' | 'tag',
  labelById?: ReadonlyMap<string, string>,
  previousByKey?: ReadonlyMap<string, number>,
  threeMonthAverageByKey?: ReadonlyMap<string, number>,
  allocationStatsByKey?: ReadonlyMap<string, BudgetPlanAllocationStats>
): BudgetPlanAllocationRow[] => {
  if (!Array.isArray(value)) return []
  return value
    .map((row) => {
      if (!row || typeof row !== 'object' || Array.isArray(row)) return null
      const obj = row as Record<string, unknown>
      const rawLabel = typeof obj[key] === 'string' ? obj[key].trim() : ''
      const amount = readNumber(obj.amount)
      if (!rawLabel || amount === null) return null
      const previousAmount = previousByKey?.get(rawLabel) ?? null
      const threeMonthAverage = threeMonthAverageByKey?.get(rawLabel) ?? null
      const allocationStats = allocationStatsByKey?.get(rawLabel) ?? null
      return {
        key: rawLabel,
        label: labelById?.get(rawLabel) ?? rawLabel,
        amount,
        previousAmount,
        delta: previousAmount === null ? null : amount - previousAmount,
        threeMonthAverage,
        allocationStats,
      }
    })
    .filter((row): row is BudgetPlanAllocationRow => row !== null)
}

export const buildBudgetPlanScenarioMeta = (item: ProposalItemView) => {
  const payload = item.current_revision.payload as Record<string, unknown>
  const details = item.current_revision.details as Record<string, unknown>
  const before = readRecord(details.before)
  const currency = readTrimmedString(payload.currency, details.currency)

  return {
    payload,
    title:
      readTrimmedString(payload.title, item.current_revision.summary) ||
      `Scenario ${item.display_order}`,
    rationale: readTrimmedString(payload.rationale, details.rationale),
    totalAmount: readNumber(payload.total_amount) ?? readNumber(details.total_amount),
    previousTotalAmount:
      readNumber(details.previous_total_amount) ??
      readNumber(before.total_amount) ??
      readNumber(before.amount),
    currency,
    month: readTrimmedString(payload.month, details.month),
    categoryBuffer: readNumber(details.category_buffer),
    tagBuffer: readNumber(details.tag_buffer),
    details,
  }
}

export const budgetPlanPreviousAmountByKey = (
  value: unknown,
  key: 'category_id' | 'tag'
): ReadonlyMap<string, number> => {
  if (!Array.isArray(value)) return new Map()
  return new Map(
    value.flatMap((row) => {
      if (!row || typeof row !== 'object' || Array.isArray(row)) return []
      const obj = row as Record<string, unknown>
      const rawKey = typeof obj[key] === 'string' ? obj[key].trim() : ''
      const amount = readNumber(obj.amount)
      return rawKey && amount !== null ? [[rawKey, amount] as const] : []
    })
  )
}

const budgetPlanAmountByKey = (
  value: unknown,
  key: 'category_id' | 'tag'
): ReadonlyMap<string, number> => {
  if (!Array.isArray(value)) return new Map()
  return new Map(
    value.flatMap((row) => {
      if (!row || typeof row !== 'object' || Array.isArray(row)) return []
      const obj = row as Record<string, unknown>
      const rawKey = typeof obj[key] === 'string' ? obj[key].trim() : ''
      const amount = readNumber(obj.amount)
      return rawKey && amount !== null ? [[rawKey, amount] as const] : []
    })
  )
}

const budgetPlanAllocationStatsByKey = (
  value: unknown,
  key: 'category_id' | 'tag'
): ReadonlyMap<string, BudgetPlanAllocationStats> => {
  if (!Array.isArray(value)) return new Map()
  return new Map(
    value.flatMap((row) => {
      if (!row || typeof row !== 'object' || Array.isArray(row)) return []
      const obj = row as Record<string, unknown>
      const rawKey = typeof obj[key] === 'string' ? obj[key].trim() : ''
      if (!rawKey) return []
      return [
        [
          rawKey,
          {
            meanAmount: readNumber(obj.mean_amount) ?? readNumber(obj.amount),
            standardDeviationAmount: readNumber(obj.standard_deviation_amount),
            varianceAmount: readNumber(obj.variance_amount),
            coefficientOfVariation: readNumber(obj.coefficient_of_variation),
            p75Amount: readNumber(obj.p75_amount),
            p90Amount: readNumber(obj.p90_amount),
            p95Amount: readNumber(obj.p95_amount),
            activeMonths: readNumber(obj.active_months),
            zeroMonths: readNumber(obj.zero_months),
          },
        ] as const,
      ]
    })
  )
}

const budgetPlanDeltaClassName = (delta: number | null): string =>
  cn(
    'tabular-nums',
    delta === null || Math.abs(delta) < 0.005
      ? 'text-zinc-300'
      : delta > 0
        ? 'text-emerald-600'
        : 'text-rose-600'
  )

const BudgetPlanMoney = ({
  amount,
  currency,
  sign = '',
  lineThrough = false,
  unitClassName,
  className,
}: {
  amount: number
  currency: string
  sign?: string
  lineThrough?: boolean
  unitClassName?: string
  className?: string
}) => (
  <MoneyParts
    amount={amount}
    currency={currency}
    sign={sign}
    className={cn('inline-block text-right', className)}
    minorClassName={unitClassName}
    lineThrough={lineThrough}
  />
)

const BudgetPlanEmptyValue = () => (
  <span aria-label="No value" className="inline-block h-px w-2 align-middle bg-zinc-300" />
)

const BudgetPlanDeltaMoney = ({
  delta,
  currency,
}: {
  delta: number | null
  currency: string
}) => {
  if (delta === null || Math.abs(delta) < 0.005) {
    return <BudgetPlanEmptyValue />
  }

  return <BudgetPlanMoney amount={delta} currency={currency} sign={delta > 0 ? '+' : '-'} />
}

const budgetPlanVolatilityLabel = (coefficientOfVariation: number | null): string | null => {
  if (coefficientOfVariation === null) return null
  if (coefficientOfVariation < 0.15) return 'Stable'
  if (coefficientOfVariation < 0.6) return 'Variable'
  return 'Volatile'
}

type BudgetPlanStatsHoverRow = { label: string; value: ReactNode }
type BudgetPlanStatsHoverGroup = { title: string; rows: BudgetPlanStatsHoverRow[] }

const isBudgetPlanStatNumber = (value: number | null | undefined): value is number =>
  value !== null && value !== undefined

const budgetPlanStatsCvLabel = (stats: BudgetPlanAllocationStats | null): string | null => {
  if (!isBudgetPlanStatNumber(stats?.coefficientOfVariation)) return null
  const volatilityLabel = budgetPlanVolatilityLabel(stats.coefficientOfVariation) ?? 'Measured'
  return `${volatilityLabel} · ${Math.round(stats.coefficientOfVariation * 100)}%`
}

const budgetPlanMoneyStatsRow = (
  label: string,
  amount: number | null | undefined,
  currency: string
): BudgetPlanStatsHoverRow | null =>
  isBudgetPlanStatNumber(amount)
    ? { label, value: <BudgetPlanMoney amount={amount} currency={currency} /> }
    : null

const budgetPlanTextStatsRow = (
  label: string,
  value: ReactNode | null | undefined
): BudgetPlanStatsHoverRow | null => (value ? { label, value } : null)

const BudgetPlanVarianceValue = ({
  amount,
  currency,
}: {
  amount: number
  currency: string
}) => <MoneyParts amount={amount} currency={`${currency}²`} className="inline-block text-right" />

const compactBudgetPlanRows = (
  rows: Array<BudgetPlanStatsHoverRow | null>
): BudgetPlanStatsHoverRow[] =>
  rows.filter((entry): entry is BudgetPlanStatsHoverRow => entry !== null)

const budgetPlanStatsHoverGroups = (
  row: BudgetPlanAllocationRow,
  currency: string
): BudgetPlanStatsHoverGroup[] => {
  const stats = row.allocationStats
  const meanAmount = stats?.meanAmount ?? row.threeMonthAverage
  const reserveHint =
    isBudgetPlanStatNumber(stats?.p90Amount) && isBudgetPlanStatNumber(stats?.p75Amount)
      ? Math.max(0, stats.p90Amount - stats.p75Amount)
      : null
  const bufferNeed = isBudgetPlanStatNumber(stats?.p90Amount)
    ? Math.max(0, stats.p90Amount - row.amount)
    : null
  const cvLabel = budgetPlanStatsCvLabel(stats)
  const totalSampleMonths =
    isBudgetPlanStatNumber(stats?.activeMonths) && isBudgetPlanStatNumber(stats?.zeroMonths)
      ? stats.activeMonths + stats.zeroMonths
      : null

  return [
    {
      title: 'Sample',
      rows: compactBudgetPlanRows([
        totalSampleMonths !== null ? { label: 'Window', value: `${totalSampleMonths} mo` } : null,
        isBudgetPlanStatNumber(stats?.activeMonths)
          ? { label: 'Active', value: `${stats.activeMonths} mo` }
          : null,
        isBudgetPlanStatNumber(stats?.zeroMonths)
          ? { label: 'Zero', value: `${stats.zeroMonths} mo` }
          : null,
      ]),
    },
    {
      title: 'Center',
      rows: compactBudgetPlanRows([
        budgetPlanMoneyStatsRow('Mean', meanAmount, currency),
        budgetPlanMoneyStatsRow('3 mo avg', row.threeMonthAverage, currency),
      ]),
    },
    {
      title: 'Spread',
      rows: compactBudgetPlanRows([
        budgetPlanMoneyStatsRow('SD', stats?.standardDeviationAmount, currency),
        isBudgetPlanStatNumber(stats?.varianceAmount)
          ? {
              label: 'Variance',
              value: <BudgetPlanVarianceValue amount={stats.varianceAmount} currency={currency} />,
            }
          : null,
        budgetPlanTextStatsRow('CV', cvLabel),
      ]),
    },
    {
      title: 'Percentiles',
      rows: compactBudgetPlanRows([
        budgetPlanMoneyStatsRow('P75 target', stats?.p75Amount, currency),
        budgetPlanMoneyStatsRow('P90 reserve', stats?.p90Amount, currency),
        budgetPlanMoneyStatsRow('P95 tail', stats?.p95Amount, currency),
      ]),
    },
    {
      title: 'Budget read',
      rows: compactBudgetPlanRows([
        budgetPlanMoneyStatsRow('Current target', row.amount, currency),
        budgetPlanMoneyStatsRow('Reserve hint', reserveHint, currency),
        budgetPlanMoneyStatsRow('Buffer need', bufferNeed, currency),
      ]),
    },
  ].filter((group) => group.rows.length > 0)
}

const BudgetPlanStatsHoverCard = ({
  row,
  currency,
}: {
  row: BudgetPlanAllocationRow
  currency: string
}) => {
  const [open, setOpen] = useState(false)
  const closeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const stats = row.allocationStats
  const meanAmount = stats?.meanAmount ?? row.threeMonthAverage
  const groups = budgetPlanStatsHoverGroups(row, currency)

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

  useEffect(() => {
    return () => {
      if (closeTimerRef.current != null) {
        clearTimeout(closeTimerRef.current)
      }
    }
  }, [])

  if (meanAmount === null && stats === null) return null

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
          aria-label={`Allocation stats for ${row.label}`}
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
          'data-[state=closed]:zoom-out-100 data-[state=open]:zoom-in-100',
          'data-[state=open]:duration-100 data-[state=closed]:duration-0'
        )}
        onPointerEnter={clearCloseTimer}
        onPointerLeave={scheduleClose}
      >
        <div className="vestry-type-xs flex flex-col px-3 py-2.5">
          <div className="flex items-baseline justify-between gap-3 pb-2 shadow-[inset_0_-1px_0_0_rgba(0,0,0,0.06)]">
            <span className="min-w-0 truncate font-medium text-zinc-900">{row.label}</span>
            <span className="shrink-0 text-zinc-400">History</span>
          </div>
          <div className="flex flex-col py-1.5">
            {groups.map((group) => (
              <section key={group.title} className="py-1.5">
                <div className="flex items-center gap-2 pb-1">
                  <p className="shrink-0 font-medium tracking-normal text-zinc-400">{group.title}</p>
                  <div className="h-px min-w-0 flex-1 bg-zinc-100" />
                </div>
                <dl className="flex flex-col">
                  {group.rows.map((item) => (
                    <div
                      key={item.label}
                      className="flex items-baseline justify-between gap-3 py-0.5"
                    >
                      <dt className="text-zinc-400">{item.label}</dt>
                      <dd className="text-right tabular-nums text-zinc-700">{item.value}</dd>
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

const BudgetPlanBeforeCell = ({
  row,
  currency,
}: {
  row: BudgetPlanAllocationRow
  currency: string
}) => {
  if (row.previousAmount === null) {
    return <BudgetPlanEmptyValue />
  }

  return <BudgetPlanMoney amount={row.previousAmount} currency={currency} />
}

const BudgetPlanApproveScopeDialog = ({
  item,
  title,
  approving,
  disabled,
  approveScenario,
}: {
  item: ProposalItemView
  title: string
  approving: boolean
  disabled: boolean
  approveScenario: (item: ProposalItemView, scope: Exclude<BudgetPlanScope, ''>) => Promise<void>
}) => {
  const [open, setOpen] = useState(false)
  const [scope, setScope] = useState<BudgetPlanScope>('')
  const scopeInputName = `${item.item_id}-budget-plan-scope`

  useEffect(() => {
    if (!open) {
      setScope('')
    }
  }, [open])

  const confirmScope = () => {
    if (scope !== 'this_month' && scope !== 'from_month') return
    setOpen(false)
    void approveScenario(item, scope)
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <ProposalDecisionButton
        type="button"
        intent="approve"
        disabled={disabled}
        aria-busy={approving}
        aria-label={`Approve ${title}`}
        onClick={() => setOpen(true)}
      >
        {approving ? 'Approving…' : 'Approve'}
      </ProposalDecisionButton>
      <DialogContent className="w-[min(360px,calc(100vw-32px))] gap-4 rounded-xl p-4" showClose>
        <BudgetPlanScopeDialogIcon />
        <DialogHeader className="space-y-1 text-left">
          <DialogTitle className="text-[14px] font-semibold tracking-tight text-zinc-900">
            Apply budget plan
          </DialogTitle>
          <DialogDescription className="text-[12px] leading-relaxed text-zinc-500">
            Choose how long this scenario should apply before approving.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-2" role="radiogroup" aria-label={`Scope for ${title}`}>
          {BUDGET_PLAN_SCOPE_CHOICES.map((choice) => {
            const active = scope === choice
            return (
              <label
                key={choice}
                className={cn(
                  'flex h-9 cursor-pointer items-center justify-between rounded-md px-3 text-left text-[12px] transition-colors',
                  active
                    ? 'bg-zinc-100 text-zinc-900'
                    : 'border border-dashed border-zinc-300 bg-transparent text-zinc-600 hover:border-zinc-400 hover:text-zinc-900'
                )}
              >
                <input
                  type="radio"
                  name={scopeInputName}
                  value={choice}
                  checked={active}
                  className="sr-only"
                  onChange={() => setScope(choice)}
                />
                <span>{budgetPlanScopeLabel(choice)}</span>
                {active ? <BudgetPlanScopeCheck /> : null}
              </label>
            )
          })}
        </div>

        <DialogFooter className="gap-1.5 sm:space-x-0">
          <Button
            type="button"
            size="sm"
            variant="ghost"
            className="h-7 rounded-md px-2.5 text-[12px] font-medium text-zinc-500 hover:text-zinc-900"
            onClick={() => setOpen(false)}
          >
            Cancel
          </Button>
          <Button
            type="button"
            size="sm"
            className="h-7 rounded-md px-2.5 text-[12px] font-medium"
            disabled={scope === ''}
            onClick={confirmScope}
          >
            Approve
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

const formatBudgetPlanShare = (share: number): string =>
  new Intl.NumberFormat('en', {
    style: 'percent',
    minimumFractionDigits: 0,
    maximumFractionDigits: share > 0 && share < 0.01 ? 1 : 0,
  }).format(share)

const renderBudgetPlanAllocationTable = (
  rows: BudgetPlanAllocationRow[],
  currency: string,
  emptyLabel: string,
  colorByKey?: ReadonlyMap<string, string>,
  highlightedKey?: string | null,
  setHighlightedKey?: (key: string | null) => void
) => {
  if (rows.length === 0) {
    return <div className="vestry-type-small py-2 text-zinc-400">{emptyLabel}</div>
  }

  const displayRows = [...rows].sort(
    (a, b) => Number(a.amount === 0) - Number(b.amount === 0) || b.amount - a.amount
  )

  return (
    <table className="vestry-type-small w-full table-fixed border-collapse">
      <colgroup>
        <col className="w-auto" />
        <col className="w-[6rem]" />
        <col className="w-[6rem]" />
        <col className="w-[6rem]" />
      </colgroup>
      <thead>
        <tr className="vestry-type-xs border-b border-zinc-100 font-normal text-zinc-400">
          <th scope="col" className="py-1.5 pr-3 text-left align-middle font-normal">
            Allocation
          </th>
          <th scope="col" className="px-3 py-1.5 text-right align-middle font-normal">
            Before
          </th>
          <th scope="col" className="px-3 py-1.5 text-right align-middle font-normal">
            Change
          </th>
          <th scope="col" className="px-3 py-1.5 text-right align-middle font-normal">
            Target
          </th>
        </tr>
      </thead>
      <tbody className="divide-y divide-zinc-100">
        {displayRows.map((row) => (
          <tr
            key={row.key}
            className={cn(
              'transition-colors duration-150',
              highlightedKey === row.key ? 'bg-zinc-50' : null
            )}
            onMouseEnter={() => setHighlightedKey?.(row.key)}
            onMouseLeave={() => setHighlightedKey?.(null)}
          >
            <td className="py-2 pr-3 align-middle text-zinc-900">
              <span className="flex min-w-0 items-center gap-2">
                {colorByKey ? (
                  <span
                    className="size-2.5 shrink-0 rounded-[3px]"
                    style={{ backgroundColor: colorByKey.get(row.key) ?? '#e4e4e7' }}
                  />
                ) : null}
                <span className="truncate">{row.label}</span>
                <BudgetPlanStatsHoverCard row={row} currency={currency} />
              </span>
            </td>
            <td className="px-3 py-2 text-right align-middle font-normal tracking-tight tabular-nums text-zinc-500">
              <BudgetPlanBeforeCell row={row} currency={currency} />
            </td>
            <td
              className={cn(
                'px-3 py-2 text-right align-middle',
                budgetPlanDeltaClassName(row.delta)
              )}
            >
              <BudgetPlanDeltaMoney delta={row.delta} currency={currency} />
            </td>
            <td className="px-3 py-2 text-right align-middle font-normal tracking-tight tabular-nums text-zinc-900">
              <BudgetPlanMoney amount={row.amount} currency={currency} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

const TAG_BUFFER_COLOR = '#e4e4e7'
const CATEGORY_ALLOCATION_BAR_COLOR = 'rgb(111 111 111 / 60%)'
const CATEGORY_ALLOCATION_INCREASE_COLOR = 'rgb(130 181 154 / 60%)'
const CATEGORY_ALLOCATION_DECREASE_COLOR = 'rgb(200 135 135 / 60%)'

type CategoryAllocationBarEntry = {
  key: string
  label: string
  amount: number
  previousAmount: number | null
  color: string
}

type CategoryAllocationBarGeometry = {
  currentWidth: number
  changeWidth: number
  delta: number
  increased: boolean
  decreased: boolean
  changedAmount: number
  baseWidth: number
  trackWidth: number
}

const categoryAllocationBarGeometry = (
  amount: number,
  previousAmount: number | null,
  maxAmount: number
): CategoryAllocationBarGeometry => {
  const delta = previousAmount !== null ? amount - previousAmount : 0
  const increased = delta > 0.005
  const decreased = delta < -0.005
  const currentWidth = Math.max(amount > 0 ? 2 : 0, (amount / maxAmount) * 100)
  const previousWidth =
    previousAmount !== null
      ? Math.max(previousAmount > 0 ? 2 : 0, (previousAmount / maxAmount) * 100)
      : 0
  const changeWidth = increased || decreased ? Math.abs(currentWidth - previousWidth) : 0
  const baseWidth = increased ? previousWidth : currentWidth
  const trackWidth = Math.max(currentWidth, previousWidth)

  return {
    currentWidth,
    changeWidth,
    delta,
    increased,
    decreased,
    changedAmount: Math.abs(delta),
    baseWidth,
    trackWidth,
  }
}

const CategoryAllocationBarRow = ({
  bar,
  maxAmount,
  currency,
}: {
  bar: CategoryAllocationBarEntry
  maxAmount: number
  currency: string
}) => {
  const geometry = categoryAllocationBarGeometry(bar.amount, bar.previousAmount, maxAmount)
  const baseShare =
    geometry.trackWidth > 0 ? Math.max(0, (geometry.baseWidth / geometry.trackWidth) * 100) : 0
  const changeShare =
    geometry.trackWidth > 0 ? Math.max(0, (geometry.changeWidth / geometry.trackWidth) * 100) : 0
  const changeColor = geometry.increased
    ? CATEGORY_ALLOCATION_INCREASE_COLOR
    : CATEGORY_ALLOCATION_DECREASE_COLOR

  return (
    <div className="vestry-type-small flex min-w-0 flex-col gap-1.5">
      <div className="flex min-w-0 items-baseline justify-between gap-3">
        <span className="truncate leading-tight text-zinc-900">{bar.label}</span>
        <span className="flex shrink-0 items-baseline gap-1.5 leading-tight tabular-nums">
          <span className="text-zinc-900">
            <BudgetPlanMoney amount={bar.amount} currency={currency} />
          </span>
          {geometry.increased || geometry.decreased ? (
            <span className={geometry.increased ? 'text-emerald-600' : 'text-rose-600'}>
              <BudgetPlanDeltaMoney delta={geometry.delta} currency={currency} />
            </span>
          ) : null}
        </span>
      </div>
      <div className="h-[3px] w-full rounded-full bg-zinc-100">
        <div
          className="relative h-full rounded-full"
          style={{ width: `${geometry.trackWidth}%` }}
          title={`${bar.label} ${formatCellValue('amount', bar.amount)} ${currency}`}
        >
          <div
            className="absolute top-0 left-0 h-full rounded-full"
            style={{
              width:
                geometry.changeWidth > 0 ? `max(0px, calc(${baseShare}% - 1px))` : `${baseShare}%`,
              backgroundColor: bar.color,
            }}
          />
          {geometry.changeWidth > 0 ? (
            <div
              className="absolute top-0 h-full rounded-full"
              style={{
                left: `calc(${baseShare}% + 1px)`,
                width: `max(0px, calc(${changeShare}% - 1px))`,
                backgroundColor: changeColor,
              }}
              title={`${geometry.increased ? 'Added' : 'Removed'} ${formatCellValue(
                'amount',
                geometry.changedAmount
              )} ${currency}`}
            />
          ) : null}
        </div>
      </div>
    </div>
  )
}

const CategoryAllocationBarChart = ({
  rows,
  bufferAmount,
  currency,
}: {
  rows: BudgetPlanAllocationRow[]
  bufferAmount: number | null
  currency: string
}) => {
  const bars = [
    ...rows
      .filter((row) => row.amount > 0 || (row.previousAmount ?? 0) > 0)
      .map((row) => ({
        key: row.key,
        label: row.label,
        amount: row.amount,
        previousAmount: row.previousAmount,
        color: CATEGORY_ALLOCATION_BAR_COLOR,
      })),
    ...(bufferAmount !== null && bufferAmount > 0
      ? [
          {
            key: 'buffer',
            label: 'Buffer',
            amount: bufferAmount,
            previousAmount: null,
            color: CATEGORY_ALLOCATION_BAR_COLOR,
          },
        ]
      : []),
  ]
  const maxAmount = Math.max(...bars.map((bar) => Math.max(bar.amount, bar.previousAmount ?? 0)), 0)

  if (maxAmount <= 0) return null

  return (
    <div className="my-2 flex w-full flex-col gap-2.5" aria-label="Category allocation bars">
      {bars.map((bar) => (
        <CategoryAllocationBarRow
          key={bar.key}
          bar={bar}
          maxAmount={maxAmount}
          currency={currency}
        />
      ))}
    </div>
  )
}
const AllocationCompositionStrip = ({
  rows,
  bufferAmount,
  colorByKey,
  ariaLabel,
  highlightedKey,
  setHighlightedKey,
}: {
  rows: BudgetPlanAllocationRow[]
  bufferAmount: number | null
  colorByKey: ReadonlyMap<string, string>
  ariaLabel: string
  highlightedKey?: string | null
  setHighlightedKey?: (key: string | null) => void
}) => {
  const segments = [
    ...rows
      .filter((row) => row.amount > 0)
      .map((row) => ({
        key: row.key,
        label: row.label,
        amount: row.amount,
        color: colorByKey.get(row.key) ?? TAG_BUFFER_COLOR,
      })),
    ...(bufferAmount !== null && bufferAmount > 0
      ? [{ key: 'buffer', label: 'Buffer', amount: bufferAmount, color: TAG_BUFFER_COLOR }]
      : []),
  ].sort((a, b) => b.amount - a.amount)
  const total = segments.reduce((sum, segment) => sum + segment.amount, 0)

  if (total <= 0) return null

  let startPercent = 0
  const positionedSegments = segments.map((segment, index) => {
    const widthPercent = (segment.amount / total) * 100
    const positioned = {
      ...segment,
      index,
      startPercent,
      widthPercent,
    }
    startPercent += widthPercent
    return positioned
  })

  return (
    <div className="relative my-1.5 h-1.5 w-full rounded-full bg-zinc-100" aria-label={ariaLabel}>
      {positionedSegments.map((segment) => {
        const leftGap = segment.index > 0 ? 1 : 0
        const rightGap = segment.index < positionedSegments.length - 1 ? 1 : 0
        const active = highlightedKey === segment.key
        const muted = highlightedKey !== null && !active

        return (
          <span
            key={segment.key}
            className="absolute top-0 h-full rounded-full transition-[filter,opacity,transform] duration-150"
            onMouseEnter={() => setHighlightedKey?.(segment.key)}
            onMouseLeave={() => setHighlightedKey?.(null)}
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

const BudgetPlanAllocationSection = ({
  title,
  rows,
  bufferAmount,
  currency,
  colorByKey,
  emptyLabel,
  visualKind,
  totalAmount,
  allocationPalette,
}: {
  title: string
  rows: BudgetPlanAllocationRow[]
  bufferAmount: number | null
  currency: string
  colorByKey: ReadonlyMap<string, string>
  emptyLabel: string
  visualKind: 'category' | 'tag'
  totalAmount?: number | null
  allocationPalette?: BudgetAllocationPaletteName
}) => {
  const [highlightedKey, setHighlightedKey] = useState<string | null>(null)
  const tableColorByKey = new Map(colorByKey)
  const tableRows =
    bufferAmount !== null
      ? [
          ...rows,
          {
            key: 'buffer',
            label: 'Buffer',
            amount: bufferAmount,
            previousAmount: null,
            delta: null,
            threeMonthAverage: null,
            allocationStats: null,
          },
        ]
      : rows
  tableColorByKey.set('buffer', TAG_BUFFER_COLOR)
  const shareTotal = tableRows.reduce((sum, row) => sum + Math.max(row.amount, 0), 0)
  const highlightedRow = highlightedKey
    ? tableRows.find((row) => row.key === highlightedKey)
    : undefined
  const highlightedShareLabel =
    highlightedRow && shareTotal > 0
      ? formatBudgetPlanShare(Math.max(highlightedRow.amount, 0) / shareTotal)
      : '100%'

  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex items-baseline justify-between gap-2">
        <span className="vestry-type-title text-zinc-900">{title}</span>
        <span
          className="vestry-type-xs tabular-nums text-zinc-400 transition-opacity duration-150"
          title={highlightedRow ? `${highlightedRow.label} share` : undefined}
        >
          {highlightedShareLabel}
        </span>
      </div>
      {visualKind === 'category' && CATEGORY_ALLOCATION_VISUAL_MODE === 'sankey' ? (
        <BudgetAllocationSankey
          rows={rows}
          total={totalAmount ?? null}
          currency={currency}
          bufferAmount={bufferAmount}
          palette={allocationPalette ?? DEFAULT_BUDGET_PLAN_ALLOCATION_PALETTE}
        />
      ) : null}
      {visualKind === 'category' && CATEGORY_ALLOCATION_VISUAL_MODE === 'delta_lines' ? (
        <CategoryAllocationBarChart rows={rows} bufferAmount={bufferAmount} currency={currency} />
      ) : null}
      {visualKind === 'tag' ||
      (visualKind === 'category' && CATEGORY_ALLOCATION_VISUAL_MODE === 'composition_strip') ? (
        <AllocationCompositionStrip
          rows={rows}
          bufferAmount={bufferAmount}
          colorByKey={colorByKey}
          ariaLabel={`${title} composition`}
          highlightedKey={highlightedKey}
          setHighlightedKey={setHighlightedKey}
        />
      ) : null}
      {renderBudgetPlanAllocationTable(
        tableRows,
        currency,
        emptyLabel,
        tableColorByKey,
        highlightedKey,
        setHighlightedKey
      )}
    </div>
  )
}

export const renderBudgetPlanScenarioCard = (
  item: ProposalItemView,
  categoryLabelById: ReadonlyMap<string, string>,
  allocationPalette: BudgetAllocationPaletteName = DEFAULT_BUDGET_PLAN_ALLOCATION_PALETTE
) => {
  const {
    payload,
    title,
    rationale,
    totalAmount,
    previousTotalAmount,
    currency,
    month,
    categoryBuffer,
    tagBuffer,
    details,
  } = buildBudgetPlanScenarioMeta(item)
  const previousCategoryByKey = budgetPlanPreviousAmountByKey(
    details.previous_category_allocations,
    'category_id'
  )
  const previousTagByKey = budgetPlanPreviousAmountByKey(details.previous_tag_allocations, 'tag')
  const categoryThreeMonthAverageByKey = budgetPlanAmountByKey(
    details.category_three_month_average_allocations,
    'category_id'
  )
  const tagThreeMonthAverageByKey = budgetPlanAmountByKey(
    details.tag_three_month_average_allocations,
    'tag'
  )
  const categoryAllocationStatsByKey = budgetPlanAllocationStatsByKey(
    details.category_allocation_stats,
    'category_id'
  )
  const tagAllocationStatsByKey = budgetPlanAllocationStatsByKey(
    details.tag_allocation_stats,
    'tag'
  )
  const categoryRows = budgetPlanAllocationRows(
    payload.allocations,
    'category_id',
    categoryLabelById,
    previousCategoryByKey,
    categoryThreeMonthAverageByKey,
    categoryAllocationStatsByKey
  )
  const tagRows = budgetPlanAllocationRows(
    payload.tag_allocations,
    'tag',
    undefined,
    previousTagByKey,
    tagThreeMonthAverageByKey,
    tagAllocationStatsByKey
  )
  const categoryColorByKey = budgetAllocationColorByKey(categoryRows, allocationPalette)
  const tagColorByKey = budgetAllocationColorByKey(tagRows, allocationPalette)
  const totalAmountChanged =
    totalAmount !== null &&
    previousTotalAmount !== null &&
    Math.abs(totalAmount - previousTotalAmount) >= 0.005
  const displayTitle = budgetPlanScenarioDisplayTitle(title, totalAmount, currency)

  return (
    <div key={item.item_id} className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <h3 className="vestry-type-title truncate text-zinc-900">{displayTitle}</h3>
          {rationale ? (
            <p className="vestry-type-small mt-2 leading-relaxed text-zinc-500">{rationale}</p>
          ) : null}
        </div>
      </div>

      <div className="grid gap-y-6">
        <div className="flex flex-col gap-2.5">
          <div className="mt-[5px] mb-5">
            <p className="vestry-type-xs font-medium tabular-nums text-zinc-400">
              {month ? formatBudgetPlanMonthLabel(month) : 'Month'}
            </p>
            <div className="mt-0.5 flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
              {totalAmountChanged ? (
                <BudgetPlanMoney
                  amount={previousTotalAmount}
                  currency={currency}
                  lineThrough
                  className="vestry-type-small text-zinc-400"
                />
              ) : null}
              {totalAmount !== null ? (
                <BudgetPlanMoney
                  amount={totalAmount}
                  currency={currency}
                  className="vestry-type-money budget-plan-hero-money text-zinc-900"
                />
              ) : (
                <span className="vestry-type-money budget-plan-hero-money text-zinc-900">—</span>
              )}
            </div>
          </div>
          <BudgetPlanAllocationSection
            title="Category allocations"
            rows={categoryRows}
            bufferAmount={categoryBuffer}
            currency={currency}
            colorByKey={categoryColorByKey}
            emptyLabel="No category allocations"
            visualKind="category"
            totalAmount={totalAmount}
            allocationPalette={allocationPalette}
          />
        </div>

        <BudgetPlanAllocationSection
          title="Tag allocations"
          rows={tagRows}
          bufferAmount={tagBuffer}
          currency={currency}
          colorByKey={tagColorByKey}
          emptyLabel="No tag allocations"
          visualKind="tag"
        />
      </div>
    </div>
  )
}

export const renderBudgetPlanScenarioActions = (
  item: ProposalItemView,
  approveScenario: (item: ProposalItemView, scope: Exclude<BudgetPlanScope, ''>) => Promise<void>,
  rejectScenario: (item: ProposalItemView) => Promise<void>,
  pendingItemId: string | null,
  pendingItemAction: 'approve' | 'reject' | null,
  canApproveItem: boolean,
  canRejectItem: boolean
) => {
  if (item.status !== 'pending') return null

  const title = budgetPlanScenarioTitle(item)
  const actionPendingForItem = pendingItemId === item.item_id
  const approving = actionPendingForItem && pendingItemAction === 'approve'
  const rejecting = actionPendingForItem && pendingItemAction === 'reject'

  return (
    <ProposalDecisionPills>
      <ProposalDecisionButton
        type="button"
        intent="reject"
        disabled={!canRejectItem || actionPendingForItem}
        aria-busy={rejecting}
        aria-label={`Reject ${title}`}
        onClick={() => {
          void rejectScenario(item)
        }}
      >
        {rejecting ? 'Rejecting…' : 'Reject'}
      </ProposalDecisionButton>
      <BudgetPlanApproveScopeDialog
        item={item}
        title={title}
        approving={approving}
        disabled={!canApproveItem || actionPendingForItem}
        approveScenario={approveScenario}
      />
    </ProposalDecisionPills>
  )
}

export const budgetPlanScenarioTitle = (item: ProposalItemView): string => {
  const payload = item.current_revision.payload as Record<string, unknown>
  return (
    readTrimmedString(payload.title, item.current_revision.summary) ||
    `Scenario ${item.display_order}`
  )
}
