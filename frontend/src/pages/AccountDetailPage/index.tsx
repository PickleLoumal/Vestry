import { ArrowDownIcon } from '@radix-ui/react-icons'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowLeftRight, Pencil, Trash2 } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'

import emvChipUrl from '@/assets/cards/emv-chip.png'
import mastercardSymbolUrl from '@/assets/cards/mastercard-symbol.svg'
import visaLogoUrl from '@/assets/cards/visa-logo.svg'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { resolveCardNetwork } from '@/components/accounts/CreditCardVisual'
import { AccountTransactionEditForm } from '@/components/transactions/AccountTransactionEditForm'
import {
  transactionKeys,
  useDeleteTransaction,
  useTransactionsList,
} from '@/components/transactions/api'
import { getCategoryIcon, splitCategoryPath } from '@/components/transactions/categoryUi'
import {
  type TransactionResponse,
  isBalanceReconciliationTransaction,
} from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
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
import { ApiError, customFetch } from '@/shared/api'
import { getListAccountsAccountsGetQueryKey } from '@/shared/api/generated/endpoints/accounts/accounts'
import { useListAccountsAccountsGet } from '@/shared/api/generated/endpoints/accounts/accounts'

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
  const [isHovered, setIsHovered] = useState(false)
  const deleteTransaction = useDeleteTransaction()
  const readOnly = isBalanceReconciliationTransaction(transaction)
  const canMutate = Boolean(onEdit) && !readOnly
  const categoryDisplay =
    transaction.category_path ?? transaction.category_name ?? transaction.category
  const categoryMeta = splitCategoryPath(categoryDisplay)
  const CategoryIcon = getCategoryIcon(categoryMeta?.parent)

  const type = transaction.type as 'expense' | 'income' | 'transfer'

  const handleDelete = async () => {
    if (readOnly) return
    if (!confirm('Delete this transaction?')) return
    try {
      await deleteTransaction.mutateAsync(transaction.id)
    } catch (error) {
      console.error('Failed to delete transaction:', error)
    }
  }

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
        'group transition-colors',
        readOnly ? 'text-zinc-500 hover:bg-zinc-50/30' : 'hover:bg-zinc-50/50',
        canMutate ? 'cursor-pointer' : 'cursor-default'
      )}
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
      onClick={() => {
        if (canMutate) onEdit?.(transaction)
      }}
    >
      <TableCell className="w-[120px] text-zinc-500">{transaction.date}</TableCell>
      <TableCell className="max-w-[300px]">
        <div
          className={cn(
            'truncate font-medium transition-colors',
            readOnly ? 'text-zinc-500' : 'text-zinc-900 group-hover:text-black'
          )}
        >
          {transaction.description}
        </div>
      </TableCell>
      <TableCell>
        {categoryMeta && (
          <span
            className={cn(
              'inline-flex min-w-0 items-center gap-2 transition-opacity',
              readOnly ? 'opacity-50' : 'opacity-60 group-hover:opacity-100'
            )}
          >
            <span className="inline-flex max-w-[10rem] items-center gap-1.5 rounded-full border border-zinc-200 px-2.5 py-1 text-[10px] font-medium tracking-tight text-zinc-600">
              <CategoryIcon className="size-3.5 shrink-0" aria-hidden />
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
            'flex items-center gap-3 text-[11px] font-mono tracking-tight min-w-0 transition-opacity',
            readOnly ? 'opacity-70' : 'opacity-60 group-hover:opacity-100'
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
        <div className="relative flex items-center justify-end">
          <div
            className={cn(
              'flex flex-col items-end whitespace-nowrap tabular-nums transition-transform duration-300',
              canMutate && isHovered ? '-translate-x-12' : '',
              amountColor
            )}
          >
            <div className="font-medium tracking-tight">{displayAmount}</div>
            {originalAmountDisplay && (
              <div className="mt-1 text-[11px] font-mono tracking-tight text-zinc-400">
                Original {originalAmountDisplay}
              </div>
            )}
          </div>

          {canMutate ? (
            <div
              className={cn(
                'absolute right-0 flex items-center gap-2 transition-all duration-300',
                isHovered
                  ? 'opacity-100 translate-x-0'
                  : 'opacity-0 translate-x-4 pointer-events-none'
              )}
            >
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation()
                  onEdit?.(transaction)
                }}
                className="p-1.5 text-zinc-400 hover:text-zinc-900 transition-colors rounded-full hover:bg-zinc-100"
                title="Edit transaction"
              >
                <Pencil className="size-3.5" />
              </button>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation()
                  void handleDelete()
                }}
                disabled={deleteTransaction.isPending}
                className="p-1.5 text-zinc-400 hover:text-red-600 transition-colors rounded-full hover:bg-red-50"
                title="Delete transaction"
              >
                <Trash2 className="size-3.5" />
              </button>
            </div>
          ) : null}
        </div>
      </TableCell>
    </TableRow>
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
  const [transactionToEdit, setTransactionToEdit] = useState<TransactionResponse | null>(null)

  const { data: accountsRes } = useListAccountsAccountsGet()
  const accounts =
    accountsRes && 'data' in accountsRes && Array.isArray(accountsRes.data) ? accountsRes.data : []

  const account = useMemo(() => accounts.find((a) => a.id === id), [accounts, id])
  const accountId = account?.id ?? null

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

  const stats = useMemo(() => {
    const now = new Date().getTime()
    const dayMs = 24 * 60 * 60 * 1000
    let day = 0,
      week = 0,
      month = 0,
      year = 0
    for (const tx of accountTransactions) {
      const txTime = new Date(tx.date).getTime()
      const amt = Math.abs(tx.amount)
      const diff = now - txTime
      if (diff <= dayMs) day += amt
      if (diff <= 7 * dayMs) week += amt
      if (diff <= 30 * dayMs) month += amt
      if (diff <= 365 * dayMs) year += amt
    }
    return { day, week, month, year }
  }, [accountTransactions])

  const momChange = useMemo(() => {
    if (!account) return { pct: null as number | null, label: 'MoM' as const }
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
  const { inflow, outflow } = accountFlowTotals

  const formattedBalanceParts = new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: account.currency_code,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).formatToParts(account.current_balance)

  const integerPart = formattedBalanceParts
    .filter((p) => p.type !== 'fraction' && p.type !== 'decimal')
    .map((p) => p.value)
    .join('')
  const decimalPart = formattedBalanceParts
    .filter((p) => p.type === 'fraction' || p.type === 'decimal')
    .map((p) => p.value)
    .join('')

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
      await queryClient.invalidateQueries({ queryKey: transactionKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['accounts', account.id, 'reconciliations'] })
      setReconcileFlash('Balance reconciled.')
      setBalanceEditOpen(false)
      setReconcileNotes('')
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const body = e.body as { detail?: { error?: string; current_balance?: number } }
        const cur = body?.detail?.current_balance
        await queryClient.invalidateQueries({ queryKey: getListAccountsAccountsGetQueryKey() })
        await queryClient.invalidateQueries({ queryKey: transactionKeys.all })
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

  return (
    <div className="flex h-full flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Accounts', to: '/accounts' }, { label: account.name }]}
      />

      <main className="flex-1 overflow-y-auto p-6 lg:p-8 select-none [&_input]:select-text [&_textarea]:select-text">
        {/* New Header Section */}
        <div className="mb-8 flex flex-col xl:flex-row gap-12 xl:items-center rounded-[24px] bg-[#F3F4F3] p-8 shadow-[0_1px_1px_rgb(0_0_0/0.04)]">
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
                  <div className="text-xs font-mono opacity-80">08 / 26</div>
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
            <div className="text-zinc-600 text-[15px] mb-1">Balance</div>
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

          {/* Right: Statistics */}
          <div className="flex-1 flex flex-col justify-center">
            <div className="text-zinc-800 font-medium text-[17px] mb-5">Statistics</div>
            <div className="grid grid-cols-2 gap-3">
              {[
                { label: '24H', value: formatMoney(stats.day, account.currency_code) },
                { label: '7D', value: formatMoney(stats.week, account.currency_code) },
                { label: '1M', value: formatMoney(stats.month, account.currency_code) },
                { label: '1Y', value: formatMoney(stats.year, account.currency_code) },
              ].map((stat) => (
                <div
                  key={stat.label}
                  className="bg-white/40 rounded-xl p-4 shadow-sm border border-white/20"
                >
                  <div className="font-semibold text-zinc-900 text-[15px] mb-1">{stat.value}</div>
                  <div className="text-zinc-400 text-[11px] font-medium">/ {stat.label}</div>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="flex flex-col gap-4">
          <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
            <div className="flex flex-col gap-1">
              <h2 className="text-lg font-semibold tracking-tight text-zinc-900">
                Recent Transactions
              </h2>
              <p className="text-xs text-zinc-500">
                Click a row or the pencil icon to edit this transaction (light form, separate from
                Transactions page).
              </p>
            </div>

            <div className="flex shrink-0 items-center gap-3 max-sm:mt-2">
              {reconcileFlash ? (
                <div className="text-xs font-medium text-emerald-600">{reconcileFlash}</div>
              ) : null}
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
                Reconcile to statement
              </Button>
            </div>
          </div>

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

          {totalPages > 1 && (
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
            open={balanceEditOpen}
            onOpenChange={(next) => {
              if (!next && reconcileBusy) return
              setBalanceEditOpen(next)
              if (!next) setReconcileError(null)
            }}
          >
            <DialogContent className="sm:max-w-md">
              <DialogHeader>
                <DialogTitle>Reconcile to statement</DialogTitle>
                <DialogDescription>
                  Enter the ending balance from your statement. If it differs from the ledger, a
                  correction entry is posted.
                </DialogDescription>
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
