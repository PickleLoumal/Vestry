import type { AccountResponse } from '@/shared/api'
import type { CreditCardStatementResponse } from '@/shared/api/generated/model/creditCardStatementResponse'
import type { TransactionResponse } from '@/components/transactions/types'

const DAY = 86_400_000
/** Calendar-month view of the same spending inputs; no extra history request. */
export function monthlySpendingForecast(
  account: AccountResponse,
  transactions: TransactionResponse[],
  today: string,
  statements: CreditCardStatementResponse[] = []
) {
  const currentMonth = today.slice(0, 7)
  const [year, month] = currentMonth.split('-').map(Number)
  const cardAmounts = new Map<string, number>()
  for (const statement of statements) {
    for (const id of statement.charge_transaction_ids ?? []) {
      cardAmounts.set(id, statement.activity_amounts[id])
    }
  }
  const knownTransactions = new Set(transactions.map(tx => tx.id))
  // Both six-month windows include the current month. Their union has
  // eleven months: offsets -5..5, with the current month present only once.
  const inclusiveWindowMonths = 6
  const months = Array.from({ length: inclusiveWindowMonths * 2 - 1 }, (_, index) => {
    const offset = index - (inclusiveWindowMonths - 1)
    const start = new Date(Date.UTC(year, month - 1 + offset, 1))
    const date = start.toISOString().slice(0, 7)
    const end = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 0))
    if (date > currentMonth) return { date, actual: 0, projected: null as number | null }
    // Missing opening history or statement members must not look like zero spend.
    const startKey = start.toISOString().slice(0, 10)
    const endKey = date === currentMonth ? today : end.toISOString().slice(0, 10)
    const relevantStatements = statements.filter(s => s.cycle_start_date <= endKey && s.closing_date >= startKey)
    let coveredUntil = Date.parse(startKey) - DAY
    for (const s of [...relevantStatements].sort((a, b) => a.cycle_start_date.localeCompare(b.cycle_start_date))) {
      if (Date.parse(s.cycle_start_date) > coveredUntil + DAY) break
      coveredUntil = Math.max(coveredUntil, Date.parse(s.closing_date))
    }
    const missingCardHistory = account.type === 'credit_card' && (
      coveredUntil < Date.parse(endKey) || relevantStatements.some(s =>
        (s.charge_transaction_ids ?? []).some(id => !knownTransactions.has(id)))
    )
    const historyStart = account.opening_balance_as_of ?? transactions
      .filter(tx => tx.source_account_id === account.id || tx.destination_account_id === account.id)
      .map(tx => tx.date.slice(0, 10)).sort()[0]
    if (missingCardHistory || (account.type !== 'credit_card' && (!historyStart || historyStart > startKey))) {
      return { date, actual: null, projected: null }
    }
    let actual = 0
    for (const tx of transactions) {
      if (tx.date.slice(0, 7) !== date || tx.date.slice(0, 10) > today) continue
      const isCard = account.type === 'credit_card'
      if (isCard ? !cardAmounts.has(tx.id) : tx.type !== 'expense' || tx.source_account_id !== account.id || tx.entry_kind === 'reconciliation') continue
      const amount = isCard ? cardAmounts.get(tx.id)
        : tx.settled_currency === account.currency_code && tx.settled_amount != null
          ? tx.settled_amount : tx.currency === account.currency_code ? tx.amount : undefined
      if (amount == null || !Number.isFinite(amount)) return { date, actual: null, projected: null }
      actual += Math.abs(amount)
    }
    return { date, actual, projected: 0 as number | null }
  })
  const completeMonths = months.filter(row => row.date < currentMonth && row.actual != null)
  const monthlyEstimate = completeMonths.length
    ? completeMonths.reduce((sum, row) => sum + (row.actual ?? 0), 0) / completeMonths.length
    : null
  const current = months.find(row => row.date === currentMonth)
  const projectedSpending = current?.actual == null || monthlyEstimate == null
    ? null : Math.max(current.actual, monthlyEstimate)
  return {
    projectedSpending,
    monthlyEstimate,
    months: months.map(row => ({ ...row,
      projected: row.date > currentMonth ? monthlyEstimate
        : row.date === currentMonth && row.actual != null
          ? monthlyEstimate == null ? null : Math.max(0, monthlyEstimate - row.actual)
          : row.projected,
    })),
  }
}
