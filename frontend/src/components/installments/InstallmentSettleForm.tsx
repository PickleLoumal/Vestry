import { type FormEvent, useEffect, useMemo, useState } from 'react'

import { Button } from '@/components/ui/Button'
import { Combobox } from '@/components/ui/Combobox'
import { Input } from '@/components/ui/Input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  Field,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSeparator,
  FieldSet,
} from '@/components/ui/field'
import { Switch } from '@/components/ui/switch'
import type { AccountResponse, CategoryResponse } from '@/shared/api/generated/model'
import currencyCodes from '@/shared/currency-codes.json'

import type { InstallmentSettleRequestInput } from './api'
import {
  INSTALLMENT_TENOR_OPTIONS,
  type InstallmentFeeMode,
  advanceInstallmentDateISO,
  currencyInputStep,
  currencyQuantum,
  deriveFeeAllocationPreview,
  roundCurrencyAmount,
} from './installmentPolicy'

type InstallmentFrequency = NonNullable<InstallmentSettleRequestInput['frequency']>

type InstallmentSettleFormState = {
  name: string
  totalAmount: string
  originalAmount: string
  currency: string
  frequency: InstallmentFrequency
  installmentsTotal: string
  installmentAmount: string
  feeMode: InstallmentFeeMode
  feeTotal: string
  feePerPeriod: string
  settleDate: string
  firstDueDate: string
  firstPaymentDate: string
  statementAmount: string
  statementPeriodStart: string
  statementPeriodEnd: string
  statementNote: string
  accountId: string
  categoryId: string
  sourceTransactionId: string
  autoPost: boolean
  notes: string
}

const FREQUENCIES = [
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
  { value: 'yearly', label: 'Yearly' },
] as const

const FEE_MODE_OPTIONS = [
  { value: 'none', label: 'No fee' },
  { value: 'fee_total', label: 'Total fee' },
  { value: 'fee_per_period', label: 'Fee per period' },
] as const

const CURRENCIES = currencyCodes as string[]

const NO_CATEGORY_VALUE = '__none__'

function toISODate(value: Date): string {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(
    value.getDate()
  ).padStart(2, '0')}`
}

function getTodayISO(): string {
  return toISODate(new Date())
}

function toOptionalNumber(value: string): number | undefined {
  const normalized = value.trim()
  if (!normalized) return undefined
  const parsed = Number.parseFloat(normalized)
  return Number.isFinite(parsed) ? parsed : undefined
}

function resolveFeeMode(
  initialValue?: Partial<InstallmentSettleRequestInput> | null
): InstallmentFeeMode {
  if (initialValue?.fee_total != null) return 'fee_total'
  if (initialValue?.fee_per_period != null) return 'fee_per_period'
  return 'none'
}

function buildInitialState(
  initialValue?: Partial<InstallmentSettleRequestInput> | null
): InstallmentSettleFormState {
  const settleDate = initialValue?.settle_date ?? getTodayISO()
  const frequency = (initialValue?.frequency ?? 'monthly') as InstallmentFrequency
  const conversionContext = initialValue?.conversion_context

  return {
    name: initialValue?.name ?? '',
    totalAmount: initialValue?.total_amount != null ? String(initialValue.total_amount) : '',
    originalAmount:
      initialValue?.original_amount != null ? String(initialValue.original_amount) : '',
    currency: initialValue?.currency ?? 'HKD',
    frequency,
    installmentsTotal:
      initialValue?.installments_total != null ? String(initialValue.installments_total) : '12',
    installmentAmount:
      initialValue?.installment_amount != null ? String(initialValue.installment_amount) : '',
    feeMode: resolveFeeMode(initialValue),
    feeTotal: initialValue?.fee_total != null ? String(initialValue.fee_total) : '',
    feePerPeriod: initialValue?.fee_per_period != null ? String(initialValue.fee_per_period) : '',
    settleDate,
    firstDueDate:
      initialValue?.first_due_date ?? advanceInstallmentDateISO(settleDate, frequency, 1),
    firstPaymentDate: initialValue?.first_payment_date ?? settleDate,
    statementAmount:
      conversionContext?.statement_amount != null ? String(conversionContext.statement_amount) : '',
    statementPeriodStart: conversionContext?.statement_period_start ?? '',
    statementPeriodEnd: conversionContext?.statement_period_end ?? '',
    statementNote: conversionContext?.statement_note ?? '',
    accountId: initialValue?.account_id ?? '',
    categoryId: initialValue?.category_id ?? '',
    sourceTransactionId: initialValue?.source_transaction_id ?? '',
    autoPost: initialValue?.auto_post ?? false,
    notes: initialValue?.notes ?? '',
  }
}

interface InstallmentSettleFormProps {
  open: boolean
  accounts: AccountResponse[]
  categories: CategoryResponse[]
  initialValue?: Partial<InstallmentSettleRequestInput> | null
  isPreviewPending?: boolean
  submitError?: string | null
  onClose: () => void
  onPreview: (request: InstallmentSettleRequestInput) => Promise<void> | void
}

export function InstallmentSettleForm({
  open,
  accounts,
  categories,
  initialValue,
  isPreviewPending = false,
  submitError,
  onClose,
  onPreview,
}: InstallmentSettleFormProps) {
  const [form, setForm] = useState<InstallmentSettleFormState>(() =>
    buildInitialState(initialValue)
  )
  const [firstDueDateTouched, setFirstDueDateTouched] = useState(false)
  const [localError, setLocalError] = useState<string | null>(null)

  const eligibleAccounts = useMemo(
    () =>
      accounts
        .filter(
          (account) => account.type === 'liability' && account.currency_code === form.currency
        )
        .sort((left, right) => left.name.localeCompare(right.name)),
    [accounts, form.currency]
  )

  const expenseCategories = useMemo(() => {
    const parentCategoryIds = new Set(
      categories
        .map((category) => category.parent_id)
        .filter((parentId): parentId is string => Boolean(parentId))
    )
    return categories.filter(
      (category) => category.type === 'expense' && !parentCategoryIds.has(category.id)
    )
  }, [categories])

  const accountOptions = useMemo(
    () =>
      eligibleAccounts.map((account) => ({
        value: account.id,
        label: `${account.name} (${account.currency_code})`,
        keywords: [account.type, account.currency_code, account.account_role ?? ''],
      })),
    [eligibleAccounts]
  )

  const categoryOptions = useMemo(
    () => [
      { value: NO_CATEGORY_VALUE, label: 'No category' },
      ...expenseCategories.map((category) => ({
        value: category.id,
        label: category.name,
        keywords: [category.type],
      })),
    ],
    [expenseCategories]
  )

  const suggestedFirstDueDate = useMemo(
    () => advanceInstallmentDateISO(form.settleDate, form.frequency, 1),
    [form.frequency, form.settleDate]
  )

  const feePreview = useMemo(
    () =>
      deriveFeeAllocationPreview({
        feeMode: form.feeMode,
        installmentsTotal: Number.parseInt(form.installmentsTotal, 10),
        feeTotal: form.feeTotal,
        feePerPeriod: form.feePerPeriod,
        currency: form.currency,
      }),
    [form.currency, form.feeMode, form.feePerPeriod, form.feeTotal, form.installmentsTotal]
  )

  const effectiveAccountId = form.accountId || eligibleAccounts[0]?.id || ''
  const wouldRecordFirstPayment =
    Boolean(form.settleDate) && Boolean(form.firstDueDate) && form.settleDate >= form.firstDueDate
  const hasConversionHint =
    Boolean(form.statementAmount.trim()) ||
    Boolean(form.statementPeriodStart) ||
    Boolean(form.statementPeriodEnd) ||
    Boolean(form.statementNote.trim())

  useEffect(() => {
    if (!open) return
    setForm(buildInitialState(initialValue))
    setFirstDueDateTouched(Boolean(initialValue?.first_due_date))
    setLocalError(null)
  }, [open, initialValue])

  useEffect(() => {
    if (eligibleAccounts.some((account) => account.id === form.accountId)) return
    setForm((current) => ({
      ...current,
      accountId: eligibleAccounts[0]?.id ?? '',
    }))
  }, [eligibleAccounts, form.accountId])

  useEffect(() => {
    if (!firstDueDateTouched && form.firstDueDate !== suggestedFirstDueDate) {
      setForm((current) => ({
        ...current,
        firstDueDate: suggestedFirstDueDate,
      }))
    }
  }, [firstDueDateTouched, form.firstDueDate, suggestedFirstDueDate])

  const updateField = <Key extends keyof InstallmentSettleFormState>(
    key: Key,
    value: InstallmentSettleFormState[Key]
  ) => {
    setForm((current) => ({
      ...current,
      [key]: value,
    }))
  }

  const handleFeeModeChange = (feeMode: InstallmentFeeMode) => {
    setForm((current) => ({
      ...current,
      feeMode,
      feeTotal: feeMode === 'fee_total' ? current.feeTotal : '',
      feePerPeriod: feeMode === 'fee_per_period' ? current.feePerPeriod : '',
    }))
  }

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    setLocalError(null)

    const totalAmount = toOptionalNumber(form.totalAmount)
    const originalAmount = toOptionalNumber(form.originalAmount)
    const installmentAmount = toOptionalNumber(form.installmentAmount)
    const feeTotal = toOptionalNumber(form.feeTotal)
    const feePerPeriod = toOptionalNumber(form.feePerPeriod)
    const statementAmount = toOptionalNumber(form.statementAmount)
    const installmentsTotal = Number.parseInt(form.installmentsTotal, 10)
    const moneyTolerance = currencyQuantum(form.currency)

    if (
      !form.name.trim() ||
      !totalAmount ||
      !installmentAmount ||
      !INSTALLMENT_TENOR_OPTIONS.includes(
        installmentsTotal as (typeof INSTALLMENT_TENOR_OPTIONS)[number]
      ) ||
      !form.settleDate ||
      !form.firstDueDate ||
      !effectiveAccountId
    ) {
      setLocalError(
        'Complete the required settlement fields and choose one of the preset tenor options.'
      )
      return
    }

    if (!hasConversionHint && !form.sourceTransactionId.trim()) {
      setLocalError(
        'Add a statement amount, statement date range, note, or source transaction reference.'
      )
      return
    }

    if (form.feeMode === 'fee_total' && !feeTotal) {
      setLocalError('Enter the total fee or switch the fee mode.')
      return
    }

    if (form.feeMode === 'fee_per_period' && !feePerPeriod) {
      setLocalError('Enter the fee per period or switch the fee mode.')
      return
    }

    if (
      form.statementPeriodStart &&
      form.statementPeriodEnd &&
      form.statementPeriodEnd < form.statementPeriodStart
    ) {
      setLocalError('Statement period end must be on or after the start date.')
      return
    }

    const contractualPrincipal = originalAmount ?? statementAmount
    if (
      contractualPrincipal != null &&
      Math.abs(contractualPrincipal + feePreview.derivedFeeTotal - totalAmount) > moneyTolerance
    ) {
      setLocalError('Total repayment must equal the principal plus the total fee.')
      return
    }

    const roundedRegularAmount = roundCurrencyAmount(totalAmount / installmentsTotal, form.currency)
    if (Math.abs(installmentAmount - roundedRegularAmount) > moneyTolerance) {
      setLocalError('Per-period amount must match the contractual total and tenor.')
      return
    }

    if (hasConversionHint && statementAmount == null && !form.sourceTransactionId.trim()) {
      setLocalError('Enter the statement amount so the original balance can be reconciled.')
      return
    }

    const request: InstallmentSettleRequestInput = {
      name: form.name.trim(),
      total_amount: totalAmount,
      original_amount: originalAmount,
      currency: form.currency,
      frequency: form.frequency,
      installments_total: installmentsTotal,
      installment_amount: installmentAmount,
      fee_total: form.feeMode === 'fee_total' ? feeTotal : undefined,
      fee_per_period: form.feeMode === 'fee_per_period' ? feePerPeriod : undefined,
      settle_date: form.settleDate,
      first_due_date: form.firstDueDate,
      first_payment_date: form.firstPaymentDate || undefined,
      account_id: effectiveAccountId,
      category_id:
        form.categoryId && form.categoryId !== NO_CATEGORY_VALUE ? form.categoryId : undefined,
      source_transaction_id: form.sourceTransactionId.trim() || undefined,
      conversion_context: hasConversionHint
        ? {
            statement_amount: statementAmount,
            statement_period_start: form.statementPeriodStart || undefined,
            statement_period_end: form.statementPeriodEnd || undefined,
            statement_note: form.statementNote.trim() || undefined,
          }
        : undefined,
      auto_post: form.autoPost,
      exclude_from_budget: true,
      exclude_from_ei: true,
      notes: form.notes.trim() || undefined,
    }

    await onPreview(request)
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(isOpen) => {
        if (!isOpen) onClose()
      }}
    >
      <DialogContent className="max-h-[94vh] max-w-3xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Settle installment</DialogTitle>
          <DialogDescription>
            Convert a statement balance into a bank-style installment plan, preview the exact
            policy, then confirm.
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit}>
          <FieldGroup>
            {(localError || submitError) && (
              <Alert variant="destructive">
                <AlertTitle>Unable to continue</AlertTitle>
                <AlertDescription>{localError ?? submitError}</AlertDescription>
              </Alert>
            )}

            <FieldSet>
              <FieldLegend>Basic information</FieldLegend>
              <FieldGroup>
                <Field>
                  <FieldLabel htmlFor="settle-name">Installment name</FieldLabel>
                  <Input
                    id="settle-name"
                    value={form.name}
                    onChange={(e) => updateField('name', e.target.value)}
                    autoComplete="off"
                    placeholder="March statement installment, MacBook card conversion..."
                    required
                    autoFocus
                  />
                </Field>
                <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                  <Field>
                    <FieldLabel htmlFor="settle-currency">Currency</FieldLabel>
                    <Select value={form.currency} onValueChange={(v) => updateField('currency', v)}>
                      <SelectTrigger id="settle-currency">
                        <SelectValue placeholder="Currency" />
                      </SelectTrigger>
                      <SelectContent>
                        {CURRENCIES.map((currency) => (
                          <SelectItem key={currency} value={currency}>
                            {currency}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="settle-total-amount">Total repayment</FieldLabel>
                    <Input
                      id="settle-total-amount"
                      type="number"
                      inputMode="decimal"
                      step={currencyInputStep(form.currency)}
                      min="0"
                      value={form.totalAmount}
                      onChange={(e) =>
                        updateField('totalAmount', e.target.value.replace(/[^0-9.]/g, ''))
                      }
                      placeholder="0.00"
                      required
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="settle-original-amount">Original amount</FieldLabel>
                    <Input
                      id="settle-original-amount"
                      type="number"
                      inputMode="decimal"
                      step={currencyInputStep(form.currency)}
                      min="0"
                      value={form.originalAmount}
                      onChange={(e) =>
                        updateField('originalAmount', e.target.value.replace(/[^0-9.]/g, ''))
                      }
                      placeholder="Optional"
                    />
                    <FieldDescription>Principal before fees, if known.</FieldDescription>
                  </Field>
                </div>
              </FieldGroup>
            </FieldSet>

            <FieldSeparator />

            <FieldSet>
              <FieldLegend>Installment plan</FieldLegend>
              <FieldDescription>
                Tenor is limited to preset bank-style periods. Future charges will be excluded from
                budget and EI to avoid double counting the original spend.
              </FieldDescription>
              <FieldGroup>
                <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                  <Field>
                    <FieldLabel htmlFor="settle-frequency">Frequency</FieldLabel>
                    <Select
                      value={form.frequency}
                      onValueChange={(value: InstallmentFrequency) =>
                        updateField('frequency', value)
                      }
                    >
                      <SelectTrigger id="settle-frequency">
                        <SelectValue placeholder="Select" />
                      </SelectTrigger>
                      <SelectContent>
                        {FREQUENCIES.map((frequency) => (
                          <SelectItem key={frequency.value} value={frequency.value}>
                            {frequency.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="settle-per-period">Per-period amount</FieldLabel>
                    <Input
                      id="settle-per-period"
                      type="number"
                      inputMode="decimal"
                      step={currencyInputStep(form.currency)}
                      min="0"
                      value={form.installmentAmount}
                      onChange={(e) =>
                        updateField('installmentAmount', e.target.value.replace(/[^0-9.]/g, ''))
                      }
                      placeholder="0.00"
                      required
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="settle-fee-mode">Fee input mode</FieldLabel>
                    <Select
                      value={form.feeMode}
                      onValueChange={(value: InstallmentFeeMode) => handleFeeModeChange(value)}
                    >
                      <SelectTrigger id="settle-fee-mode">
                        <SelectValue placeholder="Choose fee mode" />
                      </SelectTrigger>
                      <SelectContent>
                        {FEE_MODE_OPTIONS.map((option) => (
                          <SelectItem key={option.value} value={option.value}>
                            {option.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </Field>
                </div>

                <Field>
                  <FieldLabel>Tenor presets</FieldLabel>
                  <div className="grid grid-cols-4 gap-2">
                    {INSTALLMENT_TENOR_OPTIONS.map((tenor) => {
                      const selected = form.installmentsTotal === String(tenor)
                      return (
                        <Button
                          key={tenor}
                          type="button"
                          variant={selected ? 'default' : 'outline'}
                          className="shadow-none"
                          onClick={() => updateField('installmentsTotal', String(tenor))}
                        >
                          {tenor}
                        </Button>
                      )
                    })}
                  </div>
                  <FieldDescription>3 / 6 / 12 / 24 periods only.</FieldDescription>
                </Field>

                {form.feeMode !== 'none' && (
                  <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                    {form.feeMode === 'fee_total' ? (
                      <Field>
                        <FieldLabel htmlFor="settle-fee-total">Total fee</FieldLabel>
                        <Input
                          id="settle-fee-total"
                          type="number"
                          inputMode="decimal"
                          step={currencyInputStep(form.currency)}
                          min="0"
                          value={form.feeTotal}
                          onChange={(e) =>
                            updateField('feeTotal', e.target.value.replace(/[^0-9.]/g, ''))
                          }
                          placeholder="0.00"
                        />
                      </Field>
                    ) : (
                      <Field>
                        <FieldLabel htmlFor="settle-fee-per-period">Fee per period</FieldLabel>
                        <Input
                          id="settle-fee-per-period"
                          type="number"
                          inputMode="decimal"
                          step={currencyInputStep(form.currency)}
                          min="0"
                          value={form.feePerPeriod}
                          onChange={(e) =>
                            updateField('feePerPeriod', e.target.value.replace(/[^0-9.]/g, ''))
                          }
                          placeholder="0.00"
                        />
                      </Field>
                    )}

                    <div className="rounded-xl border border-zinc-100 bg-zinc-50 p-4 text-sm text-zinc-600">
                      <p className="font-medium text-zinc-900">Fee allocation preview</p>
                      <p className="mt-2">
                        Base fee per period:{' '}
                        <span className="tabular-nums text-zinc-900">
                          {feePreview.derivedFeePerPeriod.toFixed(2)}
                        </span>
                      </p>
                      <p>
                        Total fee:{' '}
                        <span className="tabular-nums text-zinc-900">
                          {feePreview.derivedFeeTotal.toFixed(2)}
                        </span>
                      </p>
                      <p>
                        Last period fee:{' '}
                        <span className="tabular-nums text-zinc-900">
                          {feePreview.lastPeriodFee.toFixed(2)}
                        </span>
                      </p>
                      <p>
                        Remainder absorbed by last period:{' '}
                        <span className="tabular-nums text-zinc-900">
                          {feePreview.remainder.toFixed(2)}
                        </span>
                      </p>
                    </div>
                  </div>
                )}
              </FieldGroup>
            </FieldSet>

            <FieldSeparator />

            <FieldSet>
              <FieldLegend>Statement conversion</FieldLegend>
              <FieldDescription>
                Add statement amount or date-range hints so the conversion is auditable even without
                a single source transaction.
              </FieldDescription>
              <FieldGroup>
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  <Field>
                    <FieldLabel htmlFor="settle-statement-amount">Statement amount</FieldLabel>
                    <Input
                      id="settle-statement-amount"
                      type="number"
                      inputMode="decimal"
                      step={currencyInputStep(form.currency)}
                      min="0"
                      value={form.statementAmount}
                      onChange={(e) =>
                        updateField('statementAmount', e.target.value.replace(/[^0-9.]/g, ''))
                      }
                      placeholder="Optional"
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="settle-source-tx">Source transaction ID</FieldLabel>
                    <Input
                      id="settle-source-tx"
                      value={form.sourceTransactionId}
                      onChange={(e) => updateField('sourceTransactionId', e.target.value)}
                      placeholder="Optional hard link"
                    />
                  </Field>
                </div>
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  <Field>
                    <FieldLabel htmlFor="settle-statement-start">Statement period start</FieldLabel>
                    <Input
                      id="settle-statement-start"
                      type="date"
                      value={form.statementPeriodStart}
                      onChange={(e) => updateField('statementPeriodStart', e.target.value)}
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="settle-statement-end">Statement period end</FieldLabel>
                    <Input
                      id="settle-statement-end"
                      type="date"
                      value={form.statementPeriodEnd}
                      onChange={(e) => updateField('statementPeriodEnd', e.target.value)}
                    />
                  </Field>
                </div>
                <Field>
                  <FieldLabel htmlFor="settle-statement-note">Statement note</FieldLabel>
                  <Input
                    id="settle-statement-note"
                    value={form.statementNote}
                    onChange={(e) => updateField('statementNote', e.target.value)}
                    placeholder="March card statement, Japan trip purchases, etc."
                  />
                </Field>
              </FieldGroup>
            </FieldSet>

            <FieldSeparator />

            <FieldSet>
              <FieldLegend>Schedule</FieldLegend>
              <FieldDescription>
                {wouldRecordFirstPayment
                  ? 'The first installment will be recorded immediately at settle.'
                  : 'Only the conversion will be created now; the first charge stays pending until due.'}
              </FieldDescription>
              <FieldGroup>
                <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                  <Field>
                    <FieldLabel htmlFor="settle-date">Settle date</FieldLabel>
                    <Input
                      id="settle-date"
                      type="date"
                      value={form.settleDate}
                      onChange={(e) => updateField('settleDate', e.target.value)}
                      required
                    />
                  </Field>
                  <Field>
                    <div className="flex items-center justify-between">
                      <FieldLabel htmlFor="settle-first-due">First due date</FieldLabel>
                      <button
                        type="button"
                        onClick={() => {
                          setFirstDueDateTouched(false)
                          updateField('firstDueDate', suggestedFirstDueDate)
                        }}
                        className="text-muted-foreground hover:text-foreground text-xs"
                      >
                        Use suggested
                      </button>
                    </div>
                    <Input
                      id="settle-first-due"
                      type="date"
                      value={form.firstDueDate}
                      onChange={(e) => {
                        setFirstDueDateTouched(true)
                        updateField('firstDueDate', e.target.value)
                      }}
                      required
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="settle-first-payment">First payment date</FieldLabel>
                    <Input
                      id="settle-first-payment"
                      type="date"
                      value={form.firstPaymentDate}
                      onChange={(e) => updateField('firstPaymentDate', e.target.value)}
                    />
                    <FieldDescription>
                      Used only when settle date is on or after first due date.
                    </FieldDescription>
                  </Field>
                </div>
              </FieldGroup>
            </FieldSet>

            <FieldSeparator />

            <FieldSet>
              <FieldLegend>Account and category</FieldLegend>
              <FieldGroup>
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  <Field>
                    <FieldLabel>Liability account</FieldLabel>
                    <Combobox
                      value={effectiveAccountId || undefined}
                      onValueChange={(value) => updateField('accountId', value)}
                      options={accountOptions}
                      disabled={accountOptions.length === 0}
                      placeholder="Select account"
                      searchPlaceholder="Search accounts"
                      emptyText="No account found"
                    />
                    {accountOptions.length === 0 && (
                      <FieldError>
                        Create a liability or card account in ledger settings first.
                      </FieldError>
                    )}
                  </Field>
                  <Field>
                    <FieldLabel>Category</FieldLabel>
                    <Combobox
                      value={form.categoryId || NO_CATEGORY_VALUE}
                      onValueChange={(value) =>
                        updateField('categoryId', value === NO_CATEGORY_VALUE ? '' : value)
                      }
                      options={categoryOptions}
                      placeholder="Select category"
                      searchPlaceholder="Search categories"
                      emptyText="No category found"
                    />
                  </Field>
                </div>
              </FieldGroup>
            </FieldSet>

            <FieldSeparator />

            <FieldSet>
              <FieldLegend>Posting policy</FieldLegend>
              <FieldGroup>
                <div className="rounded-xl border border-zinc-100 bg-zinc-50 p-4 text-sm text-zinc-600">
                  <p className="font-medium text-zinc-900">Exclusion policy</p>
                  <p className="mt-2">
                    Original posted purchases stay counted. The balance-restoring adjustment and all
                    future installment charges stay excluded from budget and EI.
                  </p>
                </div>
                <Field>
                  <FieldLabel htmlFor="settle-notes">Notes</FieldLabel>
                  <textarea
                    id="settle-notes"
                    value={form.notes}
                    onChange={(e) => updateField('notes', e.target.value)}
                    rows={3}
                    placeholder="Optional audit context for the confirmation snapshot..."
                    className="border-input bg-background ring-ring/10 flex min-h-16 w-full rounded-md border px-3 py-2 text-sm shadow-xs outline-none focus-visible:ring-4"
                  />
                </Field>
                <Field orientation="horizontal">
                  <Switch
                    id="settle-auto-post"
                    checked={form.autoPost}
                    onCheckedChange={(checked) => updateField('autoPost', checked)}
                  />
                  <FieldLabel htmlFor="settle-auto-post">
                    Auto-post future periods on their due dates
                  </FieldLabel>
                </Field>
              </FieldGroup>
            </FieldSet>

            <Field orientation="horizontal" className="justify-end pt-2">
              <Button type="button" variant="outline" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" disabled={isPreviewPending}>
                {isPreviewPending ? 'Generating preview...' : 'Preview confirmation'}
              </Button>
            </Field>
          </FieldGroup>
        </form>
      </DialogContent>
    </Dialog>
  )
}
