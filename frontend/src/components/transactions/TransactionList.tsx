import { useState, useMemo, useEffect } from 'react'
import { DatePicker } from '../ui/DatePicker'
import { TransactionCard } from './TransactionCard'
import { PeriodSelector, type Period } from './PeriodSelector'
import { useTransactionsList, useQuantDeepscan } from './api'
import { useListLedgersLedgersGet } from '@/shared/api'
import { cn } from '../../lib/utils'
import type { TransactionResponse } from './types'

interface TransactionListProps {
  onEdit?: (transaction: TransactionResponse) => void
  activeLedgerId?: string
  onLedgerChange?: (ledgerId: string) => void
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

function getPeriodDates(period: Period): { start: string; end: string } | null {
  const now = new Date()
  const today = formatLocalDate(now)
  
  switch (period) {
    case 'this_month': {
      const start = formatLocalDate(new Date(now.getFullYear(), now.getMonth(), 1))
      return { start, end: today }
    }
    case 'last_month': {
      const start = formatLocalDate(new Date(now.getFullYear(), now.getMonth() - 1, 1))
      const end = formatLocalDate(new Date(now.getFullYear(), now.getMonth(), 0))
      return { start, end }
    }
    case 'this_year': {
      const start = formatLocalDate(new Date(now.getFullYear(), 0, 1))
      return { start, end: today }
    }
    case 'all':
      return null
    case 'custom':
      return null // Handled by state
    default:
      return null
  }
}

/**
 * Get the YYYY-MM periods covered by a date range
 */
function getPeriodRange(period: Period): string[] {
  const now = new Date()
  
  switch (period) {
    case 'this_month': {
      const year = now.getFullYear()
      const month = (now.getMonth() + 1).toString().padStart(2, '0')
      return [`${year}-${month}`]
    }
    case 'last_month': {
      const lastMonth = new Date(now.getFullYear(), now.getMonth() - 1, 1)
      const year = lastMonth.getFullYear()
      const month = (lastMonth.getMonth() + 1).toString().padStart(2, '0')
      return [`${year}-${month}`]
    }
    case 'this_year': {
      const year = now.getFullYear()
      const periods: string[] = []
      for (let m = 1; m <= now.getMonth() + 1; m++) {
        periods.push(`${year}-${m.toString().padStart(2, '0')}`)
      }
      return periods
    }
    case 'all':
      return [] // Empty means all periods
    case 'custom':
      return [] // Will be handled separately
    default:
      return []
  }
}

export function TransactionList({
  onEdit,
  activeLedgerId,
  onLedgerChange,
  className,
}: TransactionListProps) {
  const [internalLedgerId, setInternalLedgerId] = useState<string>('all')
  const [period, setPeriod] = useState<Period>('this_month')
  const [page, setPage] = useState(1)
  const [customStartDate, setCustomStartDate] = useState('')
  const [customEndDate, setCustomEndDate] = useState('')

  const isControlled = activeLedgerId !== undefined && onLedgerChange !== undefined
  const ledgerId = isControlled ? activeLedgerId : internalLedgerId
  const setLedgerId = isControlled
    ? (id: string) => onLedgerChange!(id)
    : setInternalLedgerId

  const { data: ledgersRes } = useListLedgersLedgersGet()
  const ledgers =
    ledgersRes && 'items' in ledgersRes && Array.isArray(ledgersRes.items)
      ? ledgersRes.items
      : []

  // Ledger id → name map for TransactionCard display
  const ledgerNameMap = useMemo(() => {
    const m = new Map<string, string>()
    for (const l of ledgers) {
      if (l.id && l.name) m.set(l.id, l.name)
    }
    return m
  }, [ledgers])

  // Calculate dates based on period
  const periodDates = useMemo(() => getPeriodDates(period), [period])
  
  const startDate = period === 'custom' ? customStartDate : periodDates?.start
  const endDate = period === 'custom' ? customEndDate : periodDates?.end

  // Monthly periods don't need pagination - fetch all (up to 500)
  // Longer periods use smaller limit with pagination
  const isMonthlyPeriod = period === 'this_month' || period === 'last_month'
  const limit = isMonthlyPeriod ? 500 : 100

  // Fetch transaction list for display
  const { data, isLoading, isError, error, refetch } = useTransactionsList({
    page,
    limit,
    startDate: startDate || undefined,
    endDate: endDate || undefined,
    ledgerId: activeLedgerId,
  })

  // Fetch Quant data for SSOT summary stats (scoped by ledger when selected)
  const { data: quantData, isLoading: quantLoading } = useQuantDeepscan(
    36,
    ledgerId === 'all' ? null : ledgerId
  )

  // Reset page when period changes
  // Reset page when period or ledger changes
  useEffect(() => {
    setPage(1)
  }, [period, ledgerId])

  // Summary Stats — SSOT from Quant only, no transaction-list fallback
  const summary = useMemo(() => {
    const defaultSummary = { income: 0, expense: 0, balance: 0 }
    const cashFlow = quantData?.metrics?.cash_flow
    if (!cashFlow || cashFlow.length === 0) return defaultSummary

    const targetPeriods = getPeriodRange(period)

    // Filter to target periods, or use all if no specific periods (e.g. "all")
    const entries =
      targetPeriods.length > 0
        ? cashFlow.filter((item) => targetPeriods.includes(item.period))
        : cashFlow

    const income = entries.reduce((sum, item) => sum + (item.income || 0), 0)
    const expense = entries.reduce((sum, item) => sum + (item.expense || 0), 0)
    return { income, expense, balance: income - expense }
  }, [quantData, period])

  // Entry count comes from the transaction list response (accurate for selected period)
  const entryCount = data?.total ?? 0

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
        .reduce((sum, tx) => sum + tx.amount, 0)
      const totalIncome = txs
        .filter((tx) => tx.type === 'income')
        .reduce((sum, tx) => sum + tx.amount, 0)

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
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div className="flex gap-6">
              <button
                type="button"
                onClick={() => setLedgerId('all')}
                className={cn(
                  "text-[11px] font-medium transition-all duration-300 relative pb-2",
                  (ledgerId ?? 'all') === 'all'
                    ? "text-zinc-900 font-medium"
                    : "text-zinc-400 hover:text-zinc-600"
                )}
              >
                All
                <span className={cn(
                  "absolute bottom-0 left-0 w-full h-px bg-zinc-900 transition-transform duration-300 origin-left",
                  (ledgerId ?? 'all') === 'all' ? "scale-x-100" : "scale-x-0"
                )} />
              </button>
              {ledgers.map((l) => (
                <button
                  key={l.id}
                  type="button"
                  onClick={() => setLedgerId(l.id)}
                  className={cn(
                    "text-[11px] font-medium transition-all duration-300 relative pb-2",
                    ledgerId === l.id
                      ? "text-zinc-900 font-medium"
                      : "text-zinc-400 hover:text-zinc-600"
                  )}
                >
                  {l.name}
                  <span className={cn(
                    "absolute bottom-0 left-0 w-full h-px bg-zinc-900 transition-transform duration-300 origin-left",
                    ledgerId === l.id ? "scale-x-100" : "scale-x-0"
                  )} />
                </button>
              ))}
          </div>
          <PeriodSelector value={period} onChange={setPeriod} />
        </div>

        {/* Custom Date Pickers (Only visible when 'custom' is selected) */}
        {period === 'custom' && (
          <div className="flex gap-12 border-b border-zinc-100 pb-8 animate-fade-in">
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

        {/* Summary Block - Data from Quant (SSOT) */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-8 py-8 border-y border-zinc-100/50 animate-slide-up" style={{ animationDelay: '0.1s' }}>
          <div className="space-y-1">
            <div className="text-[11px] font-medium text-zinc-500">Expense</div>
            <div className={cn(
              "text-2xl font-light text-zinc-900",
              quantLoading && "animate-pulse text-zinc-300"
            )}>
              HK${summary.expense.toLocaleString()}
            </div>
          </div>
          <div className="space-y-1">
            <div className="text-[11px] font-medium text-zinc-500">Income</div>
            <div className={cn(
              "text-2xl font-light text-emerald-600",
              quantLoading && "animate-pulse text-zinc-300"
            )}>
              HK${summary.income.toLocaleString()}
            </div>
          </div>
          <div className="space-y-1">
            <div className="text-[11px] font-medium text-zinc-500">Balance</div>
            <div className={cn(
              "text-2xl font-light",
              quantLoading && "animate-pulse text-zinc-300",
              !quantLoading && (summary.balance >= 0 ? "text-zinc-900" : "text-red-500")
            )}>
              {summary.balance >= 0 ? '+' : ''}HK${summary.balance.toLocaleString()}
            </div>
          </div>
          <div className="space-y-1">
            <div className="text-[11px] font-medium text-zinc-500">Entries</div>
            <div className={cn(
              "text-2xl font-light text-zinc-900 font-mono",
              isLoading && "animate-pulse text-zinc-300"
            )}>
              {entryCount}
            </div>
          </div>
        </div>
      </div>

      {/* Content Area */}
      <div className="flex-1 relative z-10">
        
        {/* Loading */}
        {isLoading && (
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
            <button onClick={() => refetch()} className="text-[11px] font-medium text-zinc-700 border-b border-zinc-900 pb-px hover:opacity-50 transition-opacity">
              Retry
            </button>
          </div>
        )}

        {/* Empty */}
        {!isLoading && !isError && groupedTransactions.length === 0 && (
          <div className="py-32 text-center">
            <p className="text-3xl font-light text-zinc-200 tracking-tight">No Entries</p>
          </div>
        )}

        {/* List */}
        {!isLoading && !isError && groupedTransactions.length > 0 && (
          <div className="space-y-24">
            {groupedTransactions.map((group, groupIndex) => (
              <div 
                key={group.date} 
                className="grid grid-cols-1 lg:grid-cols-12 gap-8 lg:gap-16 animate-slide-up group/date"
                style={{ animationDelay: `${0.2 + groupIndex * 0.1}s` }}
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
                          <span className="text-emerald-600/60">+{group.totalIncome.toLocaleString()}</span>
                        </div>
                      )}
                      {group.totalExpense > 0 && (
                        <div className="flex justify-between w-full gap-4">
                          <span>OUT</span>
                          <span>-{group.totalExpense.toLocaleString()}</span>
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
                      <TransactionCard
                        transaction={tx}
                        ledgerName={tx.ledger_id ? ledgerNameMap.get(tx.ledger_id) : undefined}
                        onEdit={onEdit}
                      />
                    </div>
                  ))}
                </div>
              </div>
            ))}

            {/* Pagination - Only for longer periods (not monthly views) */}
            {data && data.total > limit && (period === 'this_year' || period === 'all' || period === 'custom') && (
              <div className="pt-32 pb-12 flex items-center justify-between border-t border-zinc-100 mt-32 animate-fade-in">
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
