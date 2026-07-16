import {
  AccountIdentityPicker,
  uniqueRealAssetAccounts,
} from '@/components/accounts/AccountIdentityPicker'
import { CurrencyAmountInput } from '@/components/common/CurrencyAmountInput'
import {
  type GoalPriority,
  type SavingsFundingMode,
  useCreateSavingsGoal,
} from '@/components/goals/api'
import { quantizeGoalMoney } from '@/components/goals/goalFundsMoney'
import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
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
import { cn } from '@/lib/utils'
import currencyCodes from '@/shared/currency-codes.json'
import { currencyAmountInputToWire } from '@/shared/currencyMoney'
import { Cancel01Icon, Loading03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type FormEvent, useEffect, useMemo, useState } from 'react'

const PRIORITY_OPTIONS: Array<{ value: GoalPriority; label: string }> = [
  { value: 'standard', label: 'Standard' },
  { value: 'critical', label: 'Critical' },
  { value: 'aspirational', label: 'Aspirational' },
]

const CURRENCIES = currencyCodes as string[]

function optionalPositiveAmount(value: string, currency: string): number | null {
  if (!value.trim()) return null
  const wire = currencyAmountInputToWire(value, currency)
  if (wire === null) return null
  const parsed = Number(wire)
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null
}

function optionalNonNegativeAmount(value: string, currency: string): number | null {
  if (!value.trim()) return null
  const wire = currencyAmountInputToWire(value, currency)
  if (wire === null) return null
  const parsed = Number(wire)
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : null
}

function fieldClassName() {
  return 'h-9 rounded-lg border-zinc-200 bg-white text-[13px] shadow-none focus-visible:border-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-200'
}

export function SavingsGoalCreateDialog({
  open,
  onOpenChange,
  defaultCurrency,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  defaultCurrency: string
}) {
  const createGoal = useCreateSavingsGoal()
  const accountsQuery = useAccountsForType('transfer', { enabled: open })
  const [title, setTitle] = useState('')
  const [fundingMode, setFundingMode] = useState<SavingsFundingMode>('virtual')
  const [priority, setPriority] = useState<GoalPriority>('standard')
  const [targetAmount, setTargetAmount] = useState('')
  const [targetDate, setTargetDate] = useState('')
  const [currency, setCurrency] = useState(defaultCurrency)
  const [existingAccountId, setExistingAccountId] = useState('')
  const [sourceAccountId, setSourceAccountId] = useState('')
  const [initialAmount, setInitialAmount] = useState('')
  const [initialSettledAmount, setInitialSettledAmount] = useState('')
  const [initialExecutedRate, setInitialExecutedRate] = useState('')
  const [initialFxFeeAmount, setInitialFxFeeAmount] = useState('')
  const [validationError, setValidationError] = useState<string | null>(null)

  const accounts = useMemo(
    () =>
      uniqueRealAssetAccounts([
        accountsQuery.data?.source_accounts,
        accountsQuery.data?.destination_accounts,
      ]),
    [accountsQuery.data]
  )
  const selectedExistingAccount =
    accounts.find((account) => account.id === existingAccountId) ?? null
  const selectedSourceAccount = accounts.find((account) => account.id === sourceAccountId) ?? null
  const goalCurrency =
    fundingMode === 'existing'
      ? (selectedExistingAccount?.currency_code ?? defaultCurrency)
      : currency.trim().toUpperCase()
  const initialCurrency = selectedSourceAccount?.currency_code ?? goalCurrency
  const initialCrossCurrency = Boolean(selectedSourceAccount && initialCurrency !== goalCurrency)

  useEffect(() => {
    if (!open) return
    setCurrency(defaultCurrency)
  }, [defaultCurrency, open])

  const reset = () => {
    createGoal.reset()
    setTitle('')
    setFundingMode('virtual')
    setPriority('standard')
    setTargetAmount('')
    setTargetDate('')
    setCurrency(defaultCurrency)
    setExistingAccountId('')
    setSourceAccountId('')
    setInitialAmount('')
    setInitialSettledAmount('')
    setInitialExecutedRate('')
    setInitialFxFeeAmount('')
    setValidationError(null)
  }

  const handleOpenChange = (nextOpen: boolean) => {
    if (createGoal.isPending) return
    if (!nextOpen) reset()
    onOpenChange(nextOpen)
  }

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setValidationError(null)

    const normalizedTitle = title.trim()
    if (!normalizedTitle) {
      setValidationError('Enter a goal name.')
      return
    }

    const normalizedTarget = optionalPositiveAmount(targetAmount, goalCurrency)
    if (targetAmount.trim() && normalizedTarget === null) {
      setValidationError(
        `Target amount must be greater than zero and use ${goalCurrency} precision.`
      )
      return
    }

    if (fundingMode === 'existing' && !existingAccountId) {
      setValidationError('Choose the account this goal will use.')
      return
    }

    const normalizedInitialAmount = optionalPositiveAmount(initialAmount, initialCurrency)
    if (fundingMode === 'virtual' && initialAmount.trim() && normalizedInitialAmount === null) {
      setValidationError(
        `Initial contribution must be greater than zero and use ${initialCurrency} precision.`
      )
      return
    }
    if (fundingMode === 'virtual' && normalizedInitialAmount !== null && !sourceAccountId) {
      setValidationError('Choose the account that will fund the initial contribution.')
      return
    }

    const normalizedCurrency = goalCurrency
    if (fundingMode === 'virtual' && !/^[A-Z]{3}$/.test(normalizedCurrency)) {
      setValidationError('Enter a three-letter currency code.')
      return
    }

    const normalizedInitialSettlement = optionalPositiveAmount(
      initialSettledAmount,
      normalizedCurrency
    )
    const normalizedInitialRate = Number(initialExecutedRate.replaceAll(',', '').trim())
    const normalizedInitialFee = optionalNonNegativeAmount(initialFxFeeAmount, initialCurrency)
    if (fundingMode === 'virtual' && normalizedInitialAmount !== null && initialCrossCurrency) {
      if (normalizedInitialSettlement === null) {
        setValidationError(`Enter the amount the Goal account receives in ${normalizedCurrency}.`)
        return
      }
      if (!Number.isFinite(normalizedInitialRate) || normalizedInitialRate <= 0) {
        setValidationError('Enter a valid executed FX rate for the initial transfer.')
        return
      }
      if (initialFxFeeAmount.trim() && normalizedInitialFee === null) {
        setValidationError(`FX fee must use ${initialCurrency} precision.`)
        return
      }
    }
    if (
      fundingMode === 'virtual' &&
      normalizedInitialAmount !== null &&
      selectedSourceAccount &&
      normalizedInitialAmount + (normalizedInitialFee ?? 0) > selectedSourceAccount.current_balance
    ) {
      setValidationError('Initial contribution and FX fee exceed the source account balance.')
      return
    }

    createGoal.mutate(
      {
        kind: 'savings',
        title: normalizedTitle,
        status: 'active',
        priority,
        ...(targetDate ? { target_date: targetDate } : {}),
        savings:
          fundingMode === 'existing'
            ? {
                funding_mode: 'existing',
                existing_account_id: existingAccountId,
                ...(normalizedTarget !== null ? { target_amount: normalizedTarget } : {}),
              }
            : {
                funding_mode: 'virtual',
                currency: normalizedCurrency,
                ...(normalizedTarget !== null ? { target_amount: normalizedTarget } : {}),
                ...(normalizedInitialAmount !== null
                  ? {
                      initial_contribution: {
                        source_account_id: sourceAccountId,
                        amount: normalizedInitialAmount,
                        ...(initialCrossCurrency && normalizedInitialSettlement !== null
                          ? {
                              settled_amount: normalizedInitialSettlement,
                              executed_fx_rate: normalizedInitialRate,
                              ...(normalizedInitialFee !== null
                                ? {
                                    fx_fee_amount: normalizedInitialFee,
                                    fx_fee_currency: initialCurrency,
                                  }
                                : {}),
                            }
                          : {}),
                      },
                    }
                  : {}),
              },
      },
      {
        onSuccess: () => {
          reset()
          onOpenChange(false)
        },
      }
    )
  }

  const requestError =
    createGoal.error instanceof Error
      ? createGoal.error.message
      : createGoal.error
        ? String(createGoal.error)
        : null
  const error = validationError ?? requestError

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        showClose={false}
        className="max-h-[calc(100vh-2rem)] w-[calc(100%-2rem)] max-w-[640px] gap-0 overflow-y-auto p-0"
        overlayClassName="bg-zinc-950/30 backdrop-blur-[1px]"
        onEscapeKeyDown={(event) => {
          if (createGoal.isPending) event.preventDefault()
        }}
        onPointerDownOutside={(event) => {
          if (createGoal.isPending) event.preventDefault()
        }}
      >
        <form onSubmit={handleSubmit}>
          <DialogHeader className="border-b border-zinc-100 px-5 py-4 pr-14 sm:px-6">
            <DialogTitle className="text-base font-medium text-zinc-950">
              New savings goal
            </DialogTitle>
            <DialogDescription className="text-[13px] leading-5 text-zinc-500">
              Link a dedicated account, or create a goal account funded by transfers.
            </DialogDescription>
            <DialogClose asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                disabled={createGoal.isPending}
                aria-label="Close"
                className="absolute right-4 top-3.5 text-zinc-400 hover:text-zinc-900"
              >
                <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
              </Button>
            </DialogClose>
          </DialogHeader>

          <div className="space-y-5 px-5 py-5 sm:px-6">
            <div className="space-y-2">
              <Label htmlFor="savings-goal-title" className="text-[13px] text-zinc-800">
                Goal name
              </Label>
              <Input
                id="savings-goal-title"
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                placeholder="Emergency fund"
                autoFocus
                className={fieldClassName()}
              />
            </div>

            <fieldset className="space-y-2">
              <legend className="text-[13px] font-medium text-zinc-800">
                Where the money lives
              </legend>
              <div className="grid gap-2 sm:grid-cols-2">
                {(
                  [
                    {
                      value: 'virtual',
                      title: 'Goal account',
                      description: 'Create a dedicated virtual asset account.',
                    },
                    {
                      value: 'existing',
                      title: 'Existing account',
                      description: 'Use the full balance of a dedicated account.',
                    },
                  ] as const
                ).map((option) => (
                  <button
                    key={option.value}
                    type="button"
                    onClick={() => {
                      setFundingMode(option.value)
                      setValidationError(null)
                    }}
                    aria-pressed={fundingMode === option.value}
                    className={cn(
                      'rounded-xl px-3.5 py-3 text-left ring-1 transition-[background-color,box-shadow] duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-500',
                      fundingMode === option.value
                        ? 'bg-zinc-950 text-white ring-zinc-950'
                        : 'bg-white text-zinc-900 ring-zinc-200 hover:bg-zinc-50'
                    )}
                  >
                    <span className="block text-[13px] font-medium">{option.title}</span>
                    <span
                      className={cn(
                        'mt-1 block text-xs leading-4',
                        fundingMode === option.value ? 'text-zinc-300' : 'text-zinc-500'
                      )}
                    >
                      {option.description}
                    </span>
                  </button>
                ))}
              </div>
            </fieldset>

            {fundingMode === 'existing' ? (
              <div className="space-y-2">
                <Label htmlFor="savings-existing-account" className="text-[13px] text-zinc-800">
                  Dedicated account
                </Label>
                <AccountIdentityPicker
                  id="savings-existing-account"
                  value={existingAccountId}
                  label="Dedicated account"
                  accounts={accounts}
                  onValueChange={(value) => {
                    setExistingAccountId(value)
                    setValidationError(null)
                  }}
                  loading={accountsQuery.isLoading}
                  disabled={createGoal.isPending}
                />
                <p className="text-xs leading-5 text-zinc-500">
                  The account remains usable, and its full ledger balance becomes this goal's
                  progress.
                </p>
              </div>
            ) : (
              <div className="space-y-4 rounded-xl bg-zinc-50/80 p-4 ring-1 ring-zinc-200/70">
                <div className="space-y-2">
                  <Label htmlFor="savings-source-account" className="text-[13px] text-zinc-800">
                    Initial transfer <span className="font-normal text-zinc-400">(optional)</span>
                  </Label>
                  <AccountIdentityPicker
                    id="savings-source-account"
                    value={sourceAccountId}
                    label="Transfer from"
                    accounts={accounts}
                    onValueChange={(value) => {
                      setSourceAccountId(value)
                      setInitialSettledAmount('')
                      setInitialExecutedRate('')
                      setInitialFxFeeAmount('')
                      setValidationError(null)
                    }}
                    loading={accountsQuery.isLoading}
                    disabled={createGoal.isPending}
                    placeholder="Choose a source account"
                  />
                </div>
                <CurrencyAmountInput
                  id="savings-initial-amount"
                  currency={initialCurrency}
                  currencyOptions={CURRENCIES}
                  userCurrencyCodes={[
                    defaultCurrency,
                    ...accounts.map((account) => account.currency_code),
                  ]}
                  amount={initialAmount}
                  onCurrencyChange={() => {}}
                  onAmountChange={(value) => {
                    setInitialAmount(value)
                    setValidationError(null)
                  }}
                  amountAriaLabel="Initial contribution"
                  amountPlaceholder="Optional"
                  currencyDisabled
                  disabled={createGoal.isPending}
                  className="h-14 rounded-2xl shadow-none"
                  amountInputClassName="text-[24px] sm:text-[26px]"
                  currencyLabelClassName="text-[17px] sm:text-[18px]"
                />
                <p className="text-xs leading-5 text-zinc-500">
                  This posts a real transfer from the selected account. Leave the amount blank to
                  start at zero.
                </p>

                {initialAmount.trim() && initialCrossCurrency ? (
                  <div className="grid gap-4 border-t border-zinc-200/70 pt-4 sm:grid-cols-2">
                    <label className="text-[12px] text-zinc-500" htmlFor="savings-initial-settled">
                      Goal account receives
                      <div className="mt-1.5 flex items-baseline gap-1 border-b border-zinc-200 pb-1 focus-within:border-zinc-500">
                        <input
                          id="savings-initial-settled"
                          aria-label="Goal account receives"
                          inputMode="decimal"
                          value={initialSettledAmount}
                          onChange={(event) => {
                            const value = event.target.value
                            setInitialSettledAmount(value)
                            const parsed = optionalPositiveAmount(value, goalCurrency)
                            const source = optionalPositiveAmount(initialAmount, initialCurrency)
                            if (parsed !== null && source !== null) {
                              setInitialExecutedRate(String(Number((parsed / source).toFixed(10))))
                            }
                            setValidationError(null)
                          }}
                          disabled={createGoal.isPending}
                          className="min-w-0 flex-1 border-0 bg-transparent p-0 text-right text-[17px] tabular-nums text-zinc-900 outline-none disabled:opacity-50"
                        />
                        <span className="text-[11px] font-medium text-zinc-400">
                          {goalCurrency}
                        </span>
                      </div>
                    </label>
                    <label className="text-[12px] text-zinc-500" htmlFor="savings-initial-rate">
                      Executed rate
                      <div className="mt-1.5 flex items-baseline gap-1 border-b border-zinc-200 pb-1 focus-within:border-zinc-500">
                        <span className="text-[11px] text-zinc-400">1 {initialCurrency} =</span>
                        <input
                          id="savings-initial-rate"
                          aria-label="Initial executed FX rate"
                          inputMode="decimal"
                          value={initialExecutedRate}
                          onChange={(event) => {
                            const value = event.target.value
                            setInitialExecutedRate(value)
                            const rate = Number(value.replaceAll(',', '').trim())
                            const source = optionalPositiveAmount(initialAmount, initialCurrency)
                            if (Number.isFinite(rate) && rate > 0 && source !== null) {
                              setInitialSettledAmount(
                                String(quantizeGoalMoney(source * rate, goalCurrency))
                              )
                            }
                            setValidationError(null)
                          }}
                          disabled={createGoal.isPending}
                          className="min-w-0 flex-1 border-0 bg-transparent p-0 text-right text-[17px] tabular-nums text-zinc-900 outline-none disabled:opacity-50"
                        />
                        <span className="text-[11px] font-medium text-zinc-400">
                          {goalCurrency}
                        </span>
                      </div>
                    </label>
                    <div className="space-y-2 sm:col-span-2">
                      <Label htmlFor="savings-initial-fee" className="text-[12px] text-zinc-500">
                        Bank FX fee <span className="font-normal text-zinc-400">(optional)</span>
                      </Label>
                      <CurrencyAmountInput
                        id="savings-initial-fee"
                        currency={initialCurrency}
                        currencyOptions={CURRENCIES}
                        amount={initialFxFeeAmount}
                        onCurrencyChange={() => {}}
                        onAmountChange={(value) => {
                          setInitialFxFeeAmount(value)
                          setValidationError(null)
                        }}
                        amountAriaLabel="Initial FX fee"
                        amountPlaceholder="0"
                        currencyDisabled
                        disabled={createGoal.isPending}
                        className="h-12 rounded-xl shadow-none"
                        amountInputClassName="text-[20px] sm:text-[20px]"
                        currencyLabelClassName="text-[15px] sm:text-[15px]"
                      />
                    </div>
                  </div>
                ) : null}
              </div>
            )}

            <div className="space-y-2">
              <Label htmlFor="savings-target-amount" className="text-[13px] text-zinc-800">
                Goal currency and target{' '}
                <span className="font-normal text-zinc-400">(optional amount)</span>
              </Label>
              <CurrencyAmountInput
                id="savings-target-amount"
                currency={goalCurrency}
                currencyOptions={CURRENCIES}
                userCurrencyCodes={[
                  defaultCurrency,
                  ...accounts.map((account) => account.currency_code),
                ]}
                amount={targetAmount}
                onCurrencyChange={(value) => {
                  if (fundingMode === 'virtual') {
                    setCurrency(value)
                    setInitialSettledAmount('')
                    setInitialExecutedRate('')
                    setInitialFxFeeAmount('')
                  }
                  setValidationError(null)
                }}
                onAmountChange={(value) => {
                  setTargetAmount(value)
                  setValidationError(null)
                }}
                amountAriaLabel="Target amount"
                amountPlaceholder="Open-ended"
                currencyDisabled={fundingMode === 'existing'}
                disabled={
                  createGoal.isPending ||
                  (fundingMode === 'existing' && selectedExistingAccount === null)
                }
                className="h-16 rounded-[18px] shadow-none"
              />
              {fundingMode === 'existing' && selectedExistingAccount ? (
                <p className="text-xs text-zinc-500">
                  Target currency follows {selectedExistingAccount.name}: {goalCurrency}.
                </p>
              ) : null}
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="savings-target-date" className="text-[13px] text-zinc-800">
                  Target date <span className="font-normal text-zinc-400">(optional)</span>
                </Label>
                <Input
                  id="savings-target-date"
                  type="date"
                  value={targetDate}
                  onChange={(event) => setTargetDate(event.target.value)}
                  className={fieldClassName()}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="savings-priority" className="text-[13px] text-zinc-800">
                  Priority
                </Label>
                <select
                  id="savings-priority"
                  value={priority}
                  onChange={(event) => setPriority(event.target.value as GoalPriority)}
                  className={cn('w-full px-3 outline-none', fieldClassName())}
                >
                  {PRIORITY_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {accountsQuery.isError ? (
              <div
                className="flex items-center justify-between gap-3 text-[13px] text-red-600"
                role="alert"
              >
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
              <p className="text-[13px] leading-5 text-zinc-500">
                Add a real asset account before linking a Goal or making an initial transfer.
              </p>
            ) : null}
            {error ? (
              <p className="text-[13px] text-red-600" role="alert">
                {error}
              </p>
            ) : null}
          </div>

          <DialogFooter className="flex-row items-center justify-end gap-2 border-t border-zinc-100 px-5 py-4 sm:px-6">
            <DialogClose asChild>
              <Button type="button" variant="ghost" disabled={createGoal.isPending}>
                Cancel
              </Button>
            </DialogClose>
            <Button
              type="submit"
              disabled={
                createGoal.isPending ||
                (fundingMode === 'existing' &&
                  (accountsQuery.isLoading || accounts.length === 0)) ||
                (fundingMode === 'virtual' &&
                  initialAmount.trim() !== '' &&
                  (accountsQuery.isLoading || accounts.length === 0))
              }
            >
              {createGoal.isPending ? (
                <HugeiconsIcon
                  icon={Loading03Icon}
                  size={14}
                  strokeWidth={1.7}
                  className="animate-spin"
                  aria-hidden
                />
              ) : null}
              {createGoal.isPending ? 'Creating…' : 'Create goal'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
