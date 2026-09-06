import { convertMoneyAmount } from '@/components/subscriptions/currency'
import type { AccountOption } from '@/components/transactions/types'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import type { MarketQuote } from '@/shared/api/generated/model'
import {
  currencyAmountInputToWire,
  currencyTolerance,
  formatCurrencyAmountForWire,
} from '@/shared/currencyMoney'
import {
  AnimatePresence,
  LayoutGroup,
  MotionConfig,
  motion,
  useAnimationControls,
  useReducedMotion,
} from 'motion/react'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import {
  AnimatedStatementBalance,
  PAYMENT_PANEL_SPRING,
  PaymentActionButton,
  PaymentAmountEditor,
  PaymentBackIcon,
  PaymentCompletion,
  PaymentFundingAccount,
  PaymentMoney,
  PaymentPanel,
  PaymentPreset,
  PaymentSheetSection,
  PaymentSummaryRow,
  PaymentTimeline,
} from './CreditCardPaymentSurface'

export type RepaymentMode = 'minimum' | 'remaining' | 'custom'
export type RepaymentDecision = 'carry' | 'overpay' | 'reconcile'

export type CreditCardRepaymentDraft = {
  mode: RepaymentMode
  paymentAmount: number
  fundingAccountId: string
  fundingAmount: number
  decision: RepaymentDecision | null
}

export type CreditCardRepaymentResult = { remainingAmount: number }

type CreditCardRepaymentDialogProps = {
  open: boolean
  cardAccount: AccountOption
  fundingAccounts: AccountOption[]
  defaultFundingAccountId?: string | null
  cycleStartDate: string
  closingDate: string
  dueDate: string
  paymentDate: string
  minimumAmount: number
  remainingAmount: number
  fxRates?: MarketQuote[]
  fxRatesLoading?: boolean
  busy?: boolean
  error?: string | null
  onOpenChange: (open: boolean) => void
  onSubmit: (draft: CreditCardRepaymentDraft) => Promise<CreditCardRepaymentResult | null>
}

const UNDERPAYMENT_OPTIONS: { value: RepaymentDecision; label: string; description: string }[] = [
  {
    value: 'carry',
    label: 'Carry unpaid balance',
    description: 'Keep the remainder due on the statement',
  },
  {
    value: 'reconcile',
    label: 'Treat as correction',
    description: 'Reconcile the difference instead',
  },
]

const OVERPAYMENT_OPTIONS: { value: RepaymentDecision; label: string; description: string }[] = [
  {
    value: 'overpay',
    label: 'Leave card credit',
    description: 'Keep the extra amount as card credit',
  },
  {
    value: 'reconcile',
    label: 'Treat as correction',
    description: 'Reconcile the difference instead',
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
  paymentDate,
  minimumAmount,
  remainingAmount,
  fxRates,
  fxRatesLoading = false,
  busy = false,
  error,
  onOpenChange,
  onSubmit,
}: CreditCardRepaymentDialogProps) {
  const layoutId = useId()
  const validDefault = fundingAccounts.some((account) => account.id === defaultFundingAccountId)
    ? (defaultFundingAccountId ?? '')
    : ''
  const [stage, setStage] = useState<'overview' | 'payment' | 'review' | 'complete'>('overview')
  const [mode, setMode] = useState<RepaymentMode>(minimumAmount > 0 ? 'minimum' : 'remaining')
  const [reviewDraft, setReviewDraft] = useState<CreditCardRepaymentDraft | null>(null)
  const [result, setResult] = useState<CreditCardRepaymentResult | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const submittingRef = useRef(false)
  const pending = busy || submitting
  const [sourceAccountId, setSourceAccountId] = useState(validDefault)
  const [fundingAmount, setFundingAmount] = useState('')
  const [receivedAmount, setReceivedAmount] = useState('')
  const [fundingAmountTouched, setFundingAmountTouched] = useState(false)
  const [decision, setDecision] = useState<RepaymentDecision>('carry')
  const [localError, setLocalError] = useState<string | null>(null)
  const [validationAttempted, setValidationAttempted] = useState(false)
  const reviewShake = useAnimationControls()
  const reduceMotion = useReducedMotion()
  const dialogRef = useRef<HTMLDivElement>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    if (stage === 'review' || stage === 'complete') headingRef.current?.focus()
  }, [stage])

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
    if (presetPaymentAmount == null || stage === 'review' || stage === 'complete') return
    setReceivedAmount(formatCurrencyAmountForWire(presetPaymentAmount, destinationCurrency))
    if (fundingAmountTouched) return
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
    stage,
    crossCurrency,
    destinationCurrency,
    marketExchangeRate,
    presetPaymentAmount,
    sourceAccount,
    sourceCurrency,
    fundingAmountTouched,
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
    dialogRef.current?.querySelector<HTMLInputElement>('input[inputmode="decimal"]')?.focus()
    setMode(nextMode)
    setLocalError(null)
    setDecision('carry')
    setFundingAmountTouched(false)
    if (nextMode === 'custom') {
      setFundingAmount('')
      setReceivedAmount('')
    }
  }

  const changeSourceAccount = (nextAccountId: string) => {
    setSourceAccountId(nextAccountId)
    setLocalError(null)
    setFundingAmountTouched(false)
    if (mode !== 'custom') return
    const nextAccount = fundingAccounts.find((account) => account.id === nextAccountId)
    const nextCurrency = nextAccount?.currency_code.toUpperCase()
    const rate =
      nextCurrency === destinationCurrency
        ? 1
        : nextCurrency
          ? convertMoneyAmount(1, nextCurrency, destinationCurrency, fxRates)
          : null
    setFundingAmount(
      nextCurrency && rate && Number.isFinite(paymentNumber)
        ? formatCurrencyAmountForWire(paymentNumber / rate, nextCurrency)
        : ''
    )
  }

  const changeFundingAmount = (value: string) => {
    updateDecimalInput(value, (next) => {
      setFundingAmount(next)
      setFundingAmountTouched(true)
      setLocalError(null)
    })
  }

  const changeReceivedAmount = (value: string) => {
    updateDecimalInput(value, (next) => {
      const wire = currencyAmountInputToWire(next, destinationCurrency)
      const amount = wire == null ? Number.NaN : Number(wire)
      const nextMode =
        amount > 0 && amount === minimumAmount
          ? 'minimum'
          : amount > 0 && amount === remainingAmount
            ? 'remaining'
            : 'custom'
      setMode(nextMode)
      setReceivedAmount(next)
      setDecision('carry')
      setLocalError(null)
      if (!crossCurrency) setFundingAmount(next)
      else if (!fundingAmountTouched && marketExchangeRate && Number.isFinite(amount)) {
        setFundingAmount(formatCurrencyAmountForWire(amount / marketExchangeRate, sourceCurrency))
      } else if (!next && !fundingAmountTouched) setFundingAmount('')
    })
  }

  const paymentInvalid =
    !Number.isFinite(paymentNumber) ||
    paymentNumber <= 0 ||
    paymentWire == null ||
    (mode === 'minimum' && paymentNumber <= tolerance)
  const fundingInvalid =
    !Number.isFinite(fundingNumber) || fundingNumber <= 0 || fundingWire == null
  const accountInvalid = !sourceAccount

  const review = () => {
    setValidationAttempted(true)
    if (accountInvalid || fundingInvalid || paymentInvalid) {
      void reviewShake.start({
        x: reduceMotion ? 0 : [0, -5, 5, -4, 4, -2, 2, 0],
        transition: { duration: reduceMotion ? 0 : 0.36, ease: 'easeInOut' },
      })
      return
    }
    if (!sourceAccount) return
    setValidationAttempted(false)
    setReviewDraft({
      mode,
      paymentAmount: paymentNumber,
      fundingAccountId: sourceAccount.id,
      fundingAmount: fundingNumber,
      decision: resolveDecision(paymentNumber, remainingAmount, decision, tolerance),
    })
    setLocalError(null)
    setStage('review')
  }

  const submit = async () => {
    if (pending || submittingRef.current || !reviewDraft) return
    submittingRef.current = true
    setSubmitting(true)
    setLocalError(null)
    try {
      const posted = await onSubmit(reviewDraft)
      if (posted) {
        setResult(posted)
        setStage('complete')
      }
    } catch (failure) {
      setLocalError(failure instanceof Error ? failure.message : 'Payment failed.')
    } finally {
      submittingRef.current = false
      setSubmitting(false)
    }
  }

  const selectedDecision = decisionOptions.find((option) => option.value === reviewDraft?.decision)
  const settled = stage === 'complete'
  const reviewing = stage === 'review'
  const editing = stage === 'payment'
  const actionLabel = pending
    ? 'Recording…'
    : settled
      ? 'Done'
      : reviewing
        ? 'Submit payment'
        : editing
          ? 'Review'
          : 'Make a payment'
  const advance = () => {
    if (settled) onOpenChange(false)
    else if (reviewing) void submit()
    else if (editing) review()
    else setStage('payment')
  }

  return (
    <MotionConfig reducedMotion="user">
      <LayoutGroup id={layoutId}>
        <Dialog open={open} onOpenChange={(next) => !pending && onOpenChange(next)}>
          <DialogContent
            ref={dialogRef}
            className="flex max-h-[calc(100dvh-2rem)] w-[calc(100vw-2rem)] max-w-[393px] flex-col gap-0 overflow-visible bg-transparent p-0 shadow-none font-sans text-sm font-normal tracking-normal"
            overlayClassName="bg-zinc-950/30 backdrop-blur-[1px]"
            onInteractOutside={(event) => {
              if (pending) event.preventDefault()
            }}
            onEscapeKeyDown={(event) => {
              if (pending) event.preventDefault()
            }}
          >
            <div className="flex min-h-0 flex-col overflow-y-auto rounded-[18px] bg-[#f5f5f5] p-2.5 shadow-[0_24px_80px_rgba(15,23,42,0.2)]">
              <button
                type="button"
                disabled={pending}
                onClick={() => onOpenChange(false)}
                className="sr-only"
              >
                Close statement payment
              </button>
              <AnimatePresence initial={false}>
                {(editing || reviewing) && (
                  <motion.div
                    key="back"
                    initial={{ height: 0, opacity: 0 }}
                    animate={{ height: 'auto', opacity: 1 }}
                    exit={{ height: 0, opacity: 0 }}
                    transition={{
                      height: PAYMENT_PANEL_SPRING,
                      opacity: { duration: 0.15 },
                    }}
                    style={{ overflow: 'hidden', flexShrink: 0 }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        padding: '10px 10px 18px 6px',
                      }}
                    >
                      <motion.button
                        type="button"
                        disabled={pending}
                        onClick={() => {
                          setLocalError(null)
                          setStage(reviewing ? 'payment' : 'overview')
                        }}
                        whileTap={{ scale: 0.97 }}
                        aria-label="Back"
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: 6,
                          padding: 0,
                          background: 'none',
                          border: 'none',
                          cursor: 'pointer',
                          fontFamily: 'inherit',
                          color: '#0D0D0D',
                          WebkitTapHighlightColor: 'transparent',
                        }}
                      >
                        <PaymentBackIcon />
                        <span
                          style={{
                            fontSize: 14,
                            fontWeight: 500,
                            letterSpacing: '-0.01em',
                          }}
                        >
                          Back
                        </span>
                      </motion.button>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
              <DialogTitle ref={headingRef} tabIndex={-1} className="sr-only">
                {settled ? 'Payment recorded' : reviewing ? 'Review payment' : 'Statement payment'}
              </DialogTitle>
              <DialogDescription className="sr-only">
                {cardAccount.name}. Statement {cycleStartDate} to {closingDate}. Due {dueDate}.
              </DialogDescription>

              <PaymentPanel stage={stage}>
                {stage === 'overview' ? (
                  <>
                    <div className="flex items-start justify-between gap-4 vestry-type-small text-zinc-500">
                      <span>Minimum due</span>
                      <span className="text-right">Remaining balance</span>
                    </div>
                    <div className="mt-px flex flex-wrap items-end justify-between gap-x-4 gap-y-1">
                      <PaymentMoney amount={minimumAmount} currency={destinationCurrency} shared />
                      <PaymentMoney
                        amount={remainingAmount}
                        currency={destinationCurrency}
                        className="text-lg font-normal tracking-tight text-[#CFA65F]"
                      />
                    </div>
                    <PaymentTimeline
                      cycleStartDate={cycleStartDate}
                      closingDate={closingDate}
                      dueDate={dueDate}
                      today={paymentDate}
                    />
                    <div className="mt-5 flex justify-between gap-3 text-xs text-zinc-500">
                      <span>Payment due</span>
                      <span title={dueDate}>
                        {formatDueDistance(dueDate, new Date(`${paymentDate}T12:00:00`))}
                      </span>
                    </div>
                  </>
                ) : (
                  <>
                    <PaymentSheetSection
                      name={settled ? 'success' : 'amount'}
                      duration={settled ? 0.2 : 0.16}
                    >
                      {settled ? (
                        <PaymentCompletion accountName={cardAccount.name} />
                      ) : (
                        <>
                          <p className="vestry-type-small text-zinc-500">
                            {reviewing ? 'Review payment' : 'Payment amount'}
                          </p>
                          <PaymentAmountEditor
                            value={receivedAmount}
                            currency={destinationCurrency}
                            onChange={changeReceivedAmount}
                            disabled={pending}
                            locked={reviewing}
                            invalid={validationAttempted && paymentInvalid}
                          />
                        </>
                      )}
                    </PaymentSheetSection>
                    <div className="mb-1.5 mt-5 h-px bg-black/[0.08]" />
                    <PaymentSheetSection name={reviewing || settled ? 'summary' : 'presets'}>
                      {reviewing || settled ? (
                        <dl>
                          <PaymentSummaryRow label="Pay from">
                            {sourceAccount?.name}
                          </PaymentSummaryRow>
                          <PaymentSummaryRow label="Pay to">
                            {cardAccount.name}
                            {cardAccount.card_last4 ? ` •••• ${cardAccount.card_last4}` : ''}
                          </PaymentSummaryRow>
                          <PaymentSummaryRow label="Account debit">
                            <PaymentMoney
                              amount={reviewDraft?.fundingAmount ?? 0}
                              currency={sourceCurrency}
                            />
                          </PaymentSummaryRow>
                          {settled && (
                            <PaymentSummaryRow label="Payment">
                              <PaymentMoney
                                amount={reviewDraft?.paymentAmount ?? 0}
                                currency={destinationCurrency}
                              />
                            </PaymentSummaryRow>
                          )}
                          <PaymentSummaryRow label="Remaining balance">
                            {settled && result ? (
                              <AnimatedStatementBalance
                                from={remainingAmount}
                                to={result.remainingAmount}
                                currency={destinationCurrency}
                              />
                            ) : (
                              <PaymentMoney
                                amount={remainingAmount}
                                currency={destinationCurrency}
                              />
                            )}
                          </PaymentSummaryRow>
                          <PaymentSummaryRow label="Payment date">{paymentDate}</PaymentSummaryRow>
                          {reviewDraft?.decision && (
                            <PaymentSummaryRow label="Difference">
                              {selectedDecision?.label ?? 'Carry unpaid balance'}
                            </PaymentSummaryRow>
                          )}
                        </dl>
                      ) : (
                        <>
                          <div className="flex flex-col">
                            <PaymentPreset
                              label="Remaining balance"
                              selected={mode === 'remaining'}
                              disabled={pending || remainingAmount <= tolerance}
                              onSelect={() => changeMode('remaining')}
                            >
                              <PaymentMoney
                                amount={remainingAmount}
                                currency={destinationCurrency}
                              />
                            </PaymentPreset>
                            <PaymentPreset
                              label="Minimum amount due"
                              selected={mode === 'minimum'}
                              disabled={pending || minimumAmount <= tolerance}
                              onSelect={() => changeMode('minimum')}
                            >
                              <PaymentMoney amount={minimumAmount} currency={destinationCurrency} />
                            </PaymentPreset>
                            <PaymentPreset
                              label="Custom amount"
                              selected={mode === 'custom'}
                              disabled={pending}
                              onSelect={() => changeMode('custom')}
                            >
                              Choose the amount the card receives
                            </PaymentPreset>
                          </div>
                          {crossCurrency && (
                            <div className="mt-4 border-t border-black/[0.08] pt-4">
                              <label className="flex flex-col gap-2 text-sm text-zinc-500">
                                Account debit · {sourceCurrency}
                                <input
                                  aria-label={`Account debit in ${sourceCurrency}`}
                                  aria-invalid={validationAttempted && fundingInvalid}
                                  inputMode="decimal"
                                  value={fundingAmount}
                                  disabled={pending}
                                  onChange={(event) => changeFundingAmount(event.target.value)}
                                  className="w-full rounded-xl border border-zinc-200 bg-transparent px-3 py-2 text-base tabular-nums text-zinc-950 outline-none focus:border-zinc-400 aria-[invalid=true]:border-red-500 aria-[invalid=true]:ring-1 aria-[invalid=true]:ring-red-500"
                                />
                              </label>
                              <p className="mt-2 text-xs leading-relaxed text-zinc-400">
                                {fxRatesLoading
                                  ? 'Loading reference rate…'
                                  : marketExchangeRate
                                    ? `Reference: 1 ${sourceCurrency} ≈ ${marketExchangeRate.toFixed(4)} ${destinationCurrency}. Enter the actual debit.`
                                    : 'Enter the actual debit from your account.'}
                              </p>
                            </div>
                          )}
                        </>
                      )}
                    </PaymentSheetSection>
                  </>
                )}
              </PaymentPanel>
              {!settled && (localError || error) && (
                <p role="alert" className="mb-3 px-4 text-xs text-red-600">
                  {localError || error}
                </p>
              )}
              <motion.div
                style={{ display: 'flex', alignItems: 'center', flexShrink: 0 }}
                initial={false}
                animate={{ marginBottom: reviewing || settled ? 0 : 18 }}
                transition={{ marginBottom: PAYMENT_PANEL_SPRING }}
              >
                <motion.div className="flex min-w-0 flex-1" animate={reviewShake}>
                  <PaymentActionButton
                    label={actionLabel}
                    onClick={advance}
                    disabled={pending || (!settled && fundingAccounts.length === 0)}
                  />
                </motion.div>
              </motion.div>
              <PaymentFundingAccount
                account={sourceAccount}
                accounts={fundingAccounts}
                disabled={pending}
                onSelect={changeSourceAccount}
                visible={stage === 'overview' || editing}
                invalid={validationAttempted && accountInvalid}
              />
            </div>
            {editing && needsDecision && (
              <div className="mx-2.5 mt-3 flex shrink-0">
                <PaymentActionButton
                  label={
                    resolvedDecision === 'reconcile'
                      ? 'Treat as correction'
                      : 'Carry to next statement'
                  }
                  variant={resolvedDecision === 'reconcile' ? 'green' : 'cream'}
                  aria-description={
                    paymentDiff > 0
                      ? 'Choose how to handle the overpayment'
                      : 'Choose how to handle the unpaid balance'
                  }
                  onClick={() =>
                    setDecision(
                      resolvedDecision === 'reconcile'
                        ? paymentDiff > 0
                          ? 'overpay'
                          : 'carry'
                        : 'reconcile'
                    )
                  }
                  disabled={pending}
                />
              </div>
            )}
          </DialogContent>
        </Dialog>
      </LayoutGroup>
    </MotionConfig>
  )
}
