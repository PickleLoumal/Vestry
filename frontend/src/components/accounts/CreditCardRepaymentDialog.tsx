import { ArrowDownLeft01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { convertMoneyAmount } from '@/components/subscriptions/currency'
import {
  TransactionActionPicker,
  type TransactionActionPickerOption,
  TransferMoneyPanel,
} from '@/components/transactions/AccountTransactionCreateForm'
import type { AccountOption } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import type { MarketQuote } from '@/shared/api/generated/model'
import {
  currencyAmountInputToWire,
  currencyTolerance,
  formatCurrencyAmountForWire,
} from '@/shared/currencyMoney'
import {
  Cancel01Icon,
  CheckmarkCircle02Icon,
  CreditCardIcon,
  InvoiceIcon,
  RepeatIcon,
  Wallet01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useMemo, useRef, useState } from 'react'

export type RepaymentMode = 'minimum' | 'remaining' | 'custom'
export type RepaymentDecision = 'carry' | 'overpay' | 'reconcile'

export type CreditCardRepaymentDraft = {
  mode: RepaymentMode
  paymentAmount: number
  fundingAccountId: string
  fundingAmount: number
  decision: RepaymentDecision | null
}

type CreditCardRepaymentDialogProps = {
  open: boolean
  cardAccount: AccountOption
  fundingAccounts: AccountOption[]
  defaultFundingAccountId?: string | null
  cycleStartDate: string
  closingDate: string
  dueDate: string
  minimumAmount: number
  remainingAmount: number
  fxRates?: MarketQuote[]
  fxRatesLoading?: boolean
  busy?: boolean
  error?: string | null
  onOpenChange: (open: boolean) => void
  onSubmit: (draft: CreditCardRepaymentDraft) => void | Promise<void>
}

const PAYMENT_MODE_OPTIONS: TransactionActionPickerOption<RepaymentMode>[] = [
  {
    value: 'minimum',
    label: 'Minimum due',
    description: 'Pay only the unpaid minimum',
    icon: CreditCardIcon,
  },
  {
    value: 'remaining',
    label: 'Remaining balance',
    description: 'Pay everything still due',
    icon: InvoiceIcon,
  },
  {
    value: 'custom',
    label: 'Custom amount',
    description: 'Choose the amount the card receives',
    icon: Wallet01Icon,
  },
]

const UNDERPAYMENT_OPTIONS: TransactionActionPickerOption<RepaymentDecision>[] = [
  {
    value: 'carry',
    label: 'Carry unpaid balance',
    description: 'Keep the remainder due on the statement',
    icon: RepeatIcon,
  },
  {
    value: 'reconcile',
    label: 'Treat as correction',
    description: 'Reconcile the difference instead',
    icon: CheckmarkCircle02Icon,
  },
]

const OVERPAYMENT_OPTIONS: TransactionActionPickerOption<RepaymentDecision>[] = [
  {
    value: 'overpay',
    label: 'Leave card credit',
    description: 'Keep the extra amount as card credit',
    icon: ArrowDownLeft01Icon,
  },
  {
    value: 'reconcile',
    label: 'Treat as correction',
    description: 'Reconcile the difference instead',
    icon: CheckmarkCircle02Icon,
  },
]

function updateDecimalInput(value: string, update: (next: string) => void) {
  const normalized = value.replace(/[\uFF0E，]/g, '.')
  if (normalized === '' || /^\d*\.?\d*$/.test(normalized)) update(normalized)
}

function paymentForMode(mode: RepaymentMode, minimum: number, remaining: number): number | null {
  if (mode === 'minimum') return minimum
  if (mode === 'remaining') return remaining
  return null
}

function resolveDecision(
  paymentAmount: number,
  remainingAmount: number,
  decision: RepaymentDecision,
  tolerance: number
): RepaymentDecision | null {
  const diff = paymentAmount - remainingAmount
  if (Math.abs(diff) <= tolerance) return null
  if (diff > 0) return decision === 'reconcile' ? 'reconcile' : 'overpay'
  return decision === 'reconcile' ? 'reconcile' : 'carry'
}

const MILLISECONDS_PER_DAY = 24 * 60 * 60 * 1000

function dateKeyToUtcMilliseconds(dateKey: string): number | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateKey)
  if (!match) return null

  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const value = Date.UTC(year, month - 1, day)
  const parsed = new Date(value)

  if (
    parsed.getUTCFullYear() !== year ||
    parsed.getUTCMonth() !== month - 1 ||
    parsed.getUTCDate() !== day
  ) {
    return null
  }
  return value
}

export function formatDueDistance(dueDate: string, today = new Date()): string {
  const dueDateValue = dateKeyToUtcMilliseconds(dueDate)
  if (dueDateValue == null) return 'Date unavailable'

  const todayValue = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate())
  const daysUntilDue = Math.round((dueDateValue - todayValue) / MILLISECONDS_PER_DAY)

  if (daysUntilDue === 0) return 'Today'
  if (daysUntilDue === 1) return 'Tomorrow'
  if (daysUntilDue === -1) return 'Overdue by 1 day'

  const distance = Math.abs(daysUntilDue)
  if (distance >= 14) {
    const weeks = Math.round(distance / 7)
    return daysUntilDue > 0 ? `In ${weeks} weeks` : `Overdue by ${weeks} weeks`
  }

  return daysUntilDue > 0 ? `In ${distance} days` : `Overdue by ${distance} days`
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: repayment coordinates the shared transfer draft, payment presets, FX preview, and settlement validation.
export function CreditCardRepaymentDialog({
  open,
  cardAccount,
  fundingAccounts,
  defaultFundingAccountId,
  cycleStartDate,
  closingDate,
  dueDate,
  minimumAmount,
  remainingAmount,
  fxRates,
  fxRatesLoading = false,
  busy = false,
  error,
  onOpenChange,
  onSubmit,
}: CreditCardRepaymentDialogProps) {
  const validDefault = fundingAccounts.some((account) => account.id === defaultFundingAccountId)
    ? (defaultFundingAccountId ?? '')
    : ''
  const [mode, setMode] = useState<RepaymentMode>('minimum')
  const [sourceAccountId, setSourceAccountId] = useState(validDefault)
  const [fundingAmount, setFundingAmount] = useState('')
  const [receivedAmount, setReceivedAmount] = useState('')
  const [receivedAmountTouched, setReceivedAmountTouched] = useState(false)
  const [decision, setDecision] = useState<RepaymentDecision>('carry')
  const [localError, setLocalError] = useState<string | null>(null)
  const amountInputRef = useRef<HTMLInputElement | null>(null)

  const sourceAccount = fundingAccounts.find((account) => account.id === sourceAccountId)
  const sourceCurrency = sourceAccount?.currency_code.toUpperCase() ?? cardAccount.currency_code
  const destinationCurrency = cardAccount.currency_code.toUpperCase()
  const crossCurrency = Boolean(sourceAccount) && sourceCurrency !== destinationCurrency
  const marketExchangeRate = useMemo(
    () =>
      crossCurrency
        ? convertMoneyAmount(1, sourceCurrency, destinationCurrency, fxRates)
        : sourceAccount
          ? 1
          : null,
    [crossCurrency, destinationCurrency, fxRates, sourceAccount, sourceCurrency]
  )
  const presetPaymentAmount = paymentForMode(mode, minimumAmount, remainingAmount)

  useEffect(() => {
    if (presetPaymentAmount == null) return
    setReceivedAmount(formatCurrencyAmountForWire(presetPaymentAmount, destinationCurrency))
    setReceivedAmountTouched(false)
    if (!sourceAccount) {
      setFundingAmount('')
      return
    }
    if (!crossCurrency) {
      setFundingAmount(formatCurrencyAmountForWire(presetPaymentAmount, sourceCurrency))
      return
    }
    if (marketExchangeRate && marketExchangeRate > 0) {
      setFundingAmount(
        formatCurrencyAmountForWire(presetPaymentAmount / marketExchangeRate, sourceCurrency)
      )
      return
    }
    setFundingAmount('')
  }, [
    crossCurrency,
    destinationCurrency,
    marketExchangeRate,
    presetPaymentAmount,
    sourceAccount,
    sourceCurrency,
  ])

  const paymentWire = currencyAmountInputToWire(receivedAmount, destinationCurrency)
  const fundingWire = currencyAmountInputToWire(fundingAmount, sourceCurrency)
  const paymentNumber = paymentWire == null ? Number.NaN : Number(paymentWire)
  const fundingNumber = fundingWire == null ? Number.NaN : Number(fundingWire)
  const tolerance = currencyTolerance(destinationCurrency)
  const paymentDiff = Number.isFinite(paymentNumber) ? paymentNumber - remainingAmount : 0
  const needsDecision =
    mode === 'custom' && Number.isFinite(paymentNumber) && Math.abs(paymentDiff) > tolerance
  const resolvedDecision =
    decision === 'reconcile' ? 'reconcile' : paymentDiff > 0 ? 'overpay' : 'carry'
  const decisionOptions = paymentDiff > 0 ? OVERPAYMENT_OPTIONS : UNDERPAYMENT_OPTIONS

  const changeMode = (nextMode: RepaymentMode) => {
    setMode(nextMode)
    setLocalError(null)
    setDecision('carry')
    if (nextMode === 'custom') {
      setFundingAmount('')
      setReceivedAmount('')
      setReceivedAmountTouched(false)
    }
  }

  const changeSourceAccount = (nextAccountId: string) => {
    setSourceAccountId(nextAccountId)
    setLocalError(null)
    if (mode === 'custom') {
      setFundingAmount('')
      setReceivedAmount('')
      setReceivedAmountTouched(false)
    }
  }

  const changeFundingAmount = (value: string) => {
    updateDecimalInput(value, (next) => {
      setFundingAmount(next)
      setLocalError(null)
      if (mode !== 'custom' || receivedAmountTouched) return
      if (!crossCurrency) {
        setReceivedAmount(next)
        return
      }
      const sourceValue = Number(next)
      if (marketExchangeRate && Number.isFinite(sourceValue)) {
        setReceivedAmount(
          formatCurrencyAmountForWire(sourceValue * marketExchangeRate, destinationCurrency)
        )
      }
    })
  }

  const changeReceivedAmount = (value: string) => {
    updateDecimalInput(value, (next) => {
      setReceivedAmount(next)
      setReceivedAmountTouched(true)
      setLocalError(null)
      if (!crossCurrency) setFundingAmount(next)
    })
  }

  const submit = async () => {
    if (!sourceAccount) {
      setLocalError('Choose a funding account.')
      return
    }
    if (!Number.isFinite(fundingNumber) || fundingNumber <= 0 || fundingWire == null) {
      setLocalError(`Enter a valid amount in ${sourceCurrency}.`)
      return
    }
    if (!Number.isFinite(paymentNumber) || paymentNumber <= 0 || paymentWire == null) {
      setLocalError(`Enter a valid received amount in ${destinationCurrency}.`)
      return
    }
    if (mode === 'minimum' && paymentNumber <= tolerance) {
      setLocalError('The minimum payment is already satisfied. Choose Remaining balance instead.')
      return
    }

    await onSubmit({
      mode,
      paymentAmount: paymentNumber,
      fundingAccountId: sourceAccount.id,
      fundingAmount: fundingNumber,
      decision: resolveDecision(paymentNumber, remainingAmount, decision, tolerance),
    })
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !busy && onOpenChange(next)}>
      <DialogContent
        className="flex max-h-[calc(100vh-2rem)] w-[calc(100vw-2rem)] max-w-[46rem] flex-col gap-0 rounded-[22px] p-0 tracking-[-0.01em] [font-family:var(--font-family-sans)]"
        overlayClassName="bg-zinc-950/30 backdrop-blur-[1px]"
      >
        <header className="flex h-14 shrink-0 items-center justify-between px-5">
          <div className="flex min-w-0 items-center gap-1.5 text-[13px] text-zinc-500">
            <span className="inline-flex h-[26px] shrink-0 items-center gap-1.5 rounded-full border-0 bg-white px-2.5 shadow-[0_0_0_1px_rgba(0,0,0,0.055),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_rgba(0,0,0,0.025)]">
              <HugeiconsIcon icon={CreditCardIcon} size={14} strokeWidth={1.7} aria-hidden />
              Payment
            </span>
            <HugeiconsIcon
              icon={ArrowRight01Icon}
              size={12}
              strokeWidth={1.8}
              className="shrink-0 text-zinc-300"
              aria-hidden
            />
            <DialogTitle className="shrink-0 text-[13px] font-medium leading-none tracking-normal text-zinc-800">
              Statement
            </DialogTitle>
            <span className="shrink-0 text-zinc-300" aria-hidden>
              ·
            </span>
            <DialogDescription className="truncate text-[12px] tabular-nums text-zinc-400">
              {cycleStartDate} – {closingDate}
            </DialogDescription>
          </div>
          <button
            type="button"
            onClick={() => onOpenChange(false)}
            aria-label="Close statement payment"
            disabled={busy}
            className="flex size-8 shrink-0 items-center justify-center rounded-full text-zinc-400 transition-[color,background-color,transform] duration-150 hover:bg-zinc-100 hover:text-zinc-800 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 disabled:opacity-40"
          >
            <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
          </button>
        </header>

        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-5 pb-4">
          <div className="mb-3 flex items-center justify-between rounded-[14px] bg-zinc-50 px-3.5 py-2.5 text-[12px]">
            <span className="text-zinc-500">Payment due</span>
            <span className="font-medium text-zinc-900" title={`Due ${dueDate}`}>
              {formatDueDistance(dueDate)}
            </span>
          </div>

          <TransferMoneyPanel
            amount={fundingAmount}
            amountInputRef={amountInputRef}
            amountInvalid={Boolean(localError) && fundingWire == null}
            receivedAmount={receivedAmount}
            receivedAmountInvalid={Boolean(localError) && paymentWire == null}
            sourceCurrency={sourceCurrency}
            destinationCurrency={destinationCurrency}
            destinationAccount={cardAccount}
            sourceAccounts={fundingAccounts}
            destinationAccounts={[cardAccount]}
            sourceAccountId={sourceAccountId}
            destinationAccountId={cardAccount.id}
            accountsLoading={false}
            disabled={busy}
            crossCurrency={crossCurrency}
            marketExchangeRate={marketExchangeRate}
            fxRatesLoading={fxRatesLoading}
            onAmountChange={changeFundingAmount}
            onReceivedAmountChange={changeReceivedAmount}
            onSourceAccountChange={changeSourceAccount}
            onDestinationAccountChange={() => undefined}
            onSwap={() => undefined}
            canSwap={false}
            amountReadOnly={mode !== 'custom' && !crossCurrency}
            receivedAmountReadOnly={mode !== 'custom'}
            destinationAccountLocked
            accountPickerVariant="assignment"
          />

          {localError || error ? (
            <p role="alert" className="mt-3 text-[12px] text-red-600">
              {localError || error}
            </p>
          ) : null}

          <footer className="mt-4 flex min-h-[30px] flex-wrap items-center gap-2 pt-4">
            <TransactionActionPicker
              label="Payment amount"
              value={mode}
              options={PAYMENT_MODE_OPTIONS}
              onValueChange={changeMode}
              disabled={busy}
            />
            {needsDecision ? (
              <TransactionActionPicker
                label={paymentDiff > 0 ? 'Overpayment handling' : 'Underpayment handling'}
                value={resolvedDecision}
                options={decisionOptions}
                onValueChange={setDecision}
                disabled={busy}
              />
            ) : null}
            <Button
              type="button"
              size="sm"
              className="ml-auto h-7 rounded-full px-3 text-[12px]"
              disabled={busy || fundingAccounts.length === 0}
              onClick={() => void submit()}
            >
              {busy ? 'Posting…' : 'Post payment'}
            </Button>
          </footer>
        </div>
      </DialogContent>
    </Dialog>
  )
}
