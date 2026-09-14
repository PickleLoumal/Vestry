import { AccountValueDash } from '@/components/accounts/AccountValueDash'
import { TableSectionHeaderRow } from '@/components/accounts/TableSectionHeaderRow'
import { ArrowLeft01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import type { CategoryMatrixResponse, CategoryMatrixRow } from '@/components/transactions/types'
import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import {
  InformationCircleIcon,
  PlusSignIcon,
  TransactionIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import katex from 'katex'
import 'katex/dist/katex.min.css'
import { useEffect, useMemo, useRef, useState } from 'react'

const VISIBLE_MONTHS = 6
const MONTHS_ABBR = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
]

function formatMonthLabel(period: string): string {
  const [year, month] = period.split('-')
  const idx = Number(month) - 1
  const abbr = MONTHS_ABBR[idx] ?? month
  return `${abbr} '${(year ?? '').slice(-2)}`
}

function currencySymbol(currency: string): string {
  const part = new Intl.NumberFormat('en-HK', {
    style: 'currency',
    currency,
    currencyDisplay: 'symbol',
    maximumFractionDigits: 0,
  })
    .formatToParts(0)
    .find((item) => item.type === 'currency')
  return part?.value ?? currency.toUpperCase()
}

function formatCompactNumber(value: number, signed = false): string {
  if (!Number.isFinite(value) || value === 0) return ''
  const sign = signed ? (value > 0 ? '+' : '-') : ''
  return new Intl.NumberFormat('en-HK', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
    .format(Math.abs(value))
    .replace(/^[-+]/, `${sign}`)
}

/**
 * Render a backend-computed runway value (months) for one cell. The series is
 * computed in the ledger (cash / trailing-avg consumption); ``null`` means the
 * runway is infinite (no consumption that window), shown as ∞.
 */
function formatRunwayMonths(
  value: number | null | undefined,
  hasLiquidity: boolean
): { text: string; className: string } {
  if (!hasLiquidity) return { text: '—', className: 'text-zinc-400' }
  if (value == null) return { text: '∞', className: 'text-zinc-400' }
  if (value <= 0) return { text: '0m', className: 'text-zinc-300' }
  if (value >= 100) return { text: `${value.toFixed(0)}m`, className: 'text-zinc-700' }
  return { text: `${value.toFixed(value < 10 ? 1 : 0)}m`, className: 'text-zinc-700' }
}

function AccountingAmount({
  value,
  currency,
  signed = false,
  showSymbol = true,
  symbolClassName,
  amountClassName,
}: {
  value: number
  currency: string
  signed?: boolean
  showSymbol?: boolean
  symbolClassName?: string
  amountClassName?: string
}) {
  const amount = formatCompactNumber(value, signed)
  return (
    <span className="flex w-full items-baseline justify-between gap-2">
      <span className={cn('shrink-0 text-zinc-400', !showSymbol && 'invisible', symbolClassName)}>
        {currencySymbol(currency)}
      </span>
      <span className={cn('min-w-0 text-right', amount ? amountClassName : 'text-zinc-300')}>
        {amount || <AccountValueDash />}
      </span>
    </span>
  )
}

export interface SelectedMatrixCell {
  categoryId: string
  categoryName: string
  categoryPath: string
  type: string
  period: string
}

type TreeNode = {
  row: CategoryMatrixRow
  children: TreeNode[]
}

function rowKey(row: CategoryMatrixRow): string {
  return row.category_id ?? `uncat-${row.type}`
}

function buildSectionTree(rows: CategoryMatrixRow[], sectionType: string): TreeNode[] {
  const sectionRows = rows.filter((r) => r.type === sectionType)
  const idSet = new Set(sectionRows.map((r) => r.category_id).filter((id): id is string => !!id))
  const childrenByParent = new Map<string, CategoryMatrixRow[]>()
  const roots: CategoryMatrixRow[] = []

  for (const row of sectionRows) {
    const parentId = row.parent_id
    if (parentId && idSet.has(parentId)) {
      const bucket = childrenByParent.get(parentId)
      if (bucket) bucket.push(row)
      else childrenByParent.set(parentId, [row])
    } else {
      roots.push(row)
    }
  }

  const toNode = (row: CategoryMatrixRow): TreeNode => {
    const childRows = row.category_id ? (childrenByParent.get(row.category_id) ?? []) : []
    childRows.sort((a, b) => a.category_name.localeCompare(b.category_name))
    return { row, children: childRows.map(toNode) }
  }

  roots.sort((a, b) => a.category_name.localeCompare(b.category_name))
  return roots.map(toNode)
}

function sumSection(nodes: TreeNode[], monthIndex: number, kind: 'income' | 'expense'): number {
  // Roots already carry subtree rollups, so summing roots avoids double counting.
  return nodes.reduce((acc, node) => acc + (node.row.monthly[monthIndex]?.[kind] ?? 0), 0)
}

interface FlatRow {
  node: TreeNode
  level: number
}

function flattenTree(
  nodes: TreeNode[],
  expandedIds: Set<string>,
  level: number,
  acc: FlatRow[]
): void {
  for (const node of nodes) {
    acc.push({ node, level })
    if (node.children.length > 0 && expandedIds.has(rowKey(node.row))) {
      flattenTree(node.children, expandedIds, level + 1, acc)
    }
  }
}

export interface CategoryMatrixTableProps {
  data: CategoryMatrixResponse | null | undefined
  reportingCurrency: string
  isLoading: boolean
  isError: boolean
  selectedCell: { categoryId: string | null; period: string } | null
  onSelectCell: (cell: SelectedMatrixCell | null) => void
  onAddTransaction?: () => void
}

export function CategoryMatrixTable({
  data,
  reportingCurrency,
  isLoading,
  isError,
  selectedCell,
  onSelectCell,
  onAddTransaction,
}: CategoryMatrixTableProps) {
  const months = data?.months ?? []
  const currency = reportingCurrency
  const rows = data?.rows ?? []

  const incomeTree = useMemo(() => buildSectionTree(rows, 'income'), [rows])
  const expenseTree = useMemo(() => buildSectionTree(rows, 'expense'), [rows])

  const [expandedIds, setExpandedIds] = useState<Set<string>>(
    () => new Set(['section:income', 'section:expense'])
  )
  const [windowStart, setWindowStart] = useState<number | null>(null)

  const totalMonths = months.length
  const visibleCount = Math.min(VISIBLE_MONTHS, totalMonths || VISIBLE_MONTHS)
  const maxStart = Math.max(0, totalMonths - visibleCount)
  const start = windowStart == null ? maxStart : Math.min(Math.max(0, windowStart), maxStart)
  const visibleIndices = useMemo(
    () => Array.from({ length: visibleCount }, (_, i) => start + i).filter((i) => i < totalMonths),
    [start, visibleCount, totalMonths]
  )

  // Burn + both runway series are computed in the ledger (analytics repo) so the
  // numbers stay consistent with the KPI cards / Quant page. The UI only renders.
  const burnCells = useMemo(
    () =>
      visibleIndices.map((monthIdx) => {
        const value = data?.burn_series?.[monthIdx] ?? 0
        return {
          text: value > 0 ? formatCompactNumber(value) : '—',
          symbol: value > 0 ? currencySymbol(currency) : undefined,
          className: value > 0 ? 'text-zinc-700' : 'text-zinc-300',
        }
      }),
    [visibleIndices, data?.burn_series, currency]
  )
  const grossRunwayCells = useMemo(
    () =>
      visibleIndices.map((monthIdx) =>
        formatRunwayMonths(
          data?.gross_runway_series?.[monthIdx],
          data?.cash_series?.[monthIdx] != null
        )
      ),
    [visibleIndices, data?.gross_runway_series, data?.cash_series]
  )
  const netRunwayCells = useMemo(
    () =>
      visibleIndices.map((monthIdx) =>
        formatRunwayMonths(
          data?.net_runway_series?.[monthIdx],
          data?.cash_series?.[monthIdx] != null
        )
      ),
    [visibleIndices, data?.net_runway_series, data?.cash_series]
  )
  const stableRunwayCells = useMemo(
    () =>
      visibleIndices.map((monthIdx) =>
        formatRunwayMonths(
          data?.stable_runway_series?.[monthIdx],
          data?.cash_series?.[monthIdx] != null
        )
      ),
    [visibleIndices, data?.stable_runway_series, data?.cash_series]
  )

  const toggle = (key: string) => {
    setExpandedIds((prev) => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  const incomeExpanded = expandedIds.has('section:income')
  const expenseExpanded = expandedIds.has('section:expense')

  const incomeFlat: FlatRow[] = []
  if (incomeExpanded) flattenTree(incomeTree, expandedIds, 1, incomeFlat)
  const expenseFlat: FlatRow[] = []
  if (expenseExpanded) flattenTree(expenseTree, expandedIds, 1, expenseFlat)

  if (isError) {
    return (
      <div className="px-1 py-10 text-center text-sm text-zinc-500">
        Could not load the ledger matrix. Check that the API is reachable.
      </div>
    )
  }

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col text-left">
      <div className="flex h-[36px] shrink-0 items-center justify-between gap-3 px-1">
        <span className="text-xs font-normal text-muted-foreground">Cash flow by category</span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            aria-label="Earlier months"
            disabled={start <= 0}
            onClick={() => setWindowStart(Math.max(0, start - 1))}
            className="flex size-6 items-center justify-center rounded-md text-zinc-500 transition-colors hover:bg-zinc-100 hover:text-zinc-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900/15 disabled:opacity-30 disabled:hover:bg-transparent"
          >
            <HugeiconsIcon icon={ArrowLeft01Icon} size={14} strokeWidth={1.7} aria-hidden />
          </button>
          <button
            type="button"
            aria-label="Later months"
            disabled={start >= maxStart}
            onClick={() => setWindowStart(Math.min(maxStart, start + 1))}
            className="flex size-6 items-center justify-center rounded-md text-zinc-500 transition-colors hover:bg-zinc-100 hover:text-zinc-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900/15 disabled:opacity-30 disabled:hover:bg-transparent"
          >
            <HugeiconsIcon icon={ArrowRight01Icon} size={14} strokeWidth={1.7} aria-hidden />
          </button>
        </div>
      </div>

      <div className="flex min-h-0 flex-1 overflow-x-auto duration-300 animate-in fade-in-0">
        <div className="flex min-h-full min-w-full flex-col p-0">
          {isLoading && rows.length === 0 ? (
            <div className="space-y-2 p-4">
              {Array.from({ length: 6 }).map((_, i) => (
                <Skeleton
                  // biome-ignore lint/suspicious/noArrayIndexKey: static skeleton rows
                  key={i}
                  className="h-9 w-full rounded-md bg-zinc-100"
                />
              ))}
            </div>
          ) : rows.length === 0 ? (
            <div
              className="flex min-h-40 flex-1 flex-col items-center justify-center gap-4 px-4 text-center"
              role="status"
            >
              <HugeiconsIcon
                icon={TransactionIcon}
                size={20}
                strokeWidth={1.6}
                className="text-zinc-500"
                aria-hidden
              />
              <div className="flex max-w-sm flex-col gap-1.5">
                <p className="text-[13px] tracking-[-0.01em] text-zinc-500">
                  No categorized activity yet
                </p>
                <p className="text-[13px] tracking-[-0.01em] text-zinc-400">
                  Add a transaction to start seeing cash flow by category.
                </p>
              </div>
              {onAddTransaction ? (
                <button
                  type="button"
                  onClick={onAddTransaction}
                  className="inline-flex h-7 items-center gap-1.5 rounded-[8px] border border-zinc-200 bg-white px-2.5 text-[12px] font-medium tracking-[-0.01em] text-zinc-700 transition-colors hover:bg-zinc-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
                >
                  <HugeiconsIcon
                    icon={PlusSignIcon}
                    size={14}
                    strokeWidth={1.8}
                    className="shrink-0 text-zinc-500"
                    aria-hidden
                  />
                  Add transaction
                </button>
              ) : null}
            </div>
          ) : (
            <>
              <table className="w-full table-fixed border-collapse text-sm">
                <thead>
                  <tr className="border-b border-white">
                    <th className="w-[34%] rounded-l-lg bg-zinc-100/80 px-4 py-2 text-left text-sm font-normal text-zinc-700">
                      Financial ratios
                    </th>
                    {visibleIndices.map((monthIdx, i) => (
                      <th
                        key={months[monthIdx]}
                        className={cn(
                          'bg-zinc-100/80 px-3 py-2 text-right text-sm font-normal tabular-nums text-zinc-600',
                          i === visibleIndices.length - 1 && 'rounded-r-lg'
                        )}
                      >
                        {formatMonthLabel(months[monthIdx])}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  <SummarySeriesRow
                    label="Cash"
                    values={data?.cash_series ?? []}
                    visibleIndices={visibleIndices}
                    currency={currency}
                  />
                  <SummarySeriesRow
                    label="Net change"
                    values={data?.net_series ?? []}
                    visibleIndices={visibleIndices}
                    currency={currency}
                    signed
                  />
                  <SummaryComputedRow
                    label="Burn"
                    cells={burnCells}
                    info={{
                      tex: '\\max(\\text{expense} - \\text{income},\\ 0)',
                      badge: 'per month',
                      description:
                        'Monthly net cash outflow — deficit only, surplus months count as 0 — averaged over the trailing 3 months.',
                    }}
                  />
                  <SummaryComputedRow
                    label="Gross runway"
                    cells={grossRunwayCells}
                    info={{
                      tex: '\\dfrac{\\text{cash}}{\\text{avg monthly expense}}',
                      badge: 'months',
                      description:
                        'How many months your cash would last if income stopped — emergency coverage.',
                    }}
                  />
                  <SummaryComputedRow
                    label="Net runway"
                    cells={netRunwayCells}
                    info={{
                      tex: '\\dfrac{\\text{cash}}{\\text{avg monthly net burn}}',
                      badge: 'months',
                      description:
                        'How many months your cash lasts at the current income-minus-expense pace.',
                    }}
                  />
                  <SummaryComputedRow
                    label="Stable runway"
                    cells={stableRunwayCells}
                    info={{
                      tex: '\\dfrac{\\text{cash}}{\\text{avg net burn}}',
                      badge: 'months',
                      description:
                        'How many months your cash lasts if income continues at the recent average. Avg net burn is max(avg expense - avg income, 0).',
                    }}
                  />
                  <tr aria-hidden>
                    <td colSpan={visibleIndices.length + 1} className="h-3" />
                  </tr>

                  <TableSectionHeaderRow
                    label="Income"
                    expanded={incomeExpanded}
                    hasChildren={incomeTree.length > 0}
                    onToggle={() => toggle('section:income')}
                    trailingCells={visibleIndices.map((monthIdx, index) => ({
                      key: `Income-month-${monthIdx}-${index}`,
                      content: formatMonthLabel(months[monthIdx]),
                    }))}
                  />
                  {incomeFlat.map(({ node, level }, index) => (
                    <CategoryDataRow
                      key={rowKey(node.row)}
                      node={node}
                      level={level}
                      kind="income"
                      expanded={expandedIds.has(rowKey(node.row))}
                      onToggle={() => toggle(rowKey(node.row))}
                      visibleIndices={visibleIndices}
                      months={months}
                      currency={currency}
                      showCurrencySymbol={index === 0}
                      selectedCell={selectedCell}
                      onSelectCell={onSelectCell}
                    />
                  ))}
                  <SectionTotalRow
                    label="Total income"
                    values={visibleIndices.map((i) => sumSection(incomeTree, i, 'income'))}
                    currency={currency}
                  />
                  <tr aria-hidden>
                    <td colSpan={visibleIndices.length + 1} className="h-3" />
                  </tr>

                  <TableSectionHeaderRow
                    label="Expenses"
                    expanded={expenseExpanded}
                    hasChildren={expenseTree.length > 0}
                    onToggle={() => toggle('section:expense')}
                    trailingCells={visibleIndices.map((monthIdx, index) => ({
                      key: `Expenses-month-${monthIdx}-${index}`,
                      content: formatMonthLabel(months[monthIdx]),
                    }))}
                  />
                  {expenseFlat.map(({ node, level }, index) => (
                    <CategoryDataRow
                      key={rowKey(node.row)}
                      node={node}
                      level={level}
                      kind="expense"
                      expanded={expandedIds.has(rowKey(node.row))}
                      onToggle={() => toggle(rowKey(node.row))}
                      visibleIndices={visibleIndices}
                      months={months}
                      currency={currency}
                      showCurrencySymbol={index === 0}
                      selectedCell={selectedCell}
                      onSelectCell={onSelectCell}
                    />
                  ))}
                  <SectionTotalRow
                    label="Total expenses"
                    values={visibleIndices.map((i) => sumSection(expenseTree, i, 'expense'))}
                    currency={currency}
                  />
                </tbody>
              </table>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

function SummarySeriesRow({
  label,
  values,
  visibleIndices,
  currency,
  signed = false,
}: {
  label: string
  values: (number | null)[]
  visibleIndices: number[]
  currency: string
  signed?: boolean
}) {
  return (
    <tr className="border-b border-zinc-100">
      <td className="px-4 py-2.5 text-left text-sm font-normal text-zinc-700">{label}</td>
      {visibleIndices.map((monthIdx, i) => {
        const value = values[monthIdx]
        const tone =
          signed && value != null && value !== 0
            ? value > 0
              ? 'text-emerald-600'
              : 'text-rose-600'
            : 'text-zinc-700'
        return (
          <td
            // biome-ignore lint/suspicious/noArrayIndexKey: month index is the stable identity here
            key={`${label}-${monthIdx}-${i}`}
            className="px-3 py-2.5 text-right tabular-nums"
          >
            {value == null ? (
              <AccountValueDash />
            ) : (
              <AccountingAmount
                value={value}
                currency={currency}
                signed={signed}
                amountClassName={tone}
              />
            )}
          </td>
        )
      })}
    </tr>
  )
}

function KatexFormula({ tex }: { tex: string }) {
  const html = useMemo(
    () => katex.renderToString(tex, { displayMode: true, throwOnError: false }),
    [tex]
  )
  return (
    <span
      className="block text-[14px] text-zinc-900"
      // biome-ignore lint/security/noDangerouslySetInnerHtml: KaTeX-generated markup from a static formula string
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}

function MetricInfo({
  tex,
  description,
  label,
  badge,
}: {
  tex: string
  description: string
  label: string
  badge: string
}) {
  const [open, setOpen] = useState(false)
  const closeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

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

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverAnchor asChild>
        <button
          type="button"
          className={cn(
            'inline-flex size-4 shrink-0 items-center justify-center rounded-full text-zinc-300',
            'transition-colors hover:text-zinc-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900/15',
            open && 'text-zinc-600'
          )}
          onPointerEnter={openPanel}
          onPointerLeave={scheduleClose}
          onClick={() => setOpen((value) => !value)}
          onKeyDown={(event) => {
            if (event.key === 'Escape') setOpen(false)
          }}
          aria-haspopup="dialog"
          aria-expanded={open}
          aria-label={`${label} definition`}
        >
          <HugeiconsIcon icon={InformationCircleIcon} size={12} strokeWidth={1.7} aria-hidden />
        </button>
      </PopoverAnchor>
      <PopoverContent
        align="start"
        side="top"
        sideOffset={6}
        className={cn(
          'w-64 rounded-md bg-white p-0 text-zinc-900',
          'shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_24px_rgba(0,0,0,0.08)]',
          'data-[state=closed]:zoom-out-100 data-[state=open]:zoom-in-100',
          'data-[state=open]:duration-100 data-[state=closed]:duration-0'
        )}
        onPointerEnter={clearCloseTimer}
        onPointerLeave={scheduleClose}
      >
        <div className="flex flex-col px-3 py-2.5">
          <div className="flex items-baseline justify-between gap-3 pb-2 shadow-[inset_0_-1px_0_0_rgba(0,0,0,0.06)]">
            <span className="min-w-0 truncate text-[11px] font-medium text-zinc-900">{label}</span>
            <span className="shrink-0 text-[10px] text-zinc-400">{badge}</span>
          </div>
          <div className="flex flex-col py-1.5">
            <section className="py-1.5">
              <div className="flex items-center gap-2 pb-1.5">
                <p className="shrink-0 text-[10px] font-medium tracking-normal text-zinc-400">
                  Formula
                </p>
                <div className="h-px min-w-0 flex-1 bg-zinc-100" />
              </div>
              <div className="overflow-x-auto rounded-md bg-zinc-50 px-3 py-2.5">
                <div className="w-max min-w-full">
                  <span className="mx-auto block w-max">
                    <KatexFormula tex={tex} />
                  </span>
                </div>
              </div>
            </section>
            <section className="py-1.5">
              <div className="flex items-center gap-2 pb-1.5">
                <p className="shrink-0 text-[10px] font-medium tracking-normal text-zinc-400">
                  Definition
                </p>
                <div className="h-px min-w-0 flex-1 bg-zinc-100" />
              </div>
              <p className="text-[11px] leading-snug text-zinc-600">{description}</p>
            </section>
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )
}

function SummaryComputedRow({
  label,
  cells,
  info,
}: {
  label: string
  cells: { text: string; className: string; symbol?: string }[]
  info?: { tex: string; description: string; badge: string }
}) {
  return (
    <tr className="border-b border-zinc-100 last:border-b-0">
      <td className="px-4 py-2.5 text-left text-sm font-normal text-zinc-700">
        <span className="inline-flex items-center gap-1.5">
          {label}
          {info ? (
            <MetricInfo
              tex={info.tex}
              description={info.description}
              label={label}
              badge={info.badge}
            />
          ) : null}
        </span>
      </td>
      {cells.map((c, i) => (
        <td
          // biome-ignore lint/suspicious/noArrayIndexKey: cells are positional by month
          key={`${label}-${i}`}
          className={cn('px-3 py-2.5 text-right tabular-nums', c.className)}
        >
          {c.symbol ? (
            <span className="flex w-full items-baseline justify-between gap-2">
              <span className="shrink-0 text-zinc-400">{c.symbol}</span>
              <span className="min-w-0 text-right">{c.text}</span>
            </span>
          ) : (
            c.text === '—' ? <AccountValueDash /> : c.text
          )}
        </td>
      ))}
    </tr>
  )
}

function SectionTotalRow({
  label,
  values,
  currency,
}: {
  label: string
  values: number[]
  currency: string
}) {
  return (
    <tr className="border-b border-zinc-100 bg-zinc-50/70">
      <td className="px-4 py-2.5 text-left text-sm font-normal text-zinc-700">{label}</td>
      {values.map((value, i) => (
        <td
          // biome-ignore lint/suspicious/noArrayIndexKey: totals are positional by month
          key={`${label}-total-${i}`}
          className="px-3 py-2.5 text-right text-sm font-medium tabular-nums text-zinc-900"
        >
          <AccountingAmount value={value} currency={currency} showSymbol={false} />
        </td>
      ))}
    </tr>
  )
}

function CategoryDataRow({
  node,
  level,
  kind,
  expanded,
  onToggle,
  visibleIndices,
  months,
  currency,
  showCurrencySymbol,
  selectedCell,
  onSelectCell,
}: {
  node: TreeNode
  level: number
  kind: 'income' | 'expense'
  expanded: boolean
  onToggle: () => void
  visibleIndices: number[]
  months: string[]
  currency: string
  showCurrencySymbol: boolean
  selectedCell: { categoryId: string | null; period: string } | null
  onSelectCell: (cell: SelectedMatrixCell | null) => void
}) {
  const { row } = node
  const hasChildren = node.children.length > 0
  const drillable = Boolean(row.category_id)
  const isChild = level > 1

  return (
    <tr className="group border-b border-zinc-50 last:border-b-0 hover:bg-zinc-50/40">
      <td className="py-2 pr-2 text-left">
        <div className={cn('relative flex items-center', isChild ? 'pl-8' : 'pl-4')}>
          {hasChildren ? (
            <button
              type="button"
              onClick={onToggle}
              aria-label={expanded ? 'Collapse' : 'Expand'}
              className="flex min-w-0 items-center gap-1.5 rounded-sm text-left text-sm text-zinc-700 transition-colors hover:text-zinc-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900/15"
              title={row.category_path}
            >
              <span className="min-w-0 truncate">{row.category_name}</span>
              <HugeiconsIcon
                icon={ArrowRight01Icon}
                size={12}
                strokeWidth={1.7}
                className={cn(
                  'shrink-0 text-zinc-400 transition-transform',
                  expanded && 'rotate-90'
                )}
                aria-hidden
              />
            </button>
          ) : (
            <span className="min-w-0 truncate text-sm text-zinc-700" title={row.category_path}>
              {row.category_name}
            </span>
          )}
        </div>
      </td>
      {visibleIndices.map((monthIdx) => {
        const period = months[monthIdx]
        const cell = row.monthly[monthIdx]
        const value = cell?.[kind] ?? 0
        const isSelected =
          drillable &&
          selectedCell?.categoryId === row.category_id &&
          selectedCell?.period === period
        const handleClick = () => {
          if (!drillable || !row.category_id) return
          if (isSelected) {
            onSelectCell(null)
            return
          }
          onSelectCell({
            categoryId: row.category_id,
            categoryName: row.category_name,
            categoryPath: row.category_path,
            type: row.type,
            period,
          })
        }
        return (
          <td key={period} className="px-1 py-1 text-right">
            <CategoryCellButton
              value={value}
              currency={currency}
              showCurrencySymbol={showCurrencySymbol}
              drillable={drillable}
              isSelected={isSelected}
              onClick={handleClick}
            />
          </td>
        )
      })}
    </tr>
  )
}

function CategoryCellButton({
  value,
  currency,
  showCurrencySymbol,
  drillable,
  isSelected,
  onClick,
}: {
  value: number
  currency: string
  showCurrencySymbol: boolean
  drillable: boolean
  isSelected: boolean
  onClick: () => void
}) {
  const formatted = formatCompactNumber(value)

  return (
    <button
      type="button"
      onClick={onClick}
      disabled={!drillable}
      className={cn(
        'flex min-h-7 w-full flex-col items-end justify-center rounded-md px-2 py-1 text-right text-sm tabular-nums transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900/15',
        formatted ? 'text-zinc-700' : 'text-zinc-300',
        drillable && 'cursor-pointer hover:bg-zinc-100/80 active:bg-zinc-200/70',
        !drillable && 'cursor-default',
        isSelected &&
          'bg-[#504B04] text-white hover:bg-[#504B04] active:bg-[#504B04] focus-visible:ring-[#504B04]/25'
      )}
    >
      <AccountingAmount value={value} currency={currency} showSymbol={showCurrencySymbol} />
    </button>
  )
}
