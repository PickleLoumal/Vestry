import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { AccountFavoriteButton } from '@/components/accounts/AccountFavoriteButton'
import { StatementCycleProgress } from './StatementCycleProgress'
import { AccountSpendingForecast } from './AccountSpendingForecastPanel'
import {
  accountStatementsQueryOptions,
  currentAccountStatement,
} from '@/components/accounts/accountStatementsQuery'
import { getPeriodDates } from '@/components/transactions/periodRange'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { AccountBalanceHero } from './AccountBalanceHero'
import { AccountLiquidityField } from '@/components/accounts/AccountLiquidityField'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import {
  CheckmarkCircle02Icon,
  CreditCardIcon,
  LayoutAlignLeftIcon,
  LayoutAlignRightIcon,
  MinusPlus02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useReducedMotion } from 'framer-motion'
import { ChevronRight } from '@/components/icons/AppIcons'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { toast } from 'sonner'

import { AccountCardDetailHeader } from './AccountCardDetailHeader'
import { useStatementScrollRange } from './useStatementScrollRange'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { BalanceReconciliationDialog } from '@/components/accounts/BalanceReconciliationDialog'
import {
  CreditCardRepaymentDialog,
  type CreditCardRepaymentDraft,
  type CreditCardRepaymentPreview,
  type CreditCardRepaymentResult,
} from '@/components/accounts/CreditCardRepaymentDialog'
import { StatementBreakdownDialog } from '@/components/accounts/StatementBreakdownDialog'
import { StatementStatusIcon } from '@/components/accounts/StatementStatusIcon'
import { statementPaymentProgress } from '@/components/accounts/StatementPaymentProgress'
import { StatementStatusPill } from '@/components/accounts/StatementStatusPill'
import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import { AccountTransactionDetailSidebar } from '@/components/transactions/AccountTransactionDetailSidebar'
import { TransactionActivityTable } from '@/components/transactions/TransactionActivityTable'
import { invalidateLedgerDerivedQueries, useTransactionsList } from '@/components/transactions/api'
import { splitCategoryPath } from '@/components/transactions/categoryUi'
import { TransactionReviewDetailEmpty } from '@/components/transactions/review-detail'
import {
  type TransactionResponse,
  isBalanceReconciliationTransaction,
} from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { Table, TableBody, TableCell, TableRow } from '@/components/ui/table'
import { useCategories } from '@/features/categories/hooks'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import { ApiError, customFetch } from '@/shared/api'
import { getListAccountsAccountsGetQueryKey } from '@/shared/api/generated/endpoints/accounts/accounts'
import {
  useGetAccountAccountsAccountIdGet,
  useListAccountsAccountsGet,
  useUpdateAccountAccountsAccountIdPut,
} from '@/shared/api/generated/endpoints/accounts/accounts'
import type { CreditCardStatementResponse } from '@/shared/api/generated/model/creditCardStatementResponse'
import type { TargetBalanceReconcileResponse } from '@/shared/api/generated/model/targetBalanceReconcileResponse'
import {
  currencyAmountInputToWire,
  currencyInputStep,
  currencyMoneyOptions,
  formatCurrencyAmountForWire,
} from '@/shared/currencyMoney'

type CreditCardStatement = CreditCardStatementResponse

type CreditCardStatementPaymentResponse = {
  statement: CreditCardStatement
  transaction: unknown
}

type CreditCardDetailMetrics = {
  issuer?: string | null
  credit_limit?: number | null
  statement_day?: number | null
  payment_due_day?: number | null
  default_funding_account_id?: string | null
  available_credit?: number | null
  utilization_pct?: number | null
  installment_outstanding_amount?: number | null
  total_exposure_amount?: number | null
  next_statement_amount?: number | null
  next_statement_new_charges?: number | null
  next_statement_cycle_start?: string | null
  next_statement_cycle_end?: string | null
}

type StatementDisplayStatus = 'open' | 'paid' | 'closed' | 'overdue' | 'unpaid' | 'partially paid'
type TimelineState = 'pending' | 'active' | 'inactive'

const EMPTY_STATEMENTS: CreditCardStatement[] = []

function setsEqual<T>(a: Set<T>, b: Set<T>): boolean {
  if (a.size !== b.size) return false
  for (const value of a) {
    if (!b.has(value)) return false
  }
  return true
}

function parseTxLocalDate(isoDate: string): Date {
  const [y, m, d] = isoDate.split('T')[0].split('-').map(Number)
  return new Date(y, m - 1, d)
}

function isoDateOnly(value: string): string {
  return value.split('T')[0]
}

function localIsoDate(value: Date, timeZone: string): string {
  return getLocalDateKey(value, timeZone)
}

function resolveStatementDisplayStatus(statement: CreditCardStatement): StatementDisplayStatus {
  if (statement.cycle_state === 'open') return 'open'
  if (statement.obligation_state === 'paid' || statement.reminder_state === 'resolved')
    return 'paid'
  if (statement.manually_closed) return 'closed'
  if (statement.reminder_state === 'overdue') return 'overdue'
  if (statement.obligation_state === 'partially_paid') return 'partially paid'
  return 'unpaid'
}

function timelineNodeClassName(state?: TimelineState | null): string {
  if (state === 'active') return 'border-emerald-edge bg-emerald-400'
  if (state === 'pending') return 'border-border-strong bg-background'
  return 'border-subtle bg-background'
}

function timelineSegmentClassName(state?: TimelineState | null): string | null {
  if (state === 'active') return 'bg-emerald-400'
  if (state === 'inactive') return 'bg-surface-pressed'
  return 'border-l border-dashed border-border-strong'
}

export function TransactionTableRow({
  transaction,
  onEdit,
}: {
  transaction: TransactionResponse
  onEdit?: (transaction: TransactionResponse) => void
}) {
  const readOnly = isBalanceReconciliationTransaction(transaction)
  const canActivate = Boolean(onEdit)
  const categoryDisplay =
    transaction.category_path ?? transaction.category_name ?? transaction.category
  const categoryMeta = splitCategoryPath(categoryDisplay)
  const categoryLabel = categoryMeta
    ? [categoryMeta.parent, categoryMeta.child].filter(Boolean).join(' · ')
    : null
  const accountLabel =
    transaction.source_account || transaction.destination_account
      ? [transaction.source_account, transaction.destination_account].filter(Boolean).join(' → ')
      : '—'
  const transactionMoneyOptions = currencyMoneyOptions(transaction.currency)

  const type = transaction.type as 'expense' | 'income' | 'transfer'
  const amountSign = type === 'expense' ? '−' : type === 'income' ? '+' : ''

  const isCrossCurrencyTransfer =
    type === 'transfer' &&
    transaction.original_amount != null &&
    transaction.original_currency != null &&
    transaction.settled_amount != null &&
    transaction.settled_currency != null &&
    transaction.original_currency.toUpperCase() !== transaction.settled_currency.toUpperCase()

  const sentAmount = isCrossCurrencyTransfer ? transaction.original_amount : null
  const sentCurrency = isCrossCurrencyTransfer ? transaction.original_currency : null
  const receivedAmount = isCrossCurrencyTransfer ? transaction.settled_amount : null
  const receivedCurrency = isCrossCurrencyTransfer ? transaction.settled_currency : null
  const fxGainLossAmount = transaction.fx_gain_loss_amount ?? null
  const fxGainLossCurrency =
    isCrossCurrencyTransfer &&
    fxGainLossAmount != null &&
    fxGainLossAmount !== 0 &&
    transaction.fx_gain_loss_currency
      ? transaction.fx_gain_loss_currency
      : null

  const shouldShowOriginalAmount =
    transaction.original_amount != null &&
    transaction.original_currency != null &&
    transaction.original_currency.toUpperCase() !== transaction.currency.toUpperCase()

  const originalAmount = shouldShowOriginalAmount ? transaction.original_amount : null
  const originalCurrency = shouldShowOriginalAmount ? transaction.original_currency : null

  return (
    <TableRow
      className={cn(
        'border-0 transition-colors',
        canActivate ? 'cursor-pointer hover:bg-surface-soft/60' : 'cursor-default'
      )}
      onClick={() => {
        if (canActivate) onEdit?.(transaction)
      }}
    >
      <TableCell className="w-[30%] min-w-0 py-1.5 pl-4 pr-3 align-middle">
        <div
          className={cn(
            'truncate text-[13px] font-normal leading-snug',
            readOnly ? 'text-muted-foreground' : 'text-foreground'
          )}
        >
          {transaction.description || (readOnly ? 'Balance reconciliation' : '—')}
        </div>
      </TableCell>
      <TableCell className="w-24 py-1.5 pl-3 pr-3 align-middle text-[13px] tabular-nums text-foreground">
        {formatActivityDate(transaction.date)}
      </TableCell>
      <TableCell className="w-[24%] py-1.5 pl-3 pr-3 align-middle">
        <span className="block truncate text-[13px] leading-snug text-foreground">
          {categoryLabel ?? '—'}
        </span>
      </TableCell>
      <TableCell className="w-[22%] py-1.5 pl-3 pr-3 align-middle">
        <span className="block truncate text-[13px] leading-snug text-foreground">
          {accountLabel}
        </span>
      </TableCell>
      <TableCell className="w-36 py-1.5 pl-3 pr-4 text-right align-middle">
        <div className="flex flex-col items-end whitespace-nowrap tabular-nums">
          {sentAmount != null && sentCurrency && receivedAmount != null && receivedCurrency ? (
            <>
              <div
                className={cn(
                  'text-[14px] font-normal tracking-tight',
                  readOnly ? 'text-muted-foreground' : 'text-foreground'
                )}
              >
                Sent{' '}
                <MoneyParts
                  amount={sentAmount}
                  currency={sentCurrency}
                  options={currencyMoneyOptions(sentCurrency)}
                />
              </div>
              <div className="mt-0.5 text-[10px] text-subtle">
                Received{' '}
                <MoneyParts
                  amount={receivedAmount}
                  currency={receivedCurrency}
                  options={currencyMoneyOptions(receivedCurrency)}
                />
              </div>
              {fxGainLossCurrency && fxGainLossAmount != null ? (
                <div className="mt-0.5 text-[10px] text-subtle">
                  FX difference{' '}
                  <MoneyParts
                    amount={fxGainLossAmount}
                    currency={fxGainLossCurrency}
                    options={currencyMoneyOptions(fxGainLossCurrency)}
                  />
                </div>
              ) : null}
            </>
          ) : (
            <div className="flex items-baseline justify-end gap-1.5">
              {originalAmount != null && originalCurrency ? (
                <MoneyParts
                  amount={originalAmount}
                  currency={originalCurrency}
                  options={currencyMoneyOptions(originalCurrency)}
                  className="shrink-0 text-[11px] text-subtle"
                />
              ) : null}
              <div
                className={cn(
                  'text-[14px] font-normal tracking-tight',
                  readOnly ? 'text-muted-foreground' : 'text-foreground'
                )}
              >
                <MoneyParts
                  amount={transaction.amount}
                  currency={transaction.currency}
                  sign={amountSign}
                  options={transactionMoneyOptions}
                />
              </div>
            </div>
          )}
        </div>
      </TableCell>
    </TableRow>
  )
}

/** Compact, tabular activity date — e.g. "May 16". */
function formatActivityDate(value: string): string {
  return parseTxLocalDate(value).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
  })
}

function formatTimelineDateLabel(value: string): string {
  return parseTxLocalDate(value).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

function formatStatementDateRange(statement: CreditCardStatement): string {
  return `${formatTimelineDateLabel(statement.cycle_start_date)} - ${formatTimelineDateLabel(
    statement.closing_date
  )}`
}

function statementKeyFor(statement: CreditCardStatement): string {
  return statement.id ?? `${statement.cycle_start_date}-${statement.closing_date}`
}

function formatStatementDueDate(statement: CreditCardStatement): string {
  return `Due ${formatTimelineDateLabel(statement.due_date)}`
}

function formatStatementTitle(statement: CreditCardStatement): string {
  const date = parseTxLocalDate(statement.closing_date)
  const month = date.toLocaleDateString('en-US', { month: 'long' })
  return `Statement ${month} ${date.getFullYear()}`
}

/**
 * One statement-activity line in the proposal/subscription card language:
 * grayscale, whitespace over borders, tabular numbers, sign carried by the
 * owning group rather than by colour.
 */
function StatementActivityRow({
  transaction,
  signedAmount,
  currencyCode,
  onEdit,
}: {
  transaction: TransactionResponse
  signedAmount: number
  currencyCode: string
  onEdit?: (transaction: TransactionResponse) => void
}) {
  const readOnly = isBalanceReconciliationTransaction(transaction)
  const canActivate = Boolean(onEdit)
  const categoryDisplay =
    transaction.category_path ?? transaction.category_name ?? transaction.category
  const categoryMeta = splitCategoryPath(categoryDisplay)
  const categoryLabel = categoryMeta
    ? [categoryMeta.parent, categoryMeta.child].filter(Boolean).join(' · ')
    : null
  const showOriginal =
    transaction.original_amount != null &&
    transaction.original_currency != null &&
    transaction.original_currency.toUpperCase() !== transaction.currency.toUpperCase()
  const originalAmount = showOriginal ? transaction.original_amount : null
  const originalCurrency = showOriginal ? transaction.original_currency : null

  return (
    <TableRow
      className={cn(
        'border-0 transition-colors',
        canActivate ? 'cursor-pointer hover:bg-surface-soft/60' : 'cursor-default'
      )}
      onClick={() => {
        if (canActivate) onEdit?.(transaction)
      }}
    >
      <TableCell className="min-w-0 py-1.5 pl-4 pr-3 align-middle">
        <div
          className={cn(
            'truncate text-[13px] font-normal leading-snug',
            readOnly ? 'text-muted-foreground' : 'text-foreground'
          )}
        >
          {transaction.description || (readOnly ? 'Balance reconciliation' : '—')}
        </div>
      </TableCell>
      <TableCell className="py-1.5 pl-3 pr-3 align-middle text-[13px] tabular-nums text-foreground">
        {formatActivityDate(transaction.date)}
      </TableCell>
      <TableCell className="py-1.5 pl-3 pr-3 align-middle">
        <span className="block truncate text-[13px] leading-snug text-foreground">
          {categoryLabel ?? '—'}
        </span>
      </TableCell>
      <TableCell className="py-1.5 pl-3 pr-4 text-right align-middle">
        <div className="flex items-baseline justify-end gap-1.5 whitespace-nowrap tabular-nums">
          {originalAmount != null && originalCurrency ? (
            <MoneyParts
              amount={originalAmount}
              currency={originalCurrency}
              options={currencyMoneyOptions(originalCurrency)}
              className="shrink-0 text-[11px] text-subtle"
            />
          ) : null}
          <span
            className={cn(
              'text-[14px] font-normal tracking-tight',
              readOnly ? 'text-muted-foreground' : 'text-foreground'
            )}
          >
            <MoneyParts
              amount={signedAmount}
              currency={currencyCode}
              sign={signedAmount > 0 ? '+' : ''}
              options={currencyMoneyOptions(currencyCode)}
            />
          </span>
        </div>
      </TableCell>
    </TableRow>
  )
}

/**
 * A collapsible activity group (Linear-style section: chevron · label · count,
 * with a right-aligned subtotal). Form, not colour, separates inflows from spend.
 */
function StatementActivityGroup({
  label,
  subtotal,
  amounts,
  transactions,
  currencyCode,
  onEdit,
  onBeforeCollapse,
  defaultOpen = true,
}: {
  label: string
  subtotal: number
  amounts: Record<string, number>
  transactions: TransactionResponse[]
  currencyCode: string
  onEdit?: (transaction: TransactionResponse) => void
  onBeforeCollapse: () => void
  defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  if (transactions.length === 0) return null

  return (
    <div className="py-1">
      <button
        type="button"
        onClick={() => {
          if (open) onBeforeCollapse()
          setOpen((value) => !value)
        }}
        className="flex min-h-8 w-full items-center justify-between gap-3 rounded-lg bg-muted/80 px-4 py-1.5 text-left transition-colors hover:bg-muted"
        aria-expanded={open}
      >
        <span className="flex items-center gap-2">
          <ChevronRight
            className={cn('size-3 shrink-0 text-subtle transition-transform', open && 'rotate-90')}
            strokeWidth={2}
            aria-hidden
          />
          <span className="text-[13px] font-normal text-strong">{label}</span>
          <span className="text-[12px] tabular-nums text-muted-foreground">
            {transactions.length}
          </span>
        </span>
        <MoneyParts
          amount={subtotal}
          currency={currencyCode}
          sign={subtotal > 0 ? '+' : ''}
          options={currencyMoneyOptions(currencyCode)}
          className="text-[12px] text-muted-foreground"
        />
      </button>
      {open ? (
        <Table className="mt-1 table-fixed">
          <colgroup>
            <col className="w-[52%]" />
            <col className="w-[10%]" />
            <col className="w-[24%]" />
            <col className="w-[14%]" />
          </colgroup>
          <TableBody>
            {transactions.map((tx) => (
              <StatementActivityRow
                key={tx.id}
                transaction={tx}
                signedAmount={amounts[tx.id]}
                currencyCode={currencyCode}
                onEdit={onEdit}
              />
            ))}
          </TableBody>
        </Table>
      ) : null}
    </div>
  )
}

export function AccountDetailPage() {
  const [detailView, setDetailView] = useState<'overview' | 'history'>('overview')
  const [periodControlsContainer, setPeriodControlsContainer] = useState<HTMLDivElement | null>(
    null
  )
  const { id } = useParams<{ id: string }>()
  const { scrollRef, minHeight, preserveScrollRange, releaseUnusedScrollRange } =
    useStatementScrollRange(`${id}:${detailView}`)
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const [balanceEditOpen, setBalanceEditOpen] = useState(false)
  const [reconcileAmountValue, setReconcileAmountValue] = useState('')
  const timezone = useProfileTimezone()
  const [historyRange, setHistoryRange] = useState(() => getPeriodDates('30d', timezone)!)
  const [reconcileDate, setReconcileDate] = useState(() => getLocalDateKey(new Date(), timezone))
  const [reconcileNotes, setReconcileNotes] = useState('')
  const [reconcileBusy, setReconcileBusy] = useState(false)
  const [reconcileFlash, setReconcileFlash] = useState<string | null>(null)
  const [reconcileError, setReconcileError] = useState<string | null>(null)
  const [activeTransaction, setActiveTransaction] = useState<TransactionResponse | null>(null)
  const [detailSidebarOpen, setDetailSidebarOpen] = useState(false)
  const [checkedTransactionIds, setCheckedTransactionIds] = useState<Set<string>>(() => new Set())
  const queueButtonRefs = useRef<Map<string, HTMLButtonElement>>(new Map())
  const reduceMotion = useReducedMotion() ?? false

  const toggleCheckedTransaction = (transactionId: string) => {
    setCheckedTransactionIds((current) => {
      const next = new Set(current)
      if (next.has(transactionId)) next.delete(transactionId)
      else next.add(transactionId)
      return next
    })
  }

  const toggleCheckedAllVisible = (ids: string[]) => {
    setCheckedTransactionIds((current) => {
      const allSelected = ids.length > 0 && ids.every((id) => current.has(id))
      if (allSelected) {
        const next = new Set(current)
        for (const id of ids) next.delete(id)
        return next
      }
      const next = new Set(current)
      for (const id of ids) next.add(id)
      return next
    })
  }
  const [statementToPay, setStatementToPay] = useState<CreditCardStatement | null>(null)
  const [hoveredStatementKey, setHoveredStatementKey] = useState<string | null>(null)
  const [collapsedStatementKeys, setCollapsedStatementKeys] = useState<Set<string>>(() => new Set())
  const [payBusy, setPayBusy] = useState(false)
  const [payError, setPayError] = useState<string | null>(null)
  const [breakdownStatement, setBreakdownStatement] = useState<CreditCardStatement | null>(null)
  const [carryForwardBusyStatementId, setCarryForwardBusyStatementId] = useState<string | null>(
    null
  )
  const [manualCloseBusyStatementId, setManualCloseBusyStatementId] = useState<string | null>(null)
  const [manualCloseError, setManualCloseError] = useState<{
    statementId: string
    message: string
  } | null>(null)

  const { data: accountsRes } = useListAccountsAccountsGet()
  const categoriesQuery = useCategories()
  const updateAccount = useUpdateAccountAccountsAccountIdPut()
  const accounts = accountsRes?.data ?? []

  const toggleStatementCollapsed = (statementKey: string) => {
    if (!collapsedStatementKeys.has(statementKey)) preserveScrollRange()
    setCollapsedStatementKeys((current) => {
      const next = new Set(current)
      if (next.has(statementKey)) {
        next.delete(statementKey)
      } else {
        next.add(statementKey)
      }
      return next
    })
  }

  const { data: account } = useGetAccountAccountsAccountIdGet(id ?? '', {
    query: { enabled: Boolean(id) },
  })
  const accountId = account?.id ?? null
  const isCreditCardAccount = account?.type === 'credit_card'

  const [page, setPage] = useState(1)
  const pageSize = 50

  const activateTransaction = (transaction: TransactionResponse) => {
    if (detailSidebarOpen && activeTransaction?.id === transaction.id) {
      setDetailSidebarOpen(false)
      return
    }
    setActiveTransaction(transaction)
    setDetailSidebarOpen(true)
  }

  const { data: transactionsRes, isLoading: transactionsLoading } = useTransactionsList({
    accountId: accountId ?? undefined,
    limit: 500,
    allPages: true,
    enabled: Boolean(accountId),
  })
  const allTransactions = transactionsRes?.transactions ?? []
  const accountTransactions = useMemo(
    () =>
      accountId
        ? allTransactions.filter(
            (transaction) =>
              transaction.source_account_id === accountId ||
              transaction.destination_account_id === accountId
          )
        : [],
    [accountId, allTransactions]
  )

  const statementQueryOptions = accountStatementsQueryOptions(accountId ?? '')
  const statementsQueryKey = statementQueryOptions.queryKey
  const { data: statementsData, isLoading: statementsLoading } = useQuery({
    ...statementQueryOptions,
    enabled: Boolean(accountId && isCreditCardAccount),
  })
  const statements = statementsData ?? EMPTY_STATEMENTS
  // The account projection owns which statement is current. Its pre-issuance
  // fallback is an open forecast, which must never expose a statement payment.
  const currentStatement = account ? currentAccountStatement(account, statements) : undefined
  const paymentStatementId =
    currentStatement && !currentStatement.is_open && currentStatement.cycle_state !== 'open'
      ? currentStatement.id
      : null

  const statementGroups = useMemo(() => {
    const sorted = statements
      .slice()
      .sort(
        (a, b) =>
          Number(b.is_open) - Number(a.is_open) || b.closing_date.localeCompare(a.closing_date)
      )
    const transactionsById = new Map(accountTransactions.map((tx) => [tx.id, tx]))
    const rows = (ids: string[]) =>
      ids
        .map((id) => transactionsById.get(id))
        .filter((tx): tx is TransactionResponse => tx !== undefined)
        .sort((a, b) => isoDateOnly(b.date).localeCompare(isoDateOnly(a.date)))
    return sorted.map((statement) => ({
      statement,
      credits: rows(statement.credit_transaction_ids ?? []),
      charges: rows(statement.charge_transaction_ids ?? []),
      corrections: rows(statement.correction_transaction_ids ?? []),
    }))
  }, [accountId, accountTransactions, statements])

  const statementCollapseDefaultSignature = useMemo(
    () =>
      statementGroups
        .map(
          ({ statement }) =>
            `${statementKeyFor(statement)}:${statement.timeline_node_state ?? 'none'}`
        )
        .join('|'),
    [statementGroups]
  )
  const defaultCollapsedStatementKeys = useMemo(
    () =>
      new Set(
        statementGroups
          .filter(({ statement }) => statement.timeline_node_state !== 'active')
          .map(({ statement }) => statementKeyFor(statement))
      ),
    [statementGroups]
  )

  const visibleTransactions = useMemo(
    () =>
      detailView === 'history'
        ? accountTransactions
            .filter(
              (transaction) =>
                transaction.date >= historyRange.start && transaction.date <= historyRange.end
            )
            .sort((a, b) => b.date.localeCompare(a.date))
        : accountTransactions,
    [accountTransactions, detailView, historyRange.start, historyRange.end]
  )
  const totalPages = Math.max(1, Math.ceil(visibleTransactions.length / pageSize) || 1)
  const paginatedTransactions = useMemo(() => {
    const start = (page - 1) * pageSize
    return visibleTransactions.slice(start, start + pageSize)
  }, [visibleTransactions, page])

  useEffect(() => {
    setPage(1)
    setCheckedTransactionIds(new Set())
  }, [detailView, historyRange.start, historyRange.end])

  useEffect(() => {
    if (!activeTransaction) return
    const next = accountTransactions.find((tx) => tx.id === activeTransaction.id) ?? null
    if (!next) {
      setActiveTransaction(null)
      return
    }
    if (next !== activeTransaction) setActiveTransaction(next)
  }, [accountTransactions, activeTransaction])

  const statementCollapseDefaultSignatureRef = useRef<string | null>(null)
  const expectedBalanceSnapshotStrRef = useRef<string | null>(null)
  const reconcileRequestRef = useRef<{ payload: string; key: string } | null>(null)
  const targetAmountInputRef = useRef<HTMLInputElement | null>(null)
  const payIdempotencyKeyRef = useRef<string | null>(null)

  useEffect(() => {
    setPage(1)
    setCheckedTransactionIds(new Set())
    setActiveTransaction(null)
  }, [accountId])

  useEffect(() => {
    if (!isCreditCardAccount || statementGroups.length === 0) {
      statementCollapseDefaultSignatureRef.current = null
      setCollapsedStatementKeys((current) => (current.size === 0 ? current : new Set()))
      return
    }
    if (statementCollapseDefaultSignatureRef.current === statementCollapseDefaultSignature) return
    statementCollapseDefaultSignatureRef.current = statementCollapseDefaultSignature
    setCollapsedStatementKeys((current) =>
      setsEqual(current, defaultCollapsedStatementKeys) ? current : defaultCollapsedStatementKeys
    )
  }, [
    defaultCollapsedStatementKeys,
    isCreditCardAccount,
    statementCollapseDefaultSignature,
    statementGroups.length,
  ])

  useEffect(() => {
    if (!balanceEditOpen) return
    const frame = window.requestAnimationFrame(() => {
      const el = targetAmountInputRef.current
      if (!el) return
      el.focus()
      el.select()
    })
    return () => window.cancelAnimationFrame(frame)
  }, [balanceEditOpen])

  if (!account) {
    return (
      <div className="flex h-full flex-col items-center justify-center p-8 text-center">
        <p className="text-muted-foreground">Account not found or loading...</p>
        <Button variant="outline" className="mt-4" onClick={() => navigate('/accounts')}>
          Back to Accounts
        </Button>
      </div>
    )
  }

  const isCreditCard = account.type === 'credit_card'
  const isSystemAccount = account.is_system === true
  const isGoalFundingAccount = isSystemAccount && account.system_purpose === 'goal_funding'
  const creditCard = account.credit_card as CreditCardDetailMetrics | null | undefined
  const accountInputStep = currencyInputStep(account.currency_code)
  const fundingAccounts = accounts.filter(
    (candidate) =>
      candidate.type === 'asset' && candidate.id !== account.id && candidate.is_system !== true
  )
  const reconcileButtonLabel = isCreditCard ? 'Adjust current balance' : 'Reconcile balance'
  const reconcileTitle = isCreditCard ? 'Adjust current card balance' : 'Reconcile current balance'
  const reconcileDescription = isCreditCard
    ? 'Enter the signed current credit-card balance as the bank presents it. This balance includes installment commitments that already occupy your available credit.'
    : 'Enter the current balance from your external record. If it differs from the ledger, a correction entry is posted.'

  async function submitReconcile(expectedBalance?: string) {
    if (!account) return
    setReconcileFlash(null)
    setReconcileError(null)
    const targetWire = currencyAmountInputToWire(reconcileAmountValue, account.currency_code)
    if (!targetWire) {
      setReconcileError('Enter a valid amount.')
      return
    }
    const expectedWire = expectedBalance ?? expectedBalanceSnapshotStrRef.current
    if (!expectedWire) {
      setReconcileError('Session expired. Close and open reconcile again.')
      return
    }
    setReconcileBusy(true)
    const payload = {
      target_balance: targetWire,
      currency: account.currency_code,
      expected_current_balance: expectedWire,
      date: reconcileDate,
      notes: reconcileNotes.trim() || null,
    }
    const identity = JSON.stringify({ account_id: account.id, ...payload })
    if (reconcileRequestRef.current?.payload !== identity) {
      reconcileRequestRef.current = { payload: identity, key: crypto.randomUUID() }
    }
    try {
      await customFetch<TargetBalanceReconcileResponse>(
        `/accounts/${account.id}/reconciliations/target-balance`,
        {
          method: 'POST',
          body: {
            ...payload,
            idempotency_key: reconcileRequestRef.current.key,
          },
        }
      )
      await queryClient.invalidateQueries({
        queryKey: getListAccountsAccountsGetQueryKey(),
      })
      await invalidateLedgerDerivedQueries(queryClient)
      setReconcileFlash('Balance reconciled.')
      setBalanceEditOpen(false)
      setReconcileNotes('')
    } catch (e) {
      await queryClient.invalidateQueries({ queryKey: getListAccountsAccountsGetQueryKey() })
      await invalidateLedgerDerivedQueries(queryClient)
      if (e instanceof ApiError && e.status === 409) {
        const body = e.body as {
          detail?: { error?: string; current_balance?: number }
        }
        const cur = body?.detail?.current_balance
        if (typeof cur === 'number') {
          expectedBalanceSnapshotStrRef.current = formatCurrencyAmountForWire(
            cur,
            account.currency_code
          )
        }
        setReconcileError(
          typeof cur === 'number'
            ? `Balance changed underneath you (now ${moneyDisplayString(
                cur,
                account.currency_code,
                currencyMoneyOptions(account.currency_code)
              )}). Refreshed — adjust and try again.`
            : 'Balance changed since load. Data refreshed — try again.'
        )
        return
      }
      setReconcileError(e instanceof Error ? e.message : 'Reconcile failed.')
    } finally {
      setReconcileBusy(false)
    }
  }

  function openPayDialog(statement: CreditCardStatement) {
    if (!paymentStatementId || statement.id !== paymentStatementId) return
    setStatementToPay(statement)
    setPayError(null)
    payIdempotencyKeyRef.current = crypto.randomUUID()
  }

  async function submitStatementPayment(
    draft: CreditCardRepaymentDraft
  ): Promise<CreditCardRepaymentResult | null> {
    if (!account || !paymentStatementId || statementToPay?.id !== paymentStatementId) return null
    const paymentIdempotencyKey = payIdempotencyKeyRef.current ?? crypto.randomUUID()
    payIdempotencyKeyRef.current = paymentIdempotencyKey
    setPayBusy(true)
    setPayError(null)
    try {
      const posted = await customFetch<CreditCardStatementPaymentResponse>(
        `/accounts/${account.id}/statements/${statementToPay.id}/pay`,
        {
          method: 'POST',
          body: {
            mode: draft.mode === 'remaining' ? 'full' : draft.mode,
            custom_amount: draft.mode === 'custom' ? draft.paymentAmount : null,
            funding_account_id: draft.fundingAccountId,
            funding_amount: draft.fundingAmount,
            payment_date: draft.paymentDate,
            expected_snapshot_fingerprint: draft.snapshotFingerprint,
            approved_payment_amount: draft.paymentAmount,
            idempotency_key: paymentIdempotencyKey,
          },
        }
      )
      // A refresh failure must never turn an accepted payment into a retryable write.
      const refreshes = await Promise.allSettled([
        queryClient.invalidateQueries({
          queryKey: getListAccountsAccountsGetQueryKey(),
        }),
        queryClient.invalidateQueries({ queryKey: statementsQueryKey }),
        invalidateLedgerDerivedQueries(queryClient),
      ])
      payIdempotencyKeyRef.current = null
      if (refreshes.some((refresh) => refresh.status === 'rejected')) {
        toast.warning('Payment recorded. Some balances could not refresh; reload to update them.')
      }
      return { remainingAmount: posted.statement.remaining_due }
    } catch (error) {
      setPayError(error instanceof Error ? error.message : 'Payment failed.')
      return null
    } finally {
      setPayBusy(false)
    }
  }

  async function updateStatementCarryForward(statement: CreditCardStatement, disabled: boolean) {
    if (!account || !statement.id) return
    setCarryForwardBusyStatementId(statement.id)
    setManualCloseError(null)
    try {
      await customFetch<CreditCardStatement>(
        `/accounts/${account.id}/statements/${statement.id}/carry-forward`,
        {
          method: 'PATCH',
          body: { disabled, note: disabled ? statement.carry_forward_note : null },
        }
      )
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: getListAccountsAccountsGetQueryKey() }),
        queryClient.invalidateQueries({ queryKey: statementsQueryKey }),
        invalidateLedgerDerivedQueries(queryClient),
      ])
    } catch (error) {
      setManualCloseError({
        statementId: statement.id,
        message: error instanceof Error ? error.message : 'Could not update carry forward.',
      })
    } finally {
      setCarryForwardBusyStatementId(null)
    }
  }

  async function updateStatementManualClose(statement: CreditCardStatement, closed: boolean) {
    if (!account || !statement.id) return
    setManualCloseBusyStatementId(statement.id)
    setManualCloseError(null)
    try {
      await customFetch<CreditCardStatement>(
        `/accounts/${account.id}/statements/${statement.id}/manual-close`,
        {
          method: 'PATCH',
          body: {
            closed,
            close_date: closed ? localIsoDate(new Date(), timezone) : null,
            note: null,
          },
        }
      )
      await queryClient.invalidateQueries({
        queryKey: getListAccountsAccountsGetQueryKey(),
      })
      await queryClient.invalidateQueries({ queryKey: statementsQueryKey })
      await invalidateLedgerDerivedQueries(queryClient)
    } catch (error) {
      setManualCloseError({
        statementId: statement.id,
        message: error instanceof Error ? error.message : 'Failed to update statement close.',
      })
    } finally {
      setManualCloseBusyStatementId(null)
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-background font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[
          { label: 'Accounts', to: '/accounts' },
          {
            label: account.name,
            iconNode: <AccountCardThumbnail account={account} width={24} />,
            trailing: <AccountFavoriteButton accountId={account.id} size="sm" />,
          },
        ]}
      />

      {/* One page scroll owner; collapsing statements retains its valid scroll range. */}
      <div
        ref={scrollRef}
        onScroll={releaseUnusedScrollRange}
        className="min-h-0 flex-1 overflow-x-hidden overflow-y-auto [overflow-anchor:none]"
      >
        <main
          style={{ minHeight }}
          className="vestry-page-container mx-auto min-h-full w-full max-w-[1600px] p-4 select-none [&_input]:select-text [&_textarea]:select-text"
        >
          <AccountCardDetailHeader key={account.id} account={account} />
          <Tabs
            value={detailView}
            onValueChange={(value) => setDetailView(value as 'overview' | 'history')}
            className="flex items-center justify-between gap-6 border-b border-border-soft"
          >
            <TabsList
              aria-label="Account detail view"
              className="h-auto shrink-0 justify-start gap-6 rounded-none bg-transparent p-0"
            >
              {[
                ['overview', 'Overview'],
                ['history', 'Historical Data'],
              ].map(([value, label]) => (
                <TabsTrigger
                  key={value}
                  value={value}
                  className="rounded-none border-b-2 border-transparent px-0 py-4 data-[state=active]:border-foreground data-[state=active]:bg-transparent data-[state=active]:shadow-none"
                >
                  {label}
                </TabsTrigger>
              ))}
            </TabsList>
            <div
              ref={setPeriodControlsContainer}
              className="ml-auto min-w-0 overflow-x-auto py-2"
            />
          </Tabs>
          <div className="min-w-0">
            <div className="min-w-0">
              <AccountBalanceHero
                view={detailView}
                controlsContainer={periodControlsContainer}
                onRangeChange={setHistoryRange}
                key={account.id}
                accountId={account.id}
                currency={account.currency_code}
              />

              {detailView === 'overview' && (
                <AccountSpendingForecast
                  account={account}
                  transactions={accountTransactions}
                  statements={statements}
                  loading={transactionsLoading || (isCreditCard && statementsLoading)}
                />
              )}
              <div className="flex flex-col">
                {isSystemAccount && account.type === 'asset' ? (
                  <div className="mb-4 max-w-sm">
                    <AccountLiquidityField
                      value={account.is_liquid}
                      disabled={updateAccount.isPending}
                      onChange={async (isLiquid) => {
                        try {
                          await updateAccount.mutateAsync({
                            accountId: account.id,
                            data: { is_liquid: isLiquid },
                          })
                          await invalidateLedgerDerivedQueries(queryClient)
                        } catch (error) {
                          toast.error(
                            error instanceof Error ? error.message : 'Failed to update liquidity.'
                          )
                        }
                      }}
                    />
                  </div>
                ) : null}
                <div className="flex shrink-0 flex-col gap-1 pb-3 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
                  <div className="flex flex-col">
                    <h2 className="text-sm font-medium tracking-[-0.02em] text-foreground">
                      {detailView === 'history'
                        ? 'Transaction history'
                        : isCreditCard
                          ? 'Statement activity'
                          : 'Recent transactions'}
                    </h2>
                  </div>

                  <div className="flex shrink-0 items-center gap-2 max-sm:mt-2">
                    {reconcileFlash ? (
                      <div className="text-xs font-normal text-emerald-ink">{reconcileFlash}</div>
                    ) : null}
                    {isSystemAccount ? (
                      isGoalFundingAccount && account.managed_by_goal_id ? (
                        <Link
                          to={`/goals/${account.managed_by_goal_id}`}
                          className="text-xs text-muted-foreground underline-offset-4 hover:text-strong hover:underline"
                        >
                          Managed from its Goal
                        </Link>
                      ) : (
                        <p className="text-xs text-muted-foreground">Managed by Vestry</p>
                      )
                    ) : (
                      <>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          className="h-7 gap-2 rounded-full border-[0.5px] border-black/[0.08] bg-background px-2.5 text-[12px] text-strong shadow-none"
                          onClick={() => {
                            const snap = formatCurrencyAmountForWire(
                              account.current_balance,
                              account.currency_code
                            )
                            expectedBalanceSnapshotStrRef.current = snap
                            reconcileRequestRef.current = null
                            setReconcileAmountValue(snap)
                            setReconcileDate(getLocalDateKey(new Date(), timezone))
                            setBalanceEditOpen(true)
                            setReconcileError(null)
                            setReconcileFlash(null)
                          }}
                        >
                          <HugeiconsIcon
                            icon={MinusPlus02Icon}
                            size={14}
                            strokeWidth={1.7}
                            aria-hidden
                          />
                          {reconcileButtonLabel}
                        </Button>
                      </>
                    )}
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      aria-pressed={detailSidebarOpen}
                      aria-label={
                        detailSidebarOpen ? 'Hide transaction details' : 'Show transaction details'
                      }
                      title={
                        detailSidebarOpen ? 'Hide transaction details' : 'Show transaction details'
                      }
                      onClick={() => {
                        if (detailSidebarOpen) {
                          setActiveTransaction(null)
                          setDetailSidebarOpen(false)
                          return
                        }
                        setDetailSidebarOpen(true)
                      }}
                      className="h-7 w-7 shrink-0 rounded-full border-[0.5px] border-black/[0.08] bg-background p-0 text-muted-foreground shadow-none hover:bg-surface-soft hover:text-strong"
                    >
                      <HugeiconsIcon
                        icon={detailSidebarOpen ? LayoutAlignRightIcon : LayoutAlignLeftIcon}
                        size={16}
                        strokeWidth={1.6}
                        aria-hidden
                      />
                    </Button>
                  </div>
                </div>

                {/* Match CSV review: one empty state when the queue is empty (no sidebar twin). */}
                {detailView !== 'history' &&
                !isCreditCard &&
                visibleTransactions.length === 0 &&
                !activeTransaction ? (
                  <div className="relative flex min-h-0 flex-1 flex-col">
                    <div className="flex min-h-0 flex-1 items-center justify-center px-6 text-center">
                      {transactionsLoading ? (
                        <p className="text-sm text-muted-foreground">Loading transactions…</p>
                      ) : (
                        <div>
                          <HugeiconsIcon
                            icon={CheckmarkCircle02Icon}
                            size={22}
                            strokeWidth={1.5}
                            className="mx-auto text-subtle"
                            aria-hidden
                          />
                          <p className="mt-3 text-sm font-medium text-strong">
                            No transactions found for this account.
                          </p>
                        </div>
                      )}
                    </div>
                  </div>
                ) : (
                  <div className="relative flex min-h-0 flex-1 flex-col xl:flex-row">
                    <div className="relative flex min-h-0 min-w-0 flex-1 flex-col">
                      {isCreditCard && detailView === 'overview' ? (
                        <div className="min-w-0 pt-2">
                          {statementsLoading || transactionsLoading ? (
                            <div className="rounded-xl border border-border/60 bg-background p-8 text-center text-sm text-muted-foreground">
                              Loading statement activity...
                            </div>
                          ) : statementGroups.length === 0 ? (
                            <div className="rounded-xl border border-border/60 bg-background p-8 text-center text-sm text-muted-foreground">
                              No statement cycles found for this card.
                            </div>
                          ) : (
                            <div
                              className="relative"
                              style={
                                {
                                  '--timeline-x': '12px',
                                  '--timeline-node-y': '18px',
                                } as React.CSSProperties
                              }
                            >
                              {statementGroups.map((group, index) => {
                                const { statement, credits, charges, corrections } = group
                                const statementDisplayStatus =
                                  resolveStatementDisplayStatus(statement)
                                const isLastStatement = index >= statementGroups.length - 1
                                const segmentClassName = isLastStatement
                                  ? null
                                  : timelineSegmentClassName(statement.timeline_segment_state)
                                const statementKey = statementKeyFor(statement)
                                const statementTitle = formatStatementTitle(statement)
                                const isStatementCollapsed =
                                  collapsedStatementKeys.has(statementKey)
                                const showStatementDateRange = hoveredStatementKey === statementKey
                                const segmentStyle = {
                                  bottom: 'calc(-1 * var(--timeline-node-y))',
                                } as React.CSSProperties
                                return (
                                  <section
                                    key={statementKey}
                                    className="grid grid-cols-[24px_minmax(0,1fr)] gap-2 bg-transparent"
                                  >
                                    <div className="relative">
                                      {segmentClassName ? (
                                        <span
                                          aria-hidden
                                          className={cn(
                                            'absolute left-[var(--timeline-x)] top-[var(--timeline-node-y)] w-px -translate-x-1/2',
                                            segmentClassName
                                          )}
                                          style={segmentStyle}
                                        />
                                      ) : null}
                                      <div
                                        className="relative h-9 w-full"
                                        onMouseEnter={() => setHoveredStatementKey(statementKey)}
                                        onMouseLeave={() =>
                                          setHoveredStatementKey((current) =>
                                            current === statementKey ? null : current
                                          )
                                        }
                                        onFocus={() => setHoveredStatementKey(statementKey)}
                                        onBlur={() =>
                                          setHoveredStatementKey((current) =>
                                            current === statementKey ? null : current
                                          )
                                        }
                                      >
                                        <span
                                          className={cn(
                                            'absolute left-[var(--timeline-x)] top-1/2 z-10 size-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full border bg-background',
                                            timelineNodeClassName(statement.timeline_node_state)
                                          )}
                                          aria-label={formatStatementDateRange(statement)}
                                        />
                                      </div>
                                    </div>

                                    <div className="min-w-0 pb-5">
                                      {showStatementDateRange ? (
                                        <div className="flex h-9 items-center text-[13px] font-normal text-muted-foreground tabular-nums">
                                          {formatStatementDateRange(statement)}
                                        </div>
                                      ) : (
                                        <div className="flex h-9 items-center justify-between gap-3 overflow-visible px-0">
                                          <div className="min-w-0">
                                            <div className="flex flex-wrap items-center gap-2">
                                              <StatementStatusIcon
                                                progressPercent={
                                                  statementPaymentProgress(
                                                    statement.spending_progress?.cumulative_payments ?? [],
                                                    statement.statement_balance
                                                  ).percent ?? 0
                                                }
                                                status={statementDisplayStatus}
                                              />
                                              <h3 className="text-[14px] font-normal tracking-tight text-foreground">
                                                {statementTitle}
                                              </h3>
                                              <span className="whitespace-nowrap text-[13px] text-muted-foreground tabular-nums">
                                                {formatStatementDueDate(statement)}
                                              </span>
                                              <button
                                                type="button"
                                                className="inline-flex size-5 shrink-0 items-center justify-center text-subtle outline-none transition-colors hover:text-foreground focus-visible:text-foreground"
                                                aria-label={
                                                  isStatementCollapsed
                                                    ? `Expand ${statementTitle}`
                                                    : `Collapse ${statementTitle}`
                                                }
                                                aria-expanded={!isStatementCollapsed}
                                                onClick={() =>
                                                  toggleStatementCollapsed(statementKey)
                                                }
                                              >
                                                <HugeiconsIcon
                                                  icon={ArrowRight01Icon}
                                                  size={14}
                                                  strokeWidth={1.8}
                                                  className={cn(
                                                    'transition-transform duration-150',
                                                    !isStatementCollapsed && 'rotate-90'
                                                  )}
                                                  aria-hidden
                                                />
                                              </button>
                                            </div>
                                          </div>
                                          <div className="flex shrink-0 items-center justify-end gap-4 text-[13px]">
                                            <button
                                              type="button"
                                              className="rounded-full outline-none focus-visible:ring-2 focus-visible:ring-ring"
                                              aria-label={`Statement due details for ${statementTitle}`}
                                              onClick={() => setBreakdownStatement(statement)}
                                            >
                                              <StatementStatusPill
                                                status={statementDisplayStatus}
                                              />
                                            </button>
                                            {paymentStatementId &&
                                            statement.id === paymentStatementId &&
                                            !(
                                              statement.timeline_node_state === 'active' &&
                                              statement.spending_progress
                                            ) ? (
                                              <Button
                                                type="button"
                                                variant="ghost"
                                                size="sm"
                                                className="size-7 p-0 text-muted-foreground shadow-none hover:text-foreground"
                                                onClick={() => openPayDialog(statement)}
                                                aria-label="Record statement payment"
                                                title="Record statement payment"
                                              >
                                                <HugeiconsIcon
                                                  icon={CreditCardIcon}
                                                  size={14}
                                                  strokeWidth={1.8}
                                                  aria-hidden
                                                />
                                              </Button>
                                            ) : null}
                                          </div>
                                        </div>
                                      )}
                                      {!isStatementCollapsed && (
                                        <StatementCycleProgress
                                          statement={statement}
                                          currency={account.currency_code}
                                          onMakePayment={
                                            paymentStatementId &&
                                            statement.id === paymentStatementId
                                              ? () => openPayDialog(statement)
                                              : undefined
                                          }
                                        />
                                      )}
                                      {!isStatementCollapsed ? (
                                        credits.length === 0 &&
                                        charges.length === 0 &&
                                        corrections.length === 0 ? (
                                          <div className="px-5 py-8 text-center text-[13px] text-subtle">
                                            No activity in this cycle.
                                          </div>
                                        ) : (
                                          <div className="flex flex-col">
                                            <StatementActivityGroup
                                              label="Payments & credits"
                                              onBeforeCollapse={preserveScrollRange}
                                              subtotal={statement.credit_activity_total}
                                              amounts={statement.activity_amounts}
                                              transactions={credits}
                                              currencyCode={account.currency_code}
                                              onEdit={activateTransaction}
                                            />
                                            <StatementActivityGroup
                                              label="Charges"
                                              onBeforeCollapse={preserveScrollRange}
                                              subtotal={statement.new_charges_display}
                                              amounts={statement.activity_amounts}
                                              transactions={charges}
                                              currencyCode={account.currency_code}
                                              onEdit={activateTransaction}
                                            />
                                            <StatementActivityGroup
                                              label="Balance corrections"
                                              onBeforeCollapse={preserveScrollRange}
                                              subtotal={statement.correction_activity_total}
                                              amounts={statement.activity_amounts}
                                              transactions={corrections}
                                              currencyCode={account.currency_code}
                                              onEdit={activateTransaction}
                                            />
                                          </div>
                                        )
                                      ) : null}
                                    </div>
                                  </section>
                                )
                              })}
                            </div>
                          )}
                        </div>
                      ) : (
                        // Same bleed pattern as Categories, tighter gutters for account detail density.
                        <div
                          className={cn(
                            'min-w-0 pb-28 pt-1',
                            detailView !== 'history' && '-mx-10 w-[calc(100%+5rem)] px-10'
                          )}
                        >
                          <TransactionActivityTable
                            density="compact"
                            appearance={detailView === 'history' ? 'data-table' : 'activity'}
                            showBalance={detailView === 'history'}
                            emptyMessage="No transactions found for this account."
                            className={
                              detailView === 'history'
                                ? undefined
                                : '[&_tr]:border-0 [&_th]:border-0 [&_td]:border-0'
                            }
                            transactions={paginatedTransactions}
                            categories={categoriesQuery.data?.items}
                            activeTransactionId={
                              detailSidebarOpen ? (activeTransaction?.id ?? null) : null
                            }
                            selectedIds={checkedTransactionIds}
                            accounts={accounts.map((item) => ({
                              id: item.id,
                              name: item.name,
                              card_last4: item.card_last4,
                              card_network: item.card_network,
                              currency_code: item.currency_code,
                              current_balance: item.current_balance,
                            }))}
                            loading={transactionsLoading}
                            onActivate={isSystemAccount ? undefined : activateTransaction}
                            onToggleSelect={toggleCheckedTransaction}
                            onToggleSelectAll={toggleCheckedAllVisible}
                            buttonRefs={queueButtonRefs}
                            edgeBleed={detailView !== 'history'}
                          />
                        </div>
                      )}

                      {(!isCreditCard || detailView === 'history') &&
                      visibleTransactions.length > 0 ? (
                        <div
                          className="absolute bottom-6 left-0 z-40 flex items-center gap-1 rounded-full bg-background/95 p-1.5 pl-4 shadow-[0_1px_2px_rgba(0,0,0,calc(0.06*var(--shadow-strength))),0_10px_30px_-12px_rgba(0,0,0,calc(0.22*var(--shadow-strength)))] backdrop-blur-xl"
                          data-account-pagination-pill
                        >
                          <p className="mr-1 flex items-baseline gap-3 whitespace-nowrap text-[12px] font-medium tabular-nums text-strong">
                            <span>
                              Page {page} of {totalPages}
                            </span>
                            <span className="text-subtle">
                              {visibleTransactions.length.toLocaleString()}{' '}
                              {visibleTransactions.length === 1 ? 'transaction' : 'transactions'}
                            </span>
                          </p>
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={page <= 1}
                            onClick={() => setPage((current) => Math.max(1, current - 1))}
                            className="h-7 rounded-full border-[0.5px] border-black/[0.08] bg-background px-2.5 text-[12px] text-strong shadow-none"
                          >
                            Previous
                          </Button>
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={page >= totalPages}
                            onClick={() => setPage((current) => Math.min(totalPages, current + 1))}
                            className="h-7 rounded-full border-[0.5px] border-black/[0.08] bg-background px-2.5 text-[12px] text-strong shadow-none"
                          >
                            Next
                          </Button>
                        </div>
                      ) : null}
                    </div>

                    <aside
                      aria-label="Selected transaction"
                      aria-hidden={!detailSidebarOpen}
                      inert={!detailSidebarOpen ? true : undefined}
                      className={cn(
                        'relative flex min-h-0 flex-col overflow-hidden border-t border-border-soft xl:shrink-0 xl:border-t-0',
                        reduceMotion
                          ? 'transition-none'
                          : 'transition-[width,min-height,max-height,flex-grow,flex-basis,border-color] duration-300 ease-in-out',
                        detailSidebarOpen
                          ? 'min-h-[240px] flex-[1.1_1_0%] xl:w-[clamp(420px,35%,520px)] xl:min-h-0 xl:flex-none'
                          : 'pointer-events-none min-h-0 max-h-0 flex-none border-transparent xl:max-h-none xl:w-0'
                      )}
                    >
                      <div className="flex min-h-0 min-w-[min(100%,clamp(420px,35%,520px))] flex-1 flex-col xl:min-w-[clamp(420px,35%,520px)]">
                        {activeTransaction ? (
                          <AccountTransactionDetailSidebar
                            transaction={activeTransaction}
                            categoryOptions={categoriesQuery.data?.items ?? []}
                            reduceMotion={reduceMotion}
                          />
                        ) : (
                          <TransactionReviewDetailEmpty
                            title="No transaction selected"
                            description="Select a row to review details."
                          />
                        )}
                      </div>
                    </aside>
                  </div>
                )}

                {statementToPay &&
                paymentStatementId &&
                statementToPay.id === paymentStatementId ? (
                  <CreditCardRepaymentDialog
                    open
                    cardAccount={account}
                    fundingAccounts={fundingAccounts}
                    defaultFundingAccountId={creditCard?.default_funding_account_id}
                    cycleStartDate={statementToPay.cycle_start_date}
                    closingDate={statementToPay.closing_date}
                    dueDate={statementToPay.due_date}
                    paymentDate={localIsoDate(new Date(), timezone)}
                    minimumAmount={statementToPay.minimum_remaining_due}
                    minimumAvailable={statementToPay.minimum_payment_available}
                    remainingAmount={statementToPay.remaining_due}
                    remainingAvailable={statementToPay.full_payment_available}
                    onPreview={(draft) =>
                      customFetch<CreditCardRepaymentPreview>(
                        `/accounts/${account.id}/statements/${statementToPay.id}/payment-preview`,
                        {
                          method: 'POST',
                          body: {
                            mode: draft.mode === 'remaining' ? 'full' : draft.mode,
                            custom_amount: draft.mode === 'custom' ? draft.paymentAmount : null,
                            funding_account_id: draft.fundingAccountId,
                            funding_amount: draft.fundingAmount,
                          },
                        }
                      )
                    }
                    busy={payBusy}
                    error={payError}
                    onOpenChange={(next) => {
                      if (!next && payBusy) return
                      if (!next) {
                        setStatementToPay(null)
                        setPayError(null)
                        payIdempotencyKeyRef.current = null
                      }
                    }}
                    onSubmit={submitStatementPayment}
                  />
                ) : null}

                <StatementBreakdownDialog
                  open={breakdownStatement !== null}
                  statement={
                    breakdownStatement?.id
                      ? (statements.find((item) => item.id === breakdownStatement.id) ??
                        breakdownStatement)
                      : breakdownStatement
                  }
                  currencyCode={account.currency_code}
                  title={
                    breakdownStatement
                      ? formatStatementTitle(breakdownStatement)
                      : 'Statement details'
                  }
                  dateRangeLabel={
                    breakdownStatement ? formatStatementDateRange(breakdownStatement) : ''
                  }
                  carryForwardBusy={
                    Boolean(breakdownStatement?.id) &&
                    carryForwardBusyStatementId === breakdownStatement?.id
                  }
                  onToggleCarryForward={(statement, disabled) => {
                    void updateStatementCarryForward(statement, disabled)
                  }}
                  manualCloseBusy={
                    Boolean(breakdownStatement?.id) &&
                    manualCloseBusyStatementId === breakdownStatement?.id
                  }
                  manualCloseError={
                    breakdownStatement?.id &&
                    manualCloseError?.statementId === breakdownStatement.id
                      ? manualCloseError.message
                      : null
                  }
                  onOpenChange={(next) => {
                    if (!next) setBreakdownStatement(null)
                  }}
                  onCloseStatement={(statement) => {
                    void updateStatementManualClose(statement, true)
                  }}
                  onReopenStatement={(statement) => {
                    void updateStatementManualClose(statement, false)
                  }}
                  formatManualCloseDate={formatTimelineDateLabel}
                />

                <BalanceReconciliationDialog
                  open={balanceEditOpen}
                  account={account}
                  title={reconcileTitle}
                  description={reconcileDescription}
                  currentBalance={account.current_balance}
                  targetBalanceValue={reconcileAmountValue}
                  currency={account.currency_code}
                  inputStep={accountInputStep}
                  date={reconcileDate}
                  note={reconcileNotes}
                  inputRef={targetAmountInputRef}
                  busy={reconcileBusy}
                  error={reconcileError}
                  onOpenChange={(next) => {
                    if (!next && reconcileBusy) return
                    setBalanceEditOpen(next)
                    if (!next) setReconcileError(null)
                  }}
                  onTargetBalanceChange={setReconcileAmountValue}
                  onDateChange={setReconcileDate}
                  onNoteChange={setReconcileNotes}
                  onSubmit={submitReconcile}
                />
              </div>
            </div>
          </div>
        </main>
      </div>
    </div>
  )
}
