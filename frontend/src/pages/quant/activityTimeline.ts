import type { TransactionResponse } from '@/components/transactions/types'
import type { DreamRunSummary } from '@/hooks/useCuratedMemory'
import type { PaymentOccurrenceItem } from '@/shared/api/paymentOccurrences'

export const ACTIVITY_TRANSACTION_COLLAPSE_LIMIT = 5

export interface ActivityDateRange {
  startDate: string
  endDate: string
  asOfDate: string
  budgetMonth: string
}

export interface ActivityTimelineDay {
  date: string
  dateLabel: string
  weekday: string
  isToday: boolean
  transactions: TransactionResponse[]
  installmentPayments: PaymentOccurrenceItem[]
  subscriptionPayments: PaymentOccurrenceItem[]
  dreamRuns: DreamRunSummary[]
  dailySpend: number
  dailySpendCurrency: string
}

export function formatActivityLocalDate(date: Date): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function parseLocalYmd(ymd: string): Date {
  const [year, month, day] = ymd.split('-').map((part) => Number.parseInt(part, 10))
  return new Date(year, month - 1, day)
}

function addCalendarDays(date: Date, days: number): Date {
  const copy = new Date(date.getFullYear(), date.getMonth(), date.getDate())
  copy.setDate(copy.getDate() + days)
  return copy
}

export function getOverviewActivityRange(now = new Date()): ActivityDateRange {
  const monthStart = new Date(now.getFullYear(), now.getMonth(), 1)
  const futureEnd = addCalendarDays(now, 30)
  const startDate = formatActivityLocalDate(monthStart)
  const endDate = formatActivityLocalDate(futureEnd)
  const asOfDate = formatActivityLocalDate(now)
  return {
    startDate,
    endDate,
    asOfDate,
    budgetMonth: startDate.slice(0, 7),
  }
}

function getDreamRunDate(run: DreamRunSummary): string {
  return (run.completed_at ?? run.started_at ?? run.created_at).slice(0, 10)
}

function inRange(date: string, startDate: string, endDate: string): boolean {
  return date >= startDate && date <= endDate
}

function getTransactionSpendAmount(tx: TransactionResponse): number {
  if (tx.type !== 'expense' || tx.exclude_from_budget) return 0
  const amount =
    typeof tx.amount_base === 'number' && Number.isFinite(tx.amount_base)
      ? tx.amount_base
      : tx.amount
  return Math.abs(amount)
}

function sortPayments(a: PaymentOccurrenceItem, b: PaymentOccurrenceItem): number {
  const statusRank: Record<PaymentOccurrenceItem['status'], number> = {
    overdue: 0,
    due: 1,
    posted: 2,
  }
  const statusDelta = statusRank[a.status] - statusRank[b.status]
  if (statusDelta !== 0) return statusDelta
  return a.name.localeCompare(b.name)
}

function sortDreamRuns(a: DreamRunSummary, b: DreamRunSummary): number {
  return (b.completed_at ?? b.started_at ?? b.created_at).localeCompare(
    a.completed_at ?? a.started_at ?? a.created_at
  )
}

export function buildActivityTimelineDays({
  transactions,
  payments,
  dreamRuns,
  startDate,
  endDate,
  today = new Date(),
  fallbackCurrency = 'HKD',
}: {
  transactions: TransactionResponse[]
  payments: PaymentOccurrenceItem[]
  dreamRuns: DreamRunSummary[]
  startDate: string
  endDate: string
  today?: Date
  fallbackCurrency?: string
}): ActivityTimelineDay[] {
  const todayKey = formatActivityLocalDate(today)
  const dateKeys = new Set<string>()
  const transactionsByDate = new Map<string, TransactionResponse[]>()
  const installmentPaymentsByDate = new Map<string, PaymentOccurrenceItem[]>()
  const subscriptionPaymentsByDate = new Map<string, PaymentOccurrenceItem[]>()
  const dreamRunsByDate = new Map<string, DreamRunSummary[]>()

  for (const transaction of transactions) {
    if (!inRange(transaction.date, startDate, endDate)) continue
    dateKeys.add(transaction.date)
    const rows = transactionsByDate.get(transaction.date) ?? []
    rows.push(transaction)
    transactionsByDate.set(transaction.date, rows)
  }

  for (const payment of payments) {
    if (!inRange(payment.occurrence_date, startDate, endDate)) continue
    dateKeys.add(payment.occurrence_date)
    const target =
      payment.source_type === 'installment' ? installmentPaymentsByDate : subscriptionPaymentsByDate
    const rows = target.get(payment.occurrence_date) ?? []
    rows.push(payment)
    target.set(payment.occurrence_date, rows)
  }

  for (const run of dreamRuns) {
    const date = getDreamRunDate(run)
    if (!inRange(date, startDate, endDate)) continue
    dateKeys.add(date)
    const rows = dreamRunsByDate.get(date) ?? []
    rows.push(run)
    dreamRunsByDate.set(date, rows)
  }

  return Array.from(dateKeys)
    .sort((a, b) => b.localeCompare(a))
    .map((date) => {
      const dateObj = parseLocalYmd(date)
      const dayTransactions = transactionsByDate.get(date) ?? []
      const dailySpend = dayTransactions.reduce(
        (sum, transaction) => sum + getTransactionSpendAmount(transaction),
        0
      )
      const dailySpendCurrency =
        dayTransactions.find((transaction) => transaction.reporting_currency)?.reporting_currency ??
        dayTransactions.find((transaction) => transaction.currency)?.currency ??
        fallbackCurrency

      return {
        date,
        dateLabel: dateObj.toLocaleDateString('en-US', { month: 'long', day: 'numeric' }),
        weekday: dateObj.toLocaleDateString('en-US', { weekday: 'long' }),
        isToday: date === todayKey,
        transactions: dayTransactions,
        installmentPayments: [...(installmentPaymentsByDate.get(date) ?? [])].sort(sortPayments),
        subscriptionPayments: [...(subscriptionPaymentsByDate.get(date) ?? [])].sort(sortPayments),
        dreamRuns: [...(dreamRunsByDate.get(date) ?? [])].sort(sortDreamRuns),
        dailySpend,
        dailySpendCurrency,
      }
    })
}
