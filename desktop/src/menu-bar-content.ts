const MAX_FINANCIAL_AMOUNT = 1_000_000_000_000_000
const MAX_RECENT_CHATS = 8
const MAX_RECENT_TRANSACTIONS = 3
const MAX_SESSION_ID_LENGTH = 256
const MAX_TRANSACTION_ID_LENGTH = 256
const MAX_CHAT_TITLE_LENGTH = 160
const MAX_TRANSACTION_TITLE_LENGTH = 160
const MAX_ACCOUNT_NAME_LENGTH = 120
const MAX_MENU_TITLE_LENGTH = 64

export type MenuBarBudgetSnapshot =
  | {
      availability: 'available'
      month: string
      asOfDate: string
      spent: number
      totalAmount: number
    }
  | {
      availability: 'unavailable'
      month: string
      asOfDate: string
      reason: 'no_effective_plan'
    }

export interface MenuBarRecentChat {
  sessionId: string
  title: string
}

export type MenuBarTransactionType = 'expense' | 'income' | 'transfer'

export interface MenuBarRecentTransaction {
  transactionId: string
  title: string
  accountName: string
  transactionType: MenuBarTransactionType
  amount: number
  currency: string
}

export interface MenuBarSnapshot {
  budget: MenuBarBudgetSnapshot | null
  recentChats: MenuBarRecentChat[] | null
  recentTransactions: MenuBarRecentTransaction[] | null
}

export const EMPTY_MENU_BAR_SNAPSHOT: MenuBarSnapshot = {
  budget: null,
  recentChats: null,
  recentTransactions: null,
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function normalizeText(value: unknown, label: string, maximumLength: number): string {
  if (typeof value !== 'string') {
    throw new Error(`${label} must be a string`)
  }
  const normalized = value.trim().replace(/\s+/g, ' ')
  if (
    normalized.length === 0 ||
    normalized.length > maximumLength ||
    /[\u0000-\u001f\u007f]/.test(normalized)
  ) {
    throw new Error(`${label} is invalid`)
  }
  return normalized
}

function normalizeMonth(value: unknown): string {
  const month = normalizeText(value, 'Budget month', 7)
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(month)) {
    throw new Error('Budget month must use YYYY-MM')
  }
  return month
}

function normalizeDate(value: unknown): string {
  const date = normalizeText(value, 'Budget as-of date', 10)
  if (!/^\d{4}-(0[1-9]|1[0-2])-\d{2}$/.test(date)) {
    throw new Error('Budget as-of date must use YYYY-MM-DD')
  }
  const parsed = new Date(`${date}T00:00:00.000Z`)
  if (Number.isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== date) {
    throw new Error('Budget as-of date is invalid')
  }
  return date
}

function normalizeAmount(value: unknown, label: string, allowZero: boolean): number {
  if (
    typeof value !== 'number' ||
    !Number.isFinite(value) ||
    (allowZero ? value < 0 : value <= 0) ||
    value > MAX_FINANCIAL_AMOUNT
  ) {
    throw new Error(`${label} is invalid`)
  }
  return value
}

function normalizeBudget(value: unknown): MenuBarBudgetSnapshot | null {
  if (value === null) return null
  if (!isRecord(value)) throw new Error('Menu bar budget snapshot is invalid')

  const month = normalizeMonth(value.month)
  const asOfDate = normalizeDate(value.asOfDate)
  if (value.availability === 'unavailable') {
    if (value.reason !== 'no_effective_plan') {
      throw new Error('Menu bar budget unavailable reason is invalid')
    }
    return {
      availability: 'unavailable',
      month,
      asOfDate,
      reason: 'no_effective_plan',
    }
  }
  if (value.availability !== 'available') {
    throw new Error('Menu bar budget availability is invalid')
  }

  return {
    availability: 'available',
    month,
    asOfDate,
    spent: normalizeAmount(value.spent, 'Budget spent amount', true),
    totalAmount: normalizeAmount(value.totalAmount, 'Budget total amount', false),
  }
}

function normalizeRecentChats(value: unknown): MenuBarRecentChat[] | null {
  if (value === null) return null
  if (!Array.isArray(value) || value.length > MAX_RECENT_CHATS) {
    throw new Error('Menu bar recent chats are invalid')
  }

  const sessionIds = new Set<string>()
  return value.map((entry, index) => {
    if (!isRecord(entry)) {
      throw new Error(`Menu bar recent chat ${index + 1} is invalid`)
    }
    const sessionId = normalizeText(
      entry.sessionId,
      `Menu bar recent chat ${index + 1} session ID`,
      MAX_SESSION_ID_LENGTH
    )
    if (sessionIds.has(sessionId)) {
      throw new Error('Menu bar recent chat session IDs must be unique')
    }
    sessionIds.add(sessionId)
    return {
      sessionId,
      title: normalizeText(
        entry.title,
        `Menu bar recent chat ${index + 1} title`,
        MAX_CHAT_TITLE_LENGTH
      ),
    }
  })
}

function normalizeRecentTransactions(value: unknown): MenuBarRecentTransaction[] | null {
  if (value === null) return null
  if (!Array.isArray(value) || value.length > MAX_RECENT_TRANSACTIONS) {
    throw new Error('Menu bar recent transactions are invalid')
  }

  const transactionIds = new Set<string>()
  return value.map((entry, index) => {
    if (!isRecord(entry)) {
      throw new Error(`Menu bar recent transaction ${index + 1} is invalid`)
    }
    const transactionId = normalizeText(
      entry.transactionId,
      `Menu bar recent transaction ${index + 1} transaction ID`,
      MAX_TRANSACTION_ID_LENGTH
    )
    if (transactionIds.has(transactionId)) {
      throw new Error('Menu bar recent transaction IDs must be unique')
    }
    transactionIds.add(transactionId)

    if (
      entry.transactionType !== 'expense' &&
      entry.transactionType !== 'income' &&
      entry.transactionType !== 'transfer'
    ) {
      throw new Error(`Menu bar recent transaction ${index + 1} type is invalid`)
    }
    const currency = normalizeText(
      entry.currency,
      `Menu bar recent transaction ${index + 1} currency`,
      3
    ).toUpperCase()
    if (!/^[A-Z]{3}$/.test(currency)) {
      throw new Error(`Menu bar recent transaction ${index + 1} currency is invalid`)
    }

    return {
      transactionId,
      title: normalizeText(
        entry.title,
        `Menu bar recent transaction ${index + 1} title`,
        MAX_TRANSACTION_TITLE_LENGTH
      ),
      accountName: normalizeText(
        entry.accountName,
        `Menu bar recent transaction ${index + 1} account name`,
        MAX_ACCOUNT_NAME_LENGTH
      ),
      transactionType: entry.transactionType,
      amount: normalizeAmount(
        entry.amount,
        `Menu bar recent transaction ${index + 1} amount`,
        true
      ),
      currency,
    }
  })
}

export function normalizeMenuBarSnapshot(value: unknown): MenuBarSnapshot {
  if (!isRecord(value)) throw new Error('Menu bar snapshot is invalid')
  return {
    budget: normalizeBudget(value.budget),
    recentChats: normalizeRecentChats(value.recentChats),
    recentTransactions: normalizeRecentTransactions(value.recentTransactions),
  }
}

export function formatBudgetUsageHeadline(
  budget: Extract<MenuBarBudgetSnapshot, { availability: 'available' }>
): string {
  const utilizationPercent = Math.round((budget.spent / budget.totalAmount) * 100)
  const asOf = new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  }).format(new Date(`${budget.asOfDate}T00:00:00.000Z`))
  return `Monthly ${utilizationPercent}% · ${asOf}`
}

export function formatRecentChatLabel(title: string): string {
  return truncateMenuLabel(title, MAX_MENU_TITLE_LENGTH)
}

export function formatRecentTransactionLabel(transaction: MenuBarRecentTransaction): string {
  const formattedAmount = new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: transaction.currency,
    currencyDisplay: 'symbol',
  }).format(transaction.amount)
  const sign =
    transaction.transactionType === 'expense'
      ? '−'
      : transaction.transactionType === 'income'
        ? '+'
        : ''
  const suffix = ` · ${sign}${formattedAmount}`
  const titleLength = Math.max(2, MAX_MENU_TITLE_LENGTH - Array.from(suffix).length)
  return `${truncateMenuLabel(transaction.title, titleLength)}${suffix}`
}

function truncateMenuLabel(title: string, maximumLength: number): string {
  const characters = Array.from(title)
  if (characters.length <= maximumLength) return title
  return `${characters.slice(0, maximumLength - 1).join('')}…`
}
