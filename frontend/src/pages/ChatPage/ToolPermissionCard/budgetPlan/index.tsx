import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import { useGSAP } from '@gsap/react'
import gsap from 'gsap'
import { Check } from 'lucide-react'
import { useRef } from 'react'
import type { ProposalItemView } from '../../proposals/types'
import { type InlineFactRenderCtx, renderInlineFactRefs } from '../shared/factRefs'
import { formatCellValue } from '../shared/formatters'
import {
  type BudgetAllocationPaletteName,
  BudgetAllocationSankey,
  budgetAllocationColorByKey,
} from './BudgetAllocationSankey'
import { formatBudgetPlanDelta } from './helpers'

export type BudgetPlanScope = '' | 'this_month' | 'from_month'

const DEFAULT_BUDGET_PLAN_ALLOCATION_PALETTE: BudgetAllocationPaletteName = 'earth'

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
      <Check className="size-3" aria-hidden="true" />
    </span>
  )
}

export const budgetPlanScopeLabel = (scope: BudgetPlanScope): string => {
  if (scope === 'this_month') return 'Only this month'
  if (scope === 'from_month') return 'From this month onward'
  return 'Choose scope'
}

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
}

export const budgetPlanAllocationRows = (
  value: unknown,
  key: 'category_id' | 'tag',
  labelById?: ReadonlyMap<string, string>,
  previousByKey?: ReadonlyMap<string, number>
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
      return {
        key: rawLabel,
        label: labelById?.get(rawLabel) ?? rawLabel,
        amount,
        previousAmount,
        delta: previousAmount === null ? null : amount - previousAmount,
      }
    })
    .filter((row): row is BudgetPlanAllocationRow => row !== null)
}

export const buildBudgetPlanScenarioMeta = (item: ProposalItemView) => {
  const payload = item.current_revision.payload as Record<string, unknown>
  const details = item.current_revision.details as Record<string, unknown>
  const before = readRecord(details.before)
  const currency = readTrimmedString(payload.currency, details.currency) || 'HKD'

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

const budgetPlanDeltaClassName = (delta: number | null): string =>
  cn(
    'tabular-nums',
    delta === null || Math.abs(delta) < 0.005
      ? 'text-zinc-300'
      : delta > 0
        ? 'text-emerald-600'
        : 'text-rose-600'
  )

const renderBudgetPlanAllocationTable = (
  rows: BudgetPlanAllocationRow[],
  currency: string,
  emptyLabel: string,
  colorByKey?: ReadonlyMap<string, string>
) => {
  if (rows.length === 0) {
    return <div className="py-2 text-[12px] text-zinc-400">{emptyLabel}</div>
  }

  const displayRows = [...rows].sort((a, b) => Number(a.amount === 0) - Number(b.amount === 0))

  return (
    <table className="w-full table-fixed border-collapse text-[12px]">
      <colgroup>
        <col className="w-auto" />
        <col className="w-[6.5rem]" />
        <col className="w-[7.25rem]" />
      </colgroup>
      <thead>
        <tr className="border-b border-zinc-100 text-[11px] font-normal text-zinc-400">
          <th scope="col" className="py-1.5 pr-3 text-left align-middle font-normal">
            Allocation
          </th>
          <th scope="col" className="px-3 py-1.5 text-right align-middle font-normal">
            Change
          </th>
          <th scope="col" className="py-1.5 pl-3 text-right align-middle font-normal">
            Target
          </th>
        </tr>
      </thead>
      <tbody className="divide-y divide-zinc-100">
        {displayRows.map((row) => (
          <tr key={row.key}>
            <td className="py-2 pr-3 align-middle text-zinc-900">
              <span className="flex min-w-0 items-center gap-2">
                {colorByKey ? (
                  <span
                    className="size-2.5 shrink-0 rounded-[3px]"
                    style={{ backgroundColor: colorByKey.get(row.key) ?? '#e4e4e7' }}
                  />
                ) : null}
                <span className="truncate">{row.label}</span>
              </span>
            </td>
            <td
              className={cn(
                'px-3 py-2 text-right align-middle',
                budgetPlanDeltaClassName(row.delta)
              )}
            >
              {formatBudgetPlanDelta(row.delta, currency)}
            </td>
            <td className="py-2 pl-3 text-right align-middle text-[12px] font-normal tracking-tight tabular-nums text-zinc-900">
              {formatCellValue('amount', row.amount)} {currency}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

const TAG_BUFFER_COLOR = '#e4e4e7'

const TagAllocationBar = ({
  rows,
  bufferAmount,
  colorByKey,
}: {
  rows: BudgetPlanAllocationRow[]
  bufferAmount: number | null
  colorByKey: ReadonlyMap<string, string>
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
  ]
  const total = segments.reduce((sum, segment) => sum + segment.amount, 0)

  if (total <= 0) return null

  return (
    <div
      className="my-1.5 flex h-1.5 w-full overflow-hidden rounded-full bg-zinc-100"
      aria-hidden="true"
    >
      {segments.map((segment) => (
        <span
          key={segment.key}
          className="h-full min-w-[2px]"
          title={segment.label}
          style={{
            width: `${(segment.amount / total) * 100}%`,
            backgroundColor: segment.color,
          }}
        />
      ))}
    </div>
  )
}

export const renderBudgetPlanScenarioCard = (
  item: ProposalItemView,
  selectedScope: BudgetPlanScope,
  setSelectedScope: (scope: BudgetPlanScope) => void,
  approveScenario: (item: ProposalItemView) => Promise<void>,
  rejectScenario: (item: ProposalItemView) => Promise<void>,
  pendingItemId: string | null,
  pendingItemAction: 'approve' | 'reject' | null,
  canApproveItem: boolean,
  canRejectItem: boolean,
  categoryLabelById: ReadonlyMap<string, string>,
  inlineFactCtx: InlineFactRenderCtx,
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
  const categoryRows = budgetPlanAllocationRows(
    payload.allocations,
    'category_id',
    categoryLabelById,
    previousCategoryByKey
  )
  const tagRows = budgetPlanAllocationRows(
    payload.tag_allocations,
    'tag',
    undefined,
    previousTagByKey
  )
  const categoryColorByKey = budgetAllocationColorByKey(categoryRows, allocationPalette)
  const tagColorByKey = budgetAllocationColorByKey(tagRows, allocationPalette)
  const isPending = item.status === 'pending'
  const actionPendingForItem = pendingItemId === item.item_id
  const approving = actionPendingForItem && pendingItemAction === 'approve'
  const rejecting = actionPendingForItem && pendingItemAction === 'reject'
  const totalAmountChanged =
    totalAmount !== null &&
    previousTotalAmount !== null &&
    Math.abs(totalAmount - previousTotalAmount) >= 0.005

  const scopeChoices: Exclude<BudgetPlanScope, ''>[] = ['this_month', 'from_month']

  return (
    <div key={item.item_id} className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <h3 className="truncate text-xl font-semibold tracking-tight text-zinc-900">{title}</h3>
          {rationale ? (
            <p className="mt-6 text-[12px] leading-relaxed text-zinc-500">
              {renderInlineFactRefs(rationale, inlineFactCtx, `${item.item_id}-rationale`)}
            </p>
          ) : null}
        </div>
      </div>

      <div className="grid gap-y-6">
        <div className="flex flex-col gap-2.5">
          <div className="mt-[5px] mb-5">
            <p className="text-[10px] font-medium tabular-nums text-zinc-400">
              {month ? formatBudgetPlanMonthLabel(month) : 'Month'}
            </p>
            <div className="mt-0.5 flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
              {totalAmountChanged ? (
                <span className="text-base tabular-nums text-zinc-400 line-through decoration-zinc-300">
                  {formatCellValue('amount', previousTotalAmount)} {currency}
                </span>
              ) : null}
              <span className="text-2xl font-semibold leading-none tracking-tight tabular-nums text-zinc-900">
                {totalAmount !== null
                  ? `${formatCellValue('amount', totalAmount)} ${currency}`
                  : '—'}
              </span>
            </div>
          </div>
          <div className="flex items-baseline justify-between gap-2">
            <span className="text-[13px] font-medium text-zinc-900">Category allocations</span>
            <span className="text-[11px] tabular-nums text-zinc-400">
              Buffer {categoryBuffer !== null ? formatCellValue('amount', categoryBuffer) : '—'}{' '}
              {currency}
            </span>
          </div>
          <BudgetAllocationSankey
            rows={categoryRows}
            total={totalAmount}
            currency={currency}
            bufferAmount={categoryBuffer}
            palette={allocationPalette}
          />
          {renderBudgetPlanAllocationTable(
            categoryRows,
            currency,
            'No category allocations',
            categoryColorByKey
          )}
        </div>

        <div className="flex flex-col gap-2.5">
          <div className="flex items-baseline justify-between gap-2">
            <span className="text-[13px] font-medium text-zinc-900">Tag allocations</span>
            <span className="text-[11px] tabular-nums text-zinc-400">
              Buffer {tagBuffer !== null ? formatCellValue('amount', tagBuffer) : '—'} {currency}
            </span>
          </div>
          <TagAllocationBar rows={tagRows} bufferAmount={tagBuffer} colorByKey={tagColorByKey} />
          {renderBudgetPlanAllocationTable(tagRows, currency, 'No tag allocations', tagColorByKey)}
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-zinc-100 pt-4">
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
          <div
            className="inline-flex items-center gap-1"
            role="radiogroup"
            aria-label={`Scope for ${title}`}
          >
            {scopeChoices.map((scope) => {
              const active = selectedScope === scope
              return (
                <button
                  key={scope}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  disabled={!isPending || !canApproveItem || actionPendingForItem}
                  className={cn(
                    'inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-[12px] transition-colors disabled:pointer-events-none disabled:opacity-60',
                    active
                      ? 'border border-transparent bg-zinc-100 text-zinc-700'
                      : 'border border-dashed border-zinc-300 bg-transparent text-zinc-500 hover:border-zinc-400 hover:text-zinc-700'
                  )}
                  onClick={() => setSelectedScope(scope)}
                >
                  <span>{budgetPlanScopeLabel(scope)}</span>
                  {active ? <BudgetPlanScopeCheck /> : null}
                </button>
              )
            })}
          </div>
        </div>
        <div className="flex items-center gap-1.5">
          <Button
            type="button"
            size="sm"
            variant="ghost"
            className="h-7 gap-1 rounded-md px-2.5 text-[12px] font-medium text-zinc-500 hover:text-zinc-900"
            disabled={!isPending || !canRejectItem || actionPendingForItem}
            aria-busy={rejecting}
            aria-label={`Reject ${title}`}
            onClick={() => {
              void rejectScenario(item)
            }}
          >
            {rejecting ? 'Rejecting…' : 'Reject'}
          </Button>
          <Button
            type="button"
            size="sm"
            className="h-7 gap-1 rounded-md px-2.5 text-[12px] font-medium"
            disabled={!isPending || !canApproveItem || actionPendingForItem || selectedScope === ''}
            aria-busy={approving}
            aria-label={`Approve ${title}`}
            onClick={() => {
              void approveScenario(item)
            }}
          >
            {approving ? 'Approving…' : 'Approve'}
          </Button>
        </div>
      </div>
    </div>
  )
}

export const budgetPlanScenarioTitle = (item: ProposalItemView): string => {
  const payload = item.current_revision.payload as Record<string, unknown>
  return (
    readTrimmedString(payload.title, item.current_revision.summary) ||
    `Scenario ${item.display_order}`
  )
}
