import {
  Archive03Icon,
  Cancel01Icon,
  CheckmarkCircle02Icon,
  CreditCardIcon,
  Delete02Icon,
  InformationCircleIcon,
  LayoutAlignLeftIcon,
  LayoutAlignRightIcon,
  MinusPlus02Icon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import { ArrowDown01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'
import { ArrowDownIcon } from '@radix-ui/react-icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useReducedMotion } from 'framer-motion'
import { ChevronRight } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useOutletContext, useParams } from 'react-router'
import { toast } from 'sonner'

import { AccountCardFace } from '@/components/accounts/AccountCardFace'
import { AccountNetworkMark } from '@/components/accounts/AccountNetworkMark'
import { AccountVestrySelectionOption } from '@/components/accounts/AccountVestrySelectionOption'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { BalanceReconciliationDialog } from '@/components/accounts/BalanceReconciliationDialog'
import {
  CreditCardRepaymentDialog,
  type CreditCardRepaymentDraft,
} from '@/components/accounts/CreditCardRepaymentDialog'
import { StatementStatusIcon } from '@/components/accounts/StatementStatusIcon'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import { AccountTransactionDetailSidebar } from '@/components/transactions/AccountTransactionDetailSidebar'
import { TransactionReviewDetailEmpty } from '@/components/transactions/review-detail'
import { TransactionActivityTable } from '@/components/transactions/TransactionActivityTable'
import { invalidateLedgerDerivedQueries, useTransactionsList } from '@/components/transactions/api'
import { splitCategoryPath } from '@/components/transactions/categoryUi'
import {
  type TransactionResponse,
  isBalanceReconciliationTransaction,
} from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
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
  DialogClose,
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
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import {
  WORKSPACE_FORM_OVERLAY_CLASS,
  workspaceFormLabelClassName,
} from '@/components/ui/workspace-form-dialog'
import { useCategories } from '@/features/categories/hooks'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { cn } from '@/lib/utils'
import { type AccountUpdateRequest, ApiError, customFetch } from '@/shared/api'
import currencyCodes from '@/shared/currency-codes.json'
import { getListAccountsAccountsGetQueryKey } from '@/shared/api/generated/endpoints/accounts/accounts'
import {
  useDeleteAccountAccountsAccountIdDelete,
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

const CURRENCIES = currencyCodes as string[]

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
const CARD_MODE_OPTIONS = [
  { value: 'standard', label: 'Standard account' },
  { value: 'credit_card', label: 'Credit card' },
] as const
const ACCOUNT_ROLE_OPTIONS = [
  { value: 'asset', label: 'Asset' },
  { value: 'liability', label: 'Liability' },
] as const
const CARD_NETWORK_OPTIONS = [
  { value: 'generic', label: 'Default' },
  { value: 'visa', label: 'Visa' },
  { value: 'mastercard', label: 'Mastercard' },
  { value: 'amex', label: 'Amex' },
  { value: 'unionpay', label: 'UnionPay' },
  { value: 'jcb', label: 'JCB' },
] as const

/** Dense h-8 controls — match AccountsPage / New account form. */
const cardSetupControlClassName =
  'box-border h-8 rounded-[9px] border border-zinc-200 bg-white px-2.5 py-0 text-[13px] leading-none text-zinc-900 shadow-none transition-colors hover:bg-zinc-50 focus-visible:border-zinc-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 [&::-webkit-calendar-picker-indicator]:my-0 [&::-webkit-datetime-edit]:leading-none [&::-webkit-datetime-edit-fields-wrapper]:p-0'

const cardSetupSelectTriggerClassName = cn(
  cardSetupControlClassName,
  'flex items-center justify-between gap-2 text-left font-normal leading-none [&_span]:leading-none'
)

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
  signed_remainder?: number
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
type PaymentProgressKind = 'paid' | 'overpaid'
type StatementDisplayStatus = 'open' | 'paid' | 'overdue' | 'unpaid' | 'partially paid'
type TimelineState = 'pending' | 'active' | 'inactive'
type CardNetworkOption = (typeof CARD_NETWORK_OPTIONS)[number]['value']
type CardModeOption = (typeof CARD_MODE_OPTIONS)[number]['value']

type CreditCardProfileUpdatePayload = NonNullable<AccountUpdateRequest['credit_card']> & {
  default_funding_account_id?: string
}

type AccountSettingsUpdatePayload = Omit<AccountUpdateRequest, 'account_type'> & {
  account_type?: 'asset' | 'liability' | 'credit_card'
  credit_card?: CreditCardProfileUpdatePayload | null
}

const EMPTY_STATEMENTS: CreditCardStatement[] = []

function isCardNetworkOption(value: string | null | undefined): value is CardNetworkOption {
  return CARD_NETWORK_OPTIONS.some((option) => option.value === value)
}

function cardBrandLogoClassName(network: CardNetworkOption): string | undefined {
  if (network === 'generic') return undefined
  if (network === 'amex' || network === 'jcb') return 'h-4 w-auto'
  if (network === 'visa') return 'h-3 w-auto'
  return 'h-3.5 w-auto'
}

function CardBrandMark({
  network,
  muted = false,
}: {
  network: CardNetworkOption
  muted?: boolean
}) {
  return (
    <AccountNetworkMark
      account={{ card_network: network }}
      muted={muted}
      iconSize={15}
      className={cardBrandLogoClassName(network)}
    />
  )
}

/** Label-adjacent info tip — same chrome as chat message footer tooltips. */
function CardSetupFieldInfo({ label, tip }: { label: string; tip: string }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={`${label} info`}
          className="inline-flex size-4 shrink-0 items-center justify-center rounded text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-700"
        >
          <HugeiconsIcon icon={InformationCircleIcon} size={12} strokeWidth={1.7} aria-hidden />
        </button>
      </TooltipTrigger>
      <TooltipContent
        side="top"
        className="mb-0.5 max-w-[220px] rounded-lg border border-zinc-200/80 bg-white px-2.5 py-1.5 text-[12px] font-normal leading-snug text-zinc-900 shadow-[0_6px_18px_-10px_rgba(0,0,0,0.24),0_1px_5px_-3px_rgba(0,0,0,0.16)]"
      >
        {tip}
      </TooltipContent>
    </Tooltip>
  )
}

function CardSetupFieldLabel({
  htmlFor,
  children,
  tip,
}: {
  htmlFor?: string
  children: string
  tip?: string
}) {
  return (
    <div className="flex items-center gap-1">
      <Label htmlFor={htmlFor} className={workspaceFormLabelClassName}>
        {children}
      </Label>
      {tip ? <CardSetupFieldInfo label={children} tip={tip} /> : null}
    </div>
  )
}

function normalizeMinimumPaymentRule(value: string | null | undefined): MinimumPaymentRule {
  return value === 'fixed_amount' ? 'fixed_amount' : 'issuer_default'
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

function localIsoDate(value: Date, timeZone: string): string {
  return getLocalDateKey(value, timeZone)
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

/** Backend-authored signed carry: positive owing, negative overpaid credit. */
function statementCarryForward(
  statement: CreditCardStatement,
  currency: string
): {
  signed: number
  magnitude: number
  kind: 'owing' | 'overpaid' | 'settled'
} {
  const signed = statement.signed_remainder ?? 0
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
  const timezone = useProfileTimezone()
  const [reconcileDate, setReconcileDate] = useState(() => getLocalDateKey(new Date(), timezone))
  const [reconcileNotes, setReconcileNotes] = useState('')
  const [reconcileBusy, setReconcileBusy] = useState(false)
  const [reconcileFlash, setReconcileFlash] = useState<string | null>(null)
  const [reconcileError, setReconcileError] = useState<string | null>(null)
  const [settingsEditOpen, setSettingsEditOpen] = useState(false)
  const [settingsBusy, setSettingsBusy] = useState(false)
  const [archiveBusy, setArchiveBusy] = useState(false)
  const [settingsError, setSettingsError] = useState<string | null>(null)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [metadataAccountName, setMetadataAccountName] = useState('')
  const [metadataCurrencyCode, setMetadataCurrencyCode] = useState('')
  const [metadataRole, setMetadataRole] = useState<'asset' | 'liability'>('asset')
  const [cardMode, setCardMode] = useState<CardModeOption>('standard')
  const [metadataCardNetwork, setMetadataCardNetwork] = useState<CardNetworkOption>('generic')
  const [metadataCardLast4, setMetadataCardLast4] = useState('')
  const [metadataCreditLimit, setMetadataCreditLimit] = useState('')
  const [metadataStatementDay, setMetadataStatementDay] = useState('')
  const [metadataPaymentDueDay, setMetadataPaymentDueDay] = useState('')
  const [metadataAutopayMode, setMetadataAutopayMode] = useState<
    'off' | 'minimum_due' | 'statement_balance' | 'full_balance'
  >('off')
  const [metadataMinimumPaymentRule, setMetadataMinimumPaymentRule] =
    useState<MinimumPaymentRule>('issuer_default')
  const [metadataMinimumPaymentFixedAmount, setMetadataMinimumPaymentFixedAmount] = useState('')
  const [metadataDefaultFundingAccountId, setMetadataDefaultFundingAccountId] = useState('none')
  const [cardModeMenuOpen, setCardModeMenuOpen] = useState(false)
  const [accountRoleMenuOpen, setAccountRoleMenuOpen] = useState(false)
  const [cardBrandMenuOpen, setCardBrandMenuOpen] = useState(false)
  const [autopayMenuOpen, setAutopayMenuOpen] = useState(false)
  const [minPaymentRuleMenuOpen, setMinPaymentRuleMenuOpen] = useState(false)
  const [fundingAccountMenuOpen, setFundingAccountMenuOpen] = useState(false)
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
  const { currency: reportingCurrency } = useReportingCurrency()
  const layoutContext = useOutletContext<AppLayoutChatOutletContext | null>()
  const categoriesQuery = useCategories()
  const updateAccount = useUpdateAccountAccountsAccountIdPut()
  const deleteAccount = useDeleteAccountAccountsAccountIdDelete()
  const accounts =
    accountsRes && 'data' in accountsRes && Array.isArray(accountsRes.data) ? accountsRes.data : []
  const userCurrencyCodes = useMemo(() => {
    const seen = new Set<string>()
    const codes: string[] = []
    for (const raw of [reportingCurrency, ...accounts.map((item) => item.currency_code)]) {
      const code = raw?.trim().toUpperCase() ?? ''
      if (!code || seen.has(code) || !CURRENCIES.includes(code)) continue
      seen.add(code)
      codes.push(code)
    }
    return codes
  }, [accounts, reportingCurrency])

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
      account.type === 'credit_card' &&
      installmentOutstanding > currencyTolerance(account.currency_code)
    ) {
      return { pct: null as number | null, label: 'MoM' as const }
    }
    const now = dateFromLocalDateKey(getLocalDateKey(new Date(), timezone))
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
  }, [account, accountTransactions, timezone])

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
  const creditCard = account.credit_card as CreditCardDetailMetrics | null | undefined
  const accountMoneyTolerance = currencyTolerance(account.currency_code)
  const accountInputStep = currencyInputStep(account.currency_code)
  const fundingAccounts = accounts.filter(
    (candidate) => candidate.type === 'asset' && candidate.id !== account.id
  )
  const selectedFundingAccount = fundingAccounts.find(
    (candidate) => candidate.id === metadataDefaultFundingAccountId
  )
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
    setMetadataCurrencyCode(account.currency_code)
    setMetadataRole(
      account.type === 'liability' || account.type === 'credit_card' ? 'liability' : 'asset'
    )
    setCardMode(account.type === 'credit_card' ? 'credit_card' : 'standard')
    setMetadataCardNetwork(
      isCardNetworkOption(account.card_network) ? account.card_network : 'generic'
    )
    setMetadataCardLast4(account.card_last4 ?? '')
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
    setSettingsEditOpen(true)
  }

  async function submitAccountSettings() {
    if (!account) return
    setSettingsError(null)
    const settingsCurrency = metadataCurrencyCode.trim().toUpperCase() || account.currency_code
    const creditLimitWire = metadataCreditLimit.trim()
      ? currencyAmountInputToWire(metadataCreditLimit, settingsCurrency)
      : null
    const fixedMinimumWire = metadataMinimumPaymentFixedAmount.trim()
      ? currencyAmountInputToWire(metadataMinimumPaymentFixedAmount, settingsCurrency)
      : null
    const creditLimitAmount = creditLimitWire == null ? undefined : Number(creditLimitWire)
    const fixedMinimumAmount = fixedMinimumWire == null ? undefined : Number(fixedMinimumWire)
    if (!metadataAccountName.trim()) {
      setSettingsError('Enter a card name before saving.')
      return
    }
    if (!settingsCurrency) {
      setSettingsError('Select a currency before saving.')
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
      const nextAccountType = cardMode === 'credit_card' ? 'credit_card' : metadataRole
      const updatePayload: AccountSettingsUpdatePayload = {
        name: metadataAccountName.trim(),
        ...(nextAccountType !== account.type ? { account_type: nextAccountType } : {}),
        ...(settingsCurrency !== account.currency_code ? { currency_code: settingsCurrency } : {}),
        card_network: metadataCardNetwork,
        card_last4: metadataCardLast4.trim() || null,
        credit_card:
          cardMode === 'credit_card'
            ? {
                // Issuer is no longer editable; preserve existing so card-face
                // brand matching is not cleared on save.
                ...(account.credit_card?.issuer ? { issuer: account.credit_card.issuer } : {}),
                credit_limit: creditLimitAmount,
                statement_day: parseOptionalNumber(metadataStatementDay),
                payment_due_day: parseOptionalNumber(metadataPaymentDueDay),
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
      toast.success('Card settings updated.')
      setSettingsEditOpen(false)
    } catch (error) {
      setSettingsError(error instanceof Error ? error.message : 'Failed to update card settings.')
    } finally {
      setSettingsBusy(false)
    }
  }

  async function submitAccountDeletion() {
    if (!account || deleteAccount.isPending) return
    setDeleteError(null)
    try {
      await deleteAccount.mutateAsync({ accountId: account.id })
      await queryClient.invalidateQueries({ queryKey: getListAccountsAccountsGetQueryKey() })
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
    setSettingsError(null)
    setArchiveBusy(true)
    try {
      await customFetch(`/accounts/${account.id}/archive`, { method: 'POST' })
      await queryClient.invalidateQueries({ queryKey: getListAccountsAccountsGetQueryKey() })
      await invalidateLedgerDerivedQueries(queryClient)
      toast.success('Account archived.', { description: account.name })
      setSettingsEditOpen(false)
      navigate('/accounts', { replace: true })
    } catch (error) {
      setSettingsError(error instanceof Error ? error.message : 'Failed to archive account.')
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
    setStatementToPay(statement)
    setPayError(null)
    payIdempotencyKeyRef.current = crypto.randomUUID()
  }

  async function submitStatementPayment(draft: CreditCardRepaymentDraft) {
    if (!account || !statementToPay?.id) return
    const remainingDue = statementRemainingDue(statementToPay)
    const tolerance = currencyTolerance(account.currency_code)
    if (remainingDue <= tolerance) {
      setPayError('This statement is already fully paid.')
      return
    }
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
            mode: draft.mode === 'remaining' ? 'full' : draft.mode,
            custom_amount: draft.mode === 'custom' ? draft.paymentAmount : null,
            funding_account_id: draft.fundingAccountId,
            funding_amount: draft.fundingAmount,
            over_under_decision: draft.decision,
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
            close_date: closed ? localIsoDate(new Date(), timezone) : null,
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
                {isCreditCard ? 'Statement activity' : 'Recent transactions'}
              </h2>
            </div>

            <div className="flex shrink-0 items-center gap-2 max-sm:mt-2">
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
                                      <div className="group relative flex justify-end whitespace-nowrap">
                                        <button
                                          type="button"
                                          className="text-sm text-zinc-900 tabular-nums outline-none"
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
                                                options={currencyMoneyOptions(
                                                  account.currency_code
                                                )}
                                              />
                                            </dd>
                                          </div>
                                          <div className="flex items-center justify-between gap-4 text-zinc-500">
                                            <dt>
                                              <span className="mr-1 text-zinc-400">+</span>This
                                              cycle spend
                                            </dt>
                                            <dd className="text-zinc-700">
                                              <MoneyParts
                                                amount={statement.new_charges}
                                                currency={account.currency_code}
                                                options={currencyMoneyOptions(
                                                  account.currency_code
                                                )}
                                              />
                                            </dd>
                                          </div>
                                          <div className="flex items-center justify-between gap-4 border-t border-zinc-200/70 pt-1 text-zinc-600">
                                            <dt>
                                              <span className="mr-1 text-zinc-400">=</span>Statement
                                              owed
                                            </dt>
                                            <dd className="font-normal text-zinc-900">
                                              <MoneyParts
                                                amount={statement.statement_balance}
                                                currency={account.currency_code}
                                                options={currencyMoneyOptions(
                                                  account.currency_code
                                                )}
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
                                                options={currencyMoneyOptions(
                                                  account.currency_code
                                                )}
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
                                                      void updateStatementManualClose(
                                                        statement,
                                                        false
                                                      )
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
                                                  {manualCloseBusy
                                                    ? 'Closing...'
                                                    : 'Close statement'}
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
                                            statement.is_open
                                              ? 'Pay current balance'
                                              : 'Pay statement'
                                          }
                                          title={
                                            statement.is_open
                                              ? 'Pay current balance'
                                              : 'Pay statement'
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
                    <TransactionActivityTable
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
              minimumAmount={statementMinimumRemaining(statementToPay)}
              remainingAmount={statementRemainingDue(statementToPay)}
              fxRates={layoutContext?.marketData?.fx_rates}
              fxRatesLoading={layoutContext?.marketLoading}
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
            <DialogContent
              showClose={false}
              className="flex max-h-[calc(100vh-2rem)] w-[calc(100%-2rem)] max-w-[640px] flex-col gap-0 overflow-hidden p-0"
              overlayClassName={WORKSPACE_FORM_OVERLAY_CLASS}
            >
              <DialogHeader className="shrink-0 space-y-1.5 px-5 pb-1.5 pt-5 pr-14 text-left">
                <DialogTitle className="text-[14px] font-medium tracking-[-0.02em] text-zinc-950">
                  Card setup
                </DialogTitle>
                <DialogDescription className="text-[13px] text-zinc-500">
                  Update identity and billing rules. Balance is not changed here.
                </DialogDescription>
                <DialogClose asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label="Close"
                    disabled={settingsBusy}
                    className="absolute right-4 top-4 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-900"
                  >
                    <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
                  </Button>
                </DialogClose>
              </DialogHeader>

              <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 pb-4 pt-0">
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div className="flex flex-col gap-2 sm:col-span-2">
                    <Label
                      htmlFor="account-detail-card-name"
                      className={workspaceFormLabelClassName}
                    >
                      Card name
                    </Label>
                    <Input
                      id="account-detail-card-name"
                      value={metadataAccountName}
                      onChange={(event) => setMetadataAccountName(event.target.value)}
                      placeholder="e.g. HSBC Pulse"
                      required
                      autoComplete="off"
                      className={cardSetupControlClassName}
                    />
                  </div>

                  <div className="flex flex-col gap-2">
                    <Label className={workspaceFormLabelClassName}>Mode</Label>
                    <Popover open={cardModeMenuOpen} onOpenChange={setCardModeMenuOpen}>
                      <PopoverTrigger asChild>
                        <button
                          type="button"
                          id="account-detail-card-mode"
                          aria-label="Mode"
                          aria-expanded={cardModeMenuOpen}
                          className={cn(
                            'flex w-full items-center',
                            cardSetupSelectTriggerClassName
                          )}
                        >
                          <span className="min-w-0 flex-1 truncate">
                            {CARD_MODE_OPTIONS.find((option) => option.value === cardMode)?.label ??
                              'Select mode'}
                          </span>
                          <HugeiconsIcon
                            icon={ArrowDown01Icon}
                            size={13}
                            strokeWidth={1.7}
                            className="shrink-0 text-zinc-400"
                            aria-hidden
                          />
                        </button>
                      </PopoverTrigger>
                      <VestrySelectionMenuContent
                        align="start"
                        side="bottom"
                        sideOffset={6}
                        className="w-[var(--radix-popover-trigger-width)] pt-1 pb-1"
                      >
                        {CARD_MODE_OPTIONS.map((option) => (
                          <VestrySelectionMenuOption
                            key={option.value}
                            label={option.label}
                            selected={option.value === cardMode}
                            onSelect={() => {
                              setCardMode(option.value)
                              if (option.value === 'credit_card') setMetadataRole('liability')
                              setCardModeMenuOpen(false)
                            }}
                          />
                        ))}
                      </VestrySelectionMenuContent>
                    </Popover>
                  </div>

                  <div className="flex flex-col gap-2">
                    <Label className={workspaceFormLabelClassName}>Currency</Label>
                    <CurrencyPicker
                      id="account-detail-currency"
                      ariaLabel="Currency"
                      variant="settings"
                      currencyCodes={CURRENCIES}
                      userCurrencyCodes={userCurrencyCodes}
                      value={metadataCurrencyCode}
                      onValueChange={setMetadataCurrencyCode}
                      triggerClassName={cn(
                        cardSetupSelectTriggerClassName,
                        'w-full min-w-0 gap-2 px-2.5 font-normal'
                      )}
                    />
                  </div>

                  <div className="flex flex-col gap-2">
                    <Label className={workspaceFormLabelClassName}>Account role</Label>
                    <Popover
                      open={accountRoleMenuOpen}
                      onOpenChange={(open) => {
                        if (cardMode === 'credit_card') return
                        setAccountRoleMenuOpen(open)
                      }}
                    >
                      <PopoverTrigger asChild>
                        <button
                          type="button"
                          id="account-detail-role"
                          aria-label="Account role"
                          aria-expanded={accountRoleMenuOpen}
                          disabled={cardMode === 'credit_card'}
                          className={cn(
                            'flex w-full items-center',
                            cardSetupSelectTriggerClassName,
                            cardMode === 'credit_card' && 'cursor-not-allowed opacity-60'
                          )}
                        >
                          <span className="min-w-0 flex-1 truncate">
                            {ACCOUNT_ROLE_OPTIONS.find(
                              (option) =>
                                option.value ===
                                (cardMode === 'credit_card' ? 'liability' : metadataRole)
                            )?.label ?? 'Select role'}
                          </span>
                          <HugeiconsIcon
                            icon={ArrowDown01Icon}
                            size={13}
                            strokeWidth={1.7}
                            className="shrink-0 text-zinc-400"
                            aria-hidden
                          />
                        </button>
                      </PopoverTrigger>
                      <VestrySelectionMenuContent
                        align="start"
                        side="bottom"
                        sideOffset={6}
                        className="w-[var(--radix-popover-trigger-width)] pt-1 pb-1"
                      >
                        {ACCOUNT_ROLE_OPTIONS.map((option) => (
                          <VestrySelectionMenuOption
                            key={option.value}
                            label={option.label}
                            selected={
                              option.value ===
                              (cardMode === 'credit_card' ? 'liability' : metadataRole)
                            }
                            onSelect={() => {
                              setMetadataRole(option.value)
                              setAccountRoleMenuOpen(false)
                            }}
                          />
                        ))}
                      </VestrySelectionMenuContent>
                    </Popover>
                  </div>

                  <div className="flex flex-col gap-2">
                    <Label className={workspaceFormLabelClassName}>Card brand</Label>
                    <Popover open={cardBrandMenuOpen} onOpenChange={setCardBrandMenuOpen}>
                      <PopoverTrigger asChild>
                        <button
                          type="button"
                          id="account-detail-card-network"
                          aria-label="Card brand"
                          aria-expanded={cardBrandMenuOpen}
                          className={cn(
                            'flex w-full items-center gap-2',
                            cardSetupSelectTriggerClassName
                          )}
                        >
                          <span className="flex w-6 shrink-0 items-center justify-center">
                            <CardBrandMark network={metadataCardNetwork} />
                          </span>
                          <span className="min-w-0 flex-1 truncate">
                            {CARD_NETWORK_OPTIONS.find(
                              (option) => option.value === metadataCardNetwork
                            )?.label ?? 'Card brand'}
                          </span>
                          <HugeiconsIcon
                            icon={ArrowDown01Icon}
                            size={13}
                            strokeWidth={1.7}
                            className="shrink-0 text-zinc-400"
                            aria-hidden
                          />
                        </button>
                      </PopoverTrigger>
                      <VestrySelectionMenuContent
                        align="start"
                        side="bottom"
                        sideOffset={6}
                        className="w-[var(--radix-popover-trigger-width)] pt-1 pb-1"
                      >
                        {CARD_NETWORK_OPTIONS.map((option) => (
                          <VestrySelectionMenuOption
                            key={option.value}
                            label={
                              <span className="flex min-w-0 items-center gap-2">
                                <span className="flex w-6 shrink-0 items-center justify-center">
                                  <CardBrandMark network={option.value} muted />
                                </span>
                                <span className="truncate">{option.label}</span>
                              </span>
                            }
                            selected={option.value === metadataCardNetwork}
                            onSelect={() => {
                              setMetadataCardNetwork(option.value)
                              setCardBrandMenuOpen(false)
                            }}
                          />
                        ))}
                      </VestrySelectionMenuContent>
                    </Popover>
                  </div>

                  <div className="flex flex-col gap-2">
                    <Label
                      htmlFor="account-detail-card-last4"
                      className={workspaceFormLabelClassName}
                    >
                      Last 4 digits
                    </Label>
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
                      className={cardSetupControlClassName}
                    />
                  </div>
                </div>

                {cardMode === 'credit_card' ? (
                  <TooltipProvider delayDuration={150}>
                    <div className="flex flex-col gap-2">
                      <h3 className="text-sm font-medium text-zinc-950">Billing profile</h3>
                      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                        <div className="flex flex-col gap-2">
                          <CardSetupFieldLabel htmlFor="account-detail-credit-limit">
                            Credit limit
                          </CardSetupFieldLabel>
                          <Input
                            id="account-detail-credit-limit"
                            value={metadataCreditLimit}
                            onChange={(e) => setMetadataCreditLimit(e.target.value)}
                            placeholder="e.g. 50000"
                            inputMode="decimal"
                            min="0"
                            step={currencyInputStep(metadataCurrencyCode || account.currency_code)}
                            autoComplete="off"
                            className={cn(cardSetupControlClassName, 'tabular-nums')}
                          />
                        </div>
                        <div className="flex flex-col gap-2">
                          <CardSetupFieldLabel
                            htmlFor="account-detail-statement-day"
                            tip="Applies to future cycles only."
                          >
                            Statement day
                          </CardSetupFieldLabel>
                          <Input
                            id="account-detail-statement-day"
                            type="number"
                            min={1}
                            max={31}
                            value={metadataStatementDay}
                            onChange={(e) => setMetadataStatementDay(e.target.value)}
                            placeholder="1-31"
                            autoComplete="off"
                            className={cardSetupControlClassName}
                          />
                        </div>
                        <div className="flex flex-col gap-2">
                          <CardSetupFieldLabel
                            htmlFor="account-detail-payment-due-day"
                            tip="Next matching calendar day after close."
                          >
                            Payment due day
                          </CardSetupFieldLabel>
                          <Input
                            id="account-detail-payment-due-day"
                            type="number"
                            min={1}
                            max={31}
                            value={metadataPaymentDueDay}
                            onChange={(e) => setMetadataPaymentDueDay(e.target.value)}
                            placeholder="1-31"
                            autoComplete="off"
                            className={cardSetupControlClassName}
                          />
                        </div>
                        <div className="flex flex-col gap-2">
                          <CardSetupFieldLabel tip="Preference only — no bank transfer.">
                            Payment plan preference
                          </CardSetupFieldLabel>
                          <Popover open={autopayMenuOpen} onOpenChange={setAutopayMenuOpen}>
                            <PopoverTrigger asChild>
                              <button
                                type="button"
                                id="account-detail-autopay"
                                aria-label="Payment plan preference"
                                aria-expanded={autopayMenuOpen}
                                className={cn(
                                  'flex w-full items-center',
                                  cardSetupSelectTriggerClassName
                                )}
                              >
                                <span className="min-w-0 flex-1 truncate">
                                  {AUTOPAY_MODE_OPTIONS.find(
                                    (option) => option.value === metadataAutopayMode
                                  )?.label ?? 'Autopay'}
                                </span>
                                <HugeiconsIcon
                                  icon={ArrowDown01Icon}
                                  size={13}
                                  strokeWidth={1.7}
                                  className="shrink-0 text-zinc-400"
                                  aria-hidden
                                />
                              </button>
                            </PopoverTrigger>
                            <VestrySelectionMenuContent
                              align="start"
                              side="bottom"
                              sideOffset={6}
                              className="w-[var(--radix-popover-trigger-width)] pt-1 pb-1"
                            >
                              {AUTOPAY_MODE_OPTIONS.map((option) => (
                                <VestrySelectionMenuOption
                                  key={option.value}
                                  label={option.label}
                                  selected={option.value === metadataAutopayMode}
                                  onSelect={() => {
                                    setMetadataAutopayMode(option.value)
                                    setAutopayMenuOpen(false)
                                  }}
                                />
                              ))}
                            </VestrySelectionMenuContent>
                          </Popover>
                        </div>
                        <div className="flex flex-col gap-2">
                          <CardSetupFieldLabel tip="Falls back to full statement balance.">
                            Minimum payment rule
                          </CardSetupFieldLabel>
                          <Popover
                            open={minPaymentRuleMenuOpen}
                            onOpenChange={setMinPaymentRuleMenuOpen}
                          >
                            <PopoverTrigger asChild>
                              <button
                                type="button"
                                id="account-detail-minimum-rule"
                                aria-label="Minimum payment rule"
                                aria-expanded={minPaymentRuleMenuOpen}
                                className={cn(
                                  'flex w-full items-center',
                                  cardSetupSelectTriggerClassName
                                )}
                              >
                                <span className="min-w-0 flex-1 truncate">
                                  {MINIMUM_PAYMENT_RULE_OPTIONS.find(
                                    (option) => option.value === metadataMinimumPaymentRule
                                  )?.label ?? 'Minimum payment rule'}
                                </span>
                                <HugeiconsIcon
                                  icon={ArrowDown01Icon}
                                  size={13}
                                  strokeWidth={1.7}
                                  className="shrink-0 text-zinc-400"
                                  aria-hidden
                                />
                              </button>
                            </PopoverTrigger>
                            <VestrySelectionMenuContent
                              align="start"
                              side="bottom"
                              sideOffset={6}
                              className="w-[var(--radix-popover-trigger-width)] pt-1 pb-1"
                            >
                              {MINIMUM_PAYMENT_RULE_OPTIONS.map((option) => (
                                <VestrySelectionMenuOption
                                  key={option.value}
                                  label={option.label}
                                  selected={option.value === metadataMinimumPaymentRule}
                                  onSelect={() => {
                                    setMetadataMinimumPaymentRule(option.value)
                                    setMinPaymentRuleMenuOpen(false)
                                  }}
                                />
                              ))}
                            </VestrySelectionMenuContent>
                          </Popover>
                        </div>
                        <div className="flex flex-col gap-2">
                          <CardSetupFieldLabel tip="Default source for repayments.">
                            Default funding account
                          </CardSetupFieldLabel>
                          <Popover
                            open={fundingAccountMenuOpen}
                            onOpenChange={setFundingAccountMenuOpen}
                          >
                            <PopoverTrigger asChild>
                              <button
                                type="button"
                                id="account-detail-default-funding"
                                aria-label="Default funding account"
                                aria-expanded={fundingAccountMenuOpen}
                                className={cn(
                                  'flex w-full items-center gap-2',
                                  cardSetupSelectTriggerClassName
                                )}
                              >
                                {selectedFundingAccount ? (
                                  <AccountNetworkMark
                                    account={selectedFundingAccount}
                                    iconSize={15}
                                    className="size-4"
                                  />
                                ) : (
                                  <HugeiconsIcon
                                    icon={WalletCardsIcon}
                                    size={15}
                                    strokeWidth={1.7}
                                    className="shrink-0 text-zinc-400"
                                    aria-hidden
                                  />
                                )}
                                <span className="min-w-0 flex-1 truncate">
                                  {selectedFundingAccount?.name ?? 'No default'}
                                </span>
                                <HugeiconsIcon
                                  icon={ArrowDown01Icon}
                                  size={13}
                                  strokeWidth={1.7}
                                  className="shrink-0 text-zinc-400"
                                  aria-hidden
                                />
                              </button>
                            </PopoverTrigger>
                            <VestrySelectionMenuContent
                              align="start"
                              side="bottom"
                              sideOffset={6}
                              className="w-[var(--radix-popover-trigger-width)] pt-1 pb-1"
                            >
                              <div className="relative flex max-h-72 flex-col">
                                <div className="-mx-3 min-h-0 flex-1 touch-pan-y overflow-y-auto overscroll-contain px-1 scrollbar-hide">
                                  <VestrySelectionMenuOption
                                    className="mx-0 w-full"
                                    icon={
                                      <HugeiconsIcon
                                        icon={WalletCardsIcon}
                                        size={15}
                                        strokeWidth={1.7}
                                        className="text-zinc-300"
                                        aria-hidden
                                      />
                                    }
                                    label="No default"
                                    selected={metadataDefaultFundingAccountId === 'none'}
                                    onSelect={() => {
                                      setMetadataDefaultFundingAccountId('none')
                                      setFundingAccountMenuOpen(false)
                                    }}
                                  />
                                  {fundingAccounts.map((candidate) => (
                                    <AccountVestrySelectionOption
                                      key={candidate.id}
                                      account={candidate}
                                      className="mx-0 w-full"
                                      selected={candidate.id === metadataDefaultFundingAccountId}
                                      value={candidate.currency_code}
                                      onSelect={() => {
                                        setMetadataDefaultFundingAccountId(candidate.id)
                                        setFundingAccountMenuOpen(false)
                                      }}
                                    />
                                  ))}
                                </div>
                              </div>
                            </VestrySelectionMenuContent>
                          </Popover>
                        </div>
                        {metadataMinimumPaymentRule === 'fixed_amount' ? (
                          <div className="flex flex-col gap-2 sm:col-span-2">
                            <Label
                              htmlFor="account-detail-minimum-fixed-amount"
                              className={workspaceFormLabelClassName}
                            >
                              Fixed minimum amount
                            </Label>
                            <Input
                              id="account-detail-minimum-fixed-amount"
                              value={metadataMinimumPaymentFixedAmount}
                              onChange={(e) => setMetadataMinimumPaymentFixedAmount(e.target.value)}
                              placeholder="e.g. 500"
                              inputMode="decimal"
                              min={currencyInputStep(metadataCurrencyCode || account.currency_code)}
                              step={currencyInputStep(
                                metadataCurrencyCode || account.currency_code
                              )}
                              required={metadataMinimumPaymentRule === 'fixed_amount'}
                              autoComplete="off"
                              className={cn(cardSetupControlClassName, 'tabular-nums')}
                            />
                          </div>
                        ) : null}
                      </div>
                    </div>
                  </TooltipProvider>
                ) : null}

                {settingsError ? (
                  <div className="text-sm font-normal text-red-600">{settingsError}</div>
                ) : null}
              </div>

              <DialogFooter className="shrink-0 flex-row items-center justify-between gap-2 px-5 py-3 sm:space-x-0">
                <div className="flex items-center gap-1">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => void submitAccountArchive()}
                    disabled={settingsBusy || archiveBusy}
                  >
                    <HugeiconsIcon icon={Archive03Icon} size={14} strokeWidth={1.7} aria-hidden />
                    {archiveBusy ? 'Archiving…' : 'Archive account'}
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="text-red-600 hover:text-red-700"
                    onClick={() => {
                      setSettingsEditOpen(false)
                      setDeleteError(null)
                      setDeleteOpen(true)
                    }}
                    disabled={settingsBusy || archiveBusy}
                  >
                    <HugeiconsIcon icon={Delete02Icon} size={14} strokeWidth={1.7} aria-hidden />
                    Delete account
                  </Button>
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setSettingsEditOpen(false)}
                    disabled={settingsBusy}
                  >
                    Cancel
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    onClick={submitAccountSettings}
                    disabled={settingsBusy}
                  >
                    {settingsBusy ? 'Saving...' : 'Save setup'}
                  </Button>
                </div>
              </DialogFooter>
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
