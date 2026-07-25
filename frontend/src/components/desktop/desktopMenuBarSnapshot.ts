import type { TransactionResponse, TransactionType } from '@/components/transactions/types'
import type { BudgetPlanReadResult } from '@/shared/api/budgetPlan'
import type { SessionSummary } from '@/shared/api/generated/model'
import type {
  DesktopMenuBarBudgetSnapshot,
  DesktopMenuBarRecentChat,
  DesktopMenuBarRecentTransaction,
  DesktopMenuBarSnapshot,
} from '@/types/vestry-desktop'

const MAX_RECENT_CHATS = 8
const MAX_RECENT_TRANSACTIONS = 3

export function projectDesktopMenuBarBudget(
  result: BudgetPlanReadResult | undefined,
  failed: boolean
): DesktopMenuBarBudgetSnapshot | null {
  if (failed || !result) return null
  if (result.availability === 'unavailable') {
    return {
      availability: 'unavailable',
      month: result.month,
      asOfDate: result.query_scope.as_of,
      reason: result.unavailable_reason,
    }
  }
  return {
    availability: 'available',
    month: result.month,
    asOfDate: result.as_of_date,
    spent: result.spent,
    totalAmount: result.total_amount,
  }
}

export function projectDesktopMenuBarRecentChats(
  sessions: SessionSummary[] | undefined,
  failed: boolean
): DesktopMenuBarRecentChat[] | null {
  if (failed || !sessions) return null

  return sessions
    .filter((session) => !session.archived_at && session.session_id.trim().length > 0)
    .slice(0, MAX_RECENT_CHATS)
    .map((session) => ({
      sessionId: session.session_id,
      title: session.title?.trim() || 'Untitled chat',
    }))
}

function isTransactionType(value: string): value is TransactionType {
  return value === 'expense' || value === 'income' || value === 'transfer'
}

function transactionAccountName(transaction: TransactionResponse): string {
  const source = transaction.source_account?.trim()
  const destination = transaction.destination_account?.trim()
  if (transaction.type === 'transfer') {
    return [source, destination].filter(Boolean).join(' → ') || 'Account unavailable'
  }
  if (transaction.type === 'income') {
    return destination || source || 'Account unavailable'
  }
  return source || destination || 'Account unavailable'
}

export function projectDesktopMenuBarRecentTransactions(
  transactions: TransactionResponse[] | undefined,
  failed: boolean
): DesktopMenuBarRecentTransaction[] | null {
  if (failed || !transactions) return null

  return transactions
    .filter(
      (transaction) =>
        transaction.id.trim().length > 0 &&
        isTransactionType(transaction.type) &&
        Number.isFinite(transaction.amount) &&
        transaction.amount >= 0 &&
        /^[A-Za-z]{3}$/.test(transaction.currency.trim())
    )
    .slice(0, MAX_RECENT_TRANSACTIONS)
    .map((transaction) => ({
      transactionId: transaction.id,
      title:
        transaction.description?.trim() ||
        (transaction.entry_kind === 'reconciliation' ? 'Balance reconciliation' : 'Transaction'),
      accountName: transactionAccountName(transaction),
      transactionType: transaction.type as TransactionType,
      amount: transaction.amount,
      currency: transaction.currency.trim().toUpperCase(),
    }))
}

export function createDesktopMenuBarSnapshot({
  budgetResult,
  budgetFailed,
  sessions,
  sessionsFailed,
  transactions,
  transactionsFailed,
}: {
  budgetResult: BudgetPlanReadResult | undefined
  budgetFailed: boolean
  sessions: SessionSummary[] | undefined
  sessionsFailed: boolean
  transactions: TransactionResponse[] | undefined
  transactionsFailed: boolean
}): DesktopMenuBarSnapshot {
  return {
    budget: projectDesktopMenuBarBudget(budgetResult, budgetFailed),
    recentChats: projectDesktopMenuBarRecentChats(sessions, sessionsFailed),
    recentTransactions: projectDesktopMenuBarRecentTransactions(transactions, transactionsFailed),
  }
}
