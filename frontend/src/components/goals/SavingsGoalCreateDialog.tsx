import {
  AccountIdentityPicker,
  uniqueRealAssetAccounts,
} from '@/components/accounts/AccountIdentityPicker'
import { CurrencyAmountInput } from '@/components/common/CurrencyAmountInput'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import {
  type GoalPriority,
  type SavingsFundingMode,
  useCreateSavingsGoal,
} from '@/components/goals/api'
import { quantizeGoalMoney } from '@/components/goals/goalFundsMoney'
import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { DialogClose } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import {
  WorkspaceFormDialog,
  workspaceAccountFormControlClassName,
  workspaceAccountFormSelectTriggerClassName,
  workspaceFormLabelClassName,
} from '@/components/ui/workspace-form-dialog'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { cn } from '@/lib/utils'
import currencyCodes from '@/shared/currency-codes.json'
import { currencyAmountInputToWire } from '@/shared/currencyMoney'
import { Loading03Icon } from '@hugeicons/core-free-icons'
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
  const [fundingModeMenuOpen, setFundingModeMenuOpen] = useState(false)
  const [priorityMenuOpen, setPriorityMenuOpen] = useState(false)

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
    <WorkspaceFormDialog
      open={open}
      onOpenChange={handleOpenChange}
      title="New savings goal"
      description="Link a dedicated account, or create a goal account funded by transfers."
      onSubmit={handleSubmit}
      dismissDisabled={createGoal.isPending}
      appearance="account"
      footer={
        <>
          <DialogClose asChild>
            <Button type="button" variant="outline" size="sm" disabled={createGoal.isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button
            type="submit"
            size="sm"
            disabled={
              createGoal.isPending ||
              (fundingMode === 'existing' && (accountsQuery.isLoading || accounts.length === 0)) ||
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
        </>
      }
    >
      <div className="flex flex-col gap-2">
        <Label htmlFor="savings-goal-title" className={workspaceFormLabelClassName}>
          Goal name
        </Label>
        <Input
          id="savings-goal-title"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          placeholder="Emergency fund"
          autoFocus
          className={workspaceAccountFormControlClassName}
        />
      </div>

      <div className="flex flex-col gap-2">
        <Label className={workspaceFormLabelClassName}>Where the money lives</Label>
        <Popover open={fundingModeMenuOpen} onOpenChange={setFundingModeMenuOpen}>
          <PopoverTrigger asChild>
            <button
              type="button"
              id="savings-funding-mode"
              aria-label="Where the money lives"
              aria-expanded={fundingModeMenuOpen}
              className={cn('flex w-full items-center', workspaceAccountFormSelectTriggerClassName)}
            >
              <span className="min-w-0 flex-1 truncate">
                {fundingMode === 'virtual' ? 'Goal account' : 'Existing account'}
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
            {(
              [
                { value: 'virtual', label: 'Goal account' },
                { value: 'existing', label: 'Existing account' },
              ] as const
            ).map((option) => (
              <VestrySelectionMenuOption
                key={option.value}
                label={option.label}
                selected={option.value === fundingMode}
                onSelect={() => {
                  setFundingMode(option.value)
                  setValidationError(null)
                  setFundingModeMenuOpen(false)
                }}
              />
            ))}
          </VestrySelectionMenuContent>
        </Popover>
      </div>

      {fundingMode === 'existing' ? (
        <div className="flex flex-col gap-2">
          <Label htmlFor="savings-existing-account" className={workspaceFormLabelClassName}>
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
            className={workspaceAccountFormSelectTriggerClassName}
          />
          <p className="text-xs leading-5 text-zinc-500">
            The account remains usable, and its full ledger balance becomes this goal's progress.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-col gap-2">
            <Label htmlFor="savings-source-account" className={workspaceFormLabelClassName}>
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
              className={workspaceAccountFormSelectTriggerClassName}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-2">
              <Label
                htmlFor="savings-initial-amount-currency"
                className={workspaceFormLabelClassName}
              >
                Currency
              </Label>
              <CurrencyPicker
                id="savings-initial-amount-currency"
                ariaLabel="Initial contribution currency"
                variant="settings"
                currencyCodes={CURRENCIES}
                userCurrencyCodes={[
                  defaultCurrency,
                  ...accounts.map((account) => account.currency_code),
                ]}
                value={initialCurrency}
                onValueChange={(value) => {
                  if (!selectedSourceAccount) {
                    setCurrency(value)
                    setInitialSettledAmount('')
                    setInitialExecutedRate('')
                    setInitialFxFeeAmount('')
                  }
                  setValidationError(null)
                }}
                disabled={createGoal.isPending || selectedSourceAccount !== null}
                triggerClassName={cn(
                  workspaceAccountFormSelectTriggerClassName,
                  'w-full min-w-0 gap-2 px-2.5 font-normal'
                )}
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label
                htmlFor="savings-initial-amount-amount"
                className={workspaceFormLabelClassName}
              >
                Initial contribution <span className="font-normal text-zinc-400">(optional)</span>
              </Label>
              <Input
                id="savings-initial-amount-amount"
                aria-label="Initial contribution"
                inputMode="decimal"
                value={initialAmount}
                onChange={(event) => {
                  setInitialAmount(event.target.value)
                  setValidationError(null)
                }}
                placeholder="Optional"
                disabled={createGoal.isPending}
                className={cn(workspaceAccountFormControlClassName, 'tabular-nums')}
              />
            </div>
          </div>
          <p className="text-xs leading-5 text-zinc-500">
            This posts a real transfer from the selected account. Leave the amount blank to start at
            zero.
          </p>

          {initialAmount.trim() && initialCrossCurrency ? (
            <div className="grid gap-4 sm:grid-cols-2">
              <label className={workspaceFormLabelClassName} htmlFor="savings-initial-settled">
                Goal account receives
                <div
                  className={cn(
                    'mt-2 flex items-center gap-1',
                    workspaceAccountFormControlClassName
                  )}
                >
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
                    className="min-w-0 flex-1 border-0 bg-transparent p-0 text-right text-[13px] leading-none tabular-nums text-zinc-900 outline-none disabled:opacity-50"
                  />
                  <span className="text-[11px] font-medium text-zinc-400">{goalCurrency}</span>
                </div>
              </label>
              <label className={workspaceFormLabelClassName} htmlFor="savings-initial-rate">
                Executed rate
                <div
                  className={cn(
                    'mt-2 flex items-center gap-1',
                    workspaceAccountFormControlClassName
                  )}
                >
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
                    className="min-w-0 flex-1 border-0 bg-transparent p-0 text-right text-[13px] leading-none tabular-nums text-zinc-900 outline-none disabled:opacity-50"
                  />
                  <span className="text-[11px] font-medium text-zinc-400">{goalCurrency}</span>
                </div>
              </label>
              <div className="space-y-2 sm:col-span-2">
                <Label htmlFor="savings-initial-fee" className={workspaceFormLabelClassName}>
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
                  className={workspaceAccountFormControlClassName}
                  amountInputClassName="text-[13px] font-normal leading-none tracking-normal"
                  currencyLabelClassName="text-[11px] font-medium leading-none tracking-normal"
                />
              </div>
            </div>
          ) : null}
        </div>
      )}

      <div className="space-y-2">
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="flex flex-col gap-2">
            <Label htmlFor="savings-target-amount-currency" className={workspaceFormLabelClassName}>
              Goal currency
            </Label>
            <CurrencyPicker
              id="savings-target-amount-currency"
              ariaLabel="Goal currency"
              variant="settings"
              currencyCodes={CURRENCIES}
              userCurrencyCodes={[
                defaultCurrency,
                ...accounts.map((account) => account.currency_code),
              ]}
              value={goalCurrency}
              onValueChange={(value) => {
                if (fundingMode === 'virtual') {
                  setCurrency(value)
                  setInitialSettledAmount('')
                  setInitialExecutedRate('')
                  setInitialFxFeeAmount('')
                }
                setValidationError(null)
              }}
              disabled={createGoal.isPending || fundingMode === 'existing'}
              triggerClassName={cn(
                workspaceAccountFormSelectTriggerClassName,
                'w-full min-w-0 gap-2 px-2.5 font-normal'
              )}
            />
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="savings-target-amount-amount" className={workspaceFormLabelClassName}>
              Target amount <span className="font-normal text-zinc-400">(optional)</span>
            </Label>
            <Input
              id="savings-target-amount-amount"
              aria-label="Target amount"
              inputMode="decimal"
              value={targetAmount}
              onChange={(event) => {
                setTargetAmount(event.target.value)
                setValidationError(null)
              }}
              placeholder="Open-ended"
              disabled={
                createGoal.isPending ||
                (fundingMode === 'existing' && selectedExistingAccount === null)
              }
              className={cn(workspaceAccountFormControlClassName, 'tabular-nums')}
            />
          </div>
        </div>
        {fundingMode === 'existing' && selectedExistingAccount ? (
          <p className="text-xs text-zinc-500">
            Target currency follows {selectedExistingAccount.name}: {goalCurrency}.
          </p>
        ) : null}
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <Label htmlFor="savings-target-date" className={workspaceFormLabelClassName}>
            Target date <span className="font-normal text-zinc-400">(optional)</span>
          </Label>
          <Input
            id="savings-target-date"
            type="date"
            value={targetDate}
            onChange={(event) => setTargetDate(event.target.value)}
            className={workspaceAccountFormControlClassName}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="savings-priority" className={workspaceFormLabelClassName}>
            Priority
          </Label>
          <Popover open={priorityMenuOpen} onOpenChange={setPriorityMenuOpen}>
            <PopoverTrigger asChild>
              <button
                type="button"
                id="savings-priority"
                aria-label="Priority"
                aria-expanded={priorityMenuOpen}
                className={cn(
                  'flex w-full items-center',
                  workspaceAccountFormSelectTriggerClassName
                )}
              >
                <span className="min-w-0 flex-1 truncate">
                  {PRIORITY_OPTIONS.find((option) => option.value === priority)?.label ??
                    'Priority'}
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
              {PRIORITY_OPTIONS.map((option) => (
                <VestrySelectionMenuOption
                  key={option.value}
                  label={option.label}
                  selected={option.value === priority}
                  onSelect={() => {
                    setPriority(option.value)
                    setPriorityMenuOpen(false)
                  }}
                />
              ))}
            </VestrySelectionMenuContent>
          </Popover>
        </div>
      </div>

      {accountsQuery.isError ? (
        <div
          className="flex items-center justify-between gap-3 text-[13px] text-red-600"
          role="alert"
        >
          <span>Accounts could not be loaded.</span>
          <Button type="button" variant="ghost" size="sm" onClick={() => accountsQuery.refetch()}>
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
    </WorkspaceFormDialog>
  )
}
