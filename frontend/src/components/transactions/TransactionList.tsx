import { useListAccountsAccountsGet } from '@/shared/api/generated/endpoints/accounts/accounts'
import type { AccountResponse } from '@/shared/api/generated/model'
import {
  ArrowDown01Icon,
} from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'
import NumberFlow, { type Format, NumberFlowGroup } from '@number-flow/react'
import { useEffect, useMemo, useState } from 'react'
import { cn } from '../../lib/utils'
import { MoneyParts } from '../common/MoneyParts'
import { StatementTimeline } from '../timeline/StatementTimeline'
import { Popover, PopoverTrigger } from '../ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuOption,
} from '../ui/vestry-selection-menu'
import { type Period, PeriodSelector } from './PeriodSelector'
import { TransactionCard } from './TransactionCard'
import { TransactionDateRangeDialog } from './TransactionDateRangeDialog'
import { useTransactionSummary, useTransactionsList } from './api'
import type { TransactionResponse } from './types'
import { resolveBusinessTagOptions, useTransactionBusinessTags } from './useTransactionBusinessTags'

type MetricKind = 'expense' | 'income' | 'balance'

interface TransactionListProps {
  onEdit?: (transaction: TransactionResponse) => void
  activeTag?: string
  onTagChange?: (tag: string) => void
  categoryId?: string | null
  className?: string
}

interface GroupedTransactions {
  date: string
  /** "June 9" — statement-timeline date voice. */
  dateLabel: string
  /** "Monday" */
  weekday: string
  isToday: boolean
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

function subtractCalendarMonths(date: Date, months: number): Date {
  const target = new Date(date.getFullYear(), date.getMonth() - months, 1)
  const lastDay = new Date(target.getFullYear(), target.getMonth() + 1, 0).getDate()
  target.setDate(Math.min(date.getDate(), lastDay))
  return target
}

function subtractCalendarYears(date: Date, years: number): Date {
  const target = new Date(date.getFullYear() - years, date.getMonth(), 1)
  const lastDay = new Date(target.getFullYear(), target.getMonth() + 1, 0).getDate()
  target.setDate(Math.min(date.getDate(), lastDay))
  return target
}

function getPeriodDates(period: Period): { start: string; end: string } | null {
  const now = new Date()
  const end = formatLocalDate(now)

  switch (period) {
    case '1d':
      return { start: end, end }
    case '5d':
      return { start: formatLocalDate(addCalendarDays(now, -4)), end }
    case '1m':
      return { start: formatLocalDate(subtractCalendarMonths(now, 1)), end }
    case '6m':
      return { start: formatLocalDate(subtractCalendarMonths(now, 6)), end }
    case 'ytd':
      return { start: formatLocalDate(new Date(now.getFullYear(), 0, 1)), end }
    case '1y':
      return { start: formatLocalDate(subtractCalendarYears(now, 1)), end }
    case '5y':
      return { start: formatLocalDate(subtractCalendarYears(now, 5)), end }
    case 'max':
      return null
    case 'custom':
      return null // Handled by state
    default:
      return null
  }
}

const DELTA_PCT_FORMAT: Format = {
  style: 'percent',
  maximumFractionDigits: 1,
  minimumFractionDigits: 0,
  signDisplay: 'never',
}

const TRANSACTION_MONEY_OPTIONS = {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
} as const

const DELTA_TONE = {
  up: 'text-emerald-600',
  down: 'text-rose-600',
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
  endDate: string | undefined
): { startDate: string; endDate: string } | null {
  if (period === 'max' || !startDate || !endDate) return null
  const start = parseLocalYmd(startDate)
  const end = parseLocalYmd(endDate)
  const msPerDay = 24 * 60 * 60 * 1000
  const daySpan = Math.round((end.getTime() - start.getTime()) / msPerDay) + 1
  const previousEnd = addCalendarDays(start, -1)
  const previousStart = addCalendarDays(previousEnd, -(daySpan - 1))
  return {
    startDate: formatLocalDate(previousStart),
    endDate: formatLocalDate(previousEnd),
  }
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

/**
 * Overview-KPI metric: quiet overline label, semibold tabular number,
 * trend delta in small emerald/rose type underneath.
 */
function SummaryRowWithDelta({
  label,
  kind,
  current,
  prior,
  currency,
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
  currency: string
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
        'text-2xl font-light leading-none tracking-tight',
        mainClassName,
        summarySkeleton && 'animate-pulse text-zinc-300'
      )}
    >
      <MoneyParts
        amount={current}
        currency={currency}
        options={TRANSACTION_MONEY_OPTIONS}
        sign={kind === 'balance' ? (current < 0 ? '−' : '+') : ''}
      />
    </div>
  )

  return (
    <div className="flex flex-col gap-1.5">
      <div className="text-[11px] font-medium text-zinc-400">{label}</div>
      {showDelta ? (
        <NumberFlowGroup>
          <div className="flex flex-col items-start gap-1">
            {main}
            {showComparison && delta != null && (
              <div className="flex items-baseline gap-0.5 text-[11px]">
                {priorLoading ? (
                  <span className="tabular-nums text-zinc-400">{'\u2026'}</span>
                ) : delta.mode === 'dash' ? (
                  <span
                    aria-label="No comparison"
                    className="inline-block h-px w-2 self-center bg-zinc-300"
                  />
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
                    <span className="ml-1 text-zinc-400">vs prior</span>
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

function extractAccounts(payload: unknown): AccountResponse[] {
  if (!payload || typeof payload !== 'object' || !('data' in payload)) return []
  const data = (payload as { data?: unknown }).data
  return Array.isArray(data) ? (data as AccountResponse[]) : []
}

export function TransactionList({
  onEdit,
  activeTag,
  onTagChange,
  categoryId = null,
  className,
}: TransactionListProps) {
  const [internalTag, setInternalTag] = useState<string>('all')
  const [period, setPeriod] = useState<Period>('1m')
  const [page, setPage] = useState(1)
  const [customStartDate, setCustomStartDate] = useState('')
  const [customEndDate, setCustomEndDate] = useState('')
  const [customPickerOpen, setCustomPickerOpen] = useState(false)
  const [tagPickerOpen, setTagPickerOpen] = useState(false)

  const isControlled = activeTag !== undefined && onTagChange !== undefined
  const selectedTag = isControlled ? activeTag : internalTag
  const setSelectedTag = isControlled ? onTagChange : setInternalTag

  const { data: businessTagsData } = useTransactionBusinessTags()
  const { data: accountsResponse } = useListAccountsAccountsGet()
  const tagViewOptions = useMemo(
    () => buildTagViewOptions(resolveBusinessTagOptions(businessTagsData)),
    [businessTagsData]
  )
  const selectedTagLabel =
    tagViewOptions.find((option) => option.value === selectedTag)?.label ?? 'All'
  const accountsById = useMemo(
    () => new Map(extractAccounts(accountsResponse).map((account) => [account.id, account])),
    [accountsResponse]
  )

  // Calculate dates based on period
  const periodDates = useMemo(() => getPeriodDates(period), [period])

  const startDate = period === 'custom' ? customStartDate : periodDates?.start
  const endDate = period === 'custom' ? customEndDate : periodDates?.end

  // Monthly periods don't need pagination - fetch all (up to 500)
  // Longer periods use smaller limit with pagination
  const isShortPeriod = period === '1d' || period === '5d' || period === '1m'
  const limit = isShortPeriod ? 500 : 100

  // Fetch transaction list for display
  const { data, isPending, isError, error, refetch } = useTransactionsList({
    page,
    limit,
    startDate: startDate || undefined,
    endDate: endDate || undefined,
    tag: selectedTag,
    categoryId: categoryId || undefined,
  })
  const showListSkeleton = isPending && data === undefined

  const summaryParams = {
    startDate: startDate || undefined,
    endDate: endDate || undefined,
    tag: selectedTag,
    categoryId: categoryId || undefined,
  }

  const { data: summaryData, isPending: summaryPending } = useTransactionSummary(summaryParams)
  const summarySkeleton = summaryPending && summaryData === undefined

  const comparisonSummaryParams = useMemo(
    () => getComparisonSummaryParams(period, startDate, endDate),
    [period, startDate, endDate]
  )
  const showComparison = comparisonSummaryParams !== null

  const { data: priorSummaryData, isPending: priorSummaryPending } = useTransactionSummary({
    ...(comparisonSummaryParams ?? {}),
    tag: selectedTag,
    categoryId: categoryId || undefined,
    enabled: showComparison,
  })
  const priorLoading = showComparison && priorSummaryPending && priorSummaryData === undefined
  const priorExpense = priorSummaryData?.expense ?? 0
  const priorIncome = priorSummaryData?.income ?? 0
  const priorBalance = priorSummaryData?.balance ?? 0

  // Reset page when period / tag / category changes
  useEffect(() => {
    setPage(1)
  }, [period, selectedTag, categoryId])

  const summary = summaryData ?? { income: 0, expense: 0, balance: 0, entries: 0 }
  const summaryCurrency =
    summaryData?.currency ??
    priorSummaryData?.currency ??
    data?.transactions?.[0]?.reporting_currency ??
    'HKD'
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
    const todayKey = formatLocalDate(new Date())

    return sortedDates.map((date) => {
      const txs = groups.get(date)!
      const totalExpense = txs
        .filter((tx) => tx.type === 'expense')
        .reduce((sum, tx) => sum + (tx.amount_base ?? tx.amount), 0)
      const totalIncome = txs
        .filter((tx) => tx.type === 'income')
        .reduce((sum, tx) => sum + (tx.amount_base ?? tx.amount), 0)

      const dateObj = parseLocalYmd(date)

      return {
        date,
        dateLabel: dateObj.toLocaleDateString('en-US', { month: 'long', day: 'numeric' }),
        weekday: dateObj.toLocaleDateString('en-US', { weekday: 'long' }),
        isToday: date === todayKey,
        transactions: txs,
        totalExpense,
        totalIncome,
      }
    })
  }, [data?.transactions])

  const totalPages = data ? Math.ceil(data.total / limit) : 1
  const hasMore = page < totalPages

  return (
    <div className={cn('relative flex h-full flex-col font-sans', className)}>
      {/* Header — tag views, period control, KPI strip */}
      <div className="mb-10 flex flex-col gap-8">
        <div className="flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
          <PeriodSelector
            value={period}
            onChange={setPeriod}
            onCustomRequest={() => setCustomPickerOpen(true)}
          />
          <Popover open={tagPickerOpen} onOpenChange={setTagPickerOpen}>
            <PopoverTrigger asChild>
              <button
                type="button"
                aria-label={`Filter by business tag: ${selectedTagLabel}`}
                className="inline-flex h-8 w-full items-center justify-between gap-2 rounded-[8px] px-2 text-[12px] font-medium tracking-[-0.01em] text-zinc-700 transition-colors hover:bg-zinc-100/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 xl:w-auto xl:min-w-40"
              >
                <span className="truncate">{selectedTagLabel}</span>
                <HugeiconsIcon
                  icon={ArrowDown01Icon}
                  size={13}
                  strokeWidth={1.7}
                  className="shrink-0 text-zinc-400"
                  aria-hidden
                />
              </button>
            </PopoverTrigger>
            <VestrySelectionMenuContent align="end" className="w-[210px]">
              <VestrySelectionMenuLabel>Business tag</VestrySelectionMenuLabel>
              {tagViewOptions.map((option) => (
                <VestrySelectionMenuOption
                  key={option.value}
                  label={option.label}
                  selected={selectedTag === option.value}
                  onSelect={() => {
                    setSelectedTag(option.value)
                    setTagPickerOpen(false)
                  }}
                />
              ))}
            </VestrySelectionMenuContent>
          </Popover>
        </div>

        <TransactionDateRangeDialog
          open={customPickerOpen}
          onOpenChange={setCustomPickerOpen}
          startDate={customStartDate}
          endDate={customEndDate}
          onApply={(nextStartDate, nextEndDate) => {
            setCustomStartDate(nextStartDate)
            setCustomEndDate(nextEndDate)
            setPeriod('custom')
            setPage(1)
            setCustomPickerOpen(false)
          }}
        />

        <div className="grid grid-cols-2 gap-x-8 gap-y-6 border-y border-zinc-100 py-5 lg:grid-cols-4">
          <SummaryRowWithDelta
            label="Expense"
            kind="expense"
            current={summary.expense}
            prior={priorExpense}
            currency={summaryCurrency}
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
            currency={summaryCurrency}
            mainClassName="text-zinc-900"
            summarySkeleton={summarySkeleton}
            showComparison={showComparison}
            priorLoading={priorLoading}
          />
          <SummaryRowWithDelta
            label="Balance"
            kind="balance"
            current={summary.balance}
            prior={priorBalance}
            currency={summaryCurrency}
            mainClassName={
              summarySkeleton ? '' : summary.balance >= 0 ? 'text-zinc-900' : 'text-rose-600'
            }
            summarySkeleton={summarySkeleton}
            showComparison={showComparison}
            priorLoading={priorLoading}
            showDelta={false}
          />
          <div className="flex flex-col gap-1.5">
            <div className="text-[11px] font-medium text-zinc-400">Entries</div>
            <div
              className={cn(
                'text-2xl font-light leading-none tracking-tight text-zinc-900',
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
      <div className="relative flex-1">
        {/* Loading */}
        {showListSkeleton && (
          <div className="py-20 text-center text-[13px] text-zinc-400">
            <span className="animate-pulse">Loading journal{'\u2026'}</span>
          </div>
        )}

        {/* Error */}
        {isError && (
          <div className="flex flex-col items-center gap-3 py-20 text-center">
            <p className="text-[13px] text-zinc-500">
              {error?.message || 'Unable to load transactions'}
            </p>
            <button
              type="button"
              onClick={() => refetch()}
              className="border-b border-zinc-900 pb-px text-[12px] font-medium text-zinc-700 transition-colors hover:text-zinc-900"
            >
              Retry
            </button>
          </div>
        )}

        {/* Empty */}
        {!showListSkeleton && !isError && groupedTransactions.length === 0 && (
          <div className="py-20 text-center text-[13px] text-zinc-400">
            No activity in this period.
          </div>
        )}

        {/* List — statement-style day timeline: node, hairline rail, day header, rows */}
        {!showListSkeleton && !isError && groupedTransactions.length > 0 && (
          <>
            <StatementTimeline
              days={groupedTransactions.map((group) => ({
                key: group.date,
                dateLabel: group.dateLabel,
                weekday: group.weekday,
                isToday: group.isToday,
                count: group.transactions.length,
                summary: (
                  <div className="flex shrink-0 items-center gap-4 text-[12px] tabular-nums text-zinc-500">
                    {group.totalIncome > 0 ? (
                      <MoneyParts
                        amount={group.totalIncome}
                        currency={summaryCurrency}
                        options={TRANSACTION_MONEY_OPTIONS}
                        sign="+"
                      />
                    ) : null}
                    {group.totalExpense > 0 ? (
                      <MoneyParts
                        amount={group.totalExpense}
                        currency={summaryCurrency}
                        options={TRANSACTION_MONEY_OPTIONS}
                        sign="−"
                      />
                    ) : null}
                  </div>
                ),
                children: (
                  <div className="flex flex-col divide-y divide-zinc-100">
                    {group.transactions.map((tx) => (
                      <TransactionCard
                        key={tx.id}
                        transaction={tx}
                        accountsById={accountsById}
                        onEdit={onEdit}
                      />
                    ))}
                  </div>
                ),
              }))}
            />

            {/* Pagination - Only for longer periods */}
            {data && data.total > limit && !isShortPeriod && (
              <div className="mt-10 flex items-center justify-between border-t border-zinc-100 pt-5">
                <span className="text-[12px] tabular-nums text-zinc-400">
                  Page {page} of {totalPages}
                </span>
                <div className="flex gap-8 text-[12px] font-medium text-zinc-500">
                  <button
                    type="button"
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    disabled={page === 1}
                    className="transition-colors hover:text-zinc-900 disabled:cursor-not-allowed disabled:opacity-20"
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    onClick={() => setPage((p) => p + 1)}
                    disabled={!hasMore}
                    className="transition-colors hover:text-zinc-900 disabled:cursor-not-allowed disabled:opacity-20"
                  >
                    Next
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}
