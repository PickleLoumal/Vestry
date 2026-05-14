import NumberFlow, { type Format, NumberFlowGroup } from '@number-flow/react'
import { useEffect, useMemo, useState } from 'react'
import { cn } from '../../lib/utils'
import { DatePicker } from '../ui/DatePicker'
import { Tabs, TabsList, TabsTrigger } from '../ui/tabs'
import { type MonthCursor, type Period, PeriodSelector } from './PeriodSelector'
import { TransactionCard } from './TransactionCard'
import { useTransactionSummary, useTransactionsList } from './api'
import type { TransactionResponse } from './types'
import { resolveBusinessTagOptions, useTransactionBusinessTags } from './useTransactionBusinessTags'

type MetricKind = 'expense' | 'income' | 'balance'

interface TransactionListProps {
  onEdit?: (transaction: TransactionResponse) => void
  activeTag?: string
  onTagChange?: (tag: string) => void
  className?: string
}

interface GroupedTransactions {
  date: string
  displayDate: string
  day: string
  month: string
  weekday: string
  transactions: TransactionResponse[]
  totalExpense: number
  totalIncome: number
}

/**
 * Format a Date object to YYYY-MM-DD string in LOCAL timezone.
 * Avoids UTC conversion issues with toISOString().
 */
function formatLocalDate(date: Date): string {
  const year = date.getFullYear()
  const month = (date.getMonth() + 1).toString().padStart(2, '0')
  const day = date.getDate().toString().padStart(2, '0')
  return `${year}-${month}-${day}`
}

function getPeriodDates(
  period: Period,
  monthCursor: MonthCursor
): { start: string; end: string } | null {
  const now = new Date()

  switch (period) {
    case 'month': {
      const { year, monthIndex } = monthCursor
      const start = formatLocalDate(new Date(year, monthIndex, 1))
      const end = formatLocalDate(new Date(year, monthIndex + 1, 0))
      return { start, end }
    }
    case 'this_year': {
      const start = formatLocalDate(new Date(now.getFullYear(), 0, 1))
      const end = formatLocalDate(new Date(now.getFullYear(), 12, 0))
      return { start, end }
    }
    case 'all':
      return null
    case 'custom':
      return null // Handled by state
    default:
      return null
  }
}

function summaryMoneyFormat(currency: string, signDisplay?: Format['signDisplay']): Format {
  return {
    style: 'currency',
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
    ...(signDisplay ? { signDisplay } : {}),
  }
}

const DELTA_PCT_FORMAT: Format = {
  style: 'percent',
  maximumFractionDigits: 1,
  minimumFractionDigits: 0,
  signDisplay: 'never',
}

const DELTA_TONE = {
  up: 'text-emerald-600',
  down: 'text-red-600',
  neutral: 'text-zinc-400',
} as const

function parseLocalYmd(ymd: string): Date {
  const [y, m, d] = ymd.split('-').map((x) => Number.parseInt(x, 10))
  return new Date(y, m - 1, d)
}

function addCalendarDays(d: Date, days: number): Date {
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate())
  x.setDate(x.getDate() + days)
  return x
}

/** Prior window for period-over-period / range-over-range comparison. */
function getComparisonSummaryParams(
  period: Period,
  startDate: string | undefined,
  endDate: string | undefined,
  monthCursor: MonthCursor
): { startDate: string; endDate: string } | null {
  if (period === 'all') return null
  const now = new Date()
  if (period === 'month') {
    const { year, monthIndex } = monthCursor
    const ps = new Date(year, monthIndex - 1, 1)
    const pe = new Date(year, monthIndex, 0)
    return { startDate: formatLocalDate(ps), endDate: formatLocalDate(pe) }
  }
  if (period === 'this_year') {
    const y = now.getFullYear() - 1
    return {
      startDate: formatLocalDate(new Date(y, 0, 1)),
      endDate: formatLocalDate(new Date(y, 11, 31)),
    }
  }
  if (period === 'custom' && startDate && endDate) {
    const s = parseLocalYmd(startDate)
    const e = parseLocalYmd(endDate)
    const msPerDay = 24 * 60 * 60 * 1000
    const daySpan = Math.round((e.getTime() - s.getTime()) / msPerDay) + 1
    const prevEnd = addCalendarDays(s, -1)
    const prevStart = addCalendarDays(prevEnd, -(daySpan - 1))
    return {
      startDate: formatLocalDate(prevStart),
      endDate: formatLocalDate(prevEnd),
    }
  }
  return null
}

function relChangeRatio(current: number, prior: number): number | null {
  if (prior === 0) {
    if (current === 0) return 0
    return null
  }
  return (current - prior) / prior
}

function metricDeltaUi(
  kind: MetricKind,
  current: number,
  prior: number
):
  | { mode: 'dash' }
  | { mode: 'flow'; sign: '+' | '-' | null; absRatio: number; tone: keyof typeof DELTA_TONE } {
  const r = relChangeRatio(current, prior)
  if (r === null) return { mode: 'dash' }
  if (Math.abs(r) < 1e-12) {
    return { mode: 'flow', sign: null, absRatio: 0, tone: 'neutral' }
  }
  const up = r > 0
  const sign = up ? ('+' as const) : ('-' as const)
  const absRatio = Math.abs(r)
  if (kind === 'expense') {
    return { mode: 'flow', sign, absRatio, tone: up ? 'down' : 'up' }
  }
  return { mode: 'flow', sign, absRatio, tone: up ? 'up' : 'down' }
}

function SummaryRowWithDelta({
  label,
  kind,
  current,
  prior,
  valueFormat,
  mainClassName,
  summarySkeleton,
  showComparison,
  priorLoading,
  showDelta = true,
}: {
  label: string
  kind: MetricKind
  current: number
  prior: number
  valueFormat: Format
  mainClassName: string
  summarySkeleton: boolean
  showComparison: boolean
  priorLoading: boolean
  showDelta?: boolean
}) {
  const delta = showDelta ? metricDeltaUi(kind, current, prior) : null

  const main = (
    <div
      className={cn(
        'text-2xl font-light',
        mainClassName,
        summarySkeleton && 'animate-pulse text-zinc-300'
      )}
    >
      <NumberFlow
        value={current}
        locales="en-HK"
        format={valueFormat}
        animated={!summarySkeleton}
        className="tabular-nums"
      />
    </div>
  )

  return (
    <div className="space-y-1">
      <div className="text-[11px] font-medium text-zinc-500">{label}</div>
      {showDelta ? (
        <NumberFlowGroup>
          <div className="flex flex-col items-start gap-0.5">
            {main}
            {showComparison && delta != null && (
              <div className="flex items-baseline gap-1 text-sm font-light">
                {priorLoading ? (
                  <span className="tabular-nums text-zinc-400">…</span>
                ) : delta.mode === 'dash' ? (
                  <span className="tabular-nums text-zinc-400">—</span>
                ) : (
                  <>
                    {delta.sign != null && (
                      <span className={cn('tabular-nums', DELTA_TONE[delta.tone])}>
                        {delta.sign}
                      </span>
                    )}
                    <NumberFlow
                      value={delta.absRatio}
                      locales="en-HK"
                      format={DELTA_PCT_FORMAT}
                      animated={!summarySkeleton}
                      className={cn('tabular-nums', DELTA_TONE[delta.tone])}
                    />
                  </>
                )}
              </div>
            )}
          </div>
        </NumberFlowGroup>
      ) : (
        main
      )}
    </div>
  )
}

/** Matches backend `vestry.ledger.tag_query.TAG_QUERY_UNTAGGED`. */
export const TAG_FILTER_UNTAGGED = '__untagged__' as const

const STATIC_TAG_VIEW_PREFIX = [{ value: 'all', label: 'All' }] as const
const STATIC_TAG_VIEW_SUFFIX = [{ value: TAG_FILTER_UNTAGGED, label: '未分类' }] as const

function buildTagViewOptions(businessTags: string[]): { value: string; label: string }[] {
  return [
    ...STATIC_TAG_VIEW_PREFIX,
    ...businessTags.map((tag) => ({ value: tag, label: tag })),
    ...STATIC_TAG_VIEW_SUFFIX,
  ]
}

export function TransactionList({
  onEdit,
  activeTag,
  onTagChange,
  className,
}: TransactionListProps) {
  const [internalTag, setInternalTag] = useState<string>('all')
  const [period, setPeriod] = useState<Period>('month')
  const [monthCursor, setMonthCursor] = useState<MonthCursor>(() => {
    const n = new Date()
    return { year: n.getFullYear(), monthIndex: n.getMonth() }
  })
  const [page, setPage] = useState(1)
  const [customStartDate, setCustomStartDate] = useState('')
  const [customEndDate, setCustomEndDate] = useState('')

  const isControlled = activeTag !== undefined && onTagChange !== undefined
  const selectedTag = isControlled ? activeTag : internalTag
  const setSelectedTag = isControlled ? onTagChange : setInternalTag

  const { data: businessTagsData } = useTransactionBusinessTags()
  const tagViewOptions = useMemo(
    () => buildTagViewOptions(resolveBusinessTagOptions(businessTagsData)),
    [businessTagsData]
  )

  // Calculate dates based on period
  const periodDates = useMemo(
    () => getPeriodDates(period, monthCursor),
    [period, monthCursor.year, monthCursor.monthIndex]
  )

  const startDate = period === 'custom' ? customStartDate : periodDates?.start
  const endDate = period === 'custom' ? customEndDate : periodDates?.end

  // Monthly periods don't need pagination - fetch all (up to 500)
  // Longer periods use smaller limit with pagination
  const isMonthlyPeriod = period === 'month'
  const limit = isMonthlyPeriod ? 500 : 100

  // Fetch transaction list for display
  const { data, isPending, isError, error, refetch } = useTransactionsList({
    page,
    limit,
    startDate: startDate || undefined,
    endDate: endDate || undefined,
    tag: selectedTag,
  })
  const showListSkeleton = isPending && data === undefined

  const summaryParams = {
    startDate: startDate || undefined,
    endDate: endDate || undefined,
    tag: selectedTag,
  }

  const { data: summaryData, isPending: summaryPending } = useTransactionSummary(summaryParams)
  const summarySkeleton = summaryPending && summaryData === undefined

  const comparisonSummaryParams = useMemo(
    () => getComparisonSummaryParams(period, startDate, endDate, monthCursor),
    [period, startDate, endDate, monthCursor.year, monthCursor.monthIndex]
  )
  const showComparison = comparisonSummaryParams !== null

  const { data: priorSummaryData, isPending: priorSummaryPending } = useTransactionSummary({
    ...(comparisonSummaryParams ?? {}),
    tag: selectedTag,
    enabled: showComparison,
  })
  const priorLoading = showComparison && priorSummaryPending && priorSummaryData === undefined
  const priorExpense = priorSummaryData?.expense ?? 0
  const priorIncome = priorSummaryData?.income ?? 0
  const priorBalance = priorSummaryData?.balance ?? 0

  // Reset page when period / month / tag changes
  useEffect(() => {
    setPage(1)
  }, [period, selectedTag, monthCursor.year, monthCursor.monthIndex])

  const summary = summaryData ?? { income: 0, expense: 0, balance: 0, entries: 0 }
  const summaryCurrency =
    summaryData?.currency ??
    priorSummaryData?.currency ??
    data?.transactions?.[0]?.reporting_currency ??
    'HKD'
  const summaryValueFormat = summaryMoneyFormat(summaryCurrency)
  const balanceSummaryFormat = summaryMoneyFormat(summaryCurrency, 'always')
  const entryCount = summaryData?.entries ?? data?.total ?? 0

  // Group transactions by date
  const groupedTransactions = useMemo<GroupedTransactions[]>(() => {
    if (!data?.transactions) return []

    const groups = new Map<string, TransactionResponse[]>()

    for (const tx of data.transactions) {
      const dateKey = tx.date
      if (!groups.has(dateKey)) {
        groups.set(dateKey, [])
      }
      groups.get(dateKey)!.push(tx)
    }

    // Sort by date descending
    const sortedDates = Array.from(groups.keys()).sort((a, b) => b.localeCompare(a))

    return sortedDates.map((date) => {
      const txs = groups.get(date)!
      const totalExpense = txs
        .filter((tx) => tx.type === 'expense')
        .reduce((sum, tx) => sum + (tx.amount_base ?? tx.amount), 0)
      const totalIncome = txs
        .filter((tx) => tx.type === 'income')
        .reduce((sum, tx) => sum + (tx.amount_base ?? tx.amount), 0)

      const dateObj = new Date(date)
      const displayDate = dateObj.toLocaleDateString('en-US', {
        month: 'long',
        day: 'numeric',
        weekday: 'long',
      })

      const day = dateObj.getDate().toString().padStart(2, '0')
      const month = dateObj.toLocaleDateString('en-US', { month: 'short' }).toUpperCase()
      const weekday = dateObj.toLocaleDateString('en-US', { weekday: 'short' }).toUpperCase()

      return {
        date,
        displayDate,
        day,
        month,
        weekday,
        transactions: txs,
        totalExpense,
        totalIncome,
      }
    })
  }, [data?.transactions])

  const totalPages = data ? Math.ceil(data.total / limit) : 1
  const hasMore = page < totalPages

  return (
    <div className={cn('h-full flex flex-col relative font-sans', className)}>
      {/* Background Noise Texture */}
      <div className="absolute inset-0 bg-noise opacity-30 pointer-events-none mix-blend-multiply" />

      {/* Header & Period Selector */}
      <div className="mb-16 relative z-10 space-y-12">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <Tabs
            value={selectedTag}
            onValueChange={setSelectedTag}
            className="flex w-full min-w-0 flex-col gap-0"
          >
            <TabsList className="h-auto w-full min-w-0 flex-wrap justify-start gap-x-6 gap-y-2 rounded-none bg-transparent p-0 text-muted-foreground sm:w-auto">
              {tagViewOptions.map((option) => (
                <TabsTrigger
                  key={option.value}
                  value={option.value}
                  className={cn(
                    'relative rounded-none border-0 bg-transparent px-0 pb-2 text-[11px] font-medium text-zinc-400 shadow-none ring-offset-background',
                    'hover:text-zinc-600 focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-offset-2',
                    'data-[state=active]:bg-transparent data-[state=active]:font-medium data-[state=active]:text-zinc-900 data-[state=active]:shadow-none'
                  )}
                >
                  {option.label}
                  <span
                    className={cn(
                      'pointer-events-none absolute bottom-0 left-0 h-px w-full origin-left bg-zinc-900 transition-transform duration-300',
                      selectedTag === option.value ? 'scale-x-100' : 'scale-x-0'
                    )}
                  />
                </TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
          <PeriodSelector
            value={period}
            onChange={setPeriod}
            monthCursor={monthCursor}
            onMonthCursorChange={setMonthCursor}
          />
        </div>

        {/* Custom Date Pickers (Only visible when 'custom' is selected) */}
        {period === 'custom' && (
          <div className="flex gap-12 border-b border-zinc-100 pb-8">
            <div className="w-32 group">
              <DatePicker
                label="From"
                value={customStartDate}
                onChange={(val) => {
                  setCustomStartDate(val)
                  setPage(1)
                }}
                className="bg-transparent border-none p-0 text-zinc-400 group-hover:text-zinc-900 transition-colors text-xs font-mono cursor-pointer"
              />
            </div>
            <div className="w-32 group">
              <DatePicker
                label="To"
                value={customEndDate}
                onChange={(val) => {
                  setCustomEndDate(val)
                  setPage(1)
                }}
                className="bg-transparent border-none p-0 text-zinc-400 group-hover:text-zinc-900 transition-colors text-xs font-mono cursor-pointer"
              />
            </div>
          </div>
        )}

        <div className="grid grid-cols-2 gap-8 border-y border-zinc-100/50 py-8 lg:grid-cols-4">
          <SummaryRowWithDelta
            label="Expense"
            kind="expense"
            current={summary.expense}
            prior={priorExpense}
            valueFormat={summaryValueFormat}
            mainClassName="text-zinc-900"
            summarySkeleton={summarySkeleton}
            showComparison={showComparison}
            priorLoading={priorLoading}
          />
          <SummaryRowWithDelta
            label="Income"
            kind="income"
            current={summary.income}
            prior={priorIncome}
            valueFormat={summaryValueFormat}
            mainClassName="text-emerald-600"
            summarySkeleton={summarySkeleton}
            showComparison={showComparison}
            priorLoading={priorLoading}
          />
          <SummaryRowWithDelta
            label="Balance"
            kind="balance"
            current={summary.balance}
            prior={priorBalance}
            valueFormat={balanceSummaryFormat}
            mainClassName={
              summarySkeleton ? '' : summary.balance >= 0 ? 'text-zinc-900' : 'text-red-600'
            }
            summarySkeleton={summarySkeleton}
            showComparison={showComparison}
            priorLoading={priorLoading}
            showDelta={false}
          />
          <div className="space-y-1">
            <div className="text-[11px] font-medium text-zinc-500">Entries</div>
            <div
              className={cn(
                'text-2xl font-light text-zinc-900',
                summarySkeleton && 'animate-pulse text-zinc-300'
              )}
            >
              <NumberFlow
                value={entryCount}
                locales="en-HK"
                format={{ maximumFractionDigits: 0, minimumFractionDigits: 0 }}
                animated={!summarySkeleton}
                className="tabular-nums"
              />
            </div>
          </div>
        </div>
      </div>

      {/* Content Area */}
      <div className="flex-1 relative z-10">
        {/* Loading */}
        {showListSkeleton && (
          <div className="py-32 text-center">
            <div className="text-[11px] font-medium text-zinc-400 animate-pulse">
              Loading journal...
            </div>
          </div>
        )}

        {/* Error */}
        {isError && (
          <div className="py-32 text-center">
            <p className="text-red-500 text-sm font-light mb-4">
              {error?.message || 'Unable to load transactions'}
            </p>
            <button
              onClick={() => refetch()}
              className="text-[11px] font-medium text-zinc-700 border-b border-zinc-900 pb-px hover:opacity-50 transition-opacity"
            >
              Retry
            </button>
          </div>
        )}

        {/* Empty */}
        {!showListSkeleton && !isError && groupedTransactions.length === 0 && (
          <div className="py-32 text-center">
            <p className="text-3xl font-light text-zinc-200 tracking-tight">No Entries</p>
          </div>
        )}

        {/* List */}
        {!showListSkeleton && !isError && groupedTransactions.length > 0 && (
          <div className="space-y-24">
            {groupedTransactions.map((group) => (
              <div
                key={group.date}
                className="grid grid-cols-1 lg:grid-cols-12 gap-8 lg:gap-16 group/date"
              >
                {/* Date Column - Sticky (top-[72px] = nav height 54px + padding 18px) */}
                <div className="lg:col-span-3 relative">
                  <div className="sticky top-[72px] flex flex-col items-start pt-2">
                    <div className="text-5xl font-light tracking-tighter text-zinc-900 mb-1">
                      {group.day}
                    </div>
                    <div className="flex items-center gap-3 text-[11px] font-mono tracking-tight text-zinc-400">
                      <span>{group.month}</span>
                      <span className="w-1 h-1 rounded-full bg-zinc-200" />
                      <span>{group.weekday}</span>
                    </div>

                    {/* Daily Summary */}
                    <div className="mt-6 space-y-1 text-[10px] font-mono text-zinc-300 opacity-0 group-hover/date:opacity-100 transition-opacity duration-500">
                      {group.totalIncome > 0 && (
                        <div className="flex justify-between w-full gap-4">
                          <span>IN</span>
                          <span className="text-emerald-600/60">
                            +
                            {group.totalIncome.toLocaleString('en-HK', {
                              minimumFractionDigits: 2,
                              maximumFractionDigits: 2,
                            })}
                          </span>
                        </div>
                      )}
                      {group.totalExpense > 0 && (
                        <div className="flex justify-between w-full gap-4">
                          <span>OUT</span>
                          <span>
                            -
                            {group.totalExpense.toLocaleString('en-HK', {
                              minimumFractionDigits: 2,
                              maximumFractionDigits: 2,
                            })}
                          </span>
                        </div>
                      )}
                    </div>
                  </div>
                </div>

                {/* Transactions Column */}
                <div className="lg:col-span-9 space-y-1 relative border-l border-zinc-100/50 pl-8 lg:pl-16 -ml-8 lg:-ml-16">
                  {/* Timeline Line Overlay - Optional visual guide */}
                  <div className="absolute left-0 top-0 bottom-0 w-px bg-gradient-to-b from-transparent via-zinc-100 to-transparent hidden" />

                  {group.transactions.map((tx) => (
                    <div key={tx.id} className="relative">
                      <TransactionCard transaction={tx} onEdit={onEdit} />
                    </div>
                  ))}
                </div>
              </div>
            ))}

            {/* Pagination - Only for longer periods (not monthly views) */}
            {data &&
              data.total > limit &&
              (period === 'this_year' || period === 'all' || period === 'custom') && (
                <div className="pt-32 pb-12 flex items-center justify-between border-t border-zinc-100 mt-32">
                  <span className="text-[11px] font-mono tracking-tight text-zinc-400">
                    Page {page} of {totalPages}
                  </span>
                  <div className="flex gap-12 text-[11px] font-medium text-zinc-500">
                    <button
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                      disabled={page === 1}
                      className="hover:text-zinc-900 disabled:opacity-20 disabled:cursor-not-allowed transition-colors"
                    >
                      Previous
                    </button>
                    <button
                      onClick={() => setPage((p) => p + 1)}
                      disabled={!hasMore}
                      className="hover:text-zinc-900 disabled:opacity-20 disabled:cursor-not-allowed transition-colors"
                    >
                      Next
                    </button>
                  </div>
                </div>
              )}
          </div>
        )}
      </div>
    </div>
  )
}
