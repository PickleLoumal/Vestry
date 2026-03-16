import { type FormEvent, useEffect, useMemo, useState } from 'react'

import { Button } from '@/components/ui/Button'
import { Combobox } from '@/components/ui/Combobox'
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
import { Switch } from '@/components/ui/switch'
import type {
  AccountResponse,
  CategoryResponse,
  InstallmentSettleRequest,
} from '@/shared/api/generated/model'

type InstallmentFrequency = NonNullable<InstallmentSettleRequest['frequency']>

type InstallmentSettleFormState = {
  name: string
  totalAmount: string
  originalAmount: string
  currency: string
  frequency: InstallmentFrequency
  installmentsTotal: string
  installmentAmount: string
  feeTotal: string
  feePerPeriod: string
  settleDate: string
  firstDueDate: string
  firstPaymentDate: string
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

const CURRENCIES = [
  { value: 'HKD', label: 'HK$' },
  { value: 'USD', label: 'US$' },
  { value: 'CNY', label: '¥' },
  { value: 'EUR', label: '€' },
  { value: 'GBP', label: '£' },
] as const

const NO_CATEGORY_VALUE = '__none__'

function toISODate(value: Date): string {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(
    value.getDate()
  ).padStart(2, '0')}`
}

function getTodayISO(): string {
  return toISODate(new Date())
}

function advanceDateISO(currentISO: string, frequency: InstallmentFrequency): string {
  const parsed = new Date(`${currentISO}T00:00:00`)
  if (Number.isNaN(parsed.getTime())) return currentISO

  if (frequency === 'weekly') {
    parsed.setDate(parsed.getDate() + 7)
  } else if (frequency === 'yearly') {
    parsed.setFullYear(parsed.getFullYear() + 1)
  } else {
    parsed.setMonth(parsed.getMonth() + 1)
  }

  return toISODate(parsed)
}

function toOptionalNumber(value: string): number | undefined {
  const normalized = value.trim()
  if (!normalized) return undefined

  const parsed = Number.parseFloat(normalized)
  return Number.isFinite(parsed) ? parsed : undefined
}

function buildInitialState(
  initialValue?: Partial<InstallmentSettleRequest> | null
): InstallmentSettleFormState {
  const settleDate = initialValue?.settle_date ?? getTodayISO()
  const frequency = (initialValue?.frequency ?? 'monthly') as InstallmentFrequency

  return {
    name: initialValue?.name ?? '',
    totalAmount: initialValue?.total_amount != null ? String(initialValue.total_amount) : '',
    originalAmount: initialValue?.original_amount != null ? String(initialValue.original_amount) : '',
    currency: initialValue?.currency ?? 'HKD',
    frequency,
    installmentsTotal:
      initialValue?.installments_total != null ? String(initialValue.installments_total) : '',
    installmentAmount:
      initialValue?.installment_amount != null ? String(initialValue.installment_amount) : '',
    feeTotal: initialValue?.fee_total != null ? String(initialValue.fee_total) : '',
    feePerPeriod: initialValue?.fee_per_period != null ? String(initialValue.fee_per_period) : '',
    settleDate,
    firstDueDate: initialValue?.first_due_date ?? advanceDateISO(settleDate, frequency),
    firstPaymentDate: initialValue?.first_payment_date ?? settleDate,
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
  initialValue?: Partial<InstallmentSettleRequest> | null
  isPreviewPending?: boolean
  submitError?: string | null
  onClose: () => void
  onPreview: (request: InstallmentSettleRequest) => Promise<void> | void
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
  const [form, setForm] = useState<InstallmentSettleFormState>(() => buildInitialState(initialValue))
  const [firstDueDateTouched, setFirstDueDateTouched] = useState(false)
  const [localError, setLocalError] = useState<string | null>(null)

  const sortedAccounts = useMemo(
    () =>
      [...accounts].sort((left, right) => {
        const leftPriority = left.type === 'liability' ? 0 : left.type === 'asset' ? 1 : 2
        const rightPriority = right.type === 'liability' ? 0 : right.type === 'asset' ? 1 : 2
        if (leftPriority !== rightPriority) return leftPriority - rightPriority
        return left.name.localeCompare(right.name)
      }),
    [accounts]
  )

  const expenseCategories = useMemo(
    () => categories.filter((category) => category.type === 'expense'),
    [categories]
  )

  const accountOptions = useMemo(
    () =>
      sortedAccounts.map((account) => ({
        value: account.id,
        label: `${account.name} (${account.currency_code})`,
        keywords: [account.type, account.currency_code, account.account_role ?? ''],
      })),
    [sortedAccounts]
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
    () => advanceDateISO(form.settleDate, form.frequency),
    [form.frequency, form.settleDate]
  )

  const effectiveAccountId = form.accountId || sortedAccounts[0]?.id || ''
  const wouldRecordFirstPayment =
    Boolean(form.settleDate) &&
    Boolean(form.firstDueDate) &&
    form.settleDate >= form.firstDueDate

  useEffect(() => {
    if (!open) return

    setForm(buildInitialState(initialValue))
    setFirstDueDateTouched(Boolean(initialValue?.first_due_date))
    setLocalError(null)
  }, [open, initialValue])

  useEffect(() => {
    if (!form.accountId && sortedAccounts[0]?.id) {
      setForm((current) => ({
        ...current,
        accountId: sortedAccounts[0]?.id ?? '',
      }))
    }
  }, [sortedAccounts, form.accountId])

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

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    setLocalError(null)

    const totalAmount = toOptionalNumber(form.totalAmount)
    const originalAmount = toOptionalNumber(form.originalAmount)
    const installmentAmount = toOptionalNumber(form.installmentAmount)
    const feeTotal = toOptionalNumber(form.feeTotal)
    const feePerPeriod = toOptionalNumber(form.feePerPeriod)
    const installmentsTotal = Number.parseInt(form.installmentsTotal, 10)

    if (
      !form.name.trim() ||
      !totalAmount ||
      !installmentAmount ||
      !Number.isInteger(installmentsTotal) ||
      installmentsTotal <= 0 ||
      !form.settleDate ||
      !form.firstDueDate ||
      !effectiveAccountId
    ) {
      setLocalError('Please complete all required fields before generating the confirmation sheet.')
      return
    }

    const request: InstallmentSettleRequest = {
      name: form.name.trim(),
      total_amount: totalAmount,
      original_amount: originalAmount,
      currency: form.currency,
      frequency: form.frequency,
      installments_total: installmentsTotal,
      installment_amount: installmentAmount,
      fee_total: feeTotal,
      fee_per_period: feePerPeriod,
      settle_date: form.settleDate,
      first_due_date: form.firstDueDate,
      first_payment_date: form.firstPaymentDate || undefined,
      account_id: effectiveAccountId,
      category_id:
        form.categoryId && form.categoryId !== NO_CATEGORY_VALUE ? form.categoryId : undefined,
      source_transaction_id: form.sourceTransactionId.trim() || undefined,
      auto_post: form.autoPost,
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
      <DialogContent className="max-h-[94vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Settle Installment</DialogTitle>
          <DialogDescription>
            Create the installment setup from a card settlement, preview the timeline, then confirm.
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

            {/* ── Section 1: Basic Info ── */}
            <FieldSet>
              <FieldLegend>Basic Information</FieldLegend>
              <FieldGroup>
                <Field>
                  <FieldLabel htmlFor="settle-name">Installment name</FieldLabel>
                  <Input
                    id="settle-name"
                    value={form.name}
                    onChange={(e) => updateField('name', e.target.value)}
                    autoComplete="off"
                    placeholder="Kyoto trip, MacBook Pro, annual insurance..."
                    required
                    autoFocus
                  />
                </Field>
                <div className="grid grid-cols-3 gap-4">
                  <Field>
                    <FieldLabel htmlFor="settle-currency">Currency</FieldLabel>
                    <Select value={form.currency} onValueChange={(v) => updateField('currency', v)}>
                      <SelectTrigger id="settle-currency">
                        <SelectValue placeholder="Currency" />
                      </SelectTrigger>
                      <SelectContent>
                        {CURRENCIES.map((c) => (
                          <SelectItem key={c.value} value={c.value}>
                            {c.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="settle-total-amount">Total repayment</FieldLabel>
                    <Input
                      id="settle-total-amount"
                      type="text"
                      inputMode="decimal"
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
                      type="text"
                      inputMode="decimal"
                      value={form.originalAmount}
                      onChange={(e) =>
                        updateField('originalAmount', e.target.value.replace(/[^0-9.]/g, ''))
                      }
                      placeholder="Optional"
                    />
                    <FieldDescription>Pre-interest principal, if different.</FieldDescription>
                  </Field>
                </div>
              </FieldGroup>
            </FieldSet>

            <FieldSeparator />

            {/* ── Section 2: Plan ── */}
            <FieldSet>
              <FieldLegend>Installment Plan</FieldLegend>
              <FieldGroup>
                <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
                  <Field>
                    <FieldLabel htmlFor="settle-frequency">Frequency</FieldLabel>
                    <Select
                      value={form.frequency}
                      onValueChange={(v: InstallmentFrequency) => updateField('frequency', v)}
                    >
                      <SelectTrigger id="settle-frequency">
                        <SelectValue placeholder="Select" />
                      </SelectTrigger>
                      <SelectContent>
                        {FREQUENCIES.map((f) => (
                          <SelectItem key={f.value} value={f.value}>
                            {f.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="settle-periods">Periods</FieldLabel>
                    <Input
                      id="settle-periods"
                      type="text"
                      inputMode="numeric"
                      value={form.installmentsTotal}
                      onChange={(e) =>
                        updateField('installmentsTotal', e.target.value.replace(/[^0-9]/g, ''))
                      }
                      placeholder="12"
                      required
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="settle-per-period">Per-period amount</FieldLabel>
                    <Input
                      id="settle-per-period"
                      type="text"
                      inputMode="decimal"
                      value={form.installmentAmount}
                      onChange={(e) =>
                        updateField('installmentAmount', e.target.value.replace(/[^0-9.]/g, ''))
                      }
                      placeholder="0.00"
                      required
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="settle-fee-total">Total fee</FieldLabel>
                    <Input
                      id="settle-fee-total"
                      type="text"
                      inputMode="decimal"
                      value={form.feeTotal}
                      onChange={(e) =>
                        updateField('feeTotal', e.target.value.replace(/[^0-9.]/g, ''))
                      }
                      placeholder="Optional"
                    />
                  </Field>
                </div>
                <div className="grid grid-cols-2 gap-4">
                  <Field>
                    <FieldLabel htmlFor="settle-fee-per-period">Fee per period</FieldLabel>
                    <Input
                      id="settle-fee-per-period"
                      type="text"
                      inputMode="decimal"
                      value={form.feePerPeriod}
                      onChange={(e) =>
                        updateField('feePerPeriod', e.target.value.replace(/[^0-9.]/g, ''))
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
                      placeholder="Optional reference"
                    />
                  </Field>
                </div>
              </FieldGroup>
            </FieldSet>

            <FieldSeparator />

            {/* ── Section 3: Schedule ── */}
            <FieldSet>
              <FieldLegend>Schedule</FieldLegend>
              <FieldDescription>
                {wouldRecordFirstPayment
                  ? 'With the current dates, the first installment will be recorded immediately.'
                  : 'With the current dates, only the setup will be created — first payment waits for the due date.'}
              </FieldDescription>
              <FieldGroup>
                <div className="grid grid-cols-3 gap-4">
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
                    <FieldDescription>
                      Auto-suggested from settle date + cadence.
                    </FieldDescription>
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
                      Used when settle date {'\u2265'} first due date.
                    </FieldDescription>
                  </Field>
                </div>
              </FieldGroup>
            </FieldSet>

            <FieldSeparator />

            {/* ── Section 4: Account & Category ── */}
            <FieldSet>
              <FieldLegend>Account & Category</FieldLegend>
              <FieldGroup>
                <div className="grid grid-cols-2 gap-4">
                  <Field>
                    <FieldLabel>Card / account</FieldLabel>
                    <Combobox
                      value={effectiveAccountId || undefined}
                      onValueChange={(v) => updateField('accountId', v)}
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
                      onValueChange={(v) =>
                        updateField('categoryId', v === NO_CATEGORY_VALUE ? '' : v)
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

            {/* ── Section 5: Options ── */}
            <FieldSet>
              <FieldLegend>Options</FieldLegend>
              <FieldGroup>
                <Field>
                  <FieldLabel htmlFor="settle-notes">Notes</FieldLabel>
                  <textarea
                    id="settle-notes"
                    value={form.notes}
                    onChange={(e) => updateField('notes', e.target.value)}
                    rows={3}
                    placeholder="Optional context for the confirmation snapshot..."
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

            {/* ── Actions ── */}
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
