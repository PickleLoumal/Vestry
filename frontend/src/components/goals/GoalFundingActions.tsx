import {
  AccountIdentityPicker,
  uniqueRealAssetAccounts,
} from '@/components/accounts/AccountIdentityPicker'
import { CurrencyAmountInput } from '@/components/common/CurrencyAmountInput'
import { MoneyParts } from '@/components/common/MoneyParts'
import {
  ArrowDownLeft01Icon,
  ArrowRight01Icon,
  ArrowUpRight01Icon,
} from '@/components/common/sharpArrowIcons'
import { GoalFundingArchiveDialog } from '@/components/goals/GoalFundingArchiveDialog'
import {
  type GoalFunding,
  type GoalFundsDirection,
  type GoalTransferQuote,
  useMoveGoalFunds,
  usePreviewGoalFunds,
} from '@/components/goals/api'
import { createGoalCommandIdempotencyKey } from '@/components/goals/goalCommand'
import {
  addGoalDecimals,
  compareGoalDecimals,
  divideGoalDecimals,
  multiplyGoalDecimals,
  normalizeGoalDecimal,
  normalizeGoalDecimalPrecision,
} from '@/components/goals/goalDecimal'
import { goalCurrencyFractionDigits, goalMoneyOptions } from '@/components/goals/goalFundsMoney'
import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Archive03Icon, Cancel01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type FormEvent, useMemo, useRef, useState } from 'react'

type FundedGoalForActions = {
  id: string
  lifecycle_state: string
  definition: { title: string }
  funding: GoalFunding
}

function parsePositiveNumber(value: string): string | null {
  const parsed = normalizeGoalDecimal(value.replaceAll(',', '').trim())
  return parsed !== null && compareGoalDecimals(parsed, '0') === 1 ? parsed : null
}

function parsePositiveAmount(value: string, currency: string): string | null {
  const parsed = normalizeGoalDecimalPrecision(
    value.replaceAll(',', '').trim(),
    goalCurrencyFractionDigits(currency)
  )
  return parsed !== null && compareGoalDecimals(parsed, '0') === 1 ? parsed : null
}

function parseOptionalFee(value: string, currency: string): string | null {
  if (!value.trim()) return null
  const parsed = normalizeGoalDecimalPrecision(
    value.replaceAll(',', '').trim(),
    goalCurrencyFractionDigits(currency)
  )
  return parsed !== null && (compareGoalDecimals(parsed, '0') ?? -1) >= 0 ? parsed : null
}

function mutationError(error: unknown): string | null {
  if (!error) return null
  return error instanceof Error ? error.message : String(error)
}

function QuoteMoney({ amount, currency }: { amount: string; currency: string }) {
  return (
    <MoneyParts
      amount={amount}
      currency={currency}
      options={goalMoneyOptions(currency)}
      className="text-[22px] font-light tracking-[-0.035em] text-zinc-950"
      minorClassName="text-[0.68em] text-zinc-500"
      currencyClassName="text-[0.52em] font-medium tracking-normal text-zinc-400"
    />
  )
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: the two-step transfer composer keeps quote, override, retry, and dismissal states together.
function GoalFundsDialog({
  goal,
  direction,
  onClose,
}: {
  goal: FundedGoalForActions
  direction: GoalFundsDirection
  onClose: () => void
}) {
  const previewFunds = usePreviewGoalFunds(goal.id, direction)
  const moveFunds = useMoveGoalFunds(goal.id, direction)
  const accountsQuery = useAccountsForType('transfer')
  const [accountId, setAccountId] = useState('')
  const [amount, setAmount] = useState('')
  const [quote, setQuote] = useState<GoalTransferQuote | null>(null)
  const preview = quote?.preview ?? null
  const [settledAmount, setSettledAmount] = useState('')
  const [executedRate, setExecutedRate] = useState('')
  const [fxFeeAmount, setFxFeeAmount] = useState('')
  const [settlementDirty, setSettlementDirty] = useState(false)
  const [validationError, setValidationError] = useState<string | null>(null)
  const idempotencyKeyRef = useRef<string | null>(null)
  const isContribution = direction === 'contribution'

  const accounts = useMemo(
    () =>
      uniqueRealAssetAccounts(
        [accountsQuery.data?.source_accounts, accountsQuery.data?.destination_accounts],
        [goal.funding.funding_account.id]
      ),
    [accountsQuery.data, goal.funding.funding_account.id]
  )
  const selectedAccount = accounts.find((account) => account.id === accountId) ?? null
  const amountCurrency = isContribution
    ? (selectedAccount?.currency_code ?? goal.funding.funding_account.currency_code)
    : goal.funding.funding_account.currency_code
  const busy = previewFunds.isPending || moveFunds.isPending

  const resetConfirmation = () => {
    setQuote(null)
    setSettledAmount('')
    setExecutedRate('')
    setFxFeeAmount('')
    setSettlementDirty(false)
    idempotencyKeyRef.current = null
    previewFunds.reset()
    moveFunds.reset()
  }

  const handleClose = () => {
    if (!busy) onClose()
  }

  const handlePreview = (event: FormEvent) => {
    event.preventDefault()
    const parsedAmount = parsePositiveAmount(amount, amountCurrency)
    if (!accountId) {
      setValidationError(`Choose the account to ${isContribution ? 'fund from' : 'release to'}.`)
      return
    }
    if (parsedAmount == null) {
      setValidationError(`Enter an amount greater than zero using ${amountCurrency} precision.`)
      return
    }
    const availableBalance = isContribution
      ? (selectedAccount?.current_balance ?? 0)
      : goal.funding.current_amount
    if (compareGoalDecimals(parsedAmount, String(availableBalance)) === 1) {
      setValidationError(
        isContribution
          ? 'Contribution exceeds the source account balance.'
          : 'Release exceeds the Goal account balance.'
      )
      return
    }
    setValidationError(null)
    previewFunds.mutate(
      { account_id: accountId, amount: parsedAmount },
      {
        onSuccess: (quote) => {
          setQuote(quote)
          setSettledAmount(quote.preview.settled_amount)
          setExecutedRate(quote.preview.executed_fx_rate)
          setFxFeeAmount(quote.preview.fx_fee_amount ?? '')
          setSettlementDirty(false)
          idempotencyKeyRef.current = null
        },
      }
    )
  }

  const updateSettledAmount = (value: string) => {
    setSettledAmount(value)
    const parsedSettled = preview ? parsePositiveAmount(value, preview.destination_currency) : null
    if (preview && parsedSettled != null) {
      setExecutedRate(divideGoalDecimals(parsedSettled, preview.source_amount, 10) ?? '')
    }
    idempotencyKeyRef.current = null
    setSettlementDirty(true)
    setValidationError(null)
    moveFunds.reset()
  }

  const updateExecutedRate = (value: string) => {
    setExecutedRate(value)
    const parsedRate = parsePositiveNumber(value)
    if (preview && parsedRate != null) {
      setSettledAmount(
        multiplyGoalDecimals(
          preview.source_amount,
          parsedRate,
          goalCurrencyFractionDigits(preview.destination_currency)
        ) ?? ''
      )
    }
    idempotencyKeyRef.current = null
    setSettlementDirty(true)
    setValidationError(null)
    moveFunds.reset()
  }

  const executePreview = (frozenQuote: GoalTransferQuote) => {
    const idempotencyKey =
      idempotencyKeyRef.current ?? createGoalCommandIdempotencyKey(direction, goal.id)
    idempotencyKeyRef.current = idempotencyKey
    moveFunds.mutate(
      { idempotency_key: idempotencyKey, write_payload: frozenQuote.write_payload },
      { onSuccess: onClose }
    )
  }

  const handleConfirm = (event: FormEvent) => {
    event.preventDefault()
    if (!preview || !quote) return
    const received = parsePositiveAmount(settledAmount, preview.destination_currency)
    const rate = parsePositiveNumber(executedRate)
    const fee = parseOptionalFee(fxFeeAmount, preview.source_currency)
    if (preview.is_cross_currency && received == null) {
      setValidationError('Enter the amount the destination account will receive.')
      return
    }
    if (preview.is_cross_currency && rate == null) {
      setValidationError('Enter a valid executed FX rate.')
      return
    }
    if (preview.is_cross_currency && fxFeeAmount.trim() && fee == null) {
      setValidationError(`FX fee must use ${preview.source_currency} precision.`)
      return
    }
    const sourceBalance = isContribution
      ? (selectedAccount?.current_balance ?? 0)
      : goal.funding.current_amount
    const debitedAmount = addGoalDecimals(preview.source_amount, fee ?? '0')
    if (debitedAmount !== null && compareGoalDecimals(debitedAmount, String(sourceBalance)) === 1) {
      setValidationError(
        isContribution
          ? 'Contribution and FX fee exceed the source account balance.'
          : 'Release and FX fee exceed the Goal account balance.'
      )
      return
    }
    setValidationError(null)
    if (!settlementDirty) {
      executePreview(quote)
      return
    }
    previewFunds.mutate(
      {
        account_id: accountId,
        amount: preview.source_amount,
        ...(preview.is_cross_currency && received !== null && rate !== null
          ? {
              settled_amount: received,
              executed_fx_rate: rate,
              ...(fee !== null
                ? { fx_fee_amount: fee, fx_fee_currency: preview.source_currency }
                : {}),
            }
          : {}),
      },
      {
        onSuccess: (confirmedQuote) => {
          setQuote(confirmedQuote)
          setSettledAmount(confirmedQuote.preview.settled_amount)
          setExecutedRate(confirmedQuote.preview.executed_fx_rate)
          setFxFeeAmount(confirmedQuote.preview.fx_fee_amount ?? '')
          setSettlementDirty(false)
          executePreview(confirmedQuote)
        },
      }
    )
  }

  const requestError =
    validationError ?? mutationError(previewFunds.error) ?? mutationError(moveFunds.error)
  const title = isContribution ? 'Add funds' : 'Release funds'

  return (
    <Dialog open onOpenChange={(open) => !open && handleClose()}>
      <DialogContent
        showClose={false}
        className="flex max-h-[min(540px,calc(100vh-2rem))] w-[calc(100%-2rem)] max-w-[680px] flex-col gap-0 p-0"
        overlayClassName="bg-zinc-950/30 backdrop-blur-[1px]"
        onEscapeKeyDown={(event) => busy && event.preventDefault()}
        onPointerDownOutside={(event) => busy && event.preventDefault()}
      >
        <form
          onSubmit={preview ? handleConfirm : handlePreview}
          className="flex min-h-0 flex-1 flex-col"
        >
          <DialogHeader className="flex h-14 shrink-0 flex-row items-center justify-between space-y-0 px-5 text-left">
            <div className="min-w-0">
              <DialogTitle className="truncate text-[13px] font-medium leading-none tracking-normal text-zinc-900">
                {title} · {goal.definition.title}
              </DialogTitle>
              <DialogDescription className="sr-only">
                {isContribution
                  ? 'Transfer money from a real account into this funded Goal.'
                  : 'Transfer money from this funded Goal to a real account.'}
              </DialogDescription>
            </div>
            <button
              type="button"
              aria-label={`Close ${title.toLowerCase()}`}
              onClick={handleClose}
              disabled={busy}
              className="flex size-8 shrink-0 items-center justify-center rounded-full text-zinc-400 transition-[color,background-color,transform] duration-150 hover:bg-zinc-100 hover:text-zinc-800 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
            </button>
          </DialogHeader>

          <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-4 sm:px-8">
            {!preview ? (
              <div className="pt-3">
                <CurrencyAmountInput
                  id={`goal-${direction}`}
                  currency={amountCurrency}
                  currencyOptions={[amountCurrency]}
                  amount={amount}
                  onCurrencyChange={() => {}}
                  onAmountChange={(value) => {
                    setAmount(value)
                    setValidationError(null)
                    previewFunds.reset()
                  }}
                  currencyDisabled
                  disabled={busy}
                  amountAriaInvalid={Boolean(validationError?.startsWith('Enter an amount'))}
                  amountInputClassName="font-normal tracking-[-0.01em] [font-family:var(--font-family-sans)]"
                  currencyLabelClassName="font-normal tracking-[-0.01em] [font-family:var(--font-family-sans)]"
                  className="h-[4.5rem] rounded-[20px] border-zinc-100 shadow-[0_20px_55px_-38px_rgba(24,24,27,0.5)]"
                  required
                />

                <div className="mt-6 space-y-1.5">
                  <label className="block text-[12px] text-zinc-500" htmlFor="goal-funds-account">
                    {isContribution ? 'From' : 'To'}
                  </label>
                  <AccountIdentityPicker
                    id="goal-funds-account"
                    label={isContribution ? 'From' : 'To'}
                    value={accountId}
                    accounts={accounts}
                    onValueChange={(value) => {
                      setAccountId(value)
                      setValidationError(null)
                      previewFunds.reset()
                    }}
                    disabled={busy}
                    loading={accountsQuery.isLoading}
                  />
                </div>

                {isContribution && selectedAccount ? (
                  <div className="mt-2 flex items-baseline justify-between gap-3 text-xs text-zinc-400">
                    <span>Available in source account</span>
                    <MoneyParts
                      amount={selectedAccount.current_balance}
                      currency={selectedAccount.currency_code}
                      options={goalMoneyOptions(selectedAccount.currency_code)}
                      className="font-medium text-zinc-600"
                    />
                  </div>
                ) : !isContribution ? (
                  <div className="mt-2 flex items-baseline justify-between gap-3 text-xs text-zinc-400">
                    <span>Available in Goal account</span>
                    <MoneyParts
                      amount={goal.funding.current_amount}
                      currency={goal.funding.funding_account.currency_code}
                      options={goalMoneyOptions(goal.funding.funding_account.currency_code)}
                      className="font-medium text-zinc-600"
                    />
                  </div>
                ) : null}

                {accountsQuery.isError ? (
                  <div className="mt-4 flex items-center justify-between gap-3 text-[13px] text-red-600">
                    <span>Accounts could not be loaded.</span>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => accountsQuery.refetch()}
                    >
                      Retry
                    </Button>
                  </div>
                ) : !accountsQuery.isLoading && accounts.length === 0 ? (
                  <p className="mt-4 text-[13px] text-zinc-500">
                    Add a real asset account before moving goal funds.
                  </p>
                ) : null}
              </div>
            ) : (
              <div className="pt-3">
                <div className="grid gap-4 border-y border-zinc-100 py-5 sm:grid-cols-[minmax(0,1fr)_24px_minmax(0,1fr)] sm:items-center">
                  <div className="min-w-0">
                    <div className="truncate text-xs text-zinc-500">
                      {preview.source_account_name}
                    </div>
                    <div className="mt-1.5">
                      <QuoteMoney
                        amount={preview.source_amount}
                        currency={preview.source_currency}
                      />
                    </div>
                  </div>
                  <HugeiconsIcon
                    icon={ArrowRight01Icon}
                    size={15}
                    strokeWidth={1.7}
                    className="hidden text-zinc-300 sm:block"
                    aria-hidden
                  />
                  <div className="min-w-0 sm:text-right">
                    <div className="truncate text-xs text-zinc-500">
                      {preview.destination_account_name}
                    </div>
                    <div className="mt-1.5">
                      <QuoteMoney
                        amount={
                          parsePositiveAmount(settledAmount, preview.destination_currency) ??
                          preview.estimated_settled_amount
                        }
                        currency={preview.destination_currency}
                      />
                    </div>
                  </div>
                </div>

                {preview.is_cross_currency ? (
                  <div className="mt-5 grid gap-4 sm:grid-cols-2">
                    <label className="text-[12px] text-zinc-500" htmlFor="goal-settled-amount">
                      Destination receives
                      <div className="mt-1.5 flex items-baseline gap-1 border-b border-zinc-200 pb-1 focus-within:border-zinc-500">
                        <input
                          id="goal-settled-amount"
                          aria-label="Destination receives"
                          inputMode="decimal"
                          value={settledAmount}
                          onChange={(event) => updateSettledAmount(event.target.value)}
                          disabled={busy}
                          className="min-w-0 flex-1 border-0 bg-transparent p-0 text-right text-[18px] font-normal tabular-nums text-zinc-900 outline-none disabled:opacity-50"
                        />
                        <span className="text-[11px] font-medium text-zinc-400">
                          {preview.destination_currency}
                        </span>
                      </div>
                    </label>
                    <label className="text-[12px] text-zinc-500" htmlFor="goal-executed-rate">
                      Executed rate
                      <div className="mt-1.5 flex items-baseline gap-1 border-b border-zinc-200 pb-1 focus-within:border-zinc-500">
                        <span className="text-[11px] text-zinc-400">
                          1 {preview.source_currency} =
                        </span>
                        <input
                          id="goal-executed-rate"
                          aria-label="Executed FX rate"
                          inputMode="decimal"
                          value={executedRate}
                          onChange={(event) => updateExecutedRate(event.target.value)}
                          disabled={busy}
                          className="min-w-0 flex-1 border-0 bg-transparent p-0 text-right text-[18px] font-normal tabular-nums text-zinc-900 outline-none disabled:opacity-50"
                        />
                        <span className="text-[11px] font-medium text-zinc-400">
                          {preview.destination_currency}
                        </span>
                      </div>
                    </label>
                    <p className="text-xs leading-5 text-zinc-400 sm:col-span-2">
                      System quote: 1 {preview.source_currency} = {preview.system_fx_rate}{' '}
                      {preview.destination_currency}. Replace either value with the bank's actual
                      result.
                    </p>
                    <div className="space-y-2 sm:col-span-2">
                      <label className="text-[12px] text-zinc-500" htmlFor="goal-fx-fee-amount">
                        Bank FX fee <span className="text-zinc-400">(optional)</span>
                      </label>
                      <CurrencyAmountInput
                        id="goal-fx-fee-amount"
                        currency={preview.source_currency}
                        currencyOptions={[preview.source_currency]}
                        amount={fxFeeAmount}
                        onCurrencyChange={() => {}}
                        onAmountChange={(value) => {
                          setFxFeeAmount(value)
                          idempotencyKeyRef.current = null
                          setSettlementDirty(true)
                          setValidationError(null)
                          moveFunds.reset()
                        }}
                        amountAriaLabel="FX fee"
                        amountPlaceholder="0"
                        currencyDisabled
                        disabled={busy}
                        className="h-12 rounded-xl shadow-none"
                        amountInputClassName="text-[20px] sm:text-[20px]"
                        currencyLabelClassName="text-[15px] sm:text-[15px]"
                      />
                      <p className="text-xs text-zinc-400">
                        The bank fee is debited in {preview.source_currency} from the source
                        account.
                      </p>
                    </div>
                  </div>
                ) : (
                  <p className="mt-4 text-xs text-zinc-400">No currency conversion is required.</p>
                )}

                <button
                  type="button"
                  onClick={() => {
                    resetConfirmation()
                    setValidationError(null)
                  }}
                  disabled={busy}
                  className="mt-5 text-[12px] font-medium text-zinc-500 transition-[color] hover:text-zinc-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 disabled:opacity-50"
                >
                  Change amount or account
                </button>
              </div>
            )}

            {requestError ? (
              <p role="alert" className="mt-4 text-[13px] leading-5 text-red-600">
                {requestError}
              </p>
            ) : null}
          </div>

          <DialogFooter className="min-h-16 shrink-0 items-center px-6 pb-5 sm:px-8 sm:space-x-0">
            <Button
              type="submit"
              disabled={busy || (!preview && (accountsQuery.isLoading || accounts.length === 0))}
              className="ml-auto min-w-28"
            >
              {previewFunds.isPending
                ? 'Getting quote…'
                : moveFunds.isPending
                  ? isContribution
                    ? 'Adding funds…'
                    : 'Releasing funds…'
                  : preview
                    ? `Confirm ${isContribution ? 'contribution' : 'release'}`
                    : 'Review transfer'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function GoalFundingActions({ goal }: { goal: FundedGoalForActions }) {
  const [dialog, setDialog] = useState<GoalFundsDirection | 'archive' | null>(null)

  if (goal.lifecycle_state === 'archived') return null

  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" onClick={() => setDialog('contribution')}>
          <HugeiconsIcon icon={ArrowDownLeft01Icon} size={14} strokeWidth={1.7} aria-hidden />
          Add funds
        </Button>
        <Button type="button" size="sm" variant="outline" onClick={() => setDialog('release')}>
          <HugeiconsIcon icon={ArrowUpRight01Icon} size={14} strokeWidth={1.7} aria-hidden />
          Release funds
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          onClick={() => setDialog('archive')}
          className="text-zinc-500"
        >
          <HugeiconsIcon icon={Archive03Icon} size={14} strokeWidth={1.7} aria-hidden />
          Archive
        </Button>
      </div>

      {dialog === 'contribution' ? (
        <GoalFundsDialog goal={goal} direction="contribution" onClose={() => setDialog(null)} />
      ) : null}
      {dialog === 'release' ? (
        <GoalFundsDialog goal={goal} direction="release" onClose={() => setDialog(null)} />
      ) : null}
      {dialog === 'archive' ? (
        <GoalFundingArchiveDialog goal={goal} onClose={() => setDialog(null)} />
      ) : null}
    </>
  )
}
