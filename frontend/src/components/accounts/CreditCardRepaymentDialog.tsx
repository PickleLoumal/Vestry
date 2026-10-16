import type { AccountOption } from '@/components/transactions/types'
import { VestryDatePicker } from '@/components/ui/VestryDatePicker'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { AccountMentionPill } from '@/pages/ChatPage/mentions/AccountMentionPill'
import { formatCurrencyAmountForWire } from '@/shared/currencyMoney'
import { CalendarCheckOut01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { format, isValid, parseISO } from 'date-fns'
import {
  AnimatePresence,
  LayoutGroup,
  MotionConfig,
  motion,
  useAnimationControls,
  useReducedMotion,
} from 'motion/react'
import { useEffect, useId, useRef, useState } from 'react'
import {
  PAYMENT_PANEL_SPRING,
  PaymentActionButton,
  PaymentAmountEditor,
  PaymentBackIcon,
  PaymentCompletion,
  PaymentFundingAccount,
  type PaymentFundingAccountOption,
  PaymentMoney,
  PaymentPanel,
  PaymentPreset,
  PaymentSheetSection,
  PaymentSummaryRow,
  PaymentTimeline,
} from './CreditCardPaymentSurface'

export type RepaymentMode = 'minimum' | 'remaining' | 'custom'

export type CreditCardRepaymentDraft = {
  mode: RepaymentMode
  paymentAmount: string
  fundingAccountId: string
  fundingAmount: string | null
  paymentDate: string
  snapshotFingerprint?: string
}

export type CreditCardRepaymentPreview = {
  payment_amount: string
  funding_amount: string
  remaining_due: string
  card_credit: string
  snapshot_fingerprint: string
}

export type CreditCardRepaymentResult = { remainingAmount: number }

type CreditCardRepaymentDialogProps = {
  open: boolean
  cardAccount: AccountOption
  fundingAccounts: PaymentFundingAccountOption[]
  defaultFundingAccountId?: string | null
  cycleStartDate: string
  closingDate: string
  dueDate: string
  paymentDate: string
  minimumAmount: number
  minimumAvailable?: boolean
  remainingAmount: number
  remainingAvailable: boolean
  onPreview: (draft: CreditCardRepaymentDraft) => Promise<CreditCardRepaymentPreview>
  busy?: boolean
  error?: string | null
  onOpenChange: (open: boolean) => void
  onSubmit: (draft: CreditCardRepaymentDraft) => Promise<CreditCardRepaymentResult | null>
}

function updateDecimalInput(value: string, update: (next: string) => void) {
  const normalized = value.replace(/[\uFF0E，]/g, '.')
  if (normalized === '' || /^\d*\.?\d*$/.test(normalized)) update(normalized)
}

function paymentForMode(mode: RepaymentMode, minimum: number, remaining: number): number | null {
  if (mode === 'minimum') return minimum
  if (mode === 'remaining') return remaining
  return null
}

function formatDueDistance(dueDate: string, today: string): string {
  const days = Math.round(
    (Date.parse(`${dueDate}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86_400_000
  )
  if (!Number.isFinite(days)) return 'Date unavailable'
  if (days === 0) return 'Today'
  if (days === 1) return 'Tomorrow'
  if (days === -1) return 'Overdue by 1 day'
  const distance = Math.abs(days)
  const amount = distance >= 14 ? Math.round(distance / 7) : distance
  const unit = distance >= 14 ? 'weeks' : 'days'
  return days > 0 ? `In ${amount} ${unit}` : `Overdue by ${amount} ${unit}`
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
  minimumAvailable = false,
  remainingAmount,
  remainingAvailable,
  onPreview,
  busy = false,
  error,
  onOpenChange,
  onSubmit,
}: CreditCardRepaymentDialogProps) {
  const layoutId = useId()
  const validDefault = fundingAccounts.some((account) => account.id === defaultFundingAccountId)
    ? (defaultFundingAccountId ?? '')
    : ''
  const [stage, setStage] = useState<'overview' | 'payment' | 'complete'>('overview')
  const [mode, setMode] = useState<RepaymentMode>(remainingAvailable ? 'remaining' : 'custom')
  const [recordedDraft, setRecordedDraft] = useState<CreditCardRepaymentDraft | null>(null)
  const [result, setResult] = useState<CreditCardRepaymentResult | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const submittingRef = useRef(false)
  const [actualPaymentDate, setActualPaymentDate] = useState(paymentDate)
  const selectedPaymentDate = parseISO(actualPaymentDate)
  const [sourceAccountId, setSourceAccountId] = useState(validDefault)
  const [fundingAmount, setFundingAmount] = useState('')
  const [receivedAmount, setReceivedAmount] = useState('')
  const [preview, setPreview] = useState<CreditCardRepaymentPreview | null>(null)
  const [previewing, setPreviewing] = useState(false)
  const pending = busy || submitting || previewing
  const [localError, setLocalError] = useState<string | null>(null)
  const [validationAttempted, setValidationAttempted] = useState(false)
  const reviewShake = useAnimationControls()
  const reduceMotion = useReducedMotion()
  const dialogRef = useRef<HTMLDivElement>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    if (stage === 'complete') headingRef.current?.focus()
  }, [stage])

  const sourceAccount = fundingAccounts.find((account) => account.id === sourceAccountId)
  const sourceCurrency = sourceAccount?.currency_code.toUpperCase() ?? cardAccount.currency_code
  const destinationCurrency = cardAccount.currency_code.toUpperCase()
  const crossCurrency = Boolean(sourceAccount) && sourceCurrency !== destinationCurrency
  const presetPaymentAmount = paymentForMode(mode, minimumAmount, remainingAmount)
  useEffect(() => {
    if (presetPaymentAmount != null && stage === 'payment') {
      setReceivedAmount(formatCurrencyAmountForWire(presetPaymentAmount, destinationCurrency))
    }
  }, [presetPaymentAmount, stage, destinationCurrency])

  const changeMode = (nextMode: RepaymentMode) => {
    setMode(nextMode)
    setLocalError(null)
    if (nextMode === 'custom') setReceivedAmount('')
  }
  const changeSourceAccount = (nextAccountId: string) => {
    setSourceAccountId(nextAccountId)
    setFundingAmount('')
    setLocalError(null)
  }
  const changeFundingAmount = (value: string) => updateDecimalInput(value, setFundingAmount)
  const changeReceivedAmount = (value: string) =>
    updateDecimalInput(value, (next) => {
      setMode('custom')
      setReceivedAmount(next)
      setLocalError(null)
    })
  const paymentInvalid = receivedAmount.trim() === ''
  const fundingInvalid = crossCurrency && fundingAmount.trim() === ''
  const accountInvalid = !sourceAccount
  const review = async () => {
    if (pending || submittingRef.current) return
    setValidationAttempted(true)
    if (accountInvalid || fundingInvalid || paymentInvalid) {
      void reviewShake.start({ x: reduceMotion ? 0 : [0, -5, 5, -4, 4, 0] })
      return
    }
    const draft: CreditCardRepaymentDraft = {
      mode,
      paymentAmount: receivedAmount,
      fundingAccountId: sourceAccountId,
      fundingAmount: crossCurrency ? fundingAmount : null,
      paymentDate: actualPaymentDate,
    }
    submittingRef.current = true
    setPreviewing(true)
    setLocalError(null)
    try {
      const resolved = await onPreview(draft)
      setPreview(resolved)
      const resolvedDraft = {
        ...draft,
        paymentAmount: resolved.payment_amount,
        fundingAmount: resolved.funding_amount,
        snapshotFingerprint: resolved.snapshot_fingerprint,
      }
      setRecordedDraft(resolvedDraft)
      setReceivedAmount(resolved.payment_amount)
      setValidationAttempted(false)
      setPreviewing(false)
      setSubmitting(true)
      const posted = await onSubmit(resolvedDraft)
      if (posted) {
        setResult(posted)
        setStage('complete')
      }
    } catch (failure) {
      setLocalError(failure instanceof Error ? failure.message : 'Could not record payment.')
    } finally {
      setPreviewing(false)
      setSubmitting(false)
      submittingRef.current = false
    }
  }

  const settled = stage === 'complete'
  const editing = stage === 'payment'
  const actionLabel = settled ? 'Done' : editing ? 'Record payment' : 'Make a payment'
  const advance = () => {
    if (settled) onOpenChange(false)
    else if (editing) void review()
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
            <div className="flex min-h-0 flex-col overflow-y-auto rounded-[18px] bg-surface-soft p-2.5 shadow-[0_24px_80px_rgba(0,0,0,calc(0.2*var(--shadow-strength)))] supports-[corner-shape:squircle]:rounded-[32.4px] supports-[corner-shape:squircle]:[corner-shape:squircle]">
              <button
                type="button"
                disabled={pending}
                onClick={() => onOpenChange(false)}
                className="sr-only"
              >
                Close statement payment
              </button>
              <AnimatePresence initial={false}>
                {editing && (
                  <motion.div
                    key="back"
                    initial={{ height: 0, opacity: 0 }}
                    animate={{ height: 'auto', opacity: 1 }}
                    exit={{ height: 0, opacity: 0 }}
                    transition={{ height: PAYMENT_PANEL_SPRING, opacity: { duration: 0.15 } }}
                    style={{ overflow: 'hidden', flexShrink: 0 }}
                  >
                    <div className="flex items-center justify-between pt-2.5 pr-2.5 pb-[18px] pl-1.5">
                      <motion.button
                        type="button"
                        disabled={pending}
                        aria-label="Back"
                        whileTap={{ scale: 0.97 }}
                        className="inline-flex items-center gap-1.5 border-0 bg-transparent p-0 text-sm font-medium tracking-[-0.01em] text-foreground"
                        onClick={() => {
                          setLocalError(null)
                          setStage('overview')
                        }}
                      >
                        <PaymentBackIcon />
                        <span>Back</span>
                      </motion.button>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
              <DialogTitle ref={headingRef} tabIndex={-1} className="sr-only">
                {settled ? 'Payment recorded' : 'Statement payment'}
              </DialogTitle>
              <DialogDescription className="sr-only">
                {cardAccount.name}. Statement {cycleStartDate} to {closingDate}. Due {dueDate}.
              </DialogDescription>

              <PaymentPanel stage={stage}>
                {stage === 'overview' ? (
                  <>
                    <div className="vestry-type-small flex items-start justify-between gap-4 text-muted-foreground">
                      <span>Minimum due</span>
                      <span className="text-right">Remaining balance</span>
                    </div>
                    <div className="mt-px flex flex-wrap items-end justify-between gap-x-4 gap-y-1">
                      {minimumAvailable ? (
                        <PaymentMoney
                          amount={minimumAmount}
                          currency={destinationCurrency}
                          shared
                        />
                      ) : (
                        <span className="text-[26px] text-foreground">—</span>
                      )}
                      <PaymentMoney
                        amount={remainingAmount}
                        currency={destinationCurrency}
                        className="text-lg font-normal tracking-tight text-payment-ink"
                      />
                    </div>
                    <PaymentTimeline
                      cycleStartDate={cycleStartDate}
                      closingDate={closingDate}
                      dueDate={dueDate}
                      today={paymentDate}
                    />
                    <div className="mt-5 flex justify-between gap-3 text-xs text-muted-foreground">
                      <span>Payment due</span>
                      <span title={dueDate}>{formatDueDistance(dueDate, paymentDate)}</span>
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
                          <p className="vestry-type-small text-muted-foreground">Payment amount</p>
                          <PaymentAmountEditor
                            value={receivedAmount}
                            currency={destinationCurrency}
                            onChange={changeReceivedAmount}
                            disabled={pending}
                            locked={false}
                            invalid={validationAttempted && paymentInvalid}
                          />
                        </>
                      )}
                    </PaymentSheetSection>
                    <div className="mb-1.5 mt-5 h-px bg-foreground/[0.08]" />
                    <PaymentSheetSection name={settled ? 'summary' : 'presets'}>
                      {settled ? (
                        <dl>
                          <PaymentSummaryRow label="Pay from">
                            {sourceAccount && (
                              <AccountMentionPill
                                labelClassName="font-normal"
                                mention={{
                                  type: 'account',
                                  id: sourceAccount.id,
                                  label_snapshot: sourceAccount.name,
                                  card_network: sourceAccount.card_network,
                                  card_last4: sourceAccount.card_last4,
                                }}
                              />
                            )}
                          </PaymentSummaryRow>
                          <PaymentSummaryRow label="Pay to">
                            <AccountMentionPill
                              labelClassName="font-normal"
                              mention={{
                                type: 'account',
                                id: cardAccount.id,
                                label_snapshot: cardAccount.name,
                                card_network: cardAccount.card_network,
                                card_last4: cardAccount.card_last4,
                              }}
                            />
                          </PaymentSummaryRow>
                          <PaymentSummaryRow label="Account debit">
                            <PaymentMoney
                              amount={recordedDraft?.fundingAmount ?? 0}
                              currency={sourceCurrency}
                            />
                          </PaymentSummaryRow>
                          {settled && (
                            <PaymentSummaryRow label="Payment">
                              <PaymentMoney
                                amount={recordedDraft?.paymentAmount ?? 0}
                                currency={destinationCurrency}
                              />
                            </PaymentSummaryRow>
                          )}
                          <PaymentSummaryRow label="Remaining balance">
                            <PaymentMoney
                              amount={
                                settled && result
                                  ? result.remainingAmount
                                  : (preview?.remaining_due ?? '0')
                              }
                              currency={destinationCurrency}
                            />
                          </PaymentSummaryRow>
                          <PaymentSummaryRow label="Payment date">
                            {recordedDraft?.paymentDate ?? actualPaymentDate}
                          </PaymentSummaryRow>
                          <PaymentSummaryRow label="Extra card credit">
                            <PaymentMoney
                              amount={preview?.card_credit ?? '0'}
                              currency={destinationCurrency}
                            />
                          </PaymentSummaryRow>
                        </dl>
                      ) : (
                        <>
                          <div className="flex flex-col">
                            <PaymentPreset
                              label="Remaining balance"
                              selected={mode === 'remaining'}
                              disabled={pending || !remainingAvailable}
                              onSelect={() => changeMode('remaining')}
                            >
                              <PaymentMoney
                                amount={remainingAmount}
                                currency={destinationCurrency}
                              />
                            </PaymentPreset>
                            {minimumAvailable ? (
                              <PaymentPreset
                                label="Minimum amount due"
                                selected={mode === 'minimum'}
                                disabled={pending}
                                onSelect={() => changeMode('minimum')}
                              >
                                <PaymentMoney
                                  amount={minimumAmount}
                                  currency={destinationCurrency}
                                />
                              </PaymentPreset>
                            ) : null}
                            <PaymentPreset
                              label="Custom amount"
                              selected={mode === 'custom'}
                              disabled={pending}
                              onSelect={() => changeMode('custom')}
                            >
                              Choose the amount the card receives
                            </PaymentPreset>
                          </div>
                          <div className="mt-4 flex items-center justify-between gap-2 text-sm text-muted-foreground">
                            <span>Payment date</span>
                            <VestryDatePicker
                              ariaLabel="Payment date"
                              value={actualPaymentDate}
                              maximumValue={paymentDate}
                              onChange={setActualPaymentDate}
                              disabled={pending}
                              triggerClassName="ml-auto inline-flex shrink-0 items-center justify-end gap-2 whitespace-nowrap rounded-full bg-muted px-2 py-1 text-sm text-foreground transition-colors hover:bg-control-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
                              trigger={
                                <>
                                  <HugeiconsIcon
                                    icon={CalendarCheckOut01Icon}
                                    size={16}
                                    strokeWidth={1.7}
                                    className="shrink-0 text-muted-foreground"
                                    aria-hidden
                                  />
                                  <time dateTime={actualPaymentDate} title={actualPaymentDate}>
                                    {isValid(selectedPaymentDate)
                                      ? format(selectedPaymentDate, 'MMM do')
                                      : 'Select date'}
                                  </time>
                                </>
                              }
                            />
                          </div>
                          {crossCurrency && (
                            <div className="mt-4 border-t border-black/[0.08] pt-4">
                              <label className="flex flex-col gap-2 text-sm text-muted-foreground">
                                Account debit · {sourceCurrency}
                                <input
                                  aria-label={`Account debit in ${sourceCurrency}`}
                                  aria-invalid={validationAttempted && fundingInvalid}
                                  inputMode="decimal"
                                  value={fundingAmount}
                                  disabled={pending}
                                  onChange={(event) => changeFundingAmount(event.target.value)}
                                  className="w-full rounded-xl border border-border bg-transparent px-3 py-2 text-base tabular-nums text-foreground outline-none focus:border-subtle aria-[invalid=true]:border-red-500 aria-[invalid=true]:ring-1 aria-[invalid=true]:ring-red-500"
                                />
                              </label>
                              <p className="mt-2 text-xs leading-relaxed text-subtle">
                                Enter the actual debit from your account.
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
                <p role="alert" className="mb-3 px-4 text-xs text-red-ink">
                  {localError || error}
                </p>
              )}
              <motion.div
                style={{ display: 'flex', alignItems: 'center', flexShrink: 0 }}
                initial={false}
                animate={{ marginBottom: settled ? 0 : 18 }}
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
                visible={!settled}
                invalid={validationAttempted && accountInvalid}
              />
            </div>
          </DialogContent>
        </Dialog>
      </LayoutGroup>
    </MotionConfig>
  )
}
