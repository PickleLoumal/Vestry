import { ArrowDownIcon } from '@radix-ui/react-icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeftRight, ChevronRight } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'

import emvChipUrl from '@/assets/cards/emv-chip.png'
import mastercardSymbolUrl from '@/assets/cards/mastercard-symbol.svg'
import visaLogoUrl from '@/assets/cards/visa-logo.svg'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { resolveCardNetwork } from '@/components/accounts/CreditCardVisual'
import { MonthlyDayPickerField } from '@/components/accounts/MonthlyDayPickerField'
import { AccountTransactionEditForm } from '@/components/transactions/AccountTransactionEditForm'
import { invalidateLedgerDerivedQueries, useTransactionsList } from '@/components/transactions/api'
import { resolveCategoryIcon } from '@/components/transactions/categoryResolve'
import { CATEGORY_ICON_DISPLAY, splitCategoryPath } from '@/components/transactions/categoryUi'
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
import {
  Pagination,
  PaginationContent,
  PaginationItem,
  PaginationNext,
  PaginationPrevious,
} from '@/components/ui/pagination'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn, formatCurrency } from '@/lib/utils'
import { type AccountUpdateRequest, ApiError, customFetch } from '@/shared/api'
import { getListAccountsAccountsGetQueryKey } from '@/shared/api/generated/endpoints/accounts/accounts'
import {
  useListAccountsAccountsGet,
  useUpdateAccountAccountsAccountIdPut,
} from '@/shared/api/generated/endpoints/accounts/accounts'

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
  { value: 'off', label: 'Off' },
  { value: 'minimum_due', label: 'Minimum due' },
  { value: 'statement_balance', label: 'Statement balance' },
  { value: 'full_balance', label: 'Full balance' },
] as const
const MINIMUM_PAYMENT_RULE_OPTIONS = [
  { value: 'issuer_default', label: 'Issuer default' },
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
  status: string
  source: string
  is_confirmed: boolean
  is_open: boolean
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

type CreditCardProfileUpdatePayload = NonNullable<AccountUpdateRequest['credit_card']> & {
  default_funding_account_id?: string
}

type AccountSettingsUpdatePayload = AccountUpdateRequest & {
  credit_card?: CreditCardProfileUpdatePayload | null
}

function normalizeMinimumPaymentRule(value: string | null | undefined): MinimumPaymentRule {
  return value === 'fixed_amount' ? 'fixed_amount' : 'issuer_default'
}

function resolveOverUnderDecision(diff: number, decision: OverUnderDecision): OverUnderDecision {
  if (diff > 0.005) return decision === 'reconcile' ? 'reconcile' : 'overpay'
  if (diff < -0.005) return decision === 'reconcile' ? 'reconcile' : 'carry'
  return decision
}

function parseOptionalNumber(value: string): number | undefined {
  if (!value.trim()) return undefined
  const parsed = Number.parseFloat(value)
  return Number.isFinite(parsed) ? parsed : undefined
}

function formatMoney(amount: number, currencyCode: string): string {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: currencyCode,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(amount)
}

/** Two-decimal string for stale-check snapshot (API balance is float until accounts return decimals). */
function toLedgerAmountStringFromNumber(n: number): string {
  const rounded = Math.round(n * 100) / 100
  return rounded.toFixed(2)
}

/** User-typed amount → wire string; server normalizes with Decimal to 2dp. */
function moneyInputToApiString(raw: string): string | null {
  const s = raw.trim().replace(/,/g, '').replace(/\s/g, '')
  if (!s) return null
  if (!/^-?(\d+\.?\d*|\.\d+)$/.test(s)) return null
  const n = Number(s)
  if (!Number.isFinite(n)) return null
  return s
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

function transactionFallsInStatement(
  tx: TransactionResponse,
  statement: CreditCardStatement
): boolean {
  const day = isoDateOnly(tx.date)
  return day >= statement.cycle_start_date && day < statement.closing_date
}

/** Money flowing INTO the card: a repayment/transfer-in or income booked on the card. */
function isCardCreditTransaction(tx: TransactionResponse, accountId: string): boolean {
  const kind = (tx.type || '').toLowerCase()
  if (kind === 'income') return tx.source_account_id === accountId
  return tx.destination_account_id === accountId && tx.source_account_id !== accountId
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
    if (day >= statement.closing_date && day <= statement.due_date) return statement
  }
  for (const statement of statements) {
    if (transactionFallsInStatement(tx, statement)) return statement
  }
  return null
}

function statementStatusLabel(statement: CreditCardStatement): string {
  if (statement.is_open) return 'Open'
  switch (statement.status) {
    case 'paid':
      return 'Paid'
    case 'partially_paid':
      return 'Partially paid'
    case 'overdue':
      return 'Overdue'
    case 'unpaid':
      return 'Unpaid'
    default:
      return 'Closed'
  }
}

function statementRemainingDue(statement: CreditCardStatement): number {
  return Math.max(statement.statement_balance - statement.paid_amount, 0)
}

/**
 * Signed carry into the next cycle: (previous_balance + this-cycle spend) − paid.
 * Positive => still owing (欠缴款); negative => overpaid credit (溢缴款).
 */
function statementCarryForward(statement: CreditCardStatement): {
  signed: number
  magnitude: number
  kind: 'owing' | 'overpaid' | 'settled'
} {
  const billed = statement.previous_balance + statement.new_charges
  const signed = billed - statement.paid_amount
  if (Math.abs(signed) < 0.005) return { signed: 0, magnitude: 0, kind: 'settled' }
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

/**
 * Contactless / NFC mark (card style): nested arcs with a common center on the **left**,
 * opening to the **right** (innermost arc omitted — three strokes).
 */
function ContactlessPaymentMark({ className }: { className?: string }) {
  const stroke = 1.6
  const cx = 0.75
  const cy = 12
  /** Narrower fan — arcs reach further along the horizontal. */
  const halfDeg = 36
  const φ = (halfDeg * Math.PI) / 180
  const cos = Math.cos(φ)
  const sin = Math.sin(φ)
  /** Three nested arcs (innermost / smallest ring omitted). */
  const radii = [7.1, 11.3, 15.6]

  return (
    // biome-ignore lint/a11y/noSvgWithoutTitle: Decorative contactless mark is hidden from assistive tech.
    <svg
      className={className}
      viewBox="0 0 28 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden
    >
      {radii.map((r) => {
        const x = cx + r * cos
        const yTop = cy - r * sin
        const yBot = cy + r * sin
        return (
          <path
            key={r}
            d={`M ${x.toFixed(2)} ${yTop.toFixed(2)} A ${r} ${r} 0 0 1 ${x.toFixed(2)} ${yBot.toFixed(2)}`}
            stroke="currentColor"
            strokeWidth={stroke}
            strokeLinecap="round"
          />
        )
      })}
    </svg>
  )
}

const TX_LIST_DECIMALS = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const

function TransactionTableRow({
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
  const CategoryIcon = resolveCategoryIcon({
    iconKey: transaction.category_icon_key,
    label: categoryMeta?.parent,
  })

  const type = transaction.type as 'expense' | 'income' | 'transfer'

  const displayAmount =
    type === 'expense'
      ? `-${formatCurrency(transaction.amount, transaction.currency, TX_LIST_DECIMALS)}`
      : type === 'income'
        ? `+${formatCurrency(transaction.amount, transaction.currency, TX_LIST_DECIMALS)}`
        : formatCurrency(transaction.amount, transaction.currency, TX_LIST_DECIMALS)

  const shouldShowOriginalAmount =
    transaction.original_amount != null &&
    transaction.original_currency != null &&
    transaction.original_currency.toUpperCase() !== transaction.currency.toUpperCase()

  const originalAmountDisplay = shouldShowOriginalAmount
    ? formatCurrency(transaction.original_amount!, transaction.original_currency!, TX_LIST_DECIMALS)
    : null

  const amountColor = readOnly
    ? 'text-zinc-500'
    : type === 'income'
      ? 'text-emerald-600'
      : 'text-zinc-900'

  return (
    <TableRow
      className={cn(
        'transition-colors',
        readOnly ? 'text-zinc-500 hover:bg-zinc-50/30' : 'hover:bg-zinc-50/50',
        canMutate ? 'cursor-pointer' : 'cursor-default'
      )}
      onClick={() => {
        if (canMutate) onEdit?.(transaction)
      }}
    >
      <TableCell className="w-[120px] text-zinc-500">{transaction.date}</TableCell>
      <TableCell className="max-w-[300px]">
        <div className={cn('truncate font-medium', readOnly ? 'text-zinc-500' : 'text-zinc-900')}>
          {transaction.description}
        </div>
      </TableCell>
      <TableCell>
        {categoryMeta && (
          <span
            className={cn(
              'inline-flex min-w-0 items-center gap-2',
              readOnly ? 'opacity-50' : 'opacity-100'
            )}
          >
            <span className="inline-flex max-w-[10rem] items-center gap-1.5 rounded-full border border-zinc-200 px-2.5 py-1 text-[10px] font-medium tracking-tight text-zinc-600">
              <CategoryIcon
                {...CATEGORY_ICON_DISPLAY}
                size={14}
                className="shrink-0 text-muted-foreground"
                aria-hidden
              />
              <span className="truncate">{categoryMeta.parent}</span>
            </span>
            {categoryMeta.child && (
              <span className="truncate text-[11px] font-medium text-zinc-500">
                {categoryMeta.child}
              </span>
            )}
          </span>
        )}
      </TableCell>
      <TableCell className="text-zinc-500">
        <div
          className={cn(
            'flex items-center gap-3 text-[11px] font-mono tracking-tight min-w-0',
            readOnly ? 'opacity-70' : 'opacity-100'
          )}
        >
          {type === 'transfer' &&
          (transaction.source_account || transaction.destination_account) ? (
            <span className="flex min-w-0 items-center gap-1.5">
              {transaction.source_account ? (
                <span className="truncate">{transaction.source_account}</span>
              ) : null}
              <ArrowLeftRight
                className="size-3 shrink-0 opacity-70"
                strokeWidth={1.5}
                aria-hidden
              />
              {transaction.destination_account ? (
                <span className="truncate">{transaction.destination_account}</span>
              ) : (
                <span className="truncate text-zinc-500">—</span>
              )}
            </span>
          ) : (
            transaction.source_account && <span>{transaction.source_account}</span>
          )}
        </div>
      </TableCell>
      <TableCell className="text-right">
        <div className="flex flex-col items-end whitespace-nowrap tabular-nums">
          <div className={cn('font-medium tracking-tight', amountColor)}>{displayAmount}</div>
          {originalAmountDisplay && (
            <div className="mt-1 text-[11px] font-mono tracking-tight text-zinc-400">
              Original {originalAmountDisplay}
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

  const magnitude = formatCurrency(transaction.amount, transaction.currency, TX_LIST_DECIMALS)
  const displayAmount = `${direction === 'in' ? '+' : '−'}${magnitude}`

  const showOriginal =
    transaction.original_amount != null &&
    transaction.original_currency != null &&
    transaction.original_currency.toUpperCase() !== transaction.currency.toUpperCase()
  const originalDisplay = showOriginal
    ? formatCurrency(transaction.original_amount!, transaction.original_currency!, TX_LIST_DECIMALS)
    : null

  return (
    <div
      className={cn(
        'flex items-center gap-4 border-t border-zinc-100 px-5 py-3 transition-colors first:border-t-0',
        canMutate ? 'cursor-pointer hover:bg-zinc-50/60' : 'cursor-default'
      )}
      onClick={() => {
        if (canMutate) onEdit?.(transaction)
      }}
    >
      <span className="w-12 shrink-0 text-[11px] tabular-nums text-zinc-400">
        {formatActivityDate(transaction.date)}
      </span>
      <div className="min-w-0 flex-1">
        <div
          className={cn(
            'truncate text-[13px] font-medium leading-snug',
            readOnly ? 'text-zinc-400' : 'text-zinc-800'
          )}
        >
          {transaction.description || (readOnly ? 'Balance reconciliation' : '—')}
        </div>
        {categoryLabel ? (
          <div className="mt-0.5 truncate text-[11px] leading-snug text-zinc-400">
            {categoryLabel}
          </div>
        ) : null}
      </div>
      <div className="flex shrink-0 flex-col items-end tabular-nums">
        <span
          className={cn(
            'text-[14px] font-semibold tracking-tight',
            readOnly ? 'text-zinc-400' : 'text-zinc-900'
          )}
        >
          {displayAmount}
        </span>
        {originalDisplay ? (
          <span className="mt-0.5 text-[10px] text-zinc-400">Original {originalDisplay}</span>
        ) : null}
      </div>
    </div>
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
  onEdit,
  defaultOpen = true,
}: {
  label: string
  direction: 'in' | 'out'
  transactions: TransactionResponse[]
  currencyCode: string
  onEdit?: (transaction: TransactionResponse) => void
  defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  if (transactions.length === 0) return null
  const subtotal = transactions.reduce((sum, tx) => sum + Math.abs(tx.amount), 0)
  const subtotalDisplay = `${direction === 'in' ? '+' : '−'}${formatMoney(subtotal, currencyCode)}`

  return (
    <div className="border-t border-zinc-100 first:border-t-0">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center justify-between gap-3 px-5 py-2.5 text-left transition-colors hover:bg-zinc-50/60"
        aria-expanded={open}
      >
        <span className="flex items-center gap-2">
          <ChevronRight
            className={cn(
              'size-3.5 shrink-0 text-zinc-300 transition-transform',
              open && 'rotate-90'
            )}
            strokeWidth={2}
            aria-hidden
          />
          <span className="text-[11px] font-medium text-zinc-500">{label}</span>
          <span className="text-[11px] tabular-nums text-zinc-400">{transactions.length}</span>
        </span>
        <span className="text-[11px] tabular-nums text-zinc-400">{subtotalDisplay}</span>
      </button>
      {open ? (
        <div className="flex flex-col">
          {transactions.map((tx) => (
            <StatementActivityRow
              key={tx.id}
              transaction={tx}
              direction={direction}
              onEdit={onEdit}
            />
          ))}
        </div>
      ) : null}
    </div>
  )
}

export function AccountDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const [balanceEditOpen, setBalanceEditOpen] = useState(false)
  const [reconcileAmountFieldKey, setReconcileAmountFieldKey] = useState(0)
  const [reconcileSeedAmount, setReconcileSeedAmount] = useState('')
  const [reconcileNotes, setReconcileNotes] = useState('')
  const [reconcileBusy, setReconcileBusy] = useState(false)
  const [reconcileFlash, setReconcileFlash] = useState<string | null>(null)
  const [reconcileError, setReconcileError] = useState<string | null>(null)
  const [settingsEditOpen, setSettingsEditOpen] = useState(false)
  const [settingsBusy, setSettingsBusy] = useState(false)
  const [settingsFlash, setSettingsFlash] = useState<string | null>(null)
  const [settingsError, setSettingsError] = useState<string | null>(null)
  const [metadataRole, setMetadataRole] = useState('asset')
  const [cardMode, setCardMode] = useState<'standard' | 'credit_card'>('standard')
  const [metadataCardNetwork, setMetadataCardNetwork] = useState<'generic' | 'visa' | 'mastercard'>(
    'generic'
  )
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
  const [transactionToEdit, setTransactionToEdit] = useState<TransactionResponse | null>(null)
  const [statementToPay, setStatementToPay] = useState<CreditCardStatement | null>(null)
  const [payMode, setPayMode] = useState<PaymentMode>('minimum')
  const [payCustomAmount, setPayCustomAmount] = useState('')
  const [payFundingAccountId, setPayFundingAccountId] = useState('')
  const [payDecision, setPayDecision] = useState<OverUnderDecision>('carry')
  const [payBusy, setPayBusy] = useState(false)
  const [payError, setPayError] = useState<string | null>(null)

  const { data: accountsRes } = useListAccountsAccountsGet()
  const updateAccount = useUpdateAccountAccountsAccountIdPut()
  const accounts =
    accountsRes && 'data' in accountsRes && Array.isArray(accountsRes.data) ? accountsRes.data : []

  const account = useMemo(() => accounts.find((a) => a.id === id), [accounts, id])
  const accountId = account?.id ?? null
  const isCreditCardAccount = account?.subtype === 'credit_card'

  const [page, setPage] = useState(1)
  const pageSize = 50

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
  const { data: statements = [], isLoading: statementsLoading } = useQuery({
    queryKey: statementsQueryKey,
    enabled: Boolean(accountId && isCreditCardAccount),
    queryFn: () => {
      if (!accountId) throw new Error('Account id is required to load statements.')
      return customFetch<CreditCardStatement[]>(`/accounts/${accountId}/statements`, {
        method: 'GET',
      })
    },
  })

  const statementGroups = useMemo(() => {
    const sorted = statements
      .slice()
      .sort(
        (a, b) =>
          Number(b.is_open) - Number(a.is_open) || b.closing_date.localeCompare(a.closing_date)
      )
    const keyOf = (statement: CreditCardStatement) =>
      statement.id ?? `${statement.cycle_start_date}-${statement.closing_date}`
    const buckets = new Map<
      string,
      { credits: TransactionResponse[]; charges: TransactionResponse[] }
    >()
    for (const statement of sorted) buckets.set(keyOf(statement), { credits: [], charges: [] })

    for (const tx of accountTransactions) {
      const isCredit = accountId ? isCardCreditTransaction(tx, accountId) : false
      const owner = isCredit
        ? (creditOwningStatement(tx, sorted) ??
          sorted.find((statement) => transactionFallsInStatement(tx, statement)) ??
          null)
        : (sorted.find((statement) => transactionFallsInStatement(tx, statement)) ?? null)
      if (!owner) continue
      const bucket = buckets.get(keyOf(owner))
      if (!bucket) continue
      if (isCredit) bucket.credits.push(tx)
      else bucket.charges.push(tx)
    }

    const byDateDesc = (a: TransactionResponse, b: TransactionResponse) =>
      isoDateOnly(b.date).localeCompare(isoDateOnly(a.date))
    return sorted.map((statement) => {
      const bucket = buckets.get(keyOf(statement)) ?? { credits: [], charges: [] }
      return {
        statement,
        credits: bucket.credits.slice().sort(byDateDesc),
        charges: bucket.charges.slice().sort(byDateDesc),
      }
    })
  }, [accountId, accountTransactions, statements])

  const totalPages = Math.ceil(accountTransactions.length / pageSize)
  const paginatedTransactions = useMemo(() => {
    const start = (page - 1) * pageSize
    return accountTransactions.slice(start, start + pageSize)
  }, [accountTransactions, page])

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

  const expectedBalanceSnapshotStrRef = useRef<string | null>(null)
  const targetAmountInputRef = useRef<HTMLInputElement | null>(null)

  useEffect(() => {
    setPage(1)
  }, [accountId])

  useEffect(() => {
    if (!balanceEditOpen) return
    const frame = window.requestAnimationFrame(() => {
      const el = targetAmountInputRef.current
      if (!el) return
      el.focus()
      el.select()
    })
    return () => window.cancelAnimationFrame(frame)
  }, [balanceEditOpen, reconcileAmountFieldKey])

  const momChange = useMemo(() => {
    if (!account) return { pct: null as number | null, label: 'MoM' as const }
    const creditCard = account.credit_card as CreditCardDetailMetrics | null | undefined
    const installmentOutstanding = Math.max(creditCard?.installment_outstanding_amount ?? 0, 0)
    if (account.subtype === 'credit_card' && installmentOutstanding > 0.005) {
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

  const network = resolveCardNetwork(account.card_network, account.name)
  const isCreditCard = account.subtype === 'credit_card'
  const creditCard = account.credit_card as CreditCardDetailMetrics | null | undefined
  const fundingAccounts = accounts.filter(
    (candidate) => candidate.type === 'asset' && candidate.id !== account.id
  )
  const selectedPayAmount =
    statementToPay == null
      ? 0
      : payMode === 'minimum'
        ? Math.min(statementToPay.minimum_payment_due, statementRemainingDue(statementToPay))
        : payMode === 'full'
          ? statementRemainingDue(statementToPay)
          : (parseOptionalNumber(payCustomAmount) ?? 0)
  const selectedPayDiff = statementToPay
    ? selectedPayAmount - statementRemainingDue(statementToPay)
    : 0
  const paymentNeedsDecision = statementToPay ? Math.abs(selectedPayDiff) > 0.005 : false
  const resolvedPayDecision = paymentNeedsDecision
    ? resolveOverUnderDecision(selectedPayDiff, payDecision)
    : payDecision
  const { inflow, outflow } = accountFlowTotals
  const currentCardOwed = isCreditCard ? Math.max(-account.current_balance, 0) : null
  const cardCreditBalance = isCreditCard ? Math.max(account.current_balance, 0) : null
  const headlineBalance = isCreditCard ? (currentCardOwed ?? 0) : account.current_balance

  const formattedBalanceParts = new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: account.currency_code,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).formatToParts(headlineBalance)

  const integerPart = formattedBalanceParts
    .filter((p) => p.type !== 'fraction' && p.type !== 'decimal')
    .map((p) => p.value)
    .join('')
  const decimalPart = formattedBalanceParts
    .filter((p) => p.type === 'fraction' || p.type === 'decimal')
    .map((p) => p.value)
    .join('')
  const accountBadgeLabel = isCreditCard
    ? `Stmt ${creditCard?.statement_day ?? '—'} · Due ${creditCard?.payment_due_day ?? '—'}`
    : account.subtype
      ? account.subtype.replaceAll('_', ' ')
      : account.currency_code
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
    setMetadataRole(account.type)
    setCardMode(account.subtype === 'credit_card' ? 'credit_card' : 'standard')
    setMetadataCardNetwork(account.card_network ?? 'generic')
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
    setSettingsBusy(true)
    setSettingsError(null)
    setSettingsFlash(null)
    if (
      cardMode === 'credit_card' &&
      metadataMinimumPaymentRule === 'fixed_amount' &&
      parseOptionalNumber(metadataMinimumPaymentFixedAmount) == null
    ) {
      setSettingsError('Enter a fixed minimum payment amount before saving.')
      setSettingsBusy(false)
      return
    }
    try {
      const updatePayload: AccountSettingsUpdatePayload = {
        account_role: cardMode === 'credit_card' ? 'liability' : metadataRole,
        subtype: cardMode === 'credit_card' ? 'credit_card' : null,
        card_network: metadataCardNetwork,
        credit_card:
          cardMode === 'credit_card'
            ? {
                issuer: metadataIssuer.trim() || undefined,
                credit_limit: parseOptionalNumber(metadataCreditLimit),
                statement_day: parseOptionalNumber(metadataStatementDay),
                payment_due_day: parseOptionalNumber(metadataPaymentDueDay),
                grace_period_days: parseOptionalNumber(metadataGracePeriodDays),
                autopay_mode: metadataAutopayMode,
                minimum_payment_rule: metadataMinimumPaymentRule,
                minimum_payment_fixed_amount: parseOptionalNumber(
                  metadataMinimumPaymentFixedAmount
                ),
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
    const rawFromDom = targetAmountInputRef.current?.value ?? ''
    const targetWire = moneyInputToApiString(rawFromDom)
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
            ? `Balance changed underneath you (now ${formatMoney(cur, account.currency_code)}). Refreshed — adjust and try again.`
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
  }

  async function submitStatementPayment() {
    if (!account || !statementToPay?.id) return
    const remainingDue = statementRemainingDue(statementToPay)
    if (remainingDue <= 0.005) {
      setPayError('This statement is already fully paid.')
      return
    }
    const amount =
      payMode === 'minimum'
        ? Math.min(statementToPay.minimum_payment_due, remainingDue)
        : payMode === 'full'
          ? remainingDue
          : (parseOptionalNumber(payCustomAmount) ?? Number.NaN)
    if (!payFundingAccountId) {
      setPayError('Choose a funding account.')
      return
    }
    if (!Number.isFinite(amount) || amount <= 0) {
      setPayError('Enter a valid payment amount.')
      return
    }
    const diff = amount - remainingDue
    const needsDecision = Math.abs(diff) > 0.005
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
            over_under_decision: needsDecision ? resolveOverUnderDecision(diff, payDecision) : null,
          },
        }
      )
      await queryClient.invalidateQueries({ queryKey: getListAccountsAccountsGetQueryKey() })
      await queryClient.invalidateQueries({ queryKey: statementsQueryKey })
      await invalidateLedgerDerivedQueries(queryClient)
      setStatementToPay(null)
    } catch (error) {
      setPayError(error instanceof Error ? error.message : 'Payment failed.')
    } finally {
      setPayBusy(false)
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Accounts', to: '/accounts' }, { label: account.name }]}
      />

      <main className="min-h-0 flex-1 overflow-y-auto p-6 lg:p-8 select-none [&_input]:select-text [&_textarea]:select-text">
        {/* New Header Section */}
        <div className="mb-8 flex flex-col xl:flex-row gap-12 xl:items-center rounded-[24px] bg-[#F7F7F7] p-8 shadow-[0_1px_1px_rgb(0_0_0/0.04)]">
          {/* Left: Card */}
          <div className="relative w-[320px] shrink-0">
            {/* Back card — shows through translucent front via root backdrop-filter */}
            <div className="absolute -right-3 top-3 bottom-3 z-0 w-[280px] rounded-2xl bg-[#333538] shadow-xl" />
            {/* Front card: alpha gradient + blur on this layer so the stack “sees” the card behind */}
            <div className="relative z-10 flex aspect-[1.586] w-[320px] flex-col justify-between overflow-hidden rounded-2xl border border-white/15 bg-gradient-to-br from-[#77bba6]/58 to-[#5a9a88]/42 p-6 text-white shadow-2xl backdrop-blur-md">
              <div
                aria-hidden
                className="pointer-events-none absolute inset-0 rounded-2xl bg-gradient-to-tr from-white/15 via-white/[0.04] to-transparent"
              />
              <div className="relative z-10 flex justify-between items-start">
                <div className="flex gap-1">
                  <img
                    src={emvChipUrl}
                    alt=""
                    width={82}
                    height={50}
                    draggable={false}
                    className="h-8 w-auto select-none opacity-95 mix-blend-luminosity"
                  />
                </div>
                <ContactlessPaymentMark className="size-6 shrink-0 opacity-90 text-white" />
              </div>
              <div className="relative z-10 flex justify-between items-end mt-auto">
                <div>
                  <div className="text-xs opacity-80 mb-1">{account.name}</div>
                  <div className="text-xs font-mono opacity-80">{accountBadgeLabel}</div>
                </div>
                {network === 'visa' ? (
                  <img src={visaLogoUrl} alt="" className="h-4 w-auto opacity-90" />
                ) : network === 'mastercard' ? (
                  <img src={mastercardSymbolUrl} alt="" className="h-8 w-auto opacity-90" />
                ) : (
                  <div className="flex -space-x-2">
                    <div className="w-6 h-6 rounded-full bg-red-500/80 mix-blend-multiply" />
                    <div className="w-6 h-6 rounded-full bg-yellow-500/80 mix-blend-multiply" />
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Middle: Balance & Flow */}
          <div className="flex flex-col justify-center xl:px-8 xl:border-r border-zinc-300/50 flex-1">
            <div className="text-zinc-600 text-[15px] mb-1">{balanceLabel}</div>
            <div className="text-[40px] font-semibold tracking-tight text-zinc-900 mb-2 leading-none">
              {integerPart}
              <span className="text-[24px] text-zinc-600 font-medium">{decimalPart}</span>
            </div>
            {momChange.pct == null ? (
              <div className="mb-8 text-sm font-medium text-zinc-400">MoM —</div>
            ) : (
              <div
                className={cn(
                  'mb-8 flex items-center gap-1.5 text-sm font-medium tabular-nums',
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
                <div className="text-zinc-500 text-xs mb-1.5 font-medium">Income</div>
                <div className="font-semibold text-zinc-900">
                  {formatMoney(inflow, account.currency_code)}
                </div>
              </div>
              <div>
                <div className="text-zinc-500 text-xs mb-1.5 font-medium">Expenses</div>
                <div className="font-semibold text-zinc-900">
                  {formatMoney(outflow, account.currency_code)}
                </div>
              </div>
            </div>
          </div>

          {/* Right: credit profile */}
          <div className="flex flex-1 flex-col justify-center min-w-0">
            {isCreditCard ? (
              <section aria-label="Credit card profile" className="flex flex-col gap-5">
                <div className="flex items-baseline justify-between gap-4">
                  <h2 className="text-[15px] font-semibold tracking-tight text-zinc-900">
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
                    <dd className="text-right text-2xl font-semibold tracking-tight text-zinc-900 tabular-nums">
                      {typeof creditCard?.next_statement_amount === 'number'
                        ? formatMoney(creditCard.next_statement_amount, account.currency_code)
                        : '—'}
                    </dd>
                  </div>

                  <div className="flex items-baseline justify-between gap-6 py-3">
                    <dt className="text-sm text-zinc-500">This cycle new</dt>
                    <dd className="text-right text-sm font-semibold text-zinc-900 tabular-nums">
                      {typeof creditCard?.next_statement_new_charges === 'number'
                        ? formatMoney(creditCard.next_statement_new_charges, account.currency_code)
                        : '—'}
                    </dd>
                  </div>

                  <div className="flex items-baseline justify-between gap-6 py-3">
                    <dt className="text-sm text-zinc-500">Credit limit</dt>
                    <dd className="text-right text-sm font-semibold text-zinc-900 tabular-nums">
                      {typeof creditCard?.credit_limit === 'number'
                        ? formatMoney(creditCard.credit_limit, account.currency_code)
                        : '—'}
                    </dd>
                  </div>

                  <div className="flex items-baseline justify-between gap-6 py-3">
                    <dt className="text-sm text-zinc-500">Available credit</dt>
                    <dd className="text-right text-sm font-semibold text-zinc-900 tabular-nums">
                      {typeof creditCard?.available_credit === 'number'
                        ? formatMoney(creditCard.available_credit, account.currency_code)
                        : '—'}
                    </dd>
                  </div>

                  <div className="flex items-baseline justify-between gap-6 py-3">
                    <dt className="text-sm text-zinc-500">Utilization</dt>
                    <dd className="text-right text-sm font-semibold text-zinc-900 tabular-nums">
                      {typeof creditCard?.utilization_pct === 'number'
                        ? `${creditCard.utilization_pct.toFixed(1)}%`
                        : '—'}
                    </dd>
                  </div>

                  <div className="flex items-baseline justify-between gap-6 py-3">
                    <dt className="text-sm text-zinc-500">Grace / autopay</dt>
                    <dd className="text-right text-sm font-semibold text-zinc-900">
                      {creditCard?.grace_period_days != null
                        ? `${creditCard.grace_period_days}d`
                        : '—'}
                      {creditCard?.autopay_mode
                        ? ` · ${creditCard.autopay_mode.replaceAll('_', ' ')}`
                        : ''}
                    </dd>
                  </div>
                </dl>
              </section>
            ) : null}
          </div>
        </div>

        <div className="flex flex-col gap-4">
          <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
            <div className="flex flex-col gap-1">
              <h2 className="text-lg font-semibold tracking-tight text-zinc-900">
                {isCreditCard ? 'Statement activity' : 'Recent Transactions'}
              </h2>
              <p className="text-xs text-zinc-500">
                {isCreditCard
                  ? 'Transactions are grouped by statement cycle. Open cycle appears first.'
                  : 'Click a row to edit this transaction (light form, separate from Transactions page).'}
              </p>
            </div>

            <div className="flex shrink-0 items-center gap-3 max-sm:mt-2">
              {settingsFlash ? (
                <div className="text-xs font-medium text-emerald-600">{settingsFlash}</div>
              ) : null}
              {reconcileFlash ? (
                <div className="text-xs font-medium text-emerald-600">{reconcileFlash}</div>
              ) : null}
              <Button type="button" variant="outline" size="sm" onClick={openSettingsEditor}>
                Card setup
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => {
                  const snap = toLedgerAmountStringFromNumber(account.current_balance)
                  expectedBalanceSnapshotStrRef.current = snap
                  setReconcileSeedAmount(snap)
                  setReconcileAmountFieldKey((k) => k + 1)
                  setBalanceEditOpen(true)
                  setReconcileError(null)
                  setReconcileFlash(null)
                }}
              >
                {reconcileButtonLabel}
              </Button>
            </div>
          </div>

          {isCreditCard ? (
            <div className="flex flex-col gap-4">
              {statementsLoading || transactionsLoading ? (
                <div className="rounded-xl border border-zinc-200/60 bg-white p-8 text-center text-sm text-zinc-500">
                  Loading statement activity...
                </div>
              ) : statementGroups.length === 0 ? (
                <div className="rounded-xl border border-zinc-200/60 bg-white p-8 text-center text-sm text-zinc-500">
                  No statement cycles found for this card.
                </div>
              ) : (
                statementGroups.map(({ statement, credits, charges }) => (
                  <section
                    key={statement.id ?? `${statement.cycle_start_date}-${statement.closing_date}`}
                    className="overflow-hidden rounded-xl border border-zinc-200/60 bg-white shadow-sm"
                  >
                    <div className="flex flex-col gap-3 border-b border-zinc-200/70 bg-zinc-50/60 px-4 py-3 lg:flex-row lg:items-center lg:justify-between">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="text-sm font-semibold tracking-tight text-zinc-900">
                            {statement.cycle_start_date} – {statement.closing_date}
                          </h3>
                          <span className="rounded-full border border-zinc-200 bg-white px-2 py-0.5 text-[11px] font-medium text-zinc-600">
                            {statementStatusLabel(statement)}
                          </span>
                        </div>
                        <p className="mt-1 text-xs text-zinc-500">
                          {statement.is_open ? 'Closes' : 'Due'}{' '}
                          {statement.is_open ? statement.closing_date : statement.due_date} ·
                          Minimum{' '}
                          {formatMoney(statement.minimum_payment_due, account.currency_code)}
                        </p>
                      </div>
                      <div className="flex flex-col items-stretch gap-3 sm:min-w-[300px]">
                        <div className="flex items-end justify-between gap-4">
                          <span className="text-[11px] font-medium text-zinc-500">
                            Statement owed · 本期账单
                          </span>
                          <span className="text-2xl font-semibold tracking-tight text-zinc-900 tabular-nums">
                            {formatMoney(statement.statement_balance, account.currency_code)}
                          </span>
                        </div>
                        <dl className="flex flex-col gap-1 rounded-lg bg-zinc-50/80 px-3 py-2 text-xs tabular-nums">
                          <div className="flex items-center justify-between text-zinc-500">
                            <dt>上期结余 · Previous balance</dt>
                            <dd className="text-zinc-700">
                              {formatMoney(statement.previous_balance, account.currency_code)}
                            </dd>
                          </div>
                          <div className="flex items-center justify-between text-zinc-500">
                            <dt>
                              <span className="mr-1 text-zinc-400">＋</span>本期消费 · This cycle
                              spend
                            </dt>
                            <dd className="text-zinc-700">
                              {formatMoney(statement.new_charges, account.currency_code)}
                            </dd>
                          </div>
                          <div className="flex items-center justify-between border-t border-zinc-200/70 pt-1 text-zinc-600">
                            <dt>
                              <span className="mr-1 text-zinc-400">＝</span>本期账单 · Statement
                              owed
                            </dt>
                            <dd className="font-semibold text-zinc-900">
                              {formatMoney(statement.statement_balance, account.currency_code)}
                            </dd>
                          </div>
                          <div className="flex items-center justify-between text-zinc-500">
                            <dt>
                              <span className="mr-1 text-zinc-400">−</span>已还 · Paid
                            </dt>
                            <dd className="text-zinc-700">
                              {formatMoney(statement.paid_amount, account.currency_code)}
                            </dd>
                          </div>
                          {(() => {
                            const carry = statementCarryForward(statement)
                            const label =
                              carry.kind === 'overpaid'
                                ? '溢缴款 · Overpaid credit'
                                : carry.kind === 'owing'
                                  ? '欠缴款 · Carried debt'
                                  : '已结清 · Settled'
                            return (
                              <div className="flex items-center justify-between border-t border-zinc-200/70 pt-1">
                                <dt className="font-medium text-zinc-600">
                                  结转下期 · {label}
                                </dt>
                                <dd className="font-semibold text-zinc-900">
                                  {carry.kind === 'settled'
                                    ? formatMoney(0, account.currency_code)
                                    : `${carry.kind === 'overpaid' ? '+' : '−'}${formatMoney(
                                        carry.magnitude,
                                        account.currency_code
                                      )}`}
                                </dd>
                              </div>
                            )
                          })()}
                        </dl>
                        {statement.id && statementRemainingDue(statement) > 0.005 ? (
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            className="self-end"
                            onClick={() => openPayDialog(statement)}
                          >
                            {statement.is_open ? 'Pay current balance' : 'Pay statement'}
                          </Button>
                        ) : null}
                      </div>
                    </div>
                    {credits.length === 0 && charges.length === 0 ? (
                      <div className="px-5 py-8 text-center text-[13px] text-zinc-400">
                        No activity in this cycle.
                      </div>
                    ) : (
                      <div className="flex flex-col">
                        <StatementActivityGroup
                          label="入金 · Payments & credits"
                          direction="in"
                          transactions={credits}
                          currencyCode={account.currency_code}
                          onEdit={(tx) => {
                            if (!isBalanceReconciliationTransaction(tx)) setTransactionToEdit(tx)
                          }}
                        />
                        <StatementActivityGroup
                          label="本期消费 · Charges"
                          direction="out"
                          transactions={charges}
                          currencyCode={account.currency_code}
                          onEdit={(tx) => {
                            if (!isBalanceReconciliationTransaction(tx)) setTransactionToEdit(tx)
                          }}
                        />
                      </div>
                    )}
                  </section>
                ))
              )}
            </div>
          ) : (
            <div className="rounded-xl border border-zinc-200/60 bg-white shadow-sm overflow-hidden">
              <Table>
                <TableHeader className="bg-zinc-50/50">
                  <TableRow className="hover:bg-transparent">
                    <TableHead className="w-[120px]">Date</TableHead>
                    <TableHead>Description</TableHead>
                    <TableHead>Category</TableHead>
                    <TableHead>Account</TableHead>
                    <TableHead className="text-right pr-4">Amount</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {transactionsLoading ? (
                    <TableRow>
                      <TableCell colSpan={5} className="h-24 text-center text-sm text-zinc-500">
                        Loading transactions...
                      </TableCell>
                    </TableRow>
                  ) : paginatedTransactions.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={5} className="h-24 text-center text-sm text-zinc-500">
                        No transactions found for this account.
                      </TableCell>
                    </TableRow>
                  ) : (
                    paginatedTransactions.map((transaction) => (
                      <TransactionTableRow
                        key={transaction.id}
                        transaction={transaction}
                        onEdit={(tx) => {
                          if (!isBalanceReconciliationTransaction(tx)) setTransactionToEdit(tx)
                        }}
                      />
                    ))
                  )}
                </TableBody>
              </Table>
            </div>
          )}

          {!isCreditCard && totalPages > 1 && (
            <Pagination className="mt-2 justify-end">
              <PaginationContent>
                <PaginationItem>
                  <PaginationPrevious
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    className={cn(page === 1 ? 'pointer-events-none opacity-50' : 'cursor-pointer')}
                  />
                </PaginationItem>
                <PaginationItem>
                  <span className="text-sm text-zinc-500 px-4">
                    Page {page} of {totalPages}
                  </span>
                </PaginationItem>
                <PaginationItem>
                  <PaginationNext
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                    className={cn(
                      page === totalPages ? 'pointer-events-none opacity-50' : 'cursor-pointer'
                    )}
                  />
                </PaginationItem>
              </PaginationContent>
            </Pagination>
          )}

          <Dialog
            open={transactionToEdit !== null}
            onOpenChange={(open) => {
              if (!open) setTransactionToEdit(null)
            }}
          >
            <DialogContent className="flex max-h-[min(90vh,720px)] flex-col gap-0 overflow-hidden p-0 sm:max-w-4xl">
              {transactionToEdit ? (
                <>
                  <DialogHeader className="border-b border-border px-6 py-4 text-left">
                    <DialogTitle>Edit transaction</DialogTitle>
                    <DialogDescription>
                      Update type, amount, description, date, accounts, or category.
                    </DialogDescription>
                  </DialogHeader>
                  <div className="min-h-0 flex-1 overflow-y-auto px-6 py-6">
                    <AccountTransactionEditForm
                      key={transactionToEdit.id}
                      transaction={transactionToEdit}
                      defaultAccountId={account.id}
                      onCancel={() => setTransactionToEdit(null)}
                      onSaved={() => setTransactionToEdit(null)}
                    />
                  </div>
                </>
              ) : null}
            </DialogContent>
          </Dialog>

          <Dialog
            open={statementToPay !== null}
            onOpenChange={(next) => {
              if (!next && payBusy) return
              if (!next) {
                setStatementToPay(null)
                setPayError(null)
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
                    <div className="font-medium text-zinc-900">
                      {statementToPay.cycle_start_date} – {statementToPay.closing_date}
                    </div>
                    <div className="mt-1 text-zinc-500 tabular-nums">
                      Balance {formatMoney(statementToPay.statement_balance, account.currency_code)}
                      {' · '}Remaining{' '}
                      {formatMoney(statementRemainingDue(statementToPay), account.currency_code)}
                      {' · '}Minimum{' '}
                      {formatMoney(statementToPay.minimum_payment_due, account.currency_code)}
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
                        {formatMoney(selectedPayAmount, account.currency_code)}
                      </FieldDescription>
                    </div>
                  ) : null}

                  {payError ? (
                    <div className="text-xs font-medium text-red-600">{payError}</div>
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
            open={settingsEditOpen}
            onOpenChange={(next) => {
              if (!next && settingsBusy) return
              setSettingsEditOpen(next)
              if (!next) setSettingsError(null)
            }}
          >
            <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-4xl">
              <DialogHeader>
                <DialogTitle>Card setup</DialogTitle>
                <DialogDescription>
                  Toggle whether this account behaves like a credit card and maintain its billing
                  metadata here.
                </DialogDescription>
              </DialogHeader>
              <div className="grid gap-4 py-1">
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div className="flex flex-col gap-2">
                    <Label htmlFor="account-detail-role">Account role</Label>
                    <Select value={metadataRole} onValueChange={setMetadataRole}>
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
                    <Label htmlFor="account-detail-card-mode">Card mode</Label>
                    <Select
                      value={cardMode}
                      onValueChange={(value) => setCardMode(value as 'standard' | 'credit_card')}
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
                  <div className="flex flex-col gap-2 sm:col-span-2">
                    <Label htmlFor="account-detail-card-network">Card brand</Label>
                    <Select
                      value={metadataCardNetwork}
                      onValueChange={(value) =>
                        setMetadataCardNetwork(value as 'generic' | 'visa' | 'mastercard')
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
                        </SelectGroup>
                      </SelectContent>
                    </Select>
                  </div>
                </div>

                {cardMode === 'credit_card' ? (
                  <div className="grid grid-cols-1 gap-4 rounded-2xl border border-zinc-200/70 bg-zinc-50/70 p-4 lg:grid-cols-2">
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
                        autoComplete="off"
                      />
                    </div>
                    <MonthlyDayPickerField
                      id="account-detail-statement-day"
                      label="Statement day"
                      value={metadataStatementDay}
                      onChange={setMetadataStatementDay}
                      description="This remains a recurring monthly statement day stored as 1-31 in the backend."
                      emptyLabel="No statement day selected"
                    />
                    <MonthlyDayPickerField
                      id="account-detail-payment-due-day"
                      label="Payment due day"
                      value={metadataPaymentDueDay}
                      onChange={setMetadataPaymentDueDay}
                      description="This remains a recurring monthly due day stored as 1-31 in the backend."
                      emptyLabel="No payment due day selected"
                    />
                    <div className="flex flex-col gap-2">
                      <Label htmlFor="account-detail-grace-days">Grace period (days)</Label>
                      <Input
                        id="account-detail-grace-days"
                        value={metadataGracePeriodDays}
                        onChange={(e) => setMetadataGracePeriodDays(e.target.value)}
                        placeholder="e.g. 25"
                        inputMode="numeric"
                        autoComplete="off"
                      />
                      <FieldDescription>
                        Days between statement closing and the payment due date when paying the full
                        statement balance should avoid interest.
                      </FieldDescription>
                    </div>
                    <div className="flex flex-col gap-2">
                      <Label htmlFor="account-detail-autopay">Autopay</Label>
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
                    </div>
                    <div className="flex flex-col gap-2 sm:col-span-2">
                      <Label htmlFor="account-detail-minimum-rule">Minimum payment rule</Label>
                      <Select
                        value={metadataMinimumPaymentRule}
                        onValueChange={(value) =>
                          setMetadataMinimumPaymentRule(value as 'issuer_default' | 'fixed_amount')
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
                      <FieldDescription>
                        Issuer default uses the bank rule. Fixed amount requires a concrete amount
                        below.
                      </FieldDescription>
                    </div>
                    {metadataMinimumPaymentRule === 'fixed_amount' ? (
                      <div className="flex flex-col gap-2 sm:col-span-2">
                        <Label htmlFor="account-detail-minimum-fixed-amount">
                          Fixed minimum payment amount
                        </Label>
                        <Input
                          id="account-detail-minimum-fixed-amount"
                          value={metadataMinimumPaymentFixedAmount}
                          onChange={(e) => setMetadataMinimumPaymentFixedAmount(e.target.value)}
                          placeholder="e.g. 500"
                          inputMode="decimal"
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
                      <FieldDescription>
                        Used to prefill the payment dialog. You can still choose another account
                        when paying.
                      </FieldDescription>
                    </div>
                    <div className="sm:col-span-2">
                      <FieldDescription>
                        Statement day and payment due day are recurring monthly day numbers, not
                        one-off dates. The calendar is only a safer way to pick that day-of-month.
                      </FieldDescription>
                    </div>
                  </div>
                ) : null}

                {settingsError ? (
                  <div className="text-sm font-medium text-red-600">{settingsError}</div>
                ) : null}
              </div>
              <DialogFooter>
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
                  <div className="text-[11px] font-medium text-zinc-500">Target balance</div>
                  <Input
                    key={`rec-amt-${account.id}-${reconcileAmountFieldKey}`}
                    ref={targetAmountInputRef}
                    inputMode="decimal"
                    defaultValue={reconcileSeedAmount}
                    className="font-mono tabular-nums"
                    disabled={reconcileBusy}
                    autoComplete="off"
                  />
                </div>
                <div className="flex flex-col gap-1.5">
                  <div className="text-[11px] font-medium text-zinc-500">Note (optional)</div>
                  <Input
                    value={reconcileNotes}
                    onChange={(ev) => setReconcileNotes(ev.target.value)}
                    placeholder="e.g. March statement"
                    disabled={reconcileBusy}
                  />
                </div>
                {reconcileError ? (
                  <div className="text-xs font-medium text-red-600">{reconcileError}</div>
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
