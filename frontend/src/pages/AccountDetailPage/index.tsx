import {
  CheckmarkCircle02Icon,
  CreditCardIcon,
  LayoutAlignLeftIcon,
  LayoutAlignRightIcon,
} from '@hugeicons/core-free-icons'
import {
  ArrowRight01Icon,
} from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'
import { ArrowDownIcon } from '@radix-ui/react-icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useReducedMotion } from 'framer-motion'
import { ChevronRight } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'

import { AccountCardFace } from '@/components/accounts/AccountCardFace'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { StatementStatusIcon } from '@/components/accounts/StatementStatusIcon'
import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import { AccountTransactionDetailSidebar } from '@/components/transactions/AccountTransactionDetailSidebar'
import { AccountTransactionQueue } from '@/components/transactions/AccountTransactionQueue'
import { TransactionReviewDetailEmpty } from '@/components/transactions/review-detail'
import { invalidateLedgerDerivedQueries, useTransactionsList } from '@/components/transactions/api'
import { splitCategoryPath } from '@/components/transactions/categoryUi'
import {
  type TransactionResponse,
  isBalanceReconciliationTransaction,
} from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { FieldDescription } from '@/components/ui/field'
import { Label } from '@/components/ui/label'
import { Separator } from '@/components/ui/separator'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { Textarea } from '@/components/ui/textarea'
import { useCategories } from '@/features/categories/hooks'
import { cn } from '@/lib/utils'
import { type AccountUpdateRequest, ApiError, customFetch } from '@/shared/api'
import { getListAccountsAccountsGetQueryKey } from '@/shared/api/generated/endpoints/accounts/accounts'
import {
  useListAccountsAccountsGet,
  useUpdateAccountAccountsAccountIdPut,
} from '@/shared/api/generated/endpoints/accounts/accounts'
import {
  currencyAmountInputToWire,
  currencyInputStep,
  currencyMoneyOptions,
  currencyTolerance,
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

const AUTOPAY_MODE_OPTIONS = [
  { value: 'off', label: 'No preference' },
  { value: 'minimum_due', label: 'Plan minimum due' },
  { value: 'statement_balance', label: 'Plan statement balance' },
  { value: 'full_balance', label: 'Plan full balance' },
] as const
const MINIMUM_PAYMENT_RULE_OPTIONS = [
  { value: 'issuer_default', label: 'Full statement balance fallback' },
  { value: 'fixed_amount', label: 'Fixed amount' },
] as const

type CreditCardStatement = {
  id: string | null
  account_id: string
  ledger_id: string
  cycle_start_date: string
  closing_date: string
  due_date: string
  previous_balance: number
  new_charges: number
  payments_credits: number
  statement_balance: number
  minimum_payment_due: number
  paid_amount: number
  cash_paid_amount?: number
  statement_credit_amount?: number
  remaining_due?: number
  payment_progress_label: string
  payment_progress_kind: PaymentProgressKind
  payment_progress_paid_percent: number
  payment_progress_overpaid_percent?: number | null
  status: string
  timeline_node_state?: TimelineState | null
  timeline_segment_state?: TimelineState | null
  source: string
  is_confirmed: boolean
  is_open: boolean
  carry_forward_disabled?: boolean
  carry_forward_note?: string | null
  carry_forward_updated_at?: string | null
  manually_closed?: boolean
  manual_close_date?: string | null
  manual_close_note?: string | null
  manual_close_updated_at?: string | null
  manual_close_actionable?: boolean
  notes?: string | null
}

type CreditCardStatementPaymentResponse = {
  statement: CreditCardStatement
  transaction: unknown
}

type CreditCardDetailMetrics = {
  issuer?: string | null
  credit_limit?: number | null
  statement_day?: number | null
  payment_due_day?: number | null
  grace_period_days?: number | null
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

type MinimumPaymentRule = 'issuer_default' | 'fixed_amount'
type PaymentMode = 'minimum' | 'full' | 'custom'
type OverUnderDecision = 'carry' | 'overpay' | 'reconcile'
type PaymentProgressKind = 'paid' | 'overpaid'
type StatementDisplayStatus = 'open' | 'paid' | 'overdue' | 'unpaid' | 'partially paid'
type TimelineState = 'pending' | 'active' | 'inactive'
type CardNetworkOption = 'generic' | 'visa' | 'mastercard' | 'unionpay'

type CreditCardProfileUpdatePayload = NonNullable<AccountUpdateRequest['credit_card']> & {
  default_funding_account_id?: string
}

type AccountSettingsUpdatePayload = AccountUpdateRequest & {
  credit_card?: CreditCardProfileUpdatePayload | null
}

const EMPTY_STATEMENTS: CreditCardStatement[] = []

function normalizeMinimumPaymentRule(value: string | null | undefined): MinimumPaymentRule {
  return value === 'fixed_amount' ? 'fixed_amount' : 'issuer_default'
}

function resolveOverUnderDecision(
  diff: number,
  decision: OverUnderDecision,
  tolerance: number
): OverUnderDecision {
  if (diff > tolerance) return decision === 'reconcile' ? 'reconcile' : 'overpay'
  if (diff < -tolerance) return decision === 'reconcile' ? 'reconcile' : 'carry'
  return decision
}

function parseOptionalNumber(value: string): number | undefined {
  if (!value.trim()) return undefined
  const parsed = Number.parseFloat(value)
  return Number.isFinite(parsed) ? parsed : undefined
}

function setsEqual<T>(a: Set<T>, b: Set<T>): boolean {
  if (a.size !== b.size) return false
  for (const value of a) {
    if (!b.has(value)) return false
  }
  return true
}

/**
 * List API maps DB `account_id` → `source_account_id`. For income, the receiving account is stored
 * as `account_id`, so inflow must use source + type income (not destination).
 */
function accountTransactionFlowSplit(
  tx: {
    type: string
    amount: number
    source_account_id?: string | null
    destination_account_id?: string | null
  },
  accountId: string
): { inflow: number; outflow: number } {
  const amt = tx.amount
  const src = tx.source_account_id ?? null
  const dst = tx.destination_account_id ?? null
  const kind = (tx.type || '').toLowerCase()

  if (kind === 'income') {
    return src === accountId ? { inflow: amt, outflow: 0 } : { inflow: 0, outflow: 0 }
  }
  if (kind === 'expense') {
    return src === accountId ? { inflow: 0, outflow: amt } : { inflow: 0, outflow: 0 }
  }
  let inflow = 0
  let outflow = 0
  if (dst === accountId) inflow += amt
  if (src === accountId) outflow += amt
  return { inflow, outflow }
}

function parseTxLocalDate(isoDate: string): Date {
  const [y, m, d] = isoDate.split('T')[0].split('-').map(Number)
  return new Date(y, m - 1, d)
}

function isoDateOnly(value: string): string {
  return value.split('T')[0]
}

function localIsoDate(value: Date): string {
  const year = value.getFullYear()
  const month = String(value.getMonth() + 1).padStart(2, '0')
  const day = String(value.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function statementEffectiveStart(
  statement: CreditCardStatement,
  previousStatement?: CreditCardStatement
): string {
  return previousStatement?.manual_close_date ?? statement.cycle_start_date
}

function statementEffectiveEnd(statement: CreditCardStatement): string {
  return statement.manual_close_date ?? statement.closing_date
}

function earlyManualCloseDate(statement?: CreditCardStatement): string | null {
  const manualCloseDate = statement?.manual_close_date
  if (!statement || !manualCloseDate) return null
  return manualCloseDate <= statement.closing_date ? manualCloseDate : null
}

function statementChargeStart(
  statement: CreditCardStatement,
  previousStatement?: CreditCardStatement
): { date: string; includesStart: boolean } {
  const priorEarlyClose = earlyManualCloseDate(previousStatement)
  if (priorEarlyClose) return { date: priorEarlyClose, includesStart: true }
  if (!previousStatement) return { date: statement.cycle_start_date, includesStart: true }
  return { date: statement.cycle_start_date, includesStart: false }
}

function statementChargeEnd(statement: CreditCardStatement): {
  date: string
  includesEnd: boolean
} {
  const earlyClose = earlyManualCloseDate(statement)
  if (earlyClose) return { date: earlyClose, includesEnd: false }
  return { date: statement.closing_date, includesEnd: true }
}

function transactionFallsInCreditCycle(
  tx: TransactionResponse,
  statement: CreditCardStatement,
  previousStatement?: CreditCardStatement
): boolean {
  const day = isoDateOnly(tx.date)
  const startsOn = statementEffectiveStart(statement, previousStatement)
  const endsOn = statementEffectiveEnd(statement)
  return day >= startsOn && day < endsOn
}

function transactionFallsInChargeCycle(
  tx: TransactionResponse,
  statement: CreditCardStatement,
  previousStatement?: CreditCardStatement
): boolean {
  const day = isoDateOnly(tx.date)
  const startsOn = statementChargeStart(statement, previousStatement)
  const endsOn = statementChargeEnd(statement)
  if (day < startsOn.date || day > endsOn.date) return false
  if (day === startsOn.date && !startsOn.includesStart) return false
  if (day === endsOn.date && !endsOn.includesEnd) return false
  return true
}

/** Money flowing INTO the card: a repayment/transfer-in or income booked on the card. */
function isCardCreditTransaction(tx: TransactionResponse, accountId: string): boolean {
  const kind = (tx.type || '').toLowerCase()
  if (kind === 'income') return tx.source_account_id === accountId
  return tx.destination_account_id === accountId && tx.source_account_id !== accountId
}

function isCardChargeTransaction(tx: TransactionResponse, accountId: string): boolean {
  return (tx.type || '').toLowerCase() === 'expense' && tx.source_account_id === accountId
}

/**
 * Statement a credit belongs to, mirroring the backend `credit_cycle` allocation:
 * a payment in the grace window (closing..due) pays the prior statement first,
 * otherwise it falls into the cycle that contains its date.
 */
function creditOwningStatement(
  tx: TransactionResponse,
  statements: CreditCardStatement[]
): CreditCardStatement | null {
  const day = isoDateOnly(tx.date)
  for (const statement of statements) {
    if (day >= statement.closing_date && day <= statement.due_date) {
      const manualCloseDate = statement.manual_close_date
      if (manualCloseDate && day >= manualCloseDate) continue
      return statement
    }
  }
  for (const [index, statement] of statements.entries()) {
    if (transactionFallsInCreditCycle(tx, statement, statements[index + 1])) {
      return statement
    }
  }
  return null
}

function statementCashPaid(statement: CreditCardStatement): number {
  return Math.max(statement.cash_paid_amount ?? statement.paid_amount, 0)
}

function statementRemainingDue(statement: CreditCardStatement): number {
  if (typeof statement.remaining_due === 'number' && Number.isFinite(statement.remaining_due)) {
    return Math.max(statement.remaining_due, 0)
  }
  return Math.max(statement.statement_balance - statementCashPaid(statement), 0)
}

function statementMinimumRemaining(statement: CreditCardStatement): number {
  return Math.min(
    Math.max(statement.minimum_payment_due - statementCashPaid(statement), 0),
    statementRemainingDue(statement)
  )
}

function resolveStatementDisplayStatus(
  statement: CreditCardStatement,
  currency: string
): StatementDisplayStatus {
  if (statement.is_open) return 'open'
  if (
    statementRemainingDue(statement) <= currencyTolerance(currency) ||
    statement.status === 'paid'
  )
    return 'paid'
  if (statement.status === 'overdue') return 'overdue'
  if (statement.status === 'partially_paid') return 'partially paid'
  return 'unpaid'
}

function statementStatusBadgeClassName(status: StatementDisplayStatus): string {
  if (status === 'overdue') return 'bg-zinc-900 text-white'
  if (status === 'paid') return 'bg-zinc-200 text-zinc-700'
  return 'bg-zinc-100 text-zinc-600'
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

function clampProgressPercent(value?: number | null): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) return 0
  return Math.max(0, Math.min(100, value))
}

function normalizedOverpaidPercent(kind: PaymentProgressKind, value?: number | null): number {
  if (kind !== 'overpaid' || typeof value !== 'number' || !Number.isFinite(value)) {
    return 0
  }
  return Math.max(0, value)
}

function PaymentProgressRing({
  kind,
  paidPercent,
  overpaidPercent,
  state,
}: {
  kind: PaymentProgressKind
  paidPercent: number
  overpaidPercent?: number | null
  state?: TimelineState | null
}) {
  const paidArc = clampProgressPercent(paidPercent)
  const extraPercent = normalizedOverpaidPercent(kind, overpaidPercent)
  const extraFullTurns = Math.min(Math.floor(extraPercent / 100), 2)
  const extraRemainder = extraPercent % 100
  const isActive = state === 'active'
  const paidStroke =
    kind === 'overpaid'
      ? isActive
        ? 'stroke-emerald-300'
        : 'stroke-zinc-300'
      : isActive
        ? 'stroke-emerald-500'
        : 'stroke-zinc-500'
  const extraFullStroke = isActive ? 'stroke-emerald-500' : 'stroke-zinc-500'
  const extraStroke = isActive ? 'stroke-emerald-600' : 'stroke-zinc-800'

  return (
    <span className="relative inline-flex size-4 shrink-0 items-center justify-center">
      <svg className="size-4 overflow-visible" viewBox="0 0 16 16" aria-hidden>
        <title>Payment progress</title>
        <circle cx="8" cy="8" r="5.8" fill="none" strokeWidth="1.4" className="stroke-zinc-200" />
        <g transform="rotate(-90 8 8)">
          {paidArc > 0 ? (
            <circle
              cx="8"
              cy="8"
              r="5.8"
              fill="none"
              pathLength="100"
              strokeDasharray={`${paidArc} 100`}
              strokeLinecap="round"
              strokeWidth="1.7"
              className={paidStroke}
            />
          ) : null}
          {Array.from({ length: extraFullTurns }).map((_, turn) => (
            <circle
              key={`overpaid-full-${turn}`}
              cx="8"
              cy="8"
              r={5.25 - turn * 0.45}
              fill="none"
              pathLength="100"
              strokeDasharray="100 100"
              strokeWidth={1.8 - turn * 0.15}
              className={cn(extraFullStroke, turn > 0 && 'opacity-70')}
            />
          ))}
          {extraRemainder > 0 ? (
            <circle
              cx="8"
              cy="8"
              r="5.25"
              fill="none"
              pathLength="100"
              strokeDasharray={`${extraRemainder} 100`}
              strokeLinecap="round"
              strokeWidth="2.1"
              className={extraStroke}
            />
          ) : null}
        </g>
      </svg>
    </span>
  )
}

function UtilizationProgressRing({ value }: { value: number }) {
  const arc = clampProgressPercent(value)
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

/**
 * Signed carry into the next cycle: (previous_balance + this-cycle spend) − paid.
 * Positive => still owing; negative => overpaid credit.
 */
function statementCarryForward(
  statement: CreditCardStatement,
  currency: string
): {
  signed: number
  magnitude: number
  kind: 'owing' | 'overpaid' | 'settled'
} {
  const billed = statement.previous_balance + statement.new_charges
  const signed = billed - statement.paid_amount
  if (Math.abs(signed) < currencyTolerance(currency)) {
    return { signed: 0, magnitude: 0, kind: 'settled' }
  }
  return {
    signed,
    magnitude: Math.abs(signed),
    kind: signed > 0 ? 'owing' : 'overpaid',
  }
}

/** Implied balance at start of current calendar month (before this month’s activity). */
function impliedBalanceAtMonthStart(
  currentBalance: number,
  accountId: string,
  transactions: Array<Parameters<typeof accountTransactionFlowSplit>[0] & { date: string }>,
  now: Date
): number {
  const monthStart = new Date(now.getFullYear(), now.getMonth(), 1)
  let monthToDateNet = 0
  for (const tx of transactions) {
    const d = parseTxLocalDate(tx.date)
    if (d < monthStart) continue
    const { inflow, outflow } = accountTransactionFlowSplit(tx, accountId)
    monthToDateNet += inflow - outflow
  }
  return currentBalance - monthToDateNet
}

export function TransactionTableRow({
  transaction,
  onEdit,
}: {
  transaction: TransactionResponse
  onEdit?: (transaction: TransactionResponse) => void
}) {
  const readOnly = isBalanceReconciliationTransaction(transaction)
  const canMutate = Boolean(onEdit) && !readOnly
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
        'border-zinc-100 transition-colors',
        canMutate ? 'cursor-pointer hover:bg-zinc-50/60' : 'cursor-default'
      )}
      onClick={() => {
        if (canMutate) onEdit?.(transaction)
      }}
    >
      <TableCell className="w-[30%] min-w-0 py-3 pl-4 pr-3 align-middle">
        <div
          className={cn(
            'truncate text-[13px] font-normal leading-snug',
            readOnly ? 'text-zinc-500' : 'text-zinc-900'
          )}
        >
          {transaction.description || (readOnly ? 'Balance reconciliation' : '—')}
        </div>
      </TableCell>
      <TableCell className="w-24 py-3 pl-3 pr-3 align-middle text-[13px] tabular-nums text-zinc-900">
        {formatActivityDate(transaction.date)}
      </TableCell>
      <TableCell className="w-[24%] py-3 pl-3 pr-3 align-middle">
        <span className="block truncate text-[13px] leading-snug text-zinc-900">
          {categoryLabel ?? '—'}
        </span>
      </TableCell>
      <TableCell className="w-[22%] py-3 pl-3 pr-3 align-middle">
        <span className="block truncate text-[13px] leading-snug text-zinc-900">
          {accountLabel}
        </span>
      </TableCell>
      <TableCell className="w-36 py-3 pl-3 pr-4 text-right align-middle">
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
                  FX {fxGainLossAmount < 0 ? 'loss' : 'gain'}{' '}
                  <MoneyParts
                    amount={Math.abs(fxGainLossAmount)}
                    currency={fxGainLossCurrency}
                    options={currencyMoneyOptions(fxGainLossCurrency)}
                  />
                </div>
              ) : null}
            </>
          ) : (
            <>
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
              {originalAmount != null && originalCurrency ? (
                <div className="mt-0.5 text-[10px] text-zinc-400">
                  Original{' '}
                  <MoneyParts
                    amount={originalAmount}
                    currency={originalCurrency}
                    options={currencyMoneyOptions(originalCurrency)}
                  />
                </div>
              ) : null}
            </>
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
  direction,
  onEdit,
}: {
  transaction: TransactionResponse
  direction: 'in' | 'out'
  onEdit?: (transaction: TransactionResponse) => void
}) {
  const readOnly = isBalanceReconciliationTransaction(transaction)
  const canMutate = Boolean(onEdit) && !readOnly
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

  const showOriginal =
    transaction.original_amount != null &&
    transaction.original_currency != null &&
    transaction.original_currency.toUpperCase() !== transaction.currency.toUpperCase()
  const originalAmount = showOriginal ? transaction.original_amount : null
  const originalCurrency = showOriginal ? transaction.original_currency : null

  return (
    <TableRow
      className={cn(
        'border-zinc-100 transition-colors',
        canMutate ? 'cursor-pointer hover:bg-zinc-50/60' : 'cursor-default'
      )}
      onClick={() => {
        if (canMutate) onEdit?.(transaction)
      }}
    >
      <TableCell className="w-[30%] min-w-0 py-3 pl-4 pr-3 align-middle">
        <div
          className={cn(
            'truncate text-[13px] font-normal leading-snug',
            readOnly ? 'text-zinc-500' : 'text-zinc-900'
          )}
        >
          {transaction.description || (readOnly ? 'Balance reconciliation' : '—')}
        </div>
      </TableCell>
      <TableCell className="w-24 py-3 pl-3 pr-3 align-middle text-[13px] tabular-nums text-zinc-900">
        {formatActivityDate(transaction.date)}
      </TableCell>
      <TableCell className="w-[24%] py-3 pl-3 pr-3 align-middle">
        <span className="block truncate text-[13px] leading-snug text-zinc-900">
          {categoryLabel ?? '—'}
        </span>
      </TableCell>
      <TableCell className="w-[22%] py-3 pl-3 pr-3 align-middle">
        <span className="block truncate text-[13px] leading-snug text-zinc-900">
          {accountLabel}
        </span>
      </TableCell>
      <TableCell className="w-36 py-3 pl-3 pr-4 text-right align-middle">
        <div className="flex flex-col items-end tabular-nums">
          <span
            className={cn(
              'text-[14px] font-normal tracking-tight',
              readOnly ? 'text-zinc-500' : 'text-zinc-900'
            )}
          >
            <MoneyParts
              amount={transaction.amount}
              currency={transaction.currency}
              sign={direction === 'in' ? '+' : '−'}
              options={transactionMoneyOptions}
            />
          </span>
          {originalAmount != null && originalCurrency ? (
            <span className="mt-0.5 text-[10px] text-zinc-400">
              Original{' '}
              <MoneyParts
                amount={originalAmount}
                currency={originalCurrency}
                options={currencyMoneyOptions(originalCurrency)}
              />
            </span>
          ) : null}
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
  direction,
  transactions,
  currencyCode,
  subtotalAmount,
  onEdit,
  defaultOpen = true,
}: {
  label: string
  direction: 'in' | 'out'
  transactions: TransactionResponse[]
  currencyCode: string
  subtotalAmount?: number
  onEdit?: (transaction: TransactionResponse) => void
  defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  if (transactions.length === 0) return null
  const subtotal =
    subtotalAmount == null
      ? transactions.reduce((sum, tx) => sum + Math.abs(tx.amount), 0)
      : Math.abs(subtotalAmount)

  return (
    <div className="border-t border-zinc-100 py-2 first:border-t-0">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex min-h-9 w-full items-center justify-between gap-3 rounded-lg bg-zinc-100/80 px-4 py-2 text-left transition-colors hover:bg-zinc-100"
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
          sign={direction === 'in' ? '+' : '−'}
          options={currencyMoneyOptions(currencyCode)}
          className="text-[12px] text-zinc-500"
        />
      </button>
      {open ? (
        <Table className="mt-1">
          <TableHeader>
            <TableRow className="border-zinc-100 hover:bg-transparent">
              <TableHead className="h-8 w-[30%] pl-4 text-[11px] font-normal text-zinc-400">
                Description
              </TableHead>
              <TableHead className="h-8 w-24 text-[11px] font-normal text-zinc-400">Date</TableHead>
              <TableHead className="h-8 w-[24%] text-[11px] font-normal text-zinc-400">
                Category
              </TableHead>
              <TableHead className="h-8 w-[22%] text-[11px] font-normal text-zinc-400">
                Account
              </TableHead>
              <TableHead className="h-8 w-36 pr-4 text-right text-[11px] font-normal text-zinc-400">
                Amount
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {transactions.map((tx) => (
              <StatementActivityRow
                key={tx.id}
                transaction={tx}
                direction={direction}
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
  const [reconcileNotes, setReconcileNotes] = useState('')
  const [reconcileBusy, setReconcileBusy] = useState(false)
  const [reconcileFlash, setReconcileFlash] = useState<string | null>(null)
  const [reconcileError, setReconcileError] = useState<string | null>(null)
  const [settingsEditOpen, setSettingsEditOpen] = useState(false)
  const [settingsBusy, setSettingsBusy] = useState(false)
  const [settingsFlash, setSettingsFlash] = useState<string | null>(null)
  const [settingsError, setSettingsError] = useState<string | null>(null)
  const [metadataAccountName, setMetadataAccountName] = useState('')
  const [metadataRole, setMetadataRole] = useState('asset')
  const [cardMode, setCardMode] = useState<'standard' | 'credit_card'>('standard')
  const [metadataCardNetwork, setMetadataCardNetwork] = useState<CardNetworkOption>('generic')
  const [metadataCardLast4, setMetadataCardLast4] = useState('')
  const [metadataIssuer, setMetadataIssuer] = useState('')
  const [metadataCreditLimit, setMetadataCreditLimit] = useState('')
  const [metadataStatementDay, setMetadataStatementDay] = useState('')
  const [metadataPaymentDueDay, setMetadataPaymentDueDay] = useState('')
  const [metadataGracePeriodDays, setMetadataGracePeriodDays] = useState('')
  const [metadataAutopayMode, setMetadataAutopayMode] = useState<
    'off' | 'minimum_due' | 'statement_balance' | 'full_balance'
  >('off')
  const [metadataMinimumPaymentRule, setMetadataMinimumPaymentRule] =
    useState<MinimumPaymentRule>('issuer_default')
  const [metadataMinimumPaymentFixedAmount, setMetadataMinimumPaymentFixedAmount] = useState('')
  const [metadataDefaultFundingAccountId, setMetadataDefaultFundingAccountId] = useState('none')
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
  const [payMode, setPayMode] = useState<PaymentMode>('minimum')
  const [payCustomAmount, setPayCustomAmount] = useState('')
  const [payFundingAccountId, setPayFundingAccountId] = useState('')
  const [payDecision, setPayDecision] = useState<OverUnderDecision>('carry')
  const [payBusy, setPayBusy] = useState(false)
  const [payError, setPayError] = useState<string | null>(null)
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
  const accounts =
    accountsRes && 'data' in accountsRes && Array.isArray(accountsRes.data) ? accountsRes.data : []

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
  const isCreditCardAccount = account?.subtype === 'credit_card'

  const [page, setPage] = useState(1)
  const pageSize = 50

  const activateTransaction = (transaction: TransactionResponse) => {
    if (isBalanceReconciliationTransaction(transaction)) return
    setActiveTransaction(transaction)
    setDetailSidebarOpen(true)
  }

  const { data: transactionsRes, isLoading: transactionsLoading } = useTransactionsList({
    limit: 5000,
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
    const buckets = new Map<
      string,
      { credits: TransactionResponse[]; charges: TransactionResponse[] }
    >()
    for (const statement of sorted) {
      buckets.set(statementKeyFor(statement), { credits: [], charges: [] })
    }

    for (const tx of accountTransactions) {
      const isCredit = accountId ? isCardCreditTransaction(tx, accountId) : false
      const isCharge = accountId ? isCardChargeTransaction(tx, accountId) : false
      const owner = isCredit
        ? (creditOwningStatement(tx, sorted) ??
          sorted.find((statement, index) =>
            transactionFallsInCreditCycle(tx, statement, sorted[index + 1])
          ) ??
          null)
        : isCharge
          ? (sorted.find((statement, index) =>
              transactionFallsInChargeCycle(tx, statement, sorted[index + 1])
            ) ?? null)
          : null
      if (!owner) continue
      const bucket = buckets.get(statementKeyFor(owner))
      if (!bucket) continue
      if (isCredit) bucket.credits.push(tx)
      else if (isCharge) bucket.charges.push(tx)
    }

    const byDateDesc = (a: TransactionResponse, b: TransactionResponse) =>
      isoDateOnly(b.date).localeCompare(isoDateOnly(a.date))
    return sorted.map((statement) => {
      const bucket = buckets.get(statementKeyFor(statement)) ?? { credits: [], charges: [] }
      return {
        statement,
        credits: bucket.credits.slice().sort(byDateDesc),
        charges: bucket.charges.slice().sort(byDateDesc),
      }
    })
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

  const accountFlowTotals = useMemo(() => {
    if (!accountId) return { inflow: 0, outflow: 0 }
    let inf = 0
    let out = 0
    for (const tx of accountTransactions) {
      const s = accountTransactionFlowSplit(tx, accountId)
      inf += s.inflow
      out += s.outflow
    }
    return { inflow: inf, outflow: out }
  }, [accountId, accountTransactions])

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

  const momChange = useMemo(() => {
    if (!account) return { pct: null as number | null, label: 'MoM' as const }
    const creditCard = account.credit_card as CreditCardDetailMetrics | null | undefined
    const installmentOutstanding = Math.max(creditCard?.installment_outstanding_amount ?? 0, 0)
    if (
      account.subtype === 'credit_card' &&
      installmentOutstanding > currencyTolerance(account.currency_code)
    ) {
      return { pct: null as number | null, label: 'MoM' as const }
    }
    const now = new Date()
    const prior = impliedBalanceAtMonthStart(
      account.current_balance,
      account.id,
      accountTransactions,
      now
    )
    const denom = Math.abs(prior)
    if (denom < 1e-9) {
      return { pct: null as number | null, label: 'MoM' as const }
    }
    const pct = ((account.current_balance - prior) / denom) * 100
    return { pct, label: 'MoM' as const }
  }, [account, accountTransactions])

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

  const isCreditCard = account.subtype === 'credit_card'
  const creditCard = account.credit_card as CreditCardDetailMetrics | null | undefined
  const accountMoneyTolerance = currencyTolerance(account.currency_code)
  const accountInputStep = currencyInputStep(account.currency_code)
  const fundingAccounts = accounts.filter(
    (candidate) =>
      candidate.type === 'asset' &&
      candidate.id !== account.id &&
      candidate.currency_code === account.currency_code
  )
  const selectedPayAmount =
    statementToPay == null
      ? 0
      : payMode === 'minimum'
        ? statementMinimumRemaining(statementToPay)
        : payMode === 'full'
          ? statementRemainingDue(statementToPay)
          : (parseOptionalNumber(payCustomAmount) ?? 0)
  const selectedPayDiff = statementToPay
    ? selectedPayAmount - statementRemainingDue(statementToPay)
    : 0
  const paymentNeedsDecision = statementToPay
    ? Math.abs(selectedPayDiff) > accountMoneyTolerance
    : false
  const resolvedPayDecision = paymentNeedsDecision
    ? resolveOverUnderDecision(selectedPayDiff, payDecision, accountMoneyTolerance)
    : payDecision
  const { inflow, outflow } = accountFlowTotals
  const currentCardOwed = isCreditCard ? Math.max(-account.current_balance, 0) : null
  const cardCreditBalance = isCreditCard ? Math.max(account.current_balance, 0) : null
  const headlineBalance = isCreditCard ? (currentCardOwed ?? 0) : account.current_balance
  const utilizationPct =
    typeof creditCard?.utilization_pct === 'number'
      ? Math.max(0, Math.min(100, creditCard.utilization_pct))
      : null
  const balanceLabel = isCreditCard
    ? (cardCreditBalance ?? 0) > 0
      ? 'Card credit balance'
      : 'Current amount owed'
    : 'Balance'
  const reconcileButtonLabel = isCreditCard ? 'Adjust current balance' : 'Reconcile balance'
  const reconcileTitle = isCreditCard ? 'Adjust current card balance' : 'Reconcile current balance'
  const reconcileDescription = isCreditCard
    ? 'Enter the signed current credit-card balance as the bank presents it. This balance includes installment commitments that already occupy your available credit.'
    : 'Enter the current balance from your external record. If it differs from the ledger, a correction entry is posted.'

  function openSettingsEditor() {
    if (!account) return
    setMetadataAccountName(account.name)
    setMetadataRole(account.type)
    setCardMode(account.subtype === 'credit_card' ? 'credit_card' : 'standard')
    setMetadataCardNetwork(account.card_network ?? 'generic')
    setMetadataCardLast4(account.card_last4 ?? '')
    setMetadataIssuer(account.credit_card?.issuer ?? '')
    setMetadataCreditLimit(
      account.credit_card?.credit_limit != null ? String(account.credit_card.credit_limit) : ''
    )
    setMetadataStatementDay(
      account.credit_card?.statement_day != null ? String(account.credit_card.statement_day) : ''
    )
    setMetadataPaymentDueDay(
      account.credit_card?.payment_due_day != null
        ? String(account.credit_card.payment_due_day)
        : ''
    )
    setMetadataGracePeriodDays(
      account.credit_card?.grace_period_days != null
        ? String(account.credit_card.grace_period_days)
        : ''
    )
    setMetadataAutopayMode(account.credit_card?.autopay_mode ?? 'off')
    setMetadataMinimumPaymentRule(
      normalizeMinimumPaymentRule(account.credit_card?.minimum_payment_rule)
    )
    setMetadataMinimumPaymentFixedAmount(
      account.credit_card?.minimum_payment_fixed_amount != null
        ? String(account.credit_card.minimum_payment_fixed_amount)
        : ''
    )
    setMetadataDefaultFundingAccountId(creditCard?.default_funding_account_id ?? 'none')
    setSettingsError(null)
    setSettingsFlash(null)
    setSettingsEditOpen(true)
  }

  async function submitAccountSettings() {
    if (!account) return
    setSettingsError(null)
    setSettingsFlash(null)
    const creditLimitWire = metadataCreditLimit.trim()
      ? currencyAmountInputToWire(metadataCreditLimit, account.currency_code)
      : null
    const fixedMinimumWire = metadataMinimumPaymentFixedAmount.trim()
      ? currencyAmountInputToWire(metadataMinimumPaymentFixedAmount, account.currency_code)
      : null
    const creditLimitAmount = creditLimitWire == null ? undefined : Number(creditLimitWire)
    const fixedMinimumAmount = fixedMinimumWire == null ? undefined : Number(fixedMinimumWire)
    if (!metadataAccountName.trim()) {
      setSettingsError('Enter a card name before saving.')
      return
    }
    if (metadataCreditLimit.trim() && creditLimitWire == null) {
      setSettingsError('Credit limit has invalid precision for this currency.')
      return
    }
    if (
      cardMode === 'credit_card' &&
      metadataMinimumPaymentRule === 'fixed_amount' &&
      metadataMinimumPaymentFixedAmount.trim() &&
      fixedMinimumWire == null
    ) {
      setSettingsError('Fixed minimum amount has invalid precision for this currency.')
      return
    }
    if (
      cardMode === 'credit_card' &&
      metadataMinimumPaymentRule === 'fixed_amount' &&
      (fixedMinimumAmount == null || fixedMinimumAmount <= 0)
    ) {
      setSettingsError('Fixed minimum amount must be greater than zero.')
      setSettingsBusy(false)
      return
    }
    setSettingsBusy(true)
    try {
      const updatePayload: AccountSettingsUpdatePayload = {
        name: metadataAccountName.trim(),
        account_role: cardMode === 'credit_card' ? 'liability' : metadataRole,
        subtype: cardMode === 'credit_card' ? 'credit_card' : null,
        card_network: metadataCardNetwork,
        card_last4: metadataCardLast4.trim() || null,
        credit_card:
          cardMode === 'credit_card'
            ? {
                issuer: metadataIssuer.trim() || undefined,
                credit_limit: creditLimitAmount,
                statement_day: parseOptionalNumber(metadataStatementDay),
                payment_due_day: parseOptionalNumber(metadataPaymentDueDay),
                grace_period_days: parseOptionalNumber(metadataGracePeriodDays),
                autopay_mode: metadataAutopayMode,
                minimum_payment_rule: metadataMinimumPaymentRule,
                minimum_payment_fixed_amount: fixedMinimumAmount,
                default_funding_account_id:
                  metadataDefaultFundingAccountId === 'none'
                    ? undefined
                    : metadataDefaultFundingAccountId,
              }
            : null,
      }
      await updateAccount.mutateAsync({
        accountId: account.id,
        data: updatePayload,
      })
      await queryClient.invalidateQueries({ queryKey: getListAccountsAccountsGetQueryKey() })
      setSettingsFlash('Card settings updated.')
      setSettingsEditOpen(false)
    } catch (error) {
      setSettingsError(error instanceof Error ? error.message : 'Failed to update card settings.')
    } finally {
      setSettingsBusy(false)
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
            notes: reconcileNotes.trim() ? reconcileNotes.trim() : null,
          },
        }
      )
      await queryClient.invalidateQueries({ queryKey: getListAccountsAccountsGetQueryKey() })
      await invalidateLedgerDerivedQueries(queryClient)
      await queryClient.invalidateQueries({ queryKey: ['accounts', account.id, 'reconciliations'] })
      setReconcileFlash('Balance reconciled.')
      setBalanceEditOpen(false)
      setReconcileNotes('')
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const body = e.body as { detail?: { error?: string; current_balance?: number } }
        const cur = body?.detail?.current_balance
        await queryClient.invalidateQueries({ queryKey: getListAccountsAccountsGetQueryKey() })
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
    const defaultFunding = creditCard?.default_funding_account_id
    const validDefaultFunding =
      defaultFunding && fundingAccounts.some((candidate) => candidate.id === defaultFunding)
        ? defaultFunding
        : ''
    setStatementToPay(statement)
    setPayMode('minimum')
    setPayCustomAmount('')
    setPayFundingAccountId(validDefaultFunding)
    setPayDecision('carry')
    setPayError(null)
    payIdempotencyKeyRef.current = crypto.randomUUID()
  }

  async function submitStatementPayment() {
    if (!account || !statementToPay?.id) return
    const remainingDue = statementRemainingDue(statementToPay)
    const tolerance = currencyTolerance(account.currency_code)
    if (remainingDue <= tolerance) {
      setPayError('This statement is already fully paid.')
      return
    }
    const amount =
      payMode === 'minimum'
        ? statementMinimumRemaining(statementToPay)
        : payMode === 'full'
          ? remainingDue
          : (parseOptionalNumber(payCustomAmount) ?? Number.NaN)
    if (!payFundingAccountId) {
      setPayError('Choose a funding account.')
      return
    }
    if (payMode === 'minimum' && amount <= tolerance) {
      setPayError('The minimum payment is already satisfied. Choose Remaining balance to pay more.')
      return
    }
    if (!Number.isFinite(amount) || amount <= 0) {
      setPayError('Enter a valid payment amount.')
      return
    }
    if (
      payMode === 'custom' &&
      currencyAmountInputToWire(payCustomAmount, account.currency_code) === null
    ) {
      setPayError(
        `Enter an amount with at most ${currencyMoneyOptions(account.currency_code).maximumFractionDigits} decimal places.`
      )
      return
    }
    const diff = amount - remainingDue
    const needsDecision = Math.abs(diff) > tolerance
    const paymentIdempotencyKey = payIdempotencyKeyRef.current ?? crypto.randomUUID()
    payIdempotencyKeyRef.current = paymentIdempotencyKey
    setPayBusy(true)
    setPayError(null)
    try {
      await customFetch<CreditCardStatementPaymentResponse>(
        `/accounts/${account.id}/statements/${statementToPay.id}/pay`,
        {
          method: 'POST',
          body: {
            mode: payMode,
            custom_amount: payMode === 'custom' ? amount : null,
            funding_account_id: payFundingAccountId,
            over_under_decision: needsDecision
              ? resolveOverUnderDecision(diff, payDecision, tolerance)
              : null,
            idempotency_key: paymentIdempotencyKey,
          },
        }
      )
      await queryClient.invalidateQueries({ queryKey: getListAccountsAccountsGetQueryKey() })
      await queryClient.invalidateQueries({ queryKey: statementsQueryKey })
      await invalidateLedgerDerivedQueries(queryClient)
      payIdempotencyKeyRef.current = null
      setStatementToPay(null)
    } catch (error) {
      setPayError(error instanceof Error ? error.message : 'Payment failed.')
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
      await queryClient.invalidateQueries({ queryKey: getListAccountsAccountsGetQueryKey() })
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
            close_date: closed ? localIsoDate(new Date()) : null,
            note: null,
          },
        }
      )
      await queryClient.invalidateQueries({ queryKey: getListAccountsAccountsGetQueryKey() })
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
            <AccountCardFace account={account} />
          </div>

          {/* Middle: Balance & Flow */}
          <div className="flex flex-col justify-center xl:px-8 xl:border-r border-zinc-300/50 flex-1">
            <div className="text-zinc-600 text-[15px] mb-1">{balanceLabel}</div>
            <div className="text-[40px] font-normal tracking-tight text-zinc-900 mb-2 leading-none">
              <MoneyParts
                amount={headlineBalance}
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
                <div className="text-zinc-500 text-xs mb-1.5 font-normal">Income</div>
                <div className="font-normal text-zinc-900">
                  <MoneyParts
                    amount={inflow}
                    currency={account.currency_code}
                    options={currencyMoneyOptions(account.currency_code)}
                  />
                </div>
              </div>
              <div>
                <div className="text-zinc-500 text-xs mb-1.5 font-normal">Expenses</div>
                <div className="font-normal text-zinc-900">
                  <MoneyParts
                    amount={outflow}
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

                <dl className="flex flex-col divide-y divide-zinc-200/70">
                  <div className="flex items-baseline justify-between gap-6 py-3">
                    <dt className="text-sm text-zinc-500">Current cycle owed</dt>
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

                  <div className="flex items-baseline justify-between gap-6 py-3">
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

                  <div className="flex items-baseline justify-between gap-6 py-3">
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

                  <div className="flex items-baseline justify-between gap-6 py-3">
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

                  <div className="flex items-baseline justify-between gap-6 py-3">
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
          <div className="flex shrink-0 flex-col gap-1 pb-3 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
            <div className="flex flex-col">
              <h2 className="text-sm font-medium tracking-[-0.02em] text-zinc-950">
                {isCreditCard ? 'Statement activity' : 'Recent Transactions'}
              </h2>
            </div>

            <div className="flex shrink-0 items-center gap-2 max-sm:mt-2">
              {settingsFlash ? (
                <div className="text-xs font-normal text-emerald-600">{settingsFlash}</div>
              ) : null}
              {reconcileFlash ? (
                <div className="text-xs font-normal text-emerald-600">{reconcileFlash}</div>
              ) : null}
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
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-7 rounded-full border-[0.5px] border-black/[0.08] bg-white px-2.5 text-[12px] text-zinc-700 shadow-none"
                onClick={() => {
                  const snap = formatCurrencyAmountForWire(
                    account.current_balance,
                    account.currency_code
                  )
                  expectedBalanceSnapshotStrRef.current = snap
                  setReconcileAmountValue(snap)
                  setBalanceEditOpen(true)
                  setReconcileError(null)
                  setReconcileFlash(null)
                }}
              >
                {reconcileButtonLabel}
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                aria-pressed={detailSidebarOpen}
                aria-label={detailSidebarOpen ? 'Hide transaction details' : 'Show transaction details'}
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
                  {statementGroups.map(({ statement, credits, charges }, index) => {
                    const statementDisplayStatus = resolveStatementDisplayStatus(
                      statement,
                      account.currency_code
                    )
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
                                    status={statement.status}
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
                                <span
                                  className={cn(
                                    'rounded px-1.5 py-0.5 text-[12px] font-normal capitalize leading-none',
                                    statementStatusBadgeClassName(statementDisplayStatus)
                                  )}
                                >
                                  {statementDisplayStatus}
                                </span>
                                <span className="flex items-center gap-1.5 whitespace-nowrap text-zinc-600">
                                  <PaymentProgressRing
                                    kind={statement.payment_progress_kind}
                                    paidPercent={statement.payment_progress_paid_percent}
                                    overpaidPercent={statement.payment_progress_overpaid_percent}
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
                                <div className="group relative flex justify-end whitespace-nowrap">
                                  <button
                                    type="button"
                                    className="text-sm text-zinc-900 tabular-nums outline-none"
                                  >
                                    <span
                                      className={cn(
                                        'inline rounded-sm font-medium underline underline-offset-2 transition-colors',
                                        dueAmountUnderlineClassName(statement.timeline_node_state)
                                      )}
                                    >
                                      <MoneyParts
                                        amount={statement.statement_balance}
                                        currency={account.currency_code}
                                        options={currencyMoneyOptions(account.currency_code)}
                                      />
                                    </span>{' '}
                                    <span className="font-normal">due</span>
                                  </button>
                                  <dl className="pointer-events-auto absolute right-0 top-full z-20 mt-2 hidden w-[340px] flex-col gap-1 rounded-md border border-zinc-200 bg-white px-3 py-2 text-xs tabular-nums shadow-lg group-hover:flex group-focus-within:flex">
                                    <div className="flex items-center justify-between gap-4 text-zinc-500">
                                      <dt>Previous balance</dt>
                                      <dd className="text-zinc-700">
                                        <MoneyParts
                                          amount={statement.previous_balance}
                                          currency={account.currency_code}
                                          options={currencyMoneyOptions(account.currency_code)}
                                        />
                                      </dd>
                                    </div>
                                    <div className="flex items-center justify-between gap-4 text-zinc-500">
                                      <dt>
                                        <span className="mr-1 text-zinc-400">+</span>This cycle
                                        spend
                                      </dt>
                                      <dd className="text-zinc-700">
                                        <MoneyParts
                                          amount={statement.new_charges}
                                          currency={account.currency_code}
                                          options={currencyMoneyOptions(account.currency_code)}
                                        />
                                      </dd>
                                    </div>
                                    <div className="flex items-center justify-between gap-4 border-t border-zinc-200/70 pt-1 text-zinc-600">
                                      <dt>
                                        <span className="mr-1 text-zinc-400">=</span>Statement owed
                                      </dt>
                                      <dd className="font-normal text-zinc-900">
                                        <MoneyParts
                                          amount={statement.statement_balance}
                                          currency={account.currency_code}
                                          options={currencyMoneyOptions(account.currency_code)}
                                        />
                                      </dd>
                                    </div>
                                    <div className="flex items-center justify-between gap-4 text-zinc-500">
                                      <dt>
                                        <span className="mr-1 text-zinc-400">-</span>Paid
                                      </dt>
                                      <dd className="text-zinc-700">
                                        <MoneyParts
                                          amount={statement.paid_amount}
                                          currency={account.currency_code}
                                          options={currencyMoneyOptions(account.currency_code)}
                                        />
                                      </dd>
                                    </div>
                                    {(() => {
                                      const carry = statementCarryForward(
                                        statement,
                                        account.currency_code
                                      )
                                      const label =
                                        carry.kind === 'overpaid'
                                          ? 'Overpaid credit'
                                          : carry.kind === 'owing'
                                            ? 'Carried debt'
                                            : 'Settled'
                                      const carryBusy =
                                        carryForwardBusyStatementId === statement.id &&
                                        carryForwardBusy
                                      return (
                                        <>
                                          <div className="flex items-center justify-between gap-4 border-t border-zinc-200/70 pt-1">
                                            <dt className="font-normal text-zinc-600">
                                              {statement.carry_forward_disabled
                                                ? `Would carry · ${label}`
                                                : `Carry forward · ${label}`}
                                            </dt>
                                            <dd className="font-normal text-zinc-900">
                                              <MoneyParts
                                                amount={carry.magnitude}
                                                currency={account.currency_code}
                                                sign={
                                                  carry.kind === 'settled'
                                                    ? ''
                                                    : carry.kind === 'overpaid'
                                                      ? '+'
                                                      : '−'
                                                }
                                                options={currencyMoneyOptions(
                                                  account.currency_code
                                                )}
                                              />
                                            </dd>
                                          </div>
                                          {statement.carry_forward_disabled ? (
                                            <div className="flex flex-col gap-1 border-t border-zinc-200/70 pt-1">
                                              <div className="flex items-center justify-between gap-4">
                                                <dt className="font-normal text-zinc-600">
                                                  Carry forward
                                                </dt>
                                                <dd className="font-normal text-zinc-900">
                                                  Disabled
                                                </dd>
                                              </div>
                                              {statement.carry_forward_note ? (
                                                <div className="text-[11px] leading-4 text-zinc-500">
                                                  {statement.carry_forward_note}
                                                </div>
                                              ) : null}
                                              <Button
                                                type="button"
                                                variant="ghost"
                                                size="sm"
                                                className="mt-1 h-7 justify-start px-0 text-xs text-zinc-700 shadow-none hover:text-zinc-950"
                                                disabled={carryBusy || !statement.id}
                                                onClick={() =>
                                                  void updateStatementCarryForward(
                                                    statement,
                                                    false,
                                                    null
                                                  )
                                                }
                                              >
                                                {carryBusy
                                                  ? 'Restoring...'
                                                  : 'Restore carry forward'}
                                              </Button>
                                            </div>
                                          ) : carry.kind !== 'settled' ? (
                                            <div className="border-t border-zinc-200/70 pt-1">
                                              <Button
                                                type="button"
                                                variant="ghost"
                                                size="sm"
                                                className="h-7 justify-start px-0 text-xs text-zinc-700 shadow-none hover:text-zinc-950"
                                                disabled={carryBusy || !statement.id}
                                                onClick={() => {
                                                  setCarryForwardDialogStatement(statement)
                                                  setCarryForwardNote('')
                                                  setCarryForwardError(null)
                                                }}
                                              >
                                                Disable carry forward
                                              </Button>
                                            </div>
                                          ) : null}
                                        </>
                                      )
                                    })()}
                                    {(() => {
                                      const manualCloseBusy =
                                        manualCloseBusyStatementId === statement.id
                                      return statement.manually_closed ? (
                                        <div className="flex flex-col gap-1 border-t border-zinc-200/70 pt-1">
                                          <div className="flex items-center justify-between gap-4">
                                            <dt className="font-normal text-zinc-600">
                                              Statement closed
                                            </dt>
                                            <dd className="font-normal text-zinc-900">
                                              {statement.manual_close_date
                                                ? formatTimelineDateLabel(
                                                    statement.manual_close_date
                                                  )
                                                : 'Manual'}
                                            </dd>
                                          </div>
                                          {statement.manual_close_actionable ? (
                                            <Button
                                              type="button"
                                              variant="ghost"
                                              size="sm"
                                              className="mt-1 h-7 justify-start px-0 text-xs text-zinc-700 shadow-none hover:text-zinc-950"
                                              disabled={manualCloseBusy || !statement.id}
                                              onClick={() =>
                                                void updateStatementManualClose(statement, false)
                                              }
                                            >
                                              {manualCloseBusy
                                                ? 'Reopening...'
                                                : 'Reopen statement'}
                                            </Button>
                                          ) : null}
                                        </div>
                                      ) : statement.manual_close_actionable ? (
                                        <div className="border-t border-zinc-200/70 pt-1">
                                          <Button
                                            type="button"
                                            variant="ghost"
                                            size="sm"
                                            className="h-7 justify-start px-0 text-xs text-zinc-700 shadow-none hover:text-zinc-950"
                                            disabled={manualCloseBusy || !statement.id}
                                            onClick={() =>
                                              void updateStatementManualClose(statement, true)
                                            }
                                          >
                                            {manualCloseBusy ? 'Closing...' : 'Close statement'}
                                          </Button>
                                        </div>
                                      ) : null
                                    })()}
                                    {manualCloseError?.statementId === statement.id ? (
                                      <div className="border-t border-zinc-200/70 pt-1 text-[11px] leading-4 text-red-600">
                                        {manualCloseError.message}
                                      </div>
                                    ) : null}
                                  </dl>
                                </div>
                                {statement.id &&
                                statementRemainingDue(statement) > accountMoneyTolerance ? (
                                  <Button
                                    type="button"
                                    variant="ghost"
                                    size="sm"
                                    className="size-7 p-0 text-zinc-500 shadow-none hover:text-zinc-900"
                                    onClick={() => openPayDialog(statement)}
                                    aria-label={
                                      statement.is_open ? 'Pay current balance' : 'Pay statement'
                                    }
                                    title={
                                      statement.is_open ? 'Pay current balance' : 'Pay statement'
                                    }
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
                            credits.length === 0 && charges.length === 0 ? (
                              <div className="px-5 py-8 text-center text-[13px] text-zinc-400">
                                No activity in this cycle.
                              </div>
                            ) : (
                              <div className="flex flex-col">
                                <StatementActivityGroup
                                  label="Payments & credits"
                                  direction="in"
                                  transactions={credits}
                                  currencyCode={account.currency_code}
                                  subtotalAmount={statement.payments_credits}
                                  onEdit={activateTransaction}
                                />
                                <StatementActivityGroup
                                  label="Charges"
                                  direction="out"
                                  transactions={charges}
                                  currencyCode={account.currency_code}
                                  subtotalAmount={statement.new_charges}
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
            <div className="scrollbar-hide -mx-10 h-full min-h-0 w-[calc(100%+5rem)] min-w-0 flex-1 overflow-auto px-10 pb-28 pt-1">
              <AccountTransactionQueue
                transactions={paginatedTransactions}
                activeTransactionId={activeTransaction?.id ?? null}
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
                onActivate={activateTransaction}
                onToggleSelect={toggleCheckedTransaction}
                onToggleSelectAll={toggleCheckedAllVisible}
                buttonRefs={queueButtonRefs}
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

          <Dialog
            open={statementToPay !== null}
            onOpenChange={(next) => {
              if (!next && payBusy) return
              if (!next) {
                setStatementToPay(null)
                setPayError(null)
                payIdempotencyKeyRef.current = null
              }
            }}
          >
            <DialogContent className="sm:max-w-lg">
              <DialogHeader>
                <DialogTitle>Pay statement</DialogTitle>
                <DialogDescription>
                  Create a ledger transfer from a funding account to this credit card.
                </DialogDescription>
              </DialogHeader>
              {statementToPay ? (
                <div className="flex flex-col gap-4">
                  <div className="rounded-xl border border-zinc-200/70 bg-zinc-50/70 p-3 text-sm">
                    <div className="font-normal text-zinc-900">
                      {statementToPay.cycle_start_date} – {statementToPay.closing_date}
                    </div>
                    <div className="mt-1 text-zinc-500 tabular-nums">
                      Balance{' '}
                      <MoneyParts
                        amount={statementToPay.statement_balance}
                        currency={account.currency_code}
                        options={currencyMoneyOptions(account.currency_code)}
                      />
                      {' · '}Remaining{' '}
                      <MoneyParts
                        amount={statementRemainingDue(statementToPay)}
                        currency={account.currency_code}
                        options={currencyMoneyOptions(account.currency_code)}
                      />
                      {' · '}Minimum remaining{' '}
                      <MoneyParts
                        amount={statementMinimumRemaining(statementToPay)}
                        currency={account.currency_code}
                        options={currencyMoneyOptions(account.currency_code)}
                      />
                    </div>
                  </div>

                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="flex flex-col gap-2">
                      <Label htmlFor="statement-pay-mode">Payment amount</Label>
                      <Select
                        value={payMode}
                        onValueChange={(value) => setPayMode(value as PaymentMode)}
                      >
                        <SelectTrigger id="statement-pay-mode" className="w-full">
                          <SelectValue placeholder="Payment amount" />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectGroup>
                            <SelectItem value="minimum">Minimum due</SelectItem>
                            <SelectItem value="full">Remaining balance</SelectItem>
                            <SelectItem value="custom">Custom amount</SelectItem>
                          </SelectGroup>
                        </SelectContent>
                      </Select>
                    </div>

                    <div className="flex flex-col gap-2">
                      <Label htmlFor="statement-pay-funding">Funding account</Label>
                      <Select
                        value={payFundingAccountId}
                        onValueChange={setPayFundingAccountId}
                        disabled={fundingAccounts.length === 0}
                      >
                        <SelectTrigger id="statement-pay-funding" className="w-full">
                          <SelectValue placeholder="Select account" />
                        </SelectTrigger>
                        {fundingAccounts.length > 0 ? (
                          <SelectContent>
                            <SelectGroup>
                              {fundingAccounts.map((candidate) => (
                                <SelectItem key={candidate.id} value={candidate.id}>
                                  {candidate.name} · {candidate.currency_code}
                                </SelectItem>
                              ))}
                            </SelectGroup>
                          </SelectContent>
                        ) : null}
                      </Select>
                      {fundingAccounts.length === 0 ? (
                        <FieldDescription>
                          Create an asset account before posting a statement payment.
                        </FieldDescription>
                      ) : null}
                    </div>

                    {payMode === 'custom' ? (
                      <div className="flex flex-col gap-2 sm:col-span-2">
                        <Label htmlFor="statement-pay-custom">Custom payment amount</Label>
                        <Input
                          id="statement-pay-custom"
                          value={payCustomAmount}
                          onChange={(event) => setPayCustomAmount(event.target.value)}
                          inputMode="decimal"
                          step={accountInputStep}
                          placeholder="e.g. 1500"
                          autoComplete="off"
                        />
                      </div>
                    ) : null}
                  </div>

                  {paymentNeedsDecision ? (
                    <div className="flex flex-col gap-2 rounded-xl border border-zinc-200/70 p-3">
                      <Label htmlFor="statement-pay-decision">
                        {selectedPayDiff > 0 ? 'Overpayment handling' : 'Underpayment handling'}
                      </Label>
                      <Select
                        value={resolvedPayDecision}
                        onValueChange={(value) => setPayDecision(value as OverUnderDecision)}
                      >
                        <SelectTrigger id="statement-pay-decision" className="w-full">
                          <SelectValue placeholder="Choose handling" />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectGroup>
                            {selectedPayDiff > 0 ? (
                              <SelectItem value="overpay">Leave card credit</SelectItem>
                            ) : (
                              <SelectItem value="carry">Carry unpaid balance</SelectItem>
                            )}
                            <SelectItem value="reconcile">
                              Treat difference as correction
                            </SelectItem>
                          </SelectGroup>
                        </SelectContent>
                      </Select>
                      <FieldDescription>
                        Current payment amount:{' '}
                        <MoneyParts
                          amount={selectedPayAmount}
                          currency={account.currency_code}
                          options={currencyMoneyOptions(account.currency_code)}
                        />
                      </FieldDescription>
                    </div>
                  ) : null}

                  {payError ? (
                    <div className="text-xs font-normal text-red-600">{payError}</div>
                  ) : null}
                </div>
              ) : null}
              <DialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  disabled={payBusy}
                  onClick={() => {
                    setStatementToPay(null)
                    setPayError(null)
                    payIdempotencyKeyRef.current = null
                  }}
                >
                  Cancel
                </Button>
                <Button
                  type="button"
                  disabled={payBusy || fundingAccounts.length === 0}
                  onClick={() => void submitStatementPayment()}
                >
                  {payBusy ? 'Posting...' : 'Post payment'}
                </Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>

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
                    const carry = statementCarryForward(
                      carryForwardDialogStatement,
                      account.currency_code
                    )
                    return (
                      <div className="rounded-xl border border-zinc-200/70 bg-zinc-50/70 p-3 text-sm">
                        <div className="font-normal text-zinc-900">
                          {carryForwardDialogStatement.cycle_start_date} –{' '}
                          {carryForwardDialogStatement.closing_date}
                        </div>
                        <div className="mt-1 text-zinc-500 tabular-nums">
                          Would carry{' '}
                          <MoneyParts
                            amount={carry.magnitude}
                            currency={account.currency_code}
                            sign={
                              carry.kind === 'settled' ? '' : carry.kind === 'overpaid' ? '+' : '−'
                            }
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

          <Dialog
            open={settingsEditOpen}
            onOpenChange={(next) => {
              if (!next && settingsBusy) return
              setSettingsEditOpen(next)
              if (!next) setSettingsError(null)
            }}
          >
            <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl sm:rounded-[18px] rounded-[18px]">
              <DialogHeader>
                <DialogTitle className="flex items-center gap-2">
                  <span className="flex size-7 items-center justify-center rounded-md border border-zinc-200 bg-white text-zinc-700">
                    <HugeiconsIcon icon={CreditCardIcon} size={15} strokeWidth={1.7} aria-hidden />
                  </span>
                  Card setup
                </DialogTitle>
                <DialogDescription>
                  Maintain the card identity and billing rules used by account summaries and
                  statement activity.
                </DialogDescription>
              </DialogHeader>
              <div className="space-y-6 py-1">
                <div className="flex flex-col gap-4">
                  <div>
                    <h3 className="text-sm font-semibold text-zinc-950">Card Identity</h3>
                    <p className="text-xs text-zinc-400 mt-0.5">
                      {account.name} · {account.currency_code}
                    </p>
                  </div>

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div className="flex flex-col gap-2 sm:col-span-2">
                      <Label htmlFor="account-detail-card-name">Card name</Label>
                      <Input
                        id="account-detail-card-name"
                        value={metadataAccountName}
                        onChange={(event) => setMetadataAccountName(event.target.value)}
                        placeholder="e.g. HSBC Pulse"
                        required
                        autoComplete="off"
                      />
                    </div>
                    <div className="flex flex-col gap-2">
                      <Label htmlFor="account-detail-card-mode">Mode</Label>
                      <Select
                        value={cardMode}
                        onValueChange={(value) => {
                          const nextMode = value as 'standard' | 'credit_card'
                          setCardMode(nextMode)
                          if (nextMode === 'credit_card') setMetadataRole('liability')
                        }}
                      >
                        <SelectTrigger id="account-detail-card-mode" className="w-full">
                          <SelectValue placeholder="Select mode" />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectGroup>
                            <SelectItem value="standard">Standard account</SelectItem>
                            <SelectItem value="credit_card">Credit card</SelectItem>
                          </SelectGroup>
                        </SelectContent>
                      </Select>
                    </div>
                    <div className="flex flex-col gap-2">
                      <Label htmlFor="account-detail-role">Account role</Label>
                      <Select
                        value={cardMode === 'credit_card' ? 'liability' : metadataRole}
                        onValueChange={setMetadataRole}
                        disabled={cardMode === 'credit_card'}
                      >
                        <SelectTrigger id="account-detail-role" className="w-full">
                          <SelectValue placeholder="Select role" />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectGroup>
                            <SelectItem value="asset">Asset</SelectItem>
                            <SelectItem value="liability">Liability</SelectItem>
                          </SelectGroup>
                        </SelectContent>
                      </Select>
                    </div>
                    <div className="flex flex-col gap-2">
                      <Label htmlFor="account-detail-card-network">Card brand</Label>
                      <Select
                        value={metadataCardNetwork}
                        onValueChange={(value) =>
                          setMetadataCardNetwork(value as CardNetworkOption)
                        }
                      >
                        <SelectTrigger id="account-detail-card-network" className="w-full">
                          <SelectValue placeholder="Select card brand" />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectGroup>
                            <SelectItem value="generic">None / other</SelectItem>
                            <SelectItem value="visa">Visa</SelectItem>
                            <SelectItem value="mastercard">Mastercard</SelectItem>
                            <SelectItem value="unionpay">UnionPay / 银联</SelectItem>
                          </SelectGroup>
                        </SelectContent>
                      </Select>
                    </div>
                    <div className="flex flex-col gap-2">
                      <Label htmlFor="account-detail-card-last4">Last 4 digits</Label>
                      <Input
                        id="account-detail-card-last4"
                        value={metadataCardLast4}
                        onChange={(event) =>
                          setMetadataCardLast4(event.target.value.replace(/\D/g, '').slice(0, 4))
                        }
                        placeholder="1234"
                        inputMode="numeric"
                        maxLength={4}
                        autoComplete="off"
                      />
                    </div>
                  </div>
                </div>

                {cardMode === 'credit_card' ? (
                  <div className="flex flex-col gap-4">
                    <Separator className="bg-zinc-100" />

                    <div>
                      <h3 className="text-sm font-semibold text-zinc-950">Billing profile</h3>
                    </div>

                    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                      <div className="flex flex-col gap-2">
                        <Label htmlFor="account-detail-issuer">Issuer</Label>
                        <Input
                          id="account-detail-issuer"
                          value={metadataIssuer}
                          onChange={(e) => setMetadataIssuer(e.target.value)}
                          placeholder="e.g. HSBC"
                          autoComplete="off"
                        />
                      </div>
                      <div className="flex flex-col gap-2">
                        <Label htmlFor="account-detail-credit-limit">Credit limit</Label>
                        <Input
                          id="account-detail-credit-limit"
                          value={metadataCreditLimit}
                          onChange={(e) => setMetadataCreditLimit(e.target.value)}
                          placeholder="e.g. 50000"
                          inputMode="decimal"
                          min="0"
                          step={accountInputStep}
                          autoComplete="off"
                        />
                      </div>
                      <div className="flex flex-col gap-2">
                        <Label htmlFor="account-detail-statement-day">Statement day</Label>
                        <Input
                          id="account-detail-statement-day"
                          type="number"
                          min={1}
                          max={31}
                          value={metadataStatementDay}
                          onChange={(e) => setMetadataStatementDay(e.target.value)}
                          placeholder="1-31"
                          autoComplete="off"
                        />
                        <FieldDescription>
                          Changes apply to future cycles; closed statements stay unchanged.
                        </FieldDescription>
                      </div>
                      <div className="flex flex-col gap-2">
                        <Label htmlFor="account-detail-payment-due-day">Payment due day</Label>
                        <Input
                          id="account-detail-payment-due-day"
                          type="number"
                          min={1}
                          max={31}
                          value={metadataPaymentDueDay}
                          onChange={(e) => setMetadataPaymentDueDay(e.target.value)}
                          placeholder="1-31"
                          autoComplete="off"
                        />
                        <FieldDescription>
                          Uses the next configured calendar day after the statement closes. For
                          example, a statement closing on June 14 with due day 8 is due July 8.
                        </FieldDescription>
                      </div>
                      <div className="flex flex-col gap-2">
                        <Label htmlFor="account-detail-grace-days">
                          Issuer grace period reference (days)
                        </Label>
                        <Input
                          id="account-detail-grace-days"
                          value={metadataGracePeriodDays}
                          onChange={(e) => setMetadataGracePeriodDays(e.target.value)}
                          placeholder="e.g. 25"
                          inputMode="numeric"
                          autoComplete="off"
                        />
                      </div>
                      <div className="flex flex-col gap-2">
                        <Label htmlFor="account-detail-autopay">Payment plan preference</Label>
                        <Select
                          value={metadataAutopayMode}
                          onValueChange={(value) =>
                            setMetadataAutopayMode(
                              value as 'off' | 'minimum_due' | 'statement_balance' | 'full_balance'
                            )
                          }
                        >
                          <SelectTrigger id="account-detail-autopay" className="w-full">
                            <SelectValue placeholder="Autopay" />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectGroup>
                              {AUTOPAY_MODE_OPTIONS.map(({ value, label }) => (
                                <SelectItem key={value} value={value}>
                                  {label}
                                </SelectItem>
                              ))}
                            </SelectGroup>
                          </SelectContent>
                        </Select>
                        <FieldDescription>
                          Records a plan only; it does not schedule a bank transfer.
                        </FieldDescription>
                      </div>
                      <div className="flex flex-col gap-2 sm:col-span-2">
                        <Label htmlFor="account-detail-minimum-rule">Minimum payment rule</Label>
                        <Select
                          value={metadataMinimumPaymentRule}
                          onValueChange={(value) =>
                            setMetadataMinimumPaymentRule(
                              value as 'issuer_default' | 'fixed_amount'
                            )
                          }
                        >
                          <SelectTrigger id="account-detail-minimum-rule" className="w-full">
                            <SelectValue placeholder="Minimum payment rule" />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectGroup>
                              {MINIMUM_PAYMENT_RULE_OPTIONS.map(({ value, label }) => (
                                <SelectItem key={value} value={value}>
                                  {label}
                                </SelectItem>
                              ))}
                            </SelectGroup>
                          </SelectContent>
                        </Select>
                        {metadataMinimumPaymentRule === 'issuer_default' ? (
                          <FieldDescription>
                            Uses the full statement balance when the issuer's exact minimum formula
                            is not recorded.
                          </FieldDescription>
                        ) : null}
                      </div>
                      {metadataMinimumPaymentRule === 'fixed_amount' ? (
                        <div className="flex flex-col gap-2 sm:col-span-2">
                          <Label htmlFor="account-detail-minimum-fixed-amount">
                            Fixed minimum amount
                          </Label>
                          <Input
                            id="account-detail-minimum-fixed-amount"
                            value={metadataMinimumPaymentFixedAmount}
                            onChange={(e) => setMetadataMinimumPaymentFixedAmount(e.target.value)}
                            placeholder="e.g. 500"
                            inputMode="decimal"
                            min={accountInputStep}
                            step={accountInputStep}
                            required={metadataMinimumPaymentRule === 'fixed_amount'}
                            autoComplete="off"
                          />
                        </div>
                      ) : null}
                      <div className="flex flex-col gap-2 sm:col-span-2">
                        <Label htmlFor="account-detail-default-funding">
                          Default funding account
                        </Label>
                        <Select
                          value={metadataDefaultFundingAccountId}
                          onValueChange={setMetadataDefaultFundingAccountId}
                        >
                          <SelectTrigger id="account-detail-default-funding" className="w-full">
                            <SelectValue placeholder="Select funding account" />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectGroup>
                              <SelectItem value="none">No default</SelectItem>
                              {fundingAccounts.map((candidate) => (
                                <SelectItem key={candidate.id} value={candidate.id}>
                                  {candidate.name} · {candidate.currency_code}
                                </SelectItem>
                              ))}
                            </SelectGroup>
                          </SelectContent>
                        </Select>
                      </div>
                    </div>
                  </div>
                ) : null}

                {settingsError ? (
                  <div className="text-sm font-normal text-red-600">{settingsError}</div>
                ) : null}
              </div>
              <DialogFooter className="grid w-full grid-cols-1 gap-3 sm:grid-cols-2">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setSettingsEditOpen(false)}
                  disabled={settingsBusy}
                >
                  Cancel
                </Button>
                <Button type="button" onClick={submitAccountSettings} disabled={settingsBusy}>
                  {settingsBusy ? 'Saving...' : 'Save setup'}
                </Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>

          <Dialog
            open={balanceEditOpen}
            onOpenChange={(next) => {
              if (!next && reconcileBusy) return
              setBalanceEditOpen(next)
              if (!next) setReconcileError(null)
            }}
          >
            <DialogContent className="sm:max-w-md">
              <DialogHeader>
                <DialogTitle>{reconcileTitle}</DialogTitle>
                <DialogDescription>{reconcileDescription}</DialogDescription>
              </DialogHeader>
              <div className="flex flex-col gap-3">
                <div className="flex flex-col gap-1.5">
                  <div className="text-[11px] font-normal text-zinc-500">Target balance</div>
                  <Input
                    ref={targetAmountInputRef}
                    inputMode="decimal"
                    value={reconcileAmountValue}
                    onChange={(ev) => setReconcileAmountValue(ev.target.value)}
                    className="font-mono tabular-nums"
                    step={accountInputStep}
                    disabled={reconcileBusy}
                    autoComplete="off"
                  />
                </div>
                <div className="flex flex-col gap-1.5">
                  <div className="text-[11px] font-normal text-zinc-500">Note (optional)</div>
                  <Input
                    value={reconcileNotes}
                    onChange={(ev) => setReconcileNotes(ev.target.value)}
                    placeholder="e.g. March statement"
                    disabled={reconcileBusy}
                  />
                </div>
                {reconcileError ? (
                  <div className="text-xs font-normal text-red-600">{reconcileError}</div>
                ) : null}
              </div>
              <DialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  disabled={reconcileBusy}
                  onClick={() => {
                    setBalanceEditOpen(false)
                    setReconcileError(null)
                  }}
                >
                  Cancel
                </Button>
                <Button
                  type="button"
                  disabled={reconcileBusy}
                  onClick={() => void submitReconcile()}
                >
                  {reconcileBusy ? 'Saving…' : 'Save'}
                </Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>
        </div>
      </main>
    </div>
  )
}
