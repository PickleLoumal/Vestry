import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import type { ProposalItemView } from '../../proposals/types'
import { type InlineFactRenderCtx, renderInlineFactRefs } from '../shared/factRefs'
import { formatCellValue } from '../shared/formatters'
import { formatBudgetPlanDelta } from './helpers'

export type BudgetPlanScope = '' | 'this_month' | 'from_month'

export const budgetPlanScopeLabel = (scope: BudgetPlanScope): string => {
  if (scope === 'this_month') return 'Only this month'
  if (scope === 'from_month') return 'From this month onward'
  return 'Choose scope'
}

const readNumber = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) ? value : null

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
  const currency = readTrimmedString(payload.currency, details.currency) || 'HKD'

  return {
    payload,
    title:
      readTrimmedString(payload.title, item.current_revision.summary) ||
      `Scenario ${item.display_order}`,
    rationale: readTrimmedString(payload.rationale, details.rationale),
    totalAmount: readNumber(payload.total_amount) ?? readNumber(details.total_amount),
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
      ? 'text-muted-foreground/60'
      : delta > 0
        ? 'text-emerald-700'
        : 'text-rose-700'
  )

const renderBudgetPlanAllocationTable = (
  rows: BudgetPlanAllocationRow[],
  currency: string,
  emptyLabel: string
) => {
  if (rows.length === 0) {
    return <div className="px-3 py-2 text-[12px] text-muted-foreground">{emptyLabel}</div>
  }

  return (
    <table className="w-full table-fixed border-collapse text-[12px]">
      <colgroup>
        <col className="w-auto" />
        <col className="w-[7.5rem]" />
        <col className="w-[7.75rem]" />
      </colgroup>
      <thead>
        <tr className="border-b border-border/60 text-[10px] font-normal tracking-normal text-muted-foreground/70">
          <th scope="col" className="px-3 py-1.5 text-left align-middle">
            Allocation
          </th>
          <th scope="col" className="px-3 py-1.5 text-right align-middle">
            Change
          </th>
          <th scope="col" className="px-3 py-1.5 text-right align-middle">
            Target
          </th>
        </tr>
      </thead>
      <tbody className="divide-y divide-border/60">
        {rows.map((row) => (
          <tr key={row.key}>
            <td className="min-w-0 truncate px-3 py-2 align-middle text-muted-foreground">
              {row.label}
            </td>
            <td
              className={cn(
                'px-3 py-2 text-right align-middle',
                budgetPlanDeltaClassName(row.delta)
              )}
            >
              {formatBudgetPlanDelta(row.delta, currency)}
            </td>
            <td className="px-3 py-2 text-right align-middle tabular-nums text-foreground">
              {formatCellValue('amount', row.amount)} {currency}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export const renderBudgetPlanScenarioCard = (
  item: ProposalItemView,
  selectedScope: BudgetPlanScope,
  setSelectedScope: (scope: BudgetPlanScope) => void,
  approveScenario: (item: ProposalItemView) => Promise<void>,
  pendingItemId: string | null,
  canApproveItem: boolean,
  categoryLabelById: ReadonlyMap<string, string>,
  inlineFactCtx: InlineFactRenderCtx
) => {
  const {
    payload,
    title,
    rationale,
    totalAmount,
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
  const isPending = item.status === 'pending'
  const approving = pendingItemId === item.item_id

  return (
    <div
      key={item.item_id}
      className={cn(
        'flex flex-col gap-4 border-t border-border/70 py-5 first:border-t-0 first:pt-2',
        item.status !== 'pending' && 'opacity-70'
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <h3 className="text-[15px] font-semibold leading-snug text-foreground">{title}</h3>
          </div>
          {rationale ? (
            <p className="mt-1 max-w-[44rem] text-[12px] leading-relaxed text-muted-foreground">
              {renderInlineFactRefs(rationale, inlineFactCtx, `${item.item_id}-rationale`)}
            </p>
          ) : null}
        </div>
        <div className="text-right">
          <p className="text-[10px] text-muted-foreground">{month || 'Month'}</p>
          <p className="tabular-nums text-[16px] font-semibold text-foreground">
            {totalAmount !== null ? `${formatCellValue('amount', totalAmount)} ${currency}` : '—'}
          </p>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
            <span>Category allocations</span>
            <span className="tabular-nums">
              Buffer {categoryBuffer !== null ? formatCellValue('amount', categoryBuffer) : '—'}{' '}
              {currency}
            </span>
          </div>
          <div className="overflow-hidden rounded-md border border-border/70">
            {renderBudgetPlanAllocationTable(categoryRows, currency, 'No category allocations')}
          </div>
        </div>

        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
            <span>Tag allocations</span>
            <span className="tabular-nums">
              Buffer {tagBuffer !== null ? formatCellValue('amount', tagBuffer) : '—'} {currency}
            </span>
          </div>
          <div className="overflow-hidden rounded-md border border-border/70">
            {renderBudgetPlanAllocationTable(tagRows.slice(0, 6), currency, 'No tag allocations')}
          </div>
        </div>
      </div>

      {isPending ? (
        <div className="flex flex-wrap items-end justify-end gap-2">
          <label className="flex min-w-[13rem] flex-col gap-1 text-[11px] font-medium text-muted-foreground">
            <span>Scope</span>
            <select
              className="h-8 rounded-md border border-input bg-background px-2 text-[12px] font-normal text-foreground shadow-sm outline-none focus:border-ring focus:ring-2 focus:ring-ring/30"
              aria-label={`Scope for ${title}`}
              value={selectedScope}
              disabled={!canApproveItem || approving}
              onChange={(event) => setSelectedScope(event.target.value as BudgetPlanScope)}
            >
              <option value="">{budgetPlanScopeLabel('')}</option>
              <option value="this_month">{budgetPlanScopeLabel('this_month')}</option>
              <option value="from_month">{budgetPlanScopeLabel('from_month')}</option>
            </select>
          </label>
          <Button
            type="button"
            size="sm"
            className="h-8 gap-1 rounded-md px-3 text-[12px] font-medium"
            disabled={!canApproveItem || approving || selectedScope === ''}
            aria-busy={approving}
            aria-label={`Approve ${title}`}
            onClick={() => {
              void approveScenario(item)
            }}
          >
            {approving ? 'Approving…' : 'Approve'}
          </Button>
        </div>
      ) : null}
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
