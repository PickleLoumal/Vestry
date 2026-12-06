import { TransactionCard } from '@/components/transactions/TransactionCard'
import { useTransactionsList } from '@/components/transactions/api'
import type { TransactionResponse } from '@/components/transactions/types'
import { Sheet, SheetContent, SheetTitle } from '@/components/ui/sheet'
import { Skeleton } from '@/components/ui/skeleton'
import { useCategories } from '@/features/categories/hooks'
import { formatCurrency } from '@/lib/utils'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { ArrowRight } from '@/components/icons/AppIcons'
import { useLayoutEffect, useMemo, useRef } from 'react'
import { useNavigate } from 'react-router'
import type { SelectedMatrixCell } from './CategoryMatrixTable'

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

/** Inclusive month range [first day, last day] as ISO YYYY-MM-DD for a "YYYY-MM" period. */
function monthRange(period: string): { start: string; end: string; label: string } {
  const [yearStr, monthStr] = period.split('-')
  const year = Number(yearStr)
  const month = Number(monthStr)
  const start = `${yearStr}-${monthStr}-01`
  const lastDay = new Date(year, month, 0).getDate()
  const end = `${yearStr}-${monthStr}-${String(lastDay).padStart(2, '0')}`
  const label = `${MONTHS_ABBR[month - 1] ?? monthStr} ${year}`
  return { start, end, label }
}

export interface CategoryMatrixDrilldownProps {
  selected: SelectedMatrixCell | null
  reportingCurrency: string
  onClose: () => void
}

function DrilldownBody({
  selected,
  range,
  reportingCurrency,
}: {
  selected: SelectedMatrixCell
  range: { start: string; end: string; label: string }
  reportingCurrency: string
}) {
  const navigate = useNavigate()
  const { data, isLoading, isError } = useTransactionsList({
    categoryId: selected.categoryId,
    rootCategoryId: selected.rootCategoryId,
    includeDescendants: true,
    startDate: range.start,
    endDate: range.end,
    limit: 100,
    enabled: true,
  })
  const transactions = data?.transactions ?? []
  const showPath = selected.categoryPath && selected.categoryPath !== selected.categoryName
  const total = transactions.reduce((acc, tx) => acc + (tx.amount_base ?? 0), 0)
  const totalCurrency = reportingCurrency
  const hasTransactions = transactions.length > 0

  return (
    <>
      <div className="shrink-0 border-b border-border-soft px-5 py-4 pr-12">
        <SheetTitle className="truncate">{selected.categoryName}</SheetTitle>
        <p className="mt-1 text-[11px] tabular-nums text-subtle">
          {range.label}
          {showPath ? <span className="ml-2 truncate">· {selected.categoryPath}</span> : null}
        </p>
        {hasTransactions ? (
          <div className="mt-3 flex items-baseline justify-between gap-3">
            <span className="text-[11px] tabular-nums text-subtle">
              {transactions.length} {transactions.length === 1 ? 'transaction' : 'transactions'}
            </span>
            <span className="text-sm font-light tabular-nums tracking-tight text-foreground">
              {formatCurrency(total, totalCurrency, currencyMoneyOptions(totalCurrency))}
            </span>
          </div>
        ) : null}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-1">
        <DrilldownList
          isError={isError}
          isLoading={isLoading}
          rangeLabel={range.label}
          transactions={transactions}
        />
      </div>
      <div className="shrink-0 border-t border-border-soft p-3">
        <button
          type="button"
          onClick={() => navigate('/transactions')}
          className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-muted/70 px-3 py-2 text-sm font-medium text-strong transition-colors hover:bg-surface-pressed/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-foreground/15 active:translate-y-px"
        >
          Go to transactions
          <ArrowRight className="size-4" aria-hidden />
        </button>
      </div>
    </>
  )
}

function DrilldownList({
  isError,
  isLoading,
  rangeLabel,
  transactions,
}: {
  isError: boolean
  isLoading: boolean
  rangeLabel: string
  transactions: TransactionResponse[]
}) {
  const { data: categoriesData } = useCategories()
  const categoriesById = useMemo(
    () => new Map((categoriesData?.items ?? []).map((category) => [category.id, category])),
    [categoriesData?.items]
  )
  if (isError) {
    return (
      <div className="py-10 text-center text-sm text-muted-foreground">Could not load transactions.</div>
    )
  }
  if (isLoading) {
    return (
      <div className="space-y-3 py-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <Skeleton
            // biome-ignore lint/suspicious/noArrayIndexKey: static skeleton rows
            key={i}
            className="h-12 w-full rounded-md bg-muted"
          />
        ))}
      </div>
    )
  }
  if (transactions.length === 0) {
    return (
      <div className="py-10 text-center text-sm text-muted-foreground">
        No transactions for this category in {rangeLabel}.
      </div>
    )
  }
  return (
    <div>
      {transactions.map((tx) => (
        <TransactionCard
          key={tx.id}
          transaction={tx}
          category={tx.category_id ? categoriesById.get(tx.category_id) : undefined}
        />
      ))}
    </div>
  )
}

export function CategoryMatrixDrilldown({
  selected,
  reportingCurrency,
  onClose,
}: CategoryMatrixDrilldownProps) {
  const lastSelection = useRef(selected)
  useLayoutEffect(() => {
    if (selected) lastSelection.current = selected
  }, [selected])
  const displayed = selected ?? lastSelection.current

  return (
    <Sheet
      open={selected !== null}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <SheetContent className="p-0">
        {displayed ? (
          <DrilldownBody selected={displayed} range={monthRange(displayed.period)} reportingCurrency={reportingCurrency} />
        ) : null}
      </SheetContent>
    </Sheet>
  )
}
