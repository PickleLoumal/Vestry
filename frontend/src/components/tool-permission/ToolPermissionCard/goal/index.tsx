import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import {
  AccountIdentityPicker,
  uniqueRealAssetAccounts,
} from '@/components/accounts/AccountIdentityPicker'
import { CurrencyAmountInput } from '@/components/common/CurrencyAmountInput'
import { MoneyParts } from '@/components/common/MoneyParts'
import { goalCurrencyFractionDigits, goalMoneyOptions } from '@/components/goals/goalFundsMoney'
import type { AccountOption, AccountsForTypeResponse } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import currencyCodes from '@/shared/currency-codes.json'
import { currencyAmountInputToWire } from '@/shared/currencyMoney'
import {
  PencilEdit02Icon,
} from '@hugeicons/core-free-icons'
import {
  ArrowRight01Icon,
} from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ProposalItemView } from '../../proposals/types'
import { ProposalDraftSelect, renderDraftInput } from '../shared/controls'
import { initialDraftValueForField } from '../shared/drafts'
import type { DraftValue, ProposalFieldConfig } from '../shared/types'
import {
  type GoalCardModel,
  type GoalFundsView,
  type GoalMetricView,
  type GoalSavingsView,
  buildGoalCardModel,
  formatGoalTargetValue,
  goalLabel,
  goalMetricCurrencyUnit,
  goalMetricCurrentText,
  goalMetricGapText,
  goalMetricName,
  goalMetricProgressPercent,
  goalMetricTargetText,
  goalMetricUnitLabel,
  goalOperatorSymbol,
  goalStatusTone,
} from './helpers'

const GOAL_CURRENCIES = currencyCodes as string[]

/** Thin hairline placeholder for absent values — same idiom as the budget plan table. */
const GoalEmptyValue = () => (
  <span aria-label="No value" className="inline-block h-px w-2 bg-zinc-300 align-middle" />
)

/** Restrained progress track (budget-bar weight: 3px, full rounding, zinc fill). */
const GoalProgressTrack = ({ fill, muted }: { fill: number; muted?: boolean }) => (
  <div className="h-[3px] w-full rounded-full bg-zinc-100" aria-hidden>
    <div
      className={cn('h-full rounded-full', muted ? 'bg-zinc-300' : 'bg-zinc-900/80')}
      style={{ width: `${fill}%` }}
    />
  </div>
)

/**
 * Statement-timeline node carried over to guardrail rows:
 * filled when the target is already met, outlined while pending, muted when off.
 */
const GoalMetricDot = ({ metric }: { metric: GoalMetricView }) => {
  const disabled = metric.enabled === false
  return (
    <span
      aria-hidden
      className={cn(
        'size-1.5 shrink-0 rounded-full border',
        disabled
          ? 'border-zinc-200 bg-zinc-100'
          : metric.passed === true
            ? 'border-zinc-900 bg-zinc-900'
            : 'border-zinc-300 bg-white'
      )}
    />
  )
}

const GoalMetricAmount = ({
  metric,
  value,
  className,
}: {
  metric: GoalMetricView
  value: number
  className?: string
}) => {
  const currency = goalMetricCurrencyUnit(metric)
  if (!currency) {
    const unit = goalMetricUnitLabel(metric)
    const formatted = formatGoalTargetValue(value)
    return (
      <span className={className}>
        {formatted}
        {unit === '%' ? '%' : unit ? ` ${unit}` : ''}
      </span>
    )
  }
  return (
    <MoneyParts
      amount={value}
      currency={currency}
      options={goalMoneyOptions(currency)}
      className={className}
      currencyClassName="text-[0.72em] font-normal text-zinc-400"
    />
  )
}

const goalMetricGapAmount = (metric: GoalMetricView): { amount: number; suffix: string } | null => {
  if (metric.currentValue === null || metric.targetValue === null || metric.passed === true) {
    return null
  }
  const operator = (metric.operator || 'gte').toLowerCase()
  if (operator === 'lte') {
    const amount = metric.currentValue - metric.targetValue
    return amount > 0 ? { amount, suffix: 'over' } : null
  }
  if (operator === 'eq') {
    const amount = Math.abs(metric.currentValue - metric.targetValue)
    return amount > 0 ? { amount, suffix: 'off' } : null
  }
  const amount = metric.targetValue - metric.currentValue
  return amount > 0 ? { amount, suffix: 'to go' } : null
}

/** Current ledger value with breach tone — rose is reserved for financial risk only. */
const GoalNowCell = ({ metric }: { metric: GoalMetricView }) => {
  if (metric.enabled === false) {
    return <span className="text-[11px] text-zinc-400">Off</span>
  }
  const currentText = goalMetricCurrentText(metric)
  if (!currentText) return <GoalEmptyValue />
  const currency = goalMetricCurrencyUnit(metric)
  return (
    <span
      className={cn('tabular-nums', metric.passed === false ? 'text-rose-600' : 'text-zinc-500')}
    >
      {currency && metric.currentValue !== null ? (
        <GoalMetricAmount metric={metric} value={metric.currentValue} />
      ) : (
        currentText
      )}
    </span>
  )
}

const GoalGapCell = ({ metric }: { metric: GoalMetricView }) => {
  if (metric.enabled === false) return <GoalEmptyValue />
  const gapText = goalMetricGapText(metric)
  if (!gapText) return <GoalEmptyValue />
  const gapAmount = goalMetricCurrencyUnit(metric) ? goalMetricGapAmount(metric) : null
  return (
    <span
      className={cn('tabular-nums', metric.passed === false ? 'text-rose-600' : 'text-zinc-500')}
    >
      {gapAmount ? (
        <>
          <GoalMetricAmount metric={metric} value={gapAmount.amount} /> {gapAmount.suffix}
        </>
      ) : (
        gapText
      )}
    </span>
  )
}

/**
 * Guardrails as a thin allocation-style table (mirrors the budget plan columns):
 * Guardrail | Now | Gap | Target. Form carries hierarchy; colour stays grayscale.
 */
const GoalGuardrailTable = ({ guardrails }: { guardrails: GoalMetricView[] }) => (
  <table className="w-full table-fixed border-collapse text-[12px]">
    <colgroup>
      <col className="w-auto" />
      <col className="w-[5.5rem]" />
      <col className="w-[6.5rem]" />
      <col className="w-[6rem]" />
    </colgroup>
    <thead>
      <tr className="border-b border-zinc-100 text-[11px] font-normal text-zinc-400">
        <th scope="col" className="py-1.5 pr-3 text-left align-middle font-normal">
          Guardrail
        </th>
        <th scope="col" className="px-3 py-1.5 text-right align-middle font-normal">
          Now
        </th>
        <th scope="col" className="px-3 py-1.5 text-right align-middle font-normal">
          Gap
        </th>
        <th scope="col" className="py-1.5 pl-3 text-right align-middle font-normal">
          Target
        </th>
      </tr>
    </thead>
    <tbody className="divide-y divide-zinc-100">
      {guardrails.map((metric, index) => {
        const disabled = metric.enabled === false
        return (
          <tr key={`${metric.metricId}-${metric.targetValue}-${index}`}>
            <td className="py-2 pr-3 align-middle">
              <span className="flex min-w-0 items-center gap-2">
                <GoalMetricDot metric={metric} />
                <span className={cn('truncate', disabled ? 'text-zinc-400' : 'text-zinc-900')}>
                  {goalMetricName(metric)}
                </span>
              </span>
            </td>
            <td className="px-3 py-2 text-right align-middle">
              <GoalNowCell metric={metric} />
            </td>
            <td className="px-3 py-2 text-right align-middle">
              <GoalGapCell metric={metric} />
            </td>
            <td
              className={cn(
                'py-2 pl-3 text-right align-middle tabular-nums',
                disabled ? 'text-zinc-300' : 'text-zinc-900'
              )}
            >
              {goalMetricCurrencyUnit(metric) && metric.targetValue !== null ? (
                <span className="inline-flex items-baseline gap-1">
                  <span>{goalOperatorSymbol(metric.operator)}</span>
                  <GoalMetricAmount metric={metric} value={metric.targetValue} />
                </span>
              ) : (
                goalMetricTargetText(metric)
              )}
            </td>
          </tr>
        )
      })}
    </tbody>
  </table>
)

/** "Now {value} · {gap}" caption under the primary track — statement-annotation voice. */
const GoalCurrentNote = ({ metric }: { metric: GoalMetricView }) => {
  const currentText = goalMetricCurrentText(metric)
  if (!currentText) return null
  const breached = metric.passed === false
  const gapText = goalMetricGapText(metric)
  const currency = goalMetricCurrencyUnit(metric)
  const gapAmount = currency ? goalMetricGapAmount(metric) : null
  return (
    <span className="text-[11px] tabular-nums text-zinc-400">
      Now{' '}
      <span className={cn('font-medium', breached ? 'text-rose-600' : 'text-zinc-600')}>
        {currency && metric.currentValue !== null ? (
          <GoalMetricAmount metric={metric} value={metric.currentValue} />
        ) : (
          currentText
        )}
      </span>
      {gapText ? (
        <span className="text-zinc-400">
          {' '}
          {'\u00b7'}{' '}
          {gapAmount ? (
            <>
              <GoalMetricAmount metric={metric} value={gapAmount.amount} /> {gapAmount.suffix}
            </>
          ) : (
            gapText
          )}
        </span>
      ) : null}
    </span>
  )
}

/** Footer detail row — installment language: label left, value right, hairline rules. */
const GoalDetailRow = ({
  label,
  value,
  caption,
  captionTone,
}: {
  label: string
  value: string
  caption?: string | null
  captionTone?: 'default' | 'overdue'
}) => (
  <div className="flex items-baseline justify-between gap-4 py-3">
    <span className="shrink-0 text-[13px] text-zinc-500">{label}</span>
    <span className="flex min-w-0 items-baseline gap-2 text-right">
      <span className="min-w-0 truncate text-[13px] font-medium tabular-nums text-zinc-900">
        {value}
      </span>
      {caption ? (
        <span
          className={cn(
            'shrink-0 text-[11px]',
            captionTone === 'overdue' ? 'text-rose-600' : 'text-zinc-400'
          )}
        >
          {caption}
        </span>
      ) : null}
    </span>
  </div>
)

const accountById = (
  accountsData: AccountsForTypeResponse | undefined,
  accountId: string | null
): AccountOption | null => {
  if (!accountId) return null
  return (
    accountsData?.source_accounts.find((account) => account.id === accountId) ??
    accountsData?.destination_accounts.find((account) => account.id === accountId) ??
    null
  )
}

const goalAccountOptions = (
  accountsData: AccountsForTypeResponse | undefined,
  excludedAccountIds: Iterable<string> = []
): AccountOption[] =>
  uniqueRealAssetAccounts(
    [accountsData?.source_accounts, accountsData?.destination_accounts],
    excludedAccountIds
  )

type GoalFundsDraftCurrencies = {
  sourceCurrency: string | null
  destinationCurrency: string | null
}

const goalFundsDraftCurrencies = (
  funds: GoalFundsView,
  draftValues: Record<string, DraftValue>,
  accountsData: AccountsForTypeResponse | undefined
): GoalFundsDraftCurrencies => {
  const sourceAccountId = Object.hasOwn(draftValues, 'source_account_id')
    ? String(draftValues.source_account_id ?? '').trim() || null
    : funds.sourceAccountId
  const destinationAccountId = Object.hasOwn(draftValues, 'destination_account_id')
    ? String(draftValues.destination_account_id ?? '').trim() || null
    : funds.destinationAccountId
  const sourceAccount = accountById(accountsData, sourceAccountId)
  const destinationAccount = accountById(accountsData, destinationAccountId)
  return {
    sourceCurrency:
      sourceAccount?.currency_code ??
      (sourceAccountId === funds.sourceAccountId ? funds.sourceCurrency : null),
    destinationCurrency:
      destinationAccount?.currency_code ??
      (destinationAccountId === funds.destinationAccountId ? funds.destinationCurrency : null),
  }
}

const normalizedDraftMoneyInput = (raw: string, currency: string): string =>
  currencyAmountInputToWire(raw, currency) ?? raw

const goalFundsDraftValidation = (
  funds: GoalFundsView,
  draftValues: Record<string, DraftValue>,
  accountsData: AccountsForTypeResponse | undefined
): string | null => {
  const { sourceCurrency, destinationCurrency } = goalFundsDraftCurrencies(
    funds,
    draftValues,
    accountsData
  )
  if (!sourceCurrency || !destinationCurrency) return 'Choose an account with a known currency.'

  const amountRaw = String(draftValues.amount ?? '').trim()
  const amountWire = currencyAmountInputToWire(amountRaw, sourceCurrency)
  if (amountWire === null || Number(amountWire) <= 0) {
    return `Amount must be positive and use at most ${goalCurrencyFractionDigits(sourceCurrency)} decimal places for ${sourceCurrency}.`
  }

  const crossCurrency = sourceCurrency !== destinationCurrency
  if (crossCurrency) {
    const settledRaw = String(draftValues.settled_amount ?? '').trim()
    const settledWire = currencyAmountInputToWire(settledRaw, destinationCurrency)
    if (settledWire === null || Number(settledWire) <= 0) {
      return `Settled amount must be positive and use at most ${goalCurrencyFractionDigits(destinationCurrency)} decimal places for ${destinationCurrency}.`
    }
    const rate = Number(
      String(draftValues.executed_fx_rate ?? '')
        .replaceAll(',', '')
        .trim()
    )
    if (!Number.isFinite(rate) || rate <= 0) return 'Executed FX rate must be positive.'
  }

  const feeRaw = String(draftValues.fx_fee_amount ?? '').trim()
  if (feeRaw) {
    const feeWire = currencyAmountInputToWire(feeRaw, sourceCurrency)
    if (feeWire === null || Number(feeWire) < 0) {
      return `FX fee must use at most ${goalCurrencyFractionDigits(sourceCurrency)} decimal places for ${sourceCurrency}.`
    }
  }
  return null
}

const parseDraftObject = (value: DraftValue): Record<string, unknown> => {
  if (typeof value !== 'string' || !value.trim()) return {}
  try {
    const parsed: unknown = JSON.parse(value)
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : {}
  } catch {
    return {}
  }
}

const stringifyDraftObject = (value: Record<string, unknown>): string =>
  JSON.stringify(value, null, 2)

const updateDraftObject = (
  value: Record<string, unknown>,
  key: string,
  next: unknown
): Record<string, unknown> => {
  const updated = { ...value }
  if (next === undefined || next === '') delete updated[key]
  else updated[key] = next
  return updated
}

const clearDraftFxQuote = (value: Record<string, unknown>): Record<string, unknown> => {
  const updated = { ...value }
  delete updated.settled_amount
  delete updated.executed_fx_rate
  delete updated.fx_fee_amount
  delete updated.fx_fee_currency
  return updated
}

const draftMoneyNumber = (raw: string, currency: string): number | undefined => {
  if (!raw.trim()) return undefined
  const wire = currencyAmountInputToWire(raw, currency)
  if (wire === null) return undefined
  const parsed = Number(wire)
  return Number.isFinite(parsed) ? parsed : undefined
}

function SavingsTargetDraftEditor({
  value,
  savings,
  onChange,
  disabled,
}: {
  value: DraftValue
  savings: GoalSavingsView
  onChange: (next: DraftValue) => void
  disabled: boolean
}) {
  const patch = parseDraftObject(value)
  const savingsPatch =
    patch.savings && typeof patch.savings === 'object' && !Array.isArray(patch.savings)
      ? (patch.savings as Record<string, unknown>)
      : {}
  const currency = savings.currency ?? 'HKD'
  const target = savingsPatch.target_amount
  return (
    <div className="space-y-2 sm:col-span-2">
      <CurrencyAmountInput
        id="goal-proposal-target"
        currency={currency}
        currencyOptions={GOAL_CURRENCIES}
        amount={typeof target === 'number' || typeof target === 'string' ? String(target) : ''}
        onCurrencyChange={() => {}}
        onAmountChange={(raw) => {
          const nextTarget = raw.trim() ? draftMoneyNumber(raw, currency) : null
          const nextSavings = updateDraftObject(savingsPatch, 'target_amount', nextTarget)
          onChange(stringifyDraftObject({ ...patch, savings: nextSavings }))
        }}
        amountAriaLabel="Savings target amount"
        amountPlaceholder="Open-ended"
        currencyDisabled
        disabled={disabled}
        className="h-14 rounded-2xl shadow-none"
        amountInputClassName="text-[24px] sm:text-[24px]"
        currencyLabelClassName="text-[17px] sm:text-[17px]"
      />
      <p className="text-[11px] text-zinc-400">The Goal account remains fixed in {currency}.</p>
    </div>
  )
}

function GoalSavingsDraftEditor({
  value,
  onChange,
  disabled,
  accountsData,
}: {
  value: DraftValue
  onChange: (next: DraftValue) => void
  disabled: boolean
  accountsData: AccountsForTypeResponse | undefined
}) {
  const savings = parseDraftObject(value)
  const accounts = goalAccountOptions(accountsData)
  const fundingMode = String(savings.funding_mode ?? 'virtual')
  const existingAccountId = String(savings.existing_account_id ?? '')
  const existingAccount = accounts.find((account) => account.id === existingAccountId) ?? null
  const currency =
    fundingMode === 'existing'
      ? (existingAccount?.currency_code ?? 'HKD')
      : String(savings.currency ?? 'HKD').toUpperCase()
  const initial =
    savings.initial_contribution &&
    typeof savings.initial_contribution === 'object' &&
    !Array.isArray(savings.initial_contribution)
      ? (savings.initial_contribution as Record<string, unknown>)
      : {}
  const sourceAccountId = String(initial.source_account_id ?? '')
  const sourceAccount = accounts.find((account) => account.id === sourceAccountId) ?? null
  const sourceCurrency = sourceAccount?.currency_code ?? currency
  const crossCurrency = sourceAccount !== null && sourceCurrency !== currency
  const setSavings = (key: string, next: unknown) =>
    onChange(stringifyDraftObject(updateDraftObject(savings, key, next)))
  const setInitial = (key: string, next: unknown) => {
    const nextInitial = updateDraftObject(initial, key, next)
    setSavings(
      'initial_contribution',
      Object.keys(nextInitial).length > 0 ? nextInitial : undefined
    )
  }

  return (
    <div className="space-y-4 rounded-xl bg-zinc-50/70 p-4 ring-1 ring-zinc-200/70 sm:col-span-2">
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <span className="text-[12px] text-zinc-500">Funding mode</span>
          <ProposalDraftSelect
            value={fundingMode}
            onChange={(next) => {
              const base = updateDraftObject(savings, 'funding_mode', next)
              if (next === 'existing') {
                delete base.currency
                delete base.initial_contribution
              } else {
                delete base.existing_account_id
                base.currency = currency
              }
              onChange(stringifyDraftObject(base))
            }}
            disabled={disabled}
            allowEmpty={false}
            options={[
              { value: 'virtual', label: 'Goal account' },
              { value: 'existing', label: 'Existing account' },
            ]}
          />
        </div>
        {fundingMode === 'existing' ? (
          <div className="space-y-2">
            <span className="text-[12px] text-zinc-500">Dedicated account</span>
            <AccountIdentityPicker
              id="goal-proposal-existing-account"
              label="Dedicated account"
              value={existingAccountId}
              accounts={accounts}
              onValueChange={(next) => setSavings('existing_account_id', next)}
              disabled={disabled}
            />
          </div>
        ) : null}
      </div>

      <div className="space-y-2">
        <span className="text-[12px] text-zinc-500">Goal currency and target</span>
        <CurrencyAmountInput
          id="goal-proposal-savings-target"
          currency={currency}
          currencyOptions={GOAL_CURRENCIES}
          amount={savings.target_amount == null ? '' : String(savings.target_amount)}
          onCurrencyChange={(next) => {
            const updated = updateDraftObject(savings, 'currency', next)
            if (Object.keys(initial).length > 0) {
              updated.initial_contribution = clearDraftFxQuote(initial)
            }
            onChange(stringifyDraftObject(updated))
          }}
          onAmountChange={(raw) => setSavings('target_amount', draftMoneyNumber(raw, currency))}
          amountAriaLabel="Savings target amount"
          amountPlaceholder="Open-ended"
          currencyDisabled={fundingMode === 'existing'}
          disabled={disabled || (fundingMode === 'existing' && existingAccount === null)}
          className="h-14 rounded-2xl shadow-none"
          amountInputClassName="text-[24px] sm:text-[24px]"
          currencyLabelClassName="text-[17px] sm:text-[17px]"
        />
      </div>

      {fundingMode === 'virtual' ? (
        <div className="space-y-3 border-t border-zinc-200/70 pt-4">
          <span className="text-[12px] font-medium text-zinc-700">Initial transfer (optional)</span>
          <AccountIdentityPicker
            id="goal-proposal-source-account"
            label="Initial transfer source"
            value={sourceAccountId}
            accounts={accounts}
            onValueChange={(next) => {
              const updated = clearDraftFxQuote(
                updateDraftObject(initial, 'source_account_id', next)
              )
              setSavings('initial_contribution', updated)
            }}
            disabled={disabled}
          />
          <CurrencyAmountInput
            id="goal-proposal-initial-amount"
            currency={sourceCurrency}
            currencyOptions={GOAL_CURRENCIES}
            amount={initial.amount == null ? '' : String(initial.amount)}
            onCurrencyChange={() => {}}
            onAmountChange={(raw) => {
              const updated = clearDraftFxQuote(
                updateDraftObject(initial, 'amount', draftMoneyNumber(raw, sourceCurrency))
              )
              setSavings('initial_contribution', updated)
            }}
            amountAriaLabel="Initial contribution amount"
            amountPlaceholder="Optional"
            currencyDisabled
            disabled={disabled}
            className="h-12 rounded-xl shadow-none"
            amountInputClassName="text-[20px] sm:text-[20px]"
            currencyLabelClassName="text-[15px] sm:text-[15px]"
          />
          {crossCurrency ? (
            <div className="grid gap-3 sm:grid-cols-2">
              <CurrencyAmountInput
                id="goal-proposal-initial-settled"
                currency={currency}
                currencyOptions={GOAL_CURRENCIES}
                amount={initial.settled_amount == null ? '' : String(initial.settled_amount)}
                onCurrencyChange={() => {}}
                onAmountChange={(raw) =>
                  setInitial('settled_amount', draftMoneyNumber(raw, currency))
                }
                amountAriaLabel="Initial settled amount"
                amountPlaceholder="Received"
                currencyDisabled
                disabled={disabled}
                className="h-12 rounded-xl shadow-none"
                amountInputClassName="text-[20px] sm:text-[20px]"
                currencyLabelClassName="text-[15px] sm:text-[15px]"
              />
              <input
                aria-label="Initial executed FX rate"
                inputMode="decimal"
                value={initial.executed_fx_rate == null ? '' : String(initial.executed_fx_rate)}
                onChange={(event) => {
                  const parsed = Number(event.target.value)
                  setInitial('executed_fx_rate', Number.isFinite(parsed) ? parsed : undefined)
                }}
                disabled={disabled}
                placeholder="Executed rate"
                className="h-12 rounded-xl border border-zinc-200 bg-white px-3 text-[13px] tabular-nums outline-none focus:border-zinc-400 focus:ring-2 focus:ring-zinc-200"
              />
              <CurrencyAmountInput
                id="goal-proposal-initial-fee"
                currency={sourceCurrency}
                currencyOptions={GOAL_CURRENCIES}
                amount={initial.fx_fee_amount == null ? '' : String(initial.fx_fee_amount)}
                onCurrencyChange={() => {}}
                onAmountChange={(raw) => {
                  const fee = draftMoneyNumber(raw, sourceCurrency)
                  const nextInitial = updateDraftObject(initial, 'fx_fee_amount', fee)
                  const withCurrency = updateDraftObject(
                    nextInitial,
                    'fx_fee_currency',
                    fee === undefined ? undefined : sourceCurrency
                  )
                  setSavings('initial_contribution', withCurrency)
                }}
                amountAriaLabel="Initial FX fee"
                amountPlaceholder="Optional fee"
                currencyDisabled
                disabled={disabled}
                className="h-12 rounded-xl shadow-none sm:col-span-2"
                amountInputClassName="text-[20px] sm:text-[20px]"
                currencyLabelClassName="text-[15px] sm:text-[15px]"
              />
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

const renderGoalDraftInput = (
  field: ProposalFieldConfig,
  value: DraftValue,
  onChange: (next: DraftValue) => void,
  disabled: boolean,
  accountsData: AccountsForTypeResponse | undefined,
  model: GoalCardModel,
  setDraftValues: React.Dispatch<React.SetStateAction<Record<string, DraftValue>>>,
  draftValues: Record<string, DraftValue>
) => {
  if (field.key === 'savings') {
    return (
      <GoalSavingsDraftEditor
        value={value}
        onChange={onChange}
        disabled={disabled}
        accountsData={accountsData}
      />
    )
  }
  if (field.key === 'patch' && model.savings) {
    return (
      <SavingsTargetDraftEditor
        value={value}
        savings={model.savings}
        onChange={onChange}
        disabled={disabled}
      />
    )
  }
  if (field.key === 'status' && model.savings && !model.isUpdate) {
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={onChange}
        disabled={disabled}
        allowEmpty={false}
        options={(field.options ?? [])
          .filter((option) => option !== 'archived')
          .map((option) => ({ value: option, label: goalLabel(option) }))}
      />
    )
  }
  if (field.key === 'source_account_id' || field.key === 'destination_account_id') {
    const fixedGoalAccountIds = [
      model.funds?.direction === 'contribute' ? model.funds.destinationAccountId : null,
      model.funds?.direction === 'release' ? model.funds.sourceAccountId : null,
    ].filter((value): value is string => Boolean(value))
    return (
      <AccountIdentityPicker
        id={`goal-proposal-${field.key}`}
        label={field.label}
        value={String(value ?? '')}
        onValueChange={(next) => {
          if (!model.funds) {
            onChange(next)
            return
          }
          setDraftValues((current) => ({
            ...current,
            [field.key]: next,
            settled_amount: '',
            executed_fx_rate: '',
            fx_fee_amount: '',
          }))
        }}
        disabled={disabled}
        accounts={goalAccountOptions(accountsData, fixedGoalAccountIds)}
      />
    )
  }
  if (
    model.funds &&
    (field.key === 'amount' || field.key === 'settled_amount' || field.key === 'fx_fee_amount')
  ) {
    const { sourceCurrency, destinationCurrency } = goalFundsDraftCurrencies(
      model.funds,
      draftValues,
      accountsData
    )
    const currency = field.key === 'settled_amount' ? destinationCurrency : sourceCurrency
    if (!currency) {
      return <p className="text-[12px] text-red-600">Account currency unavailable.</p>
    }
    const raw = String(value ?? '')
    const invalid = raw.trim() !== '' && currencyAmountInputToWire(raw, currency) === null
    return (
      <div className="space-y-1.5">
        <CurrencyAmountInput
          id={`goal-proposal-${field.key}`}
          currency={currency}
          currencyOptions={GOAL_CURRENCIES}
          amount={raw}
          onCurrencyChange={() => {}}
          onAmountChange={(next) => {
            const normalized = normalizedDraftMoneyInput(next, currency)
            if (field.key === 'amount') {
              setDraftValues((current) => ({
                ...current,
                amount: normalized,
                settled_amount: '',
                executed_fx_rate: '',
                fx_fee_amount: '',
              }))
            } else {
              onChange(normalized)
            }
          }}
          amountAriaLabel={field.label}
          amountAriaInvalid={invalid}
          amountPlaceholder={field.key === 'fx_fee_amount' ? 'Optional' : undefined}
          currencyDisabled
          disabled={disabled}
          className="h-14 rounded-2xl shadow-none"
          amountInputClassName="text-[24px] sm:text-[24px]"
          currencyLabelClassName="text-[17px] sm:text-[17px]"
        />
        {field.key === 'fx_fee_amount' ? (
          <p className="text-[11px] text-zinc-400">Fixed to the debit account · {currency}</p>
        ) : null}
      </div>
    )
  }
  return renderDraftInput(field, value, onChange, disabled)
}

const GoalAccount = ({
  account,
  fallback,
}: {
  account: AccountOption | null
  fallback?: string | null
}) => {
  const name = fallback?.trim() || account?.name.trim() || ''
  if (!name) return <span className="text-[12px] text-zinc-400">Account unavailable</span>
  return (
    <AccountCardPill
      variant="account"
      accountName={name}
      cardLast4={account?.card_last4}
      network={account?.card_network}
      size="sm"
      className="max-w-full font-normal"
    />
  )
}

const GoalMoney = ({
  amount,
  currency,
  className,
}: {
  amount: number | null
  currency: string | null
  className?: string
}) => {
  if (amount === null || !currency) return <GoalEmptyValue />
  return (
    <MoneyParts
      amount={amount}
      currency={currency}
      options={goalMoneyOptions(currency)}
      className={className}
    />
  )
}

const GoalFlowArrow = () => (
  <>
    <span className="sr-only">to</span>
    <HugeiconsIcon
      icon={ArrowRight01Icon}
      size={12}
      strokeWidth={1.6}
      className="shrink-0 text-zinc-300"
      aria-hidden
    />
  </>
)

const GoalFundingAccountRow = ({
  savings,
  account,
}: {
  savings: GoalSavingsView
  account: AccountOption | null
}) => (
  <div className="flex min-w-0 items-center justify-between gap-4 py-3">
    <span className="shrink-0 text-[13px] text-zinc-500">Funding account</span>
    {savings.fundingMode === 'existing' ? (
      <GoalAccount account={account} fallback={savings.fundingAccountDisplay} />
    ) : (
      <span className="min-w-0 text-right text-[13px] text-zinc-900">
        {savings.fundingAccountDisplay ?? 'Virtual Goal account'}
        {savings.currency ? <span className="ml-1.5 text-zinc-400">{savings.currency}</span> : null}
      </span>
    )}
  </div>
)

const GoalSavingsFunding = ({
  savings,
  accountsData,
}: {
  savings: GoalSavingsView
  accountsData: AccountsForTypeResponse | undefined
}) => {
  const fundingAccount = accountById(accountsData, savings.existingAccountId)
  const targetCurrency = savings.currency ?? fundingAccount?.currency_code ?? null
  const initial = savings.initialContribution
  const sourceAccount = accountById(accountsData, initial?.sourceAccountId ?? null)
  const sourceCurrency = initial?.sourceCurrency ?? sourceAccount?.currency_code ?? null
  const destinationCurrency = initial?.destinationCurrency ?? targetCurrency
  const hasSettlement =
    initial?.settledAmount !== null &&
    initial?.settledAmount !== undefined &&
    Boolean(destinationCurrency)

  return (
    <div className="flex flex-col border-t border-zinc-100 pt-4">
      <div className="flex items-baseline justify-between gap-4 pb-2">
        <span className="text-[13px] font-medium text-zinc-900">Savings funding</span>
        <span className="text-[11px] text-zinc-400">
          {savings.fundingMode === 'existing'
            ? 'Existing account'
            : savings.fundingMode === 'virtual'
              ? 'Virtual account'
              : 'Target update'}
        </span>
      </div>

      <div className="divide-y divide-zinc-100">
        {savings.fundingMode ? (
          <GoalFundingAccountRow savings={savings} account={fundingAccount} />
        ) : null}
        <div className="flex items-baseline justify-between gap-4 py-3">
          <span className="shrink-0 text-[13px] text-zinc-500">Target</span>
          {savings.targetAmount === null ? (
            <span className="text-[13px] text-zinc-500">Open-ended</span>
          ) : (
            <GoalMoney
              amount={savings.targetAmount}
              currency={targetCurrency}
              className="text-[15px] font-medium text-zinc-900"
            />
          )}
        </div>
      </div>

      {initial ? (
        <div className="mt-1 flex flex-col border-t border-zinc-100 pt-4">
          <div className="flex items-center justify-between gap-4">
            <span className="text-[13px] font-medium text-zinc-900">Initial contribution</span>
            <GoalAccount account={sourceAccount} fallback={initial.sourceAccountDisplay} />
          </div>
          <div className="mt-3 flex min-w-0 items-baseline justify-end gap-2 text-right">
            <GoalMoney
              amount={initial.amount}
              currency={sourceCurrency}
              className="text-lg font-semibold tracking-tight text-zinc-900"
            />
            {hasSettlement ? (
              <>
                <GoalFlowArrow />
                <GoalMoney
                  amount={initial.settledAmount}
                  currency={destinationCurrency}
                  className="text-lg font-semibold tracking-tight text-zinc-900"
                />
              </>
            ) : null}
          </div>
          {initial.executedFxRate !== null || initial.fxFeeAmount !== null ? (
            <div className="mt-2 flex flex-wrap justify-end gap-x-3 gap-y-1 text-[11px] text-zinc-400">
              {initial.executedFxRate !== null ? (
                <span className="tabular-nums">FX rate {initial.executedFxRate}</span>
              ) : null}
              {initial.fxFeeAmount !== null ? (
                <span>
                  Fee{' '}
                  <GoalMoney
                    amount={initial.fxFeeAmount}
                    currency={initial.fxFeeCurrency ?? sourceCurrency}
                  />
                </span>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

const GoalFundsTransfer = ({
  funds,
  accountsData,
}: {
  funds: GoalFundsView
  accountsData: AccountsForTypeResponse | undefined
}) => {
  const sourceAccount = accountById(accountsData, funds.sourceAccountId)
  const destinationAccount = accountById(accountsData, funds.destinationAccountId)
  const sourceCurrency = funds.sourceCurrency ?? sourceAccount?.currency_code ?? null
  const destinationCurrency = funds.destinationCurrency ?? destinationAccount?.currency_code ?? null
  const crossCurrency =
    funds.settledAmount !== null &&
    sourceCurrency !== null &&
    destinationCurrency !== null &&
    sourceCurrency !== destinationCurrency

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1.5 pr-9">
        <span className="text-[11px] font-medium text-zinc-400">
          {funds.direction === 'contribute' ? 'Goal contribution' : 'Goal release'}
        </span>
        <h3 className="text-balance text-xl font-semibold leading-tight tracking-tight text-zinc-900">
          {funds.goalDisplay ?? 'Savings Goal'}
        </h3>
      </div>

      <div className="flex flex-col border-t border-zinc-100 pt-4">
        <div className="flex flex-wrap items-center gap-2">
          {funds.direction === 'contribute' ? (
            <>
              <GoalAccount account={sourceAccount} fallback={funds.sourceAccountDisplay} />
              <GoalFlowArrow />
              <span className="text-[12px] text-zinc-600">
                {funds.destinationAccountDisplay ?? 'Goal account'}
              </span>
            </>
          ) : (
            <>
              <span className="text-[12px] text-zinc-600">
                {funds.sourceAccountDisplay ?? 'Goal account'}
              </span>
              <GoalFlowArrow />
              <GoalAccount
                account={destinationAccount}
                fallback={funds.destinationAccountDisplay}
              />
            </>
          )}
        </div>

        <div className="mt-4 flex flex-wrap items-end justify-between gap-4">
          <span className="text-[13px] text-zinc-500">Amount</span>
          <div className="flex items-baseline gap-2 text-right">
            <GoalMoney
              amount={funds.amount}
              currency={sourceCurrency}
              className="text-2xl font-semibold tracking-tight text-zinc-900"
            />
            {crossCurrency ? (
              <>
                <GoalFlowArrow />
                <GoalMoney
                  amount={funds.settledAmount}
                  currency={destinationCurrency}
                  className="text-lg font-medium tracking-tight text-zinc-700"
                />
              </>
            ) : null}
          </div>
        </div>

        {funds.executedFxRate !== null || funds.fxFeeAmount !== null ? (
          <div className="mt-3 flex flex-wrap justify-end gap-x-3 gap-y-1 text-[11px] text-zinc-400">
            {funds.executedFxRate !== null ? (
              <span className="tabular-nums">FX rate {funds.executedFxRate}</span>
            ) : null}
            {funds.fxFeeAmount !== null ? (
              <span>
                Fee{' '}
                <GoalMoney
                  amount={funds.fxFeeAmount}
                  currency={funds.fxFeeCurrency ?? sourceCurrency}
                />
              </span>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  )
}

export const renderGoalCard = (
  item: ProposalItemView,
  isEditing: boolean,
  editableFields: readonly ProposalFieldConfig[],
  draftValues: Record<string, DraftValue>,
  setDraftValues: React.Dispatch<React.SetStateAction<Record<string, DraftValue>>>,
  startEdit: (item: ProposalItemView) => void,
  cancelEdit: () => void,
  saveEdit: (item: ProposalItemView) => Promise<void>,
  savingEdit: boolean,
  canEdit: boolean,
  accountsData?: AccountsForTypeResponse
) => {
  const model = buildGoalCardModel(item)
  const editable = editableFields.length > 0
  const primary = model.primaryMetric
  const fundsValidation =
    isEditing && model.funds
      ? goalFundsDraftValidation(model.funds, draftValues, accountsData)
      : null

  if (isEditing) {
    return (
      <div className="flex flex-col gap-6 pt-1">
        <div className="flex flex-col gap-1.5">
          <span className="text-[11px] font-medium text-zinc-400">
            {model.funds
              ? model.funds.direction === 'contribute'
                ? 'Edit Goal contribution'
                : 'Edit Goal release'
              : model.isUpdate
                ? 'Edit goal update'
                : 'Edit goal'}
          </span>
          <h3 className="text-xl font-semibold tracking-tight text-zinc-900">{model.title}</h3>
        </div>

        <div className="grid grid-cols-1 gap-x-8 gap-y-5 sm:grid-cols-2">
          {editableFields.map((field) => {
            const wide = field.kind === 'json'
            const draftValue = draftValues[field.key] ?? initialDraftValueForField(item, field)
            const fieldLabel =
              field.key === 'savings'
                ? 'Savings funding'
                : field.key === 'patch' && model.savings
                  ? 'Savings target'
                  : field.label
            return (
              <div key={field.key} className={cn('flex flex-col gap-2', wide && 'sm:col-span-2')}>
                <span className="text-[13px] font-medium text-zinc-700">{fieldLabel}</span>
                {renderGoalDraftInput(
                  field,
                  draftValue,
                  (next) => setDraftValues((current) => ({ ...current, [field.key]: next })),
                  savingEdit,
                  accountsData,
                  model,
                  setDraftValues,
                  draftValues
                )}
              </div>
            )
          })}
        </div>

        {fundsValidation ? (
          <p role="alert" className="text-[12px] leading-5 text-red-600">
            {fundsValidation}
          </p>
        ) : null}

        <div className="mt-1 flex flex-wrap items-center justify-end gap-1.5 border-t border-zinc-100 pt-5">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 gap-1.5 px-1.5 text-[12px] font-normal text-zinc-500 hover:text-zinc-800"
            disabled={savingEdit}
            onClick={cancelEdit}
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="default"
            size="sm"
            className="h-7 gap-1 rounded-md px-2.5 text-[12px] font-medium"
            disabled={savingEdit || Boolean(fundsValidation)}
            aria-busy={savingEdit}
            onClick={() => void saveEdit(item)}
          >
            {savingEdit ? 'Saving\u2026' : 'Save changes'}
          </Button>
        </div>
      </div>
    )
  }

  if (model.funds) {
    return (
      <div className="relative pt-1">
        <GoalFundsTransfer funds={model.funds} accountsData={accountsData} />
        {item.status === 'pending' && canEdit && editable ? (
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            className="absolute right-0 top-0 size-7 rounded-md text-muted-foreground hover:text-foreground"
            aria-label="Edit Goal funds transfer"
            onClick={() => startEdit(item)}
          >
            <HugeiconsIcon icon={PencilEdit02Icon} size={13} strokeWidth={1.7} aria-hidden />
          </Button>
        ) : null}
      </div>
    )
  }

  const primaryProgress = primary ? goalMetricProgressPercent(primary) : null
  const primaryUnit = primary ? goalMetricUnitLabel(primary) : null
  const metaParts = [
    model.priority ? `${goalLabel(model.priority)} priority` : null,
    model.scopeText,
  ].filter((part): part is string => Boolean(part))

  return (
    <div className="flex flex-col gap-6 pt-1">
      {/* Hero — overline, title, quiet meta line (statement voice: one chip, dotted text) */}
      <div className="flex items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-2">
          {model.isUpdate ? (
            <span className="text-[11px] font-medium text-zinc-400">
              Updating goal{model.goalId ? ` \u00b7 ${model.goalId}` : ''}
            </span>
          ) : null}
          <h3 className="text-balance text-xl font-semibold leading-tight tracking-tight text-zinc-900">
            {model.title}
          </h3>
          {model.status || metaParts.length > 0 ? (
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              {model.status ? (
                <span
                  className={cn(
                    'rounded border px-1.5 py-0.5 text-[12px] font-normal leading-none',
                    goalStatusTone(model.status)
                  )}
                >
                  {goalLabel(model.status)}
                </span>
              ) : null}
              {metaParts.length > 0 ? (
                <span className="text-[12px] text-zinc-500">{metaParts.join(' \u00b7 ')}</span>
              ) : null}
            </div>
          ) : null}
        </div>
        {item.status === 'pending' && canEdit && editable ? (
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            className="size-6 shrink-0 rounded-md text-muted-foreground hover:text-foreground [&_svg]:size-3"
            aria-label="Edit goal"
            onClick={() => startEdit(item)}
          >
            <HugeiconsIcon icon={PencilEdit02Icon} size={13} strokeWidth={1.7} aria-hidden />
          </Button>
        ) : null}
      </div>

      {model.savings ? (
        <GoalSavingsFunding savings={model.savings} accountsData={accountsData} />
      ) : null}

      {/* Primary target — budget-plan hero number: light operator, bold value, small unit */}
      {primary ? (
        <div className="flex flex-col gap-3 border-t border-zinc-100 pt-5">
          <div className="flex items-end justify-between gap-4">
            <div className="min-w-0">
              <p className="text-[10px] font-medium text-zinc-400">Primary target</p>
              <p className="mt-1 truncate text-[15px] font-medium leading-snug text-zinc-900">
                {goalMetricName(primary)}
              </p>
            </div>
            <div className="flex shrink-0 items-baseline gap-1.5 tabular-nums">
              <span className="text-lg font-normal leading-none text-zinc-300">
                {goalOperatorSymbol(primary.operator)}
              </span>
              {goalMetricCurrencyUnit(primary) && primary.targetValue !== null ? (
                <GoalMetricAmount
                  metric={primary}
                  value={primary.targetValue}
                  className="text-2xl font-semibold leading-none tracking-tight text-zinc-900"
                />
              ) : (
                <span className="text-2xl font-semibold leading-none tracking-tight text-zinc-900">
                  {formatGoalTargetValue(primary.targetValue)}
                </span>
              )}
              {primaryUnit && !goalMetricCurrencyUnit(primary) ? (
                <span className="text-[0.78em] font-normal text-zinc-400">{primaryUnit}</span>
              ) : null}
            </div>
          </div>
          {primaryProgress !== null ? (
            <div className="flex flex-col gap-1.5">
              <GoalProgressTrack fill={primaryProgress} />
              <GoalCurrentNote metric={primary} />
            </div>
          ) : (
            <GoalCurrentNote metric={primary} />
          )}
        </div>
      ) : null}

      {/* Guardrails — allocation-style table, count on the right like every section header */}
      {model.guardrails.length > 0 ? (
        <div className="flex flex-col gap-2.5 border-t border-zinc-100 pt-5">
          <div className="flex items-baseline justify-between gap-2">
            <span className="text-[13px] font-medium text-zinc-900">Guardrails</span>
            <span className="text-[11px] tabular-nums text-zinc-400">
              {model.guardrails.length}
            </span>
          </div>
          <GoalGuardrailTable guardrails={model.guardrails} />
        </div>
      ) : null}

      {/* Details — installment-style hairline rows: target date, then flattened metadata */}
      {model.targetDate || model.metadataRows.length > 0 ? (
        <div className="flex flex-col divide-y divide-zinc-100 border-t border-zinc-100 pt-2">
          {model.targetDate ? (
            <GoalDetailRow
              label="Target date"
              value={model.targetDate.absolute}
              caption={model.targetDate.relative}
              captionTone={model.targetDate.overdue ? 'overdue' : 'default'}
            />
          ) : null}
          {model.metadataRows.map((row) => (
            <GoalDetailRow key={row.key} label={row.label} value={row.value} />
          ))}
        </div>
      ) : null}
    </div>
  )
}
