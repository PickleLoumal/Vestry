import { AccountLiquidityField } from '@/components/accounts/AccountLiquidityField'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import {
  Archive03Icon,
  CheckmarkCircle02Icon,
  CreditCardIcon,
  Delete02Icon,
  LayoutAlignLeftIcon,
  LayoutAlignRightIcon,
  MinusPlus02Icon,
  MoreHorizontalIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { ArrowDownIcon } from '@radix-ui/react-icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useReducedMotion } from 'framer-motion'
import { ChevronRight } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { toast } from 'sonner'

import { AccountCardDesignControl } from '@/components/accounts/AccountCardArtPicker'
import { AccountCardDetailFace } from '@/components/accounts/AccountCardDetailFace'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { BalanceReconciliationDialog } from '@/components/accounts/BalanceReconciliationDialog'
import {
  CreditCardRepaymentDialog,
  type CreditCardRepaymentDraft,
  type CreditCardRepaymentResult,
  type CreditCardRepaymentPreview,
} from '@/components/accounts/CreditCardRepaymentDialog'
import { StatementBreakdownDialog } from '@/components/accounts/StatementBreakdownDialog'
import { StatementStatusIcon } from '@/components/accounts/StatementStatusIcon'
import { StatementStatusPill } from '@/components/accounts/StatementStatusPill'
import {
  ACCOUNT_BALANCE_TYPOGRAPHY,
  MoneyParts,
  moneyDisplayString,
} from '@/components/common/MoneyParts'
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
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { Textarea } from '@/components/ui/textarea'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { WORKSPACE_FORM_OVERLAY_CLASS } from '@/components/ui/workspace-form-dialog'
import { useCategories } from '@/features/categories/hooks'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import {
  type CreateAccountCardNetwork,
  CreateAccountMorphingForm,
  type CreateAccountMorphingSubmitData,
} from '@/pages/AccountsPage/CreateAccountMorphingForm'
import { type AccountUpdateRequest, ApiError, customFetch } from '@/shared/api'
import { getListAccountsAccountsGetQueryKey } from '@/shared/api/generated/endpoints/accounts/accounts'
import {
  useDeleteAccountAccountsAccountIdDelete,
  useListAccountsAccountsGet,
  useUpdateAccountAccountsAccountIdPut,
} from '@/shared/api/generated/endpoints/accounts/accounts'
import type { CreditCardStatementResponse } from '@/shared/api/generated/model/creditCardStatementResponse'
import {
  currencyAmountInputToWire,
  currencyInputStep,
  currencyMoneyOptions,
  formatCurrencyAmountForWire,
} from '@/shared/currencyMoney'

type ReconciliationRecord = {
  id: string
  account_id: string
  currency: string
  balance_before: number
  target_balance: number
  difference_amount: number
  balance_after: number
  correction_transaction_id: string | null
  status: string
  notes: string | null
  trigger_source: string
  created_at: string
}

type TargetBalanceReconcileResponse = {
  reconciliation: ReconciliationRecord
  idempotent_retry: boolean
}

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
  autopay_mode?: string | null
  minimum_payment_rule?: string | null
  minimum_payment_fixed_amount?: number | null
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

type PaymentProgressKind = CreditCardStatement['payment_progress_kind']
type StatementDisplayStatus = 'open' | 'paid' | 'closed' | 'overdue' | 'unpaid' | 'partially paid'
type TimelineState = 'pending' | 'active' | 'inactive'

type CreditCardProfileUpdatePayload = NonNullable<AccountUpdateRequest['credit_card']> & {
  default_funding_account_id?: string
}

type AccountSettingsUpdatePayload = Omit<AccountUpdateRequest, 'account_type'> & {
  account_type?: 'asset' | 'liability' | 'credit_card'
  credit_card?: CreditCardProfileUpdatePayload | null
}

const EMPTY_STATEMENTS: CreditCardStatement[] = []

function isCardNetworkOption(value: string | null | undefined): value is CreateAccountCardNetwork {
  return (
    value === 'generic' ||
    value === 'visa' ||
    value === 'mastercard' ||
    value === 'amex' ||
    value === 'unionpay' ||
    value === 'jcb'
  )
}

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
  if (statement.cycle_state === 'manually_closed') return 'closed'
  if (statement.reminder_state === 'overdue') return 'overdue'
  if (statement.obligation_state === 'partially_paid') return 'partially paid'
  return 'unpaid'
}

function timelineNodeClassName(state?: TimelineState | null): string {
  if (state === 'active') return 'border-emerald-400 bg-emerald-400'
  if (state === 'pending') return 'border-zinc-300 bg-white'
  return 'border-zinc-400 bg-white'
}

function timelineSegmentClassName(state?: TimelineState | null): string | null {
  if (state === 'active') return 'bg-emerald-400'
  if (state === 'inactive') return 'bg-zinc-200'
  return 'border-l border-dashed border-zinc-300'
}

function dueAmountUnderlineClassName(state?: TimelineState | null): string {
  if (state === 'active') return 'decoration-emerald-400 group-hover:decoration-emerald-500'
  return 'decoration-zinc-300 group-hover:decoration-zinc-700'
}

function PaymentProgressRing({
  paidPercent,
  state,
}: {
  kind: PaymentProgressKind
  paidPercent: number
  overpaidPercent?: number | null
  state?: TimelineState | null
}) {
  return (
    <svg className="size-4" viewBox="0 0 16 16" aria-hidden>
      <title>Payment progress</title>
      <circle cx="8" cy="8" r="5.8" fill="none" strokeWidth="1.4" className="stroke-zinc-200" />
      <circle
        cx="8"
        cy="8"
        r="5.8"
        fill="none"
        strokeWidth="1.7"
        pathLength="100"
        strokeDasharray={`${paidPercent} 100`}
        transform="rotate(-90 8 8)"
        className={state === 'active' ? 'stroke-emerald-500' : 'stroke-zinc-500'}
      />
    </svg>
  )
}

function UtilizationProgressRing({ value }: { value: number }) {
  const arc = value
  const strokeClassName = value >= 80 ? 'stroke-zinc-900' : 'stroke-zinc-500'

  return (
    <span className="inline-flex size-4 shrink-0 items-center justify-center">
      <svg className="size-4 overflow-visible" viewBox="0 0 16 16" aria-hidden>
        <title>Credit utilization</title>
        <circle cx="8" cy="8" r="5.8" fill="none" strokeWidth="1.4" className="stroke-zinc-200" />
        {arc > 0 ? (
          <circle
            cx="8"
            cy="8"
            r="5.8"
            fill="none"
            pathLength="100"
            strokeDasharray={`${arc} 100`}
            strokeLinecap="round"
            strokeWidth="1.7"
            className={strokeClassName}
            transform="rotate(-90 8 8)"
          />
        ) : null}
      </svg>
    </span>
  )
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
        canActivate ? 'cursor-pointer hover:bg-zinc-50/60' : 'cursor-default'
      )}
      onClick={() => {
        if (canActivate) onEdit?.(transaction)
      }}
    >
      <TableCell className="w-[30%] min-w-0 py-1.5 pl-4 pr-3 align-middle">
        <div
          className={cn(
            'truncate text-[13px] font-normal leading-snug',
            readOnly ? 'text-zinc-500' : 'text-zinc-900'
          )}
        >
          {transaction.description || (readOnly ? 'Balance reconciliation' : '—')}
        </div>
      </TableCell>
      <TableCell className="w-24 py-1.5 pl-3 pr-3 align-middle text-[13px] tabular-nums text-zinc-900">
        {formatActivityDate(transaction.date)}
      </TableCell>
      <TableCell className="w-[24%] py-1.5 pl-3 pr-3 align-middle">
        <span className="block truncate text-[13px] leading-snug text-zinc-900">
          {categoryLabel ?? '—'}
        </span>
      </TableCell>
      <TableCell className="w-[22%] py-1.5 pl-3 pr-3 align-middle">
        <span className="block truncate text-[13px] leading-snug text-zinc-900">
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
                  readOnly ? 'text-zinc-500' : 'text-zinc-900'
                )}
              >
                Sent{' '}
                <MoneyParts
                  amount={sentAmount}
                  currency={sentCurrency}
                  options={currencyMoneyOptions(sentCurrency)}
                />
              </div>
              <div className="mt-0.5 text-[10px] text-zinc-400">
                Received{' '}
                <MoneyParts
                  amount={receivedAmount}
                  currency={receivedCurrency}
                  options={currencyMoneyOptions(receivedCurrency)}
                />
              </div>
              {fxGainLossCurrency && fxGainLossAmount != null ? (
                <div className="mt-0.5 text-[10px] text-zinc-400">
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
                  className="shrink-0 text-[11px] text-zinc-400"
                />
              ) : null}
              <div
                className={cn(
                  'text-[14px] font-normal tracking-tight',
                  readOnly ? 'text-zinc-500' : 'text-zinc-900'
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
  const accountLabel =
    transaction.source_account || transaction.destination_account
      ? [transaction.source_account, transaction.destination_account].filter(Boolean).join(' → ')
      : '—'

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
        canActivate ? 'cursor-pointer hover:bg-zinc-50/60' : 'cursor-default'
      )}
      onClick={() => {
        if (canActivate) onEdit?.(transaction)
      }}
    >
      <TableCell className="min-w-0 py-1.5 pl-4 pr-3 align-middle">
        <div
          className={cn(
            'truncate text-[13px] font-normal leading-snug',
            readOnly ? 'text-zinc-500' : 'text-zinc-900'
          )}
        >
          {transaction.description || (readOnly ? 'Balance reconciliation' : '—')}
        </div>
      </TableCell>
      <TableCell className="py-1.5 pl-3 pr-3 align-middle text-[13px] tabular-nums text-zinc-900">
        {formatActivityDate(transaction.date)}
      </TableCell>
      <TableCell className="py-1.5 pl-3 pr-3 align-middle">
        <span className="block truncate text-[13px] leading-snug text-zinc-900">
          {categoryLabel ?? '—'}
        </span>
      </TableCell>
      <TableCell className="py-1.5 pl-3 pr-3 align-middle">
        <span className="block truncate text-[13px] leading-snug text-zinc-900">
          {accountLabel}
        </span>
      </TableCell>
      <TableCell className="py-1.5 pl-3 pr-4 text-right align-middle">
        <div className="flex items-baseline justify-end gap-1.5 whitespace-nowrap tabular-nums">
          {originalAmount != null && originalCurrency ? (
            <MoneyParts
              amount={originalAmount}
              currency={originalCurrency}
              options={currencyMoneyOptions(originalCurrency)}
              className="shrink-0 text-[11px] text-zinc-400"
            />
          ) : null}
          <span
            className={cn(
              'text-[14px] font-normal tracking-tight',
              readOnly ? 'text-zinc-500' : 'text-zinc-900'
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
  defaultOpen = true,
}: {
  label: string
  subtotal: number
  amounts: Record<string, number>
  transactions: TransactionResponse[]
  currencyCode: string
  onEdit?: (transaction: TransactionResponse) => void
  defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  if (transactions.length === 0) return null

  return (
    <div className="py-1">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex min-h-8 w-full items-center justify-between gap-3 rounded-lg bg-zinc-100/80 px-4 py-1.5 text-left transition-colors hover:bg-zinc-100"
        aria-expanded={open}
      >
        <span className="flex items-center gap-2">
          <ChevronRight
            className={cn(
              'size-3 shrink-0 text-zinc-400 transition-transform',
              open && 'rotate-90'
            )}
            strokeWidth={2}
            aria-hidden
          />
          <span className="text-[13px] font-normal text-zinc-700">{label}</span>
          <span className="text-[12px] tabular-nums text-zinc-500">{transactions.length}</span>
        </span>
        <MoneyParts
          amount={subtotal}
          currency={currencyCode}
          sign={subtotal > 0 ? '+' : ''}
          options={currencyMoneyOptions(currencyCode)}
          className="text-[12px] text-zinc-500"
        />
      </button>
      {open ? (
        <Table className="mt-1 table-fixed">
          <colgroup>
            <col className="w-[30%]" />
            <col className="w-[10%]" />
            <col className="w-[24%]" />
            <col className="w-[22%]" />
            <col className="w-[14%]" />
          </colgroup>
          <TableHeader className="[&_tr]:border-0">
            <TableRow className="border-0 hover:bg-transparent">
              <TableHead className="h-7 pl-4 pr-3 text-[11px] font-normal text-zinc-400">
                Description
              </TableHead>
              <TableHead className="h-7 px-3 text-[11px] font-normal text-zinc-400">Date</TableHead>
              <TableHead className="h-7 px-3 text-[11px] font-normal text-zinc-400">
                Category
              </TableHead>
              <TableHead className="h-7 px-3 text-[11px] font-normal text-zinc-400">
                Account
              </TableHead>
              <TableHead className="h-7 pl-3 pr-4 text-right text-[11px] font-normal text-zinc-400">
                Amount
              </TableHead>
            </TableRow>
          </TableHeader>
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
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const [balanceEditOpen, setBalanceEditOpen] = useState(false)
  const [reconcileAmountValue, setReconcileAmountValue] = useState('')
  const timezone = useProfileTimezone()
  const [reconcileDate, setReconcileDate] = useState(() => getLocalDateKey(new Date(), timezone))
  const [reconcileNotes, setReconcileNotes] = useState('')
  const [reconcileBusy, setReconcileBusy] = useState(false)
  const [reconcileFlash, setReconcileFlash] = useState<string | null>(null)
  const [reconcileError, setReconcileError] = useState<string | null>(null)
  const [settingsEditOpen, setSettingsEditOpen] = useState(false)
  const [archiveBusy, setArchiveBusy] = useState(false)
  const [accountActionsOpen, setAccountActionsOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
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
  const [carryForwardDialogStatement, setCarryForwardDialogStatement] =
    useState<CreditCardStatement | null>(null)
  const [carryForwardNote, setCarryForwardNote] = useState('')
  const [carryForwardBusy, setCarryForwardBusy] = useState(false)
  const [carryForwardBusyStatementId, setCarryForwardBusyStatementId] = useState<string | null>(
    null
  )
  const [carryForwardError, setCarryForwardError] = useState<string | null>(null)
  const [manualCloseBusyStatementId, setManualCloseBusyStatementId] = useState<string | null>(null)
  const [manualCloseError, setManualCloseError] = useState<{
    statementId: string
    message: string
  } | null>(null)

  const { data: accountsRes } = useListAccountsAccountsGet()
  const categoriesQuery = useCategories()
  const updateAccount = useUpdateAccountAccountsAccountIdPut()
  const deleteAccount = useDeleteAccountAccountsAccountIdDelete()
  const accounts = accountsRes?.data ?? []

  const toggleStatementCollapsed = (statementKey: string) => {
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

  const account = useMemo(() => accounts.find((a) => a.id === id), [accounts, id])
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

  const statementsQueryKey = ['accounts', accountId, 'statements']
  const { data: statementsData, isLoading: statementsLoading } = useQuery({
    queryKey: statementsQueryKey,
    enabled: Boolean(accountId && isCreditCardAccount),
    queryFn: () => {
      if (!accountId) throw new Error('Account id is required to load statements.')
      return customFetch<CreditCardStatement[]>(`/accounts/${accountId}/statements`, {
        method: 'GET',
      })
    },
  })
  const statements = statementsData ?? EMPTY_STATEMENTS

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

  const totalPages = Math.max(1, Math.ceil(accountTransactions.length / pageSize) || 1)
  const paginatedTransactions = useMemo(() => {
    const start = (page - 1) * pageSize
    return accountTransactions.slice(start, start + pageSize)
  }, [accountTransactions, page])

  useEffect(() => {
    if (!activeTransaction) return
    const next = accountTransactions.find((tx) => tx.id === activeTransaction.id) ?? null
    if (!next) {
      setActiveTransaction(null)
      return
    }
    if (next !== activeTransaction) setActiveTransaction(next)
  }, [accountTransactions, activeTransaction])

  const { data: activitySummary } = useQuery({
    queryKey: ['accounts', accountId, 'activity-summary'],
    enabled: Boolean(accountId),
    queryFn: () =>
      customFetch<{ inflow: number; outflow: number; month_change_percent: number | null }>(
        `/accounts/${accountId}/activity-summary`
      ),
  })
  const statementCollapseDefaultSignatureRef = useRef<string | null>(null)
  const expectedBalanceSnapshotStrRef = useRef<string | null>(null)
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

  const momChange = { pct: activitySummary?.month_change_percent ?? null }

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
  const inflow = activitySummary?.inflow
  const outflow = activitySummary?.outflow
  const utilizationPct =
    typeof creditCard?.utilization_pct === 'number' ? creditCard.utilization_pct : null
  const reconcileButtonLabel = isCreditCard ? 'Adjust current balance' : 'Reconcile balance'
  const reconcileTitle = isCreditCard ? 'Adjust current card balance' : 'Reconcile current balance'
  const reconcileDescription = isCreditCard
    ? 'Enter the signed current credit-card balance as the bank presents it. This balance includes installment commitments that already occupy your available credit.'
    : 'Enter the current balance from your external record. If it differs from the ledger, a correction entry is posted.'

  function openSettingsEditor() {
    setSettingsEditOpen(true)
  }

  async function submitAccountSettings(data: CreateAccountMorphingSubmitData) {
    if (!account) return
    const nextAccountType = data.accountType
    const updatePayload: AccountSettingsUpdatePayload = {
      name: data.name,
      ...(nextAccountType !== account.type ? { account_type: nextAccountType } : {}),
      ...(data.currencyCode !== account.currency_code ? { currency_code: data.currencyCode } : {}),
      include_net_worth: data.includeNetWorth,
      liquidity_class: data.liquidityClass,
      debt_class: data.debtClass,
      notes: data.notes,
      card_network: data.cardNetwork,
      card_last4: data.cardLast4 ?? null,
      credit_card:
        nextAccountType === 'credit_card'
          ? {
              ...(account.credit_card?.issuer ? { issuer: account.credit_card.issuer } : {}),
              ...data.creditCard,
            }
          : null,
    }
    try {
      await updateAccount.mutateAsync({
        accountId: account.id,
        data: updatePayload,
      })
      await invalidateLedgerDerivedQueries(queryClient)
      toast.success('Card settings updated.')
      setSettingsEditOpen(false)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Failed to update card settings.')
    }
  }

  async function submitAccountDeletion() {
    if (!account || deleteAccount.isPending) return
    setDeleteError(null)
    try {
      await deleteAccount.mutateAsync({ accountId: account.id })
      await queryClient.invalidateQueries({
        queryKey: getListAccountsAccountsGetQueryKey(),
      })
      await invalidateLedgerDerivedQueries(queryClient)
      toast.success('Account deleted.', { description: account.name })
      setDeleteOpen(false)
      navigate('/accounts', { replace: true })
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        setDeleteError(
          'This account has financial history or active dependencies and cannot be deleted.'
        )
        return
      }
      setDeleteError(error instanceof Error ? error.message : 'Failed to delete account.')
    }
  }

  async function submitAccountArchive() {
    if (!account || archiveBusy) return
    setArchiveBusy(true)
    try {
      await customFetch(`/accounts/${account.id}/archive`, { method: 'POST' })
      await queryClient.invalidateQueries({
        queryKey: getListAccountsAccountsGetQueryKey(),
      })
      await invalidateLedgerDerivedQueries(queryClient)
      toast.success('Account archived.', { description: account.name })
      navigate('/accounts', { replace: true })
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Failed to archive account.')
    } finally {
      setArchiveBusy(false)
    }
  }

  async function submitReconcile() {
    if (!account) return
    setReconcileFlash(null)
    setReconcileError(null)
    const targetWire = currencyAmountInputToWire(reconcileAmountValue, account.currency_code)
    if (!targetWire) {
      setReconcileError('Enter a valid amount.')
      return
    }
    const expectedWire = expectedBalanceSnapshotStrRef.current
    if (!expectedWire) {
      setReconcileError('Session expired. Close and open reconcile again.')
      return
    }
    setReconcileBusy(true)
    try {
      await customFetch<TargetBalanceReconcileResponse>(
        `/accounts/${account.id}/reconciliations/target-balance`,
        {
          method: 'POST',
          body: {
            target_balance: targetWire,
            currency: account.currency_code,
            expected_current_balance: expectedWire,
            idempotency_key: crypto.randomUUID(),
            date: reconcileDate,
            notes: reconcileNotes.trim() ? reconcileNotes.trim() : null,
          },
        }
      )
      await queryClient.invalidateQueries({
        queryKey: getListAccountsAccountsGetQueryKey(),
      })
      await invalidateLedgerDerivedQueries(queryClient)
      await queryClient.invalidateQueries({
        queryKey: ['accounts', account.id, 'reconciliations'],
      })
      setReconcileFlash('Balance reconciled.')
      setBalanceEditOpen(false)
      setReconcileNotes('')
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const body = e.body as {
          detail?: { error?: string; current_balance?: number }
        }
        const cur = body?.detail?.current_balance
        await queryClient.invalidateQueries({
          queryKey: getListAccountsAccountsGetQueryKey(),
        })
        await invalidateLedgerDerivedQueries(queryClient)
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
    setStatementToPay(statement)
    setPayError(null)
    payIdempotencyKeyRef.current = crypto.randomUUID()
  }

  async function submitStatementPayment(
    draft: CreditCardRepaymentDraft
  ): Promise<CreditCardRepaymentResult | null> {
    if (!account || !statementToPay?.id) return null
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

  async function updateStatementCarryForward(
    statement: CreditCardStatement,
    disabled: boolean,
    note?: string | null
  ) {
    if (!account || !statement.id) return
    setCarryForwardBusy(true)
    setCarryForwardBusyStatementId(statement.id)
    setCarryForwardError(null)
    try {
      await customFetch<CreditCardStatement>(
        `/accounts/${account.id}/statements/${statement.id}/carry-forward`,
        {
          method: 'PATCH',
          body: {
            disabled,
            note: disabled ? note?.trim() || null : null,
          },
        }
      )
      await queryClient.invalidateQueries({
        queryKey: getListAccountsAccountsGetQueryKey(),
      })
      await queryClient.invalidateQueries({ queryKey: statementsQueryKey })
      await invalidateLedgerDerivedQueries(queryClient)
      if (disabled) {
        setCarryForwardDialogStatement(null)
        setCarryForwardNote('')
      }
    } catch (error) {
      setCarryForwardError(
        error instanceof Error ? error.message : 'Failed to update carry forward.'
      )
    } finally {
      setCarryForwardBusy(false)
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
    <div className="flex min-h-0 flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Accounts', to: '/accounts' }, { label: account.name }]}
      />

      {/* px-10 leaves room for the queue's 32px hover bleed plus an 8px gap from the card edge. */}
      <main className="flex min-h-0 flex-1 flex-col overflow-hidden px-10 py-6 select-none [&_input]:select-text [&_textarea]:select-text lg:py-8">
        {/* New Header Section */}
        <div className="mb-4 flex shrink-0 flex-col gap-12 rounded-[24px] bg-gradient-to-b from-zinc-100/70 to-zinc-50/40 p-8 xl:mb-6 xl:flex-row xl:items-center">
          {/* Left: Card */}
          <div className="w-[320px] shrink-0">
            <AccountCardDetailFace key={account.id} account={account} />
            <div className="mt-2 flex justify-center">
              <AccountCardDesignControl accountId={account.id} />
            </div>
          </div>

          {/* Middle: Balance & Flow */}
          <div className="flex flex-col justify-center xl:px-8 xl:border-r border-zinc-300/50 flex-1">
            <div className="text-zinc-600 text-[15px] mb-1">Balance</div>
            <div
              className={cn(
                ACCOUNT_BALANCE_TYPOGRAPHY,
                'text-[40px] text-zinc-900 mb-2 leading-none'
              )}
            >
              <MoneyParts
                amount={account.current_balance}
                currency={account.currency_code}
                options={currencyMoneyOptions(account.currency_code)}
                minorClassName="text-[24px] text-zinc-600"
                currencyClassName="text-[18px] text-zinc-500"
              />
            </div>
            {momChange.pct == null ? (
              <div className="mb-8 text-sm font-normal text-zinc-400">MoM —</div>
            ) : (
              <div
                className={cn(
                  'mb-8 flex items-center gap-1.5 text-sm font-normal tabular-nums',
                  momChange.pct >= 0 ? 'text-emerald-600' : 'text-red-600'
                )}
              >
                <ArrowDownIcon
                  className={cn('size-4 shrink-0', momChange.pct >= 0 && 'rotate-180')}
                  aria-hidden
                />
                <span>
                  MoM {momChange.pct >= 0 ? '+' : ''}
                  {momChange.pct.toFixed(2)}%
                </span>
              </div>
            )}

            <div className="flex gap-12">
              <div>
                <div className="text-zinc-500 text-xs mb-1.5 font-normal">Money in</div>
                <div className="font-normal text-zinc-900">
                  <MoneyParts
                    amount={inflow ?? '—'}
                    currency={account.currency_code}
                    options={currencyMoneyOptions(account.currency_code)}
                  />
                </div>
              </div>
              <div>
                <div className="text-zinc-500 text-xs mb-1.5 font-normal">Money out</div>
                <div className="font-normal text-zinc-900">
                  <MoneyParts
                    amount={outflow ?? '—'}
                    currency={account.currency_code}
                    options={currencyMoneyOptions(account.currency_code)}
                  />
                </div>
              </div>
            </div>
          </div>

          {/* Right: credit profile */}
          <div className="flex flex-1 flex-col justify-center min-w-0">
            {isCreditCard ? (
              <section aria-label="Credit card profile" className="flex flex-col gap-5">
                <div className="flex items-baseline justify-between gap-4">
                  <h2 className="text-[15px] font-normal tracking-tight text-zinc-900">
                    Credit profile
                  </h2>
                  <span className="text-xs text-zinc-500">
                    {creditCard?.next_statement_cycle_start && creditCard?.next_statement_cycle_end
                      ? `Cycle ${creditCard.next_statement_cycle_start} – ${creditCard.next_statement_cycle_end}`
                      : 'Statement cycle unavailable'}
                  </span>
                </div>

                <dl className="flex flex-col">
                  <div className="flex items-baseline justify-between gap-6 py-2">
                    <dt className="text-sm text-zinc-500">Current cycle forecast</dt>
                    <dd className="text-right text-2xl font-normal tracking-tight text-zinc-900 tabular-nums">
                      {typeof creditCard?.next_statement_amount === 'number' ? (
                        <MoneyParts
                          amount={creditCard.next_statement_amount}
                          currency={account.currency_code}
                          options={currencyMoneyOptions(account.currency_code)}
                        />
                      ) : (
                        '—'
                      )}
                    </dd>
                  </div>

                  <div className="flex items-baseline justify-between gap-6 py-2">
                    <dt className="text-sm text-zinc-500">This cycle new</dt>
                    <dd className="text-right text-sm font-normal text-zinc-900 tabular-nums">
                      {typeof creditCard?.next_statement_new_charges === 'number' ? (
                        <MoneyParts
                          amount={creditCard.next_statement_new_charges}
                          currency={account.currency_code}
                          options={currencyMoneyOptions(account.currency_code)}
                        />
                      ) : (
                        '—'
                      )}
                    </dd>
                  </div>

                  <div className="flex items-baseline justify-between gap-6 py-2">
                    <dt className="text-sm text-zinc-500">Credit limit</dt>
                    <dd className="text-right text-sm font-normal text-zinc-900 tabular-nums">
                      {typeof creditCard?.credit_limit === 'number' ? (
                        <MoneyParts
                          amount={creditCard.credit_limit}
                          currency={account.currency_code}
                          options={currencyMoneyOptions(account.currency_code)}
                        />
                      ) : (
                        '—'
                      )}
                    </dd>
                  </div>

                  <div className="flex items-baseline justify-between gap-6 py-2">
                    <dt className="text-sm text-zinc-500">Available credit</dt>
                    <dd className="text-right text-sm font-normal text-zinc-900 tabular-nums">
                      {typeof creditCard?.available_credit === 'number' ? (
                        <MoneyParts
                          amount={creditCard.available_credit}
                          currency={account.currency_code}
                          options={currencyMoneyOptions(account.currency_code)}
                        />
                      ) : (
                        '—'
                      )}
                    </dd>
                  </div>

                  <div className="flex items-baseline justify-between gap-6 py-2">
                    <dt className="text-sm text-zinc-500">Utilization</dt>
                    <dd className="flex min-w-[180px] items-center justify-end gap-2 text-right text-sm font-normal text-zinc-900 tabular-nums">
                      {utilizationPct == null ? (
                        '—'
                      ) : (
                        <>
                          <UtilizationProgressRing value={utilizationPct} />
                          <span>{creditCard?.utilization_pct?.toFixed(1)}%</span>
                        </>
                      )}
                    </dd>
                  </div>
                </dl>
              </section>
            ) : null}
          </div>
        </div>

        <div className="flex min-h-0 flex-1 flex-col">
          {isSystemAccount && account.type === 'asset' ? (
            <div className="mb-4 max-w-sm">
              <AccountLiquidityField
                value={account.liquidity_class ?? 'unclassified'}
                disabled={updateAccount.isPending}
                onChange={async (liquidityClass) => {
                  try {
                    await updateAccount.mutateAsync({
                      accountId: account.id,
                      data: { liquidity_class: liquidityClass },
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
              <h2 className="text-sm font-medium tracking-[-0.02em] text-zinc-950">
                {isCreditCard ? 'Statement activity' : 'Recent transactions'}
              </h2>
            </div>

            <div className="flex shrink-0 items-center gap-2 max-sm:mt-2">
              {reconcileFlash ? (
                <div className="text-xs font-normal text-emerald-600">{reconcileFlash}</div>
              ) : null}
              {isSystemAccount ? (
                isGoalFundingAccount && account.managed_by_goal_id ? (
                  <Link
                    to={`/goals/${account.managed_by_goal_id}`}
                    className="text-xs text-zinc-500 underline-offset-4 hover:text-zinc-800 hover:underline"
                  >
                    Managed from its Goal
                  </Link>
                ) : (
                  <p className="text-xs text-zinc-500">Managed by Vestry</p>
                )
              ) : (
                <>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-7 gap-2 rounded-full border-[0.5px] border-black/[0.08] bg-white px-2.5 text-[12px] text-zinc-700 shadow-none"
                    onClick={openSettingsEditor}
                  >
                    <HugeiconsIcon icon={CreditCardIcon} size={14} strokeWidth={1.7} aria-hidden />
                    Card setup
                  </Button>
                  <Popover open={accountActionsOpen} onOpenChange={setAccountActionsOpen}>
                    <PopoverTrigger asChild>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        aria-label="Account actions"
                        className="h-7 w-7 shrink-0 rounded-full border-[0.5px] border-black/[0.08] bg-white p-0 text-zinc-500 shadow-none hover:bg-zinc-50 hover:text-zinc-700"
                      >
                        <HugeiconsIcon
                          icon={MoreHorizontalIcon}
                          size={14}
                          strokeWidth={1.7}
                          aria-hidden
                        />
                      </Button>
                    </PopoverTrigger>
                    <VestrySelectionMenuContent align="end" sideOffset={6} className="pt-1 pb-1">
                      <VestrySelectionMenuOption
                        icon={
                          <HugeiconsIcon
                            icon={Archive03Icon}
                            size={14}
                            strokeWidth={1.7}
                            aria-hidden
                          />
                        }
                        label={archiveBusy ? 'Archiving…' : 'Archive account'}
                        selected={false}
                        disabled={archiveBusy}
                        onSelect={() => {
                          setAccountActionsOpen(false)
                          void submitAccountArchive()
                        }}
                      />
                      <VestrySelectionMenuOption
                        icon={
                          <HugeiconsIcon
                            icon={Delete02Icon}
                            size={14}
                            strokeWidth={1.7}
                            aria-hidden
                          />
                        }
                        label="Delete account"
                        selected={false}
                        className="text-red-600 hover:text-red-700"
                        onSelect={() => {
                          setAccountActionsOpen(false)
                          setDeleteError(null)
                          setDeleteOpen(true)
                        }}
                      />
                    </VestrySelectionMenuContent>
                  </Popover>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-7 gap-2 rounded-full border-[0.5px] border-black/[0.08] bg-white px-2.5 text-[12px] text-zinc-700 shadow-none"
                    onClick={() => {
                      const snap = formatCurrencyAmountForWire(
                        account.current_balance,
                        account.currency_code
                      )
                      expectedBalanceSnapshotStrRef.current = snap
                      setReconcileAmountValue(snap)
                      setReconcileDate(getLocalDateKey(new Date(), timezone))
                      setBalanceEditOpen(true)
                      setReconcileError(null)
                      setReconcileFlash(null)
                    }}
                  >
                    <HugeiconsIcon icon={MinusPlus02Icon} size={14} strokeWidth={1.7} aria-hidden />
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
                title={detailSidebarOpen ? 'Hide transaction details' : 'Show transaction details'}
                onClick={() => {
                  if (detailSidebarOpen) {
                    setActiveTransaction(null)
                    setDetailSidebarOpen(false)
                    return
                  }
                  setDetailSidebarOpen(true)
                }}
                className="h-7 w-7 shrink-0 rounded-full border-[0.5px] border-black/[0.08] bg-white p-0 text-zinc-500 shadow-none hover:bg-zinc-50 hover:text-zinc-700"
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
          {!isCreditCard && accountTransactions.length === 0 && !activeTransaction ? (
            <div className="relative flex min-h-0 flex-1 flex-col">
              <div className="flex min-h-0 flex-1 items-center justify-center px-6 text-center">
                {transactionsLoading ? (
                  <p className="text-sm text-zinc-500">Loading transactions…</p>
                ) : (
                  <div>
                    <HugeiconsIcon
                      icon={CheckmarkCircle02Icon}
                      size={22}
                      strokeWidth={1.5}
                      className="mx-auto text-zinc-400"
                      aria-hidden
                    />
                    <p className="mt-3 text-sm font-medium text-zinc-800">
                      No transactions found for this account.
                    </p>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className="relative flex min-h-0 flex-1 flex-col xl:flex-row">
              <div className="relative flex min-h-0 min-w-0 flex-1 flex-col">
                {isCreditCard ? (
                  <div className="min-h-0 flex-1 overflow-y-auto scrollbar-hide pt-2">
                    {statementsLoading || transactionsLoading ? (
                      <div className="rounded-xl border border-zinc-200/60 bg-white p-8 text-center text-sm text-zinc-500">
                        Loading statement activity...
                      </div>
                    ) : statementGroups.length === 0 ? (
                      <div className="rounded-xl border border-zinc-200/60 bg-white p-8 text-center text-sm text-zinc-500">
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
                          const statementDisplayStatus = resolveStatementDisplayStatus(statement)
                          const isLastStatement = index >= statementGroups.length - 1
                          const segmentClassName = isLastStatement
                            ? null
                            : timelineSegmentClassName(statement.timeline_segment_state)
                          const statementKey = statementKeyFor(statement)
                          const statementTitle = formatStatementTitle(statement)
                          const isStatementCollapsed = collapsedStatementKeys.has(statementKey)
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
                                      'absolute left-[var(--timeline-x)] top-1/2 z-10 size-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full border bg-white',
                                      timelineNodeClassName(statement.timeline_node_state)
                                    )}
                                    aria-label={formatStatementDateRange(statement)}
                                  />
                                </div>
                              </div>

                              <div className="min-w-0 pb-5">
                                {showStatementDateRange ? (
                                  <div className="flex h-9 items-center text-[13px] font-normal text-zinc-500 tabular-nums">
                                    {formatStatementDateRange(statement)}
                                  </div>
                                ) : (
                                  <div className="flex h-9 items-center justify-between gap-3 overflow-visible px-0">
                                    <div className="min-w-0">
                                      <div className="flex flex-wrap items-center gap-2">
                                        <StatementStatusIcon
                                          progressPercent={statement.payment_progress_paid_percent}
                                          status={statementDisplayStatus}
                                        />
                                        <h3 className="text-[14px] font-normal tracking-tight text-zinc-900">
                                          {statementTitle}
                                        </h3>
                                        <span className="whitespace-nowrap text-[13px] text-zinc-500 tabular-nums">
                                          {formatStatementDueDate(statement)}
                                        </span>
                                        <button
                                          type="button"
                                          className="inline-flex size-5 shrink-0 items-center justify-center text-zinc-400 outline-none transition-colors hover:text-zinc-900 focus-visible:text-zinc-900"
                                          aria-label={
                                            isStatementCollapsed
                                              ? `Expand ${statementTitle}`
                                              : `Collapse ${statementTitle}`
                                          }
                                          aria-expanded={!isStatementCollapsed}
                                          onClick={() => toggleStatementCollapsed(statementKey)}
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
                                    <div className="flex items-center justify-end gap-4 text-[13px] sm:min-w-[560px]">
                                      <StatementStatusPill status={statementDisplayStatus} />
                                      <span className="flex items-center gap-1.5 whitespace-nowrap text-zinc-600">
                                        <PaymentProgressRing
                                          kind={statement.payment_progress_kind}
                                          paidPercent={statement.payment_progress_paid_percent}
                                          overpaidPercent={
                                            statement.payment_progress_overpaid_percent
                                          }
                                          state={statement.timeline_node_state}
                                        />
                                        <span className="tabular-nums">
                                          {statement.payment_progress_label}
                                        </span>
                                      </span>
                                      <span className="whitespace-nowrap tabular-nums text-zinc-700">
                                        <MoneyParts
                                          amount={statement.paid_amount}
                                          currency={account.currency_code}
                                          options={currencyMoneyOptions(account.currency_code)}
                                        />{' '}
                                        paid
                                      </span>
                                      <button
                                        type="button"
                                        className="whitespace-nowrap text-sm text-zinc-900 tabular-nums outline-none"
                                        aria-label={`Statement due details for ${statementTitle}`}
                                        onClick={() => setBreakdownStatement(statement)}
                                      >
                                        <span
                                          className={cn(
                                            'inline rounded-sm font-medium underline underline-offset-2 transition-colors',
                                            dueAmountUnderlineClassName(
                                              statement.timeline_node_state
                                            )
                                          )}
                                        >
                                          <MoneyParts
                                            amount={statement.remaining_due}
                                            currency={account.currency_code}
                                            options={currencyMoneyOptions(account.currency_code)}
                                          />
                                        </span>{' '}
                                        <span className="font-normal">
                                          {statement.is_open ? 'forecast' : 'due'}
                                        </span>
                                      </button>
                                      {statement.id ? (
                                        <Button
                                          type="button"
                                          variant="ghost"
                                          size="sm"
                                          className="size-7 p-0 text-zinc-500 shadow-none hover:text-zinc-900"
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
                                {!isStatementCollapsed ? (
                                  credits.length === 0 &&
                                  charges.length === 0 &&
                                  corrections.length === 0 ? (
                                    <div className="px-5 py-8 text-center text-[13px] text-zinc-400">
                                      No activity in this cycle.
                                    </div>
                                  ) : (
                                    <div className="flex flex-col">
                                      <StatementActivityGroup
                                        label="Payments & credits"
                                        subtotal={statement.credit_activity_total}
                                        amounts={statement.activity_amounts}
                                        transactions={credits}
                                        currencyCode={account.currency_code}
                                        onEdit={activateTransaction}
                                      />
                                      <StatementActivityGroup
                                        label="Charges"
                                        subtotal={statement.new_charges_display}
                                        amounts={statement.activity_amounts}
                                        transactions={charges}
                                        currencyCode={account.currency_code}
                                        onEdit={activateTransaction}
                                      />
                                      <StatementActivityGroup
                                        label="Balance corrections"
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
                  <div className="-mx-10 h-full min-h-0 w-[calc(100%+5rem)] min-w-0 flex-1 overflow-auto px-10 pb-28 pt-1 scrollbar-hide">
                    <TransactionActivityTable
                      density="compact"
                      className="[&_tr]:border-0 [&_th]:border-0 [&_td]:border-0"
                      transactions={paginatedTransactions}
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
                      edgeBleed
                    />
                  </div>
                )}

                {!isCreditCard && accountTransactions.length > 0 ? (
                  <div
                    className="absolute bottom-6 left-0 z-40 flex items-center gap-1 rounded-full bg-white/95 p-1.5 pl-4 shadow-[0_1px_2px_rgba(0,0,0,0.06),0_10px_30px_-12px_rgba(0,0,0,0.22)] backdrop-blur-xl"
                    data-account-pagination-pill
                  >
                    <p className="mr-1 flex items-baseline gap-3 whitespace-nowrap text-[12px] font-medium tabular-nums text-zinc-700">
                      <span>
                        Page {page} of {totalPages}
                      </span>
                      <span className="text-zinc-400">
                        {accountTransactions.length.toLocaleString()}{' '}
                        {accountTransactions.length === 1 ? 'transaction' : 'transactions'}
                      </span>
                    </p>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={page <= 1}
                      onClick={() => setPage((current) => Math.max(1, current - 1))}
                      className="h-7 rounded-full border-[0.5px] border-black/[0.08] bg-white px-2.5 text-[12px] text-zinc-700 shadow-none"
                    >
                      Previous
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={page >= totalPages}
                      onClick={() => setPage((current) => Math.min(totalPages, current + 1))}
                      className="h-7 rounded-full border-[0.5px] border-black/[0.08] bg-white px-2.5 text-[12px] text-zinc-700 shadow-none"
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
                  'relative flex min-h-0 flex-col overflow-hidden border-t border-zinc-100 xl:shrink-0 xl:border-t-0',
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

          {statementToPay ? (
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
              breakdownStatement ? formatStatementTitle(breakdownStatement) : 'Statement details'
            }
            dateRangeLabel={breakdownStatement ? formatStatementDateRange(breakdownStatement) : ''}
            carryForwardBusy={
              Boolean(breakdownStatement?.id) &&
              carryForwardBusyStatementId === breakdownStatement?.id &&
              carryForwardBusy
            }
            manualCloseBusy={
              Boolean(breakdownStatement?.id) &&
              manualCloseBusyStatementId === breakdownStatement?.id
            }
            manualCloseError={
              breakdownStatement?.id && manualCloseError?.statementId === breakdownStatement.id
                ? manualCloseError.message
                : null
            }
            onOpenChange={(next) => {
              if (!next) setBreakdownStatement(null)
            }}
            onDisableCarryForward={(statement) => {
              setCarryForwardDialogStatement(statement)
              setCarryForwardNote('')
              setCarryForwardError(null)
            }}
            onRestoreCarryForward={(statement) => {
              void updateStatementCarryForward(statement, false, null)
            }}
            onCloseStatement={(statement) => {
              void updateStatementManualClose(statement, true)
            }}
            onReopenStatement={(statement) => {
              void updateStatementManualClose(statement, false)
            }}
            formatManualCloseDate={formatTimelineDateLabel}
          />

          <Dialog
            open={carryForwardDialogStatement !== null}
            onOpenChange={(next) => {
              if (!next && carryForwardBusy) return
              if (!next) {
                setCarryForwardDialogStatement(null)
                setCarryForwardNote('')
                setCarryForwardError(null)
              }
            }}
          >
            <DialogContent className="sm:max-w-md">
              <DialogHeader>
                <DialogTitle>Disable carry forward?</DialogTitle>
                <DialogDescription>
                  This keeps the statement history unchanged and stops its residual from entering
                  the next cycle.
                </DialogDescription>
              </DialogHeader>
              {carryForwardDialogStatement ? (
                <div className="flex flex-col gap-4">
                  {(() => {
                    const carry = carryForwardDialogStatement
                    return (
                      <div className="rounded-xl border border-zinc-200/70 bg-zinc-50/70 p-3 text-sm">
                        <div className="font-normal text-zinc-900">
                          {carryForwardDialogStatement.cycle_start_date} –{' '}
                          {carryForwardDialogStatement.closing_date}
                        </div>
                        <div className="mt-1 text-zinc-500 tabular-nums">
                          Would carry{' '}
                          <MoneyParts
                            amount={carry.carry_forward_balance}
                            currency={account.currency_code}
                            sign={carry.carry_forward_kind === 'overpaid' ? '+' : ''}
                            options={currencyMoneyOptions(account.currency_code)}
                          />
                        </div>
                      </div>
                    )
                  })()}
                  <div className="flex flex-col gap-2">
                    <Label htmlFor="carry-forward-note">Note (optional)</Label>
                    <Textarea
                      id="carry-forward-note"
                      value={carryForwardNote}
                      onChange={(event) => setCarryForwardNote(event.target.value)}
                      placeholder="e.g. Bank current balance already includes this outside the statement cycle"
                      disabled={carryForwardBusy}
                      className="min-h-24"
                    />
                  </div>
                  {carryForwardError ? (
                    <div className="text-xs font-normal text-red-600">{carryForwardError}</div>
                  ) : null}
                </div>
              ) : null}
              <DialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  disabled={carryForwardBusy}
                  onClick={() => {
                    setCarryForwardDialogStatement(null)
                    setCarryForwardNote('')
                    setCarryForwardError(null)
                  }}
                >
                  Cancel
                </Button>
                <Button
                  type="button"
                  disabled={carryForwardBusy || !carryForwardDialogStatement}
                  onClick={() => {
                    if (carryForwardDialogStatement) {
                      void updateStatementCarryForward(
                        carryForwardDialogStatement,
                        true,
                        carryForwardNote
                      )
                    }
                  }}
                >
                  {carryForwardBusy ? 'Saving...' : 'Disable carry'}
                </Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>

          <Dialog open={settingsEditOpen} onOpenChange={setSettingsEditOpen}>
            <DialogContent
              showClose={false}
              className="flex max-h-[calc(100vh-2rem)] w-[calc(100%-2rem)] max-w-[384px] flex-col gap-0 overflow-hidden rounded-3xl border bg-card p-0 shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_12px_36px_-16px_rgba(0,0,0,0.22)]"
              overlayClassName={WORKSPACE_FORM_OVERLAY_CLASS}
            >
              <DialogTitle className="sr-only">Card setup</DialogTitle>
              <DialogDescription className="sr-only">
                Update this account using the same steps as creating a card.
              </DialogDescription>
              <CreateAccountMorphingForm
                key={account.id}
                existingAccountId={account.id}
                accounts={accounts}
                initialData={{
                  name: account.name,
                  accountType:
                    account.type === 'credit_card'
                      ? 'credit_card'
                      : account.type === 'liability'
                        ? 'liability'
                        : 'asset',
                  currencyCode: account.currency_code,
                  openingBalance:
                    account.type === 'credit_card'
                      ? (account.credit_card?.total_exposure_amount ?? 0)
                      : account.current_balance,
                  includeNetWorth: account.include_net_worth,
                  liquidityClass: account.liquidity_class,
                  debtClass: account.debt_class,
                  notes: account.notes ?? undefined,
                  cardNetwork: isCardNetworkOption(account.card_network)
                    ? account.card_network
                    : 'generic',
                  cardLast4: account.card_last4,
                  creditCard:
                    account.type === 'credit_card' && account.credit_card
                      ? {
                          issuer: account.credit_card.issuer ?? undefined,
                          credit_limit: account.credit_card.credit_limit ?? undefined,
                          statement_day: account.credit_card.statement_day ?? undefined,
                          payment_due_day: account.credit_card.payment_due_day ?? undefined,
                          autopay_mode: account.credit_card.autopay_mode ?? 'off',
                          minimum_payment_rule:
                            account.credit_card.minimum_payment_rule ?? 'issuer_default',
                          minimum_payment_fixed_amount:
                            account.credit_card.minimum_payment_fixed_amount ?? undefined,
                          default_funding_account_id:
                            creditCard?.default_funding_account_id ?? undefined,
                        }
                      : undefined,
                }}
                onCancel={() => setSettingsEditOpen(false)}
                onSubmit={submitAccountSettings}
              />
            </DialogContent>
          </Dialog>

          <AlertDialog
            open={deleteOpen}
            onOpenChange={(next) => {
              if (deleteAccount.isPending) return
              setDeleteOpen(next)
              if (!next) setDeleteError(null)
            }}
          >
            <AlertDialogContent
              className="w-[min(92vw,440px)] max-w-none gap-0 rounded-[18px] p-0"
              overlayClassName={WORKSPACE_FORM_OVERLAY_CLASS}
            >
              <AlertDialogHeader className="space-y-1.5 px-5 pb-3 pt-5 text-left">
                <AlertDialogTitle className="text-[14px] font-medium tracking-[-0.02em] text-zinc-950">
                  Delete account?
                </AlertDialogTitle>
                <AlertDialogDescription className="text-[13px] leading-5 text-zinc-500">
                  <span className="font-medium text-zinc-800">{account.name}</span> will be
                  permanently removed. Accounts with financial history or active dependencies cannot
                  be deleted.
                </AlertDialogDescription>
              </AlertDialogHeader>

              <div className="px-5 pb-4">
                <div className="rounded-xl border border-red-100 bg-red-50/70 px-3 py-2.5 text-[12px] leading-5 text-red-700">
                  This action cannot be undone.
                </div>
                {deleteError ? (
                  <p role="alert" className="mt-3 text-[12px] leading-5 text-red-600">
                    {deleteError}
                  </p>
                ) : null}
              </div>

              <AlertDialogFooter className="flex-row items-center justify-end gap-2 border-t border-zinc-100 px-5 py-3 sm:space-x-0">
                <AlertDialogCancel asChild>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={deleteAccount.isPending}
                  >
                    Keep account
                  </Button>
                </AlertDialogCancel>
                <AlertDialogAction asChild>
                  <Button
                    type="button"
                    variant="destructive"
                    size="sm"
                    disabled={deleteAccount.isPending}
                    aria-busy={deleteAccount.isPending}
                    onClick={(event) => {
                      event.preventDefault()
                      void submitAccountDeletion()
                    }}
                  >
                    <HugeiconsIcon icon={Delete02Icon} size={14} strokeWidth={1.7} aria-hidden />
                    {deleteAccount.isPending ? 'Deleting…' : 'Delete permanently'}
                  </Button>
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>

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
      </main>
    </div>
  )
}
