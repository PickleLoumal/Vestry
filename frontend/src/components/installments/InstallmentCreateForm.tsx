import { AccountIdentityPicker } from '@/components/accounts/AccountIdentityPicker'
import { CurrencyAmountInput } from '@/components/common/CurrencyAmountInput'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import type { AccountOption } from '@/components/transactions/types'
import { type FormEvent, useEffect, useMemo, useState } from 'react'

import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Switch } from '@/components/ui/switch'
import { VestrySearchableSelection } from '@/components/ui/vestry-selection-menu'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import {
  WorkspaceFormDialog,
  workspaceAccountFormControlClassName,
  workspaceAccountFormSelectTriggerClassName,
  workspaceFormHelperClassName,
  workspaceFormLabelClassName,
} from '@/components/ui/workspace-form-dialog'
import { cn } from '@/lib/utils'
import type { AccountResponse, CategoryResponse } from '@/shared/api/generated/model'
import currencyCodes from '@/shared/currency-codes.json'
import { Alert02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import type { InstallmentPreviewInput } from './api'
import { INSTALLMENT_TENOR_OPTIONS, currencyInputStep } from './installmentPolicy'

type AmountBasis = InstallmentPreviewInput['amount_basis']
type FeeBasis = NonNullable<InstallmentPreviewInput['fee_basis']>
type Frequency = NonNullable<InstallmentPreviewInput['frequency']>

type FormState = {
  name: string
  amountBasis: AmountBasis
  amount: string
  feeBasis: FeeBasis
  feeAmount: string
  currency: string
  frequency: Frequency
  installmentsTotal: string
  startDate: string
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
  tags: string
  excludeFromBudget: boolean
  excludeFromEi: boolean
}

const AMOUNT_BASIS_OPTIONS: Array<{
  value: AmountBasis
  label: string
}> = [
  {
    value: 'repayment_total',
    label: 'Total repayment',
  },
  {
    value: 'principal_total',
    label: 'Total principal',
  },
  {
    value: 'repayment_per_period',
    label: 'Payment per period',
  },
  {
    value: 'principal_per_period',
    label: 'Principal per period',
  },
]

const FEE_BASIS_OPTIONS: Array<{ value: FeeBasis; label: string }> = [
  { value: 'none', label: 'No fee' },
  { value: 'total', label: 'Total fee' },
  { value: 'per_period', label: 'Fee per period' },
]

const FREQUENCIES: Array<{ value: Frequency; label: string }> = [
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
  { value: 'yearly', label: 'Yearly' },
]
const TENOR_OPTIONS = INSTALLMENT_TENOR_OPTIONS.map((tenor) => ({
  value: String(tenor),
  label: `${tenor} periods`,
}))

const CURRENCIES = currencyCodes as string[]
const NO_CATEGORY_VALUE = '__none__'

function InstallmentSelect<Value extends string>({
  id,
  ariaLabel,
  value,
  options,
  onValueChange,
}: {
  id: string
  ariaLabel: string
  value: Value
  options: ReadonlyArray<{ value: Value; label: string }>
  onValueChange: (value: Value) => void
}) {
  const [open, setOpen] = useState(false)
  const selected = options.find((option) => option.value === value)

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          id={id}
          type="button"
          // biome-ignore lint/a11y/useSemanticElements: Vestry selection uses a button-triggered popover.
          role="combobox"
          aria-label={ariaLabel}
          aria-expanded={open}
          aria-controls={`${id}-menu`}
          className={cn('w-full', workspaceAccountFormSelectTriggerClassName)}
        >
          <span className="min-w-0 flex-1 truncate">{selected?.label ?? value}</span>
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
        id={`${id}-menu`}
        align="start"
        side="bottom"
        sideOffset={6}
        className="w-[var(--radix-popover-trigger-width)] pt-1 pb-1"
      >
        {options.map((option) => (
          <VestrySelectionMenuOption
            key={option.value}
            label={option.label}
            selected={option.value === value}
            onSelect={() => {
              onValueChange(option.value)
              setOpen(false)
            }}
          />
        ))}
      </VestrySelectionMenuContent>
    </Popover>
  )
}

function toOptionalNumber(value: string): number | undefined {
  const normalized = value.trim()
  if (!normalized) return undefined
  const parsed = Number.parseFloat(normalized)
  return Number.isFinite(parsed) ? parsed : undefined
}

function initialState(initialValue?: Partial<InstallmentPreviewInput> | null): FormState {
  const context = initialValue?.conversion_context
  return {
    name: initialValue?.name ?? '',
    amountBasis: initialValue?.amount_basis ?? 'repayment_total',
    amount: initialValue?.amount != null ? String(initialValue.amount) : '',
    feeBasis: initialValue?.fee_basis ?? 'none',
    feeAmount: initialValue?.fee_amount != null ? String(initialValue.fee_amount) : '',
    currency: initialValue?.currency ?? '',
    frequency: initialValue?.frequency ?? 'monthly',
    installmentsTotal:
      initialValue?.installments_total != null ? String(initialValue.installments_total) : '6',
    startDate: initialValue?.start_date ?? '',
    firstPaymentDate: initialValue?.first_payment_date ?? '',
    statementAmount: context?.statement_amount != null ? String(context.statement_amount) : '',
    statementPeriodStart: context?.statement_period_start ?? '',
    statementPeriodEnd: context?.statement_period_end ?? '',
    statementNote: context?.statement_note ?? '',
    accountId: initialValue?.account_id ?? '',
    categoryId: initialValue?.category_id ?? '',
    sourceTransactionId: initialValue?.source_transaction_id ?? '',
    autoPost: initialValue?.auto_post ?? false,
    notes: initialValue?.notes ?? '',
    tags: initialValue?.tags?.join(', ') ?? '',
    excludeFromBudget: initialValue?.exclude_from_budget ?? false,
    excludeFromEi: initialValue?.exclude_from_ei ?? false,
  }
}

interface InstallmentCreateFormProps {
  metadataOnly?: boolean
  mode?: 'create' | 'edit'
  open: boolean
  accounts: AccountResponse[]
  accountsLoading?: boolean
  accountsError?: boolean
  categories: CategoryResponse[]
  initialValue?: Partial<InstallmentPreviewInput> | null
  isPreviewPending?: boolean
  submitError?: string | null
  onClose: () => void
  onPreview: (request: InstallmentPreviewInput) => Promise<void> | void
}

export function InstallmentCreateForm({
  metadataOnly = false,
  mode = 'create',
  open,
  accounts,
  accountsLoading = false,
  accountsError = false,
  categories,
  initialValue,
  isPreviewPending = false,
  submitError,
  onClose,
  onPreview,
}: InstallmentCreateFormProps) {
  const [form, setForm] = useState<FormState>(() => initialState(initialValue))
  const [localError, setLocalError] = useState<string | null>(null)
  const showStatementContext = Boolean(
    mode === 'create' && (initialValue?.conversion_context || initialValue?.source_transaction_id)
  )
  const displayedError =
    localError ??
    submitError ??
    (accountsError ? 'Unable to load accounts. Retry after the ledger reconnects.' : null)

  const postingAccounts = useMemo(
    () =>
      accounts
        .filter(
          (account) =>
            (account.type === 'liability' || account.type === 'credit_card') &&
            !(
              mode === 'edit' &&
              (initialValue?.installments_paid ?? 0) > 0 &&
              account.currency_code !== initialValue?.currency
            )
        )
        .sort((left, right) => left.name.localeCompare(right.name)),
    [accounts, mode, initialValue?.installments_paid, initialValue?.currency]
  )

  const expenseCategories = useMemo(() => {
    const parentIds = new Set(
      categories
        .map((category) => category.parent_id)
        .filter((parentId): parentId is string => Boolean(parentId))
    )
    return categories.filter(
      (category) => category.type === 'expense' && !parentIds.has(category.id)
    )
  }, [categories])

  const accountIdentityOptions = useMemo<AccountOption[]>(
    () =>
      postingAccounts.map((account) => ({
        id: account.id,
        name: account.name,
        type: account.type,
        currency_code: account.currency_code,
        current_balance: account.current_balance,
        card_network: account.card_network,
        card_last4: account.card_last4,
      })),
    [postingAccounts]
  )
  const categoryOptions = useMemo(
    () => [
      { value: NO_CATEGORY_VALUE, label: 'No category' },
      ...expenseCategories.map((category) => ({
        value: category.id,
        label: category.full_path ?? category.name,
        keywords: [category.type, category.name],
      })),
    ],
    [expenseCategories]
  )

  useEffect(() => {
    if (!open) return
    setForm(initialState(initialValue))
    setLocalError(null)
  }, [open, initialValue])

  useEffect(() => {
    if (postingAccounts.length === 0) return
    const selectedAccount = postingAccounts.find((account) => account.id === form.accountId)
    if (selectedAccount) {
      if (form.currency === selectedAccount.currency_code) return
      setForm((current) => ({
        ...current,
        currency: selectedAccount.currency_code,
      }))
      return
    }
    const nextAccount =
      postingAccounts.find((account) => account.currency_code === form.currency) ??
      postingAccounts[0]
    if (mode === 'edit') return
    setForm((current) => ({
      ...current,
      accountId: nextAccount.id,
      currency: current.currency || nextAccount.currency_code,
    }))
  }, [postingAccounts, form.accountId, form.currency, mode])

  const update = <Key extends keyof FormState>(key: Key, value: FormState[Key]) => {
    setForm((current) => ({ ...current, [key]: value }))
  }

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    setLocalError(null)

    if (metadataOnly && initialValue) {
      if (!form.name.trim()) {
        setLocalError('Enter an installment name.')
        return
      }
      await onPreview({
        ...initialValue,
        name: form.name.trim(),
        auto_post: form.autoPost,
        notes: form.notes.trim() || null,
      } as InstallmentPreviewInput)
      return
    }

    const amount = toOptionalNumber(form.amount)
    const feeAmount = toOptionalNumber(form.feeAmount)
    const statementAmount = toOptionalNumber(form.statementAmount)
    const installmentsTotal = Number.parseInt(form.installmentsTotal, 10)
    const accountId = form.accountId || postingAccounts[0]?.id || ''

    if (
      !form.name.trim() ||
      amount == null ||
      !form.currency ||
      !form.startDate ||
      !accountId ||
      !INSTALLMENT_TENOR_OPTIONS.includes(
        installmentsTotal as (typeof INSTALLMENT_TENOR_OPTIONS)[number]
      )
    ) {
      setLocalError('Complete the contract amount, tenor, first due date, and account.')
      return
    }
    if (form.feeBasis !== 'none' && feeAmount == null) {
      setLocalError('Enter the one fee amount described by the selected fee basis.')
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
    if (
      statementAmount == null &&
      (form.statementPeriodStart || form.statementPeriodEnd || form.statementNote.trim())
    ) {
      setLocalError('Statement dates or notes require a statement principal amount.')
      return
    }

    await onPreview({
      name: form.name.trim(),
      amount_basis: form.amountBasis,
      amount,
      fee_basis: form.feeBasis,
      fee_amount: form.feeBasis === 'none' ? undefined : feeAmount,
      currency: form.currency,
      frequency: form.frequency,
      installments_total: installmentsTotal,
      installments_paid: mode === 'edit' ? (initialValue?.installments_paid ?? 0) : 0,
      start_date: form.startDate,
      first_payment_date: mode === 'create' ? form.firstPaymentDate || undefined : undefined,
      account_id: accountId,
      category_id:
        form.categoryId && form.categoryId !== NO_CATEGORY_VALUE ? form.categoryId : null,
      source_transaction_id: form.sourceTransactionId.trim() || undefined,
      origin:
        mode === 'edit'
          ? initialValue?.origin
          : statementAmount == null
            ? 'manual'
            : 'statement_conversion',
      conversion_context:
        mode === 'edit'
          ? initialValue?.conversion_context
          : statementAmount == null
            ? undefined
            : {
                statement_amount: statementAmount,
                statement_period_start: form.statementPeriodStart || undefined,
                statement_period_end: form.statementPeriodEnd || undefined,
                statement_note: form.statementNote.trim() || undefined,
              },
      auto_post: form.autoPost,
      exclude_from_budget:
        form.excludeFromBudget ||
        statementAmount != null ||
        Boolean(form.sourceTransactionId.trim()),
      exclude_from_ei:
        form.excludeFromEi || statementAmount != null || Boolean(form.sourceTransactionId.trim()),
      tags: [
        ...new Set(
          form.tags
            .split(',')
            .map((tag) => tag.trim())
            .filter(Boolean)
        ),
      ],
      notes: form.notes.trim() || null,
    })
  }

  return (
    <WorkspaceFormDialog
      open={open}
      onOpenChange={(isOpen) => {
        if (!isOpen) onClose()
      }}
      title={mode === 'edit' ? 'Edit installment' : 'Create installment'}
      appearance="account"
      maxWidthClassName="max-w-[640px] supports-[corner-shape:squircle]:rounded-[32.4px] supports-[corner-shape:squircle]:[corner-shape:squircle] sm:supports-[corner-shape:squircle]:rounded-[32.4px]"
      onSubmit={handleSubmit}
      dismissDisabled={isPreviewPending}
      footer={
        <>
          <CurrencyPicker
            id="installment-currency"
            value={form.currency}
            currencyCodes={CURRENCIES}
            userCurrencyCodes={CURRENCIES}
            variant="pill"
            disabled={
              metadataOnly ||
              isPreviewPending ||
              (mode === 'edit' && (initialValue?.installments_paid ?? 0) > 0)
            }
            triggerClassName="mr-auto"
            onValueChange={(value) => {
              const selectedAccount = postingAccounts.find(
                (account) => account.id === form.accountId
              )
              const nextAccount =
                selectedAccount?.currency_code === value
                  ? selectedAccount
                  : postingAccounts.find((account) => account.currency_code === value)
              setForm((current) => ({
                ...current,
                currency: value,
                accountId: nextAccount?.id ?? '',
              }))
            }}
          />
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={isPreviewPending}
            onClick={onClose}
          >
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={isPreviewPending}>
            {isPreviewPending ? 'Generating preview…' : 'Preview contract'}
          </Button>
        </>
      }
    >
      <fieldset disabled={isPreviewPending} className="contents">
        <FieldGroup className="gap-5 [&_[data-slot=field]]:gap-2">
          {metadataOnly ? (
            <p className={workspaceFormHelperClassName}>
              This plan is not active. You can edit its name, notes, and automatic posting setting;
              financial terms are read-only.
            </p>
          ) : mode === 'edit' ? (
            <p className={workspaceFormHelperClassName}>
              {initialValue?.installments_paid ?? 0} periods already billed. Changes apply to unpaid
              periods only. Billed payments, their currency, and the original purchase link are
              preserved.
            </p>
          ) : null}
          {displayedError && (
            <div role="alert">
              <VestryStatusPill
                tone="warning"
                icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
              >
                {displayedError}
              </VestryStatusPill>
            </div>
          )}

          <FieldGroup className="gap-4">
            <Field>
              <FieldLabel htmlFor="installment-name" className={workspaceFormLabelClassName}>
                Installment name
              </FieldLabel>
              <Input
                id="installment-name"
                value={form.name}
                onChange={(event) => update('name', event.target.value)}
                placeholder="2026 June statement, Kyoto trip..."
                autoComplete="off"
                autoFocus
                required
                className={workspaceAccountFormControlClassName}
              />
            </Field>
            <fieldset disabled={metadataOnly} className="contents">
              <Field>
                <CurrencyAmountInput
                  id="installment-contract-amount"
                  currency={form.currency}
                  amount={form.amount}
                  amountAriaLabel="Amount"
                  amountInputStep={currencyInputStep(form.currency)}
                  onAmountChange={(value) => update('amount', value.replace(/[^0-9.]/g, ''))}
                  required
                  className="shrink-0"
                />
              </Field>
              <Field>
                <FieldLabel
                  htmlFor="installment-amount-basis"
                  className={workspaceFormLabelClassName}
                >
                  Amount means
                </FieldLabel>
                <InstallmentSelect
                  id="installment-amount-basis"
                  ariaLabel="Amount means"
                  value={form.amountBasis}
                  options={AMOUNT_BASIS_OPTIONS}
                  onValueChange={(value) => update('amountBasis', value)}
                />
              </Field>
            </fieldset>
          </FieldGroup>

          <fieldset disabled={metadataOnly} className="contents">
            <FieldGroup className="gap-4">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Field>
                  <FieldLabel
                    htmlFor="installment-frequency"
                    className={workspaceFormLabelClassName}
                  >
                    Frequency
                  </FieldLabel>
                  <InstallmentSelect
                    id="installment-frequency"
                    ariaLabel="Frequency"
                    value={form.frequency}
                    options={FREQUENCIES}
                    onValueChange={(value) => update('frequency', value)}
                  />
                </Field>
                <Field>
                  <FieldLabel htmlFor="installment-tenor" className={workspaceFormLabelClassName}>
                    Tenor
                  </FieldLabel>
                  <InstallmentSelect
                    id="installment-tenor"
                    ariaLabel="Tenor"
                    value={form.installmentsTotal}
                    options={TENOR_OPTIONS}
                    onValueChange={(value) => update('installmentsTotal', value)}
                  />
                </Field>
              </div>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Field>
                  <FieldLabel
                    htmlFor="installment-start-date"
                    className={workspaceFormLabelClassName}
                  >
                    First due date
                  </FieldLabel>
                  <Input
                    id="installment-start-date"
                    type="date"
                    value={form.startDate}
                    onChange={(event) => update('startDate', event.target.value)}
                    required
                    className={workspaceAccountFormControlClassName}
                  />
                </Field>
                {mode === 'create' ? (
                  <Field>
                    <FieldLabel
                      htmlFor="installment-first-payment"
                      className={workspaceFormLabelClassName}
                    >
                      Record payment 1 on
                    </FieldLabel>
                    <Input
                      id="installment-first-payment"
                      type="date"
                      value={form.firstPaymentDate}
                      onChange={(event) => update('firstPaymentDate', event.target.value)}
                      className={workspaceAccountFormControlClassName}
                    />
                  </Field>
                ) : null}
              </div>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Field>
                  <FieldLabel
                    htmlFor="installment-fee-basis"
                    className={workspaceFormLabelClassName}
                  >
                    Fee means
                  </FieldLabel>
                  <InstallmentSelect
                    id="installment-fee-basis"
                    ariaLabel="Fee means"
                    value={form.feeBasis}
                    options={FEE_BASIS_OPTIONS}
                    onValueChange={(value) => {
                      update('feeBasis', value)
                      if (value === 'none') update('feeAmount', '')
                    }}
                  />
                </Field>
                {form.feeBasis !== 'none' && (
                  <Field>
                    <FieldLabel
                      htmlFor="installment-fee-amount"
                      className={workspaceFormLabelClassName}
                    >
                      Fee amount
                    </FieldLabel>
                    <Input
                      id="installment-fee-amount"
                      type="number"
                      inputMode="decimal"
                      step={currencyInputStep(form.currency)}
                      min="0"
                      value={form.feeAmount}
                      onChange={(event) =>
                        update('feeAmount', event.target.value.replace(/[^0-9.]/g, ''))
                      }
                      placeholder="0.00"
                      className={cn(workspaceAccountFormControlClassName, 'tabular-nums')}
                    />
                  </Field>
                )}
              </div>
            </FieldGroup>
          </fieldset>
          {showStatementContext ? (
            <>
              <FieldGroup className="gap-4">
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <Field>
                    <FieldLabel
                      htmlFor="installment-statement-amount"
                      className={workspaceFormLabelClassName}
                    >
                      Statement principal
                    </FieldLabel>
                    <Input
                      id="installment-statement-amount"
                      type="number"
                      inputMode="decimal"
                      step={currencyInputStep(form.currency)}
                      min="0"
                      value={form.statementAmount}
                      onChange={(event) =>
                        update('statementAmount', event.target.value.replace(/[^0-9.]/g, ''))
                      }
                      placeholder="Optional"
                      className={cn(workspaceAccountFormControlClassName, 'tabular-nums')}
                    />
                  </Field>
                  <Field>
                    <FieldLabel
                      htmlFor="installment-source-transaction"
                      className={workspaceFormLabelClassName}
                    >
                      Source transaction ID
                    </FieldLabel>
                    <Input
                      id="installment-source-transaction"
                      value={form.sourceTransactionId}
                      onChange={(event) => update('sourceTransactionId', event.target.value)}
                      placeholder="Optional exact purchase link"
                      className={workspaceAccountFormControlClassName}
                    />
                  </Field>
                </div>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <Field>
                    <FieldLabel
                      htmlFor="installment-statement-start"
                      className={workspaceFormLabelClassName}
                    >
                      Statement start
                    </FieldLabel>
                    <Input
                      id="installment-statement-start"
                      type="date"
                      value={form.statementPeriodStart}
                      onChange={(event) => update('statementPeriodStart', event.target.value)}
                      className={workspaceAccountFormControlClassName}
                    />
                  </Field>
                  <Field>
                    <FieldLabel
                      htmlFor="installment-statement-end"
                      className={workspaceFormLabelClassName}
                    >
                      Statement end
                    </FieldLabel>
                    <Input
                      id="installment-statement-end"
                      type="date"
                      value={form.statementPeriodEnd}
                      onChange={(event) => update('statementPeriodEnd', event.target.value)}
                      className={workspaceAccountFormControlClassName}
                    />
                  </Field>
                </div>
                <Field>
                  <FieldLabel
                    htmlFor="installment-statement-note"
                    className={workspaceFormLabelClassName}
                  >
                    Statement note
                  </FieldLabel>
                  <Input
                    id="installment-statement-note"
                    value={form.statementNote}
                    onChange={(event) => update('statementNote', event.target.value)}
                    placeholder="Optional audit context"
                    className={workspaceAccountFormControlClassName}
                  />
                </Field>
              </FieldGroup>
            </>
          ) : null}

          <FieldGroup className="gap-4">
            <fieldset disabled={metadataOnly} className="contents">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Field>
                  <FieldLabel htmlFor="installment-account" className={workspaceFormLabelClassName}>
                    Liability account
                  </FieldLabel>
                  <AccountIdentityPicker
                    id="installment-account"
                    label="Liability account"
                    value={form.accountId || postingAccounts[0]?.id}
                    accounts={accountIdentityOptions}
                    onValueChange={(value) => {
                      const account = postingAccounts.find((candidate) => candidate.id === value)
                      setForm((current) => ({
                        ...current,
                        accountId: value,
                        currency: account?.currency_code ?? current.currency,
                      }))
                    }}
                    disabled={accountsError || accountIdentityOptions.length === 0}
                    loading={accountsLoading}
                    placeholder="Choose an account"
                    emptyMessage="No liability or credit card accounts found."
                    className={workspaceAccountFormSelectTriggerClassName}
                  />
                  {accountsLoading ? (
                    <FieldDescription className={workspaceFormHelperClassName}>
                      Loading liability and card accounts…
                    </FieldDescription>
                  ) : accountsError ? (
                    <FieldDescription className={workspaceFormHelperClassName}>
                      Account selection is temporarily unavailable.
                    </FieldDescription>
                  ) : accountIdentityOptions.length === 0 ? (
                    <FieldDescription className={workspaceFormHelperClassName}>
                      Create a liability or credit card account before posting this plan.
                    </FieldDescription>
                  ) : null}
                </Field>
                <Field>
                  <FieldLabel className={workspaceFormLabelClassName}>Category</FieldLabel>
                  <VestrySearchableSelection
                    value={form.categoryId || NO_CATEGORY_VALUE}
                    onValueChange={(value) =>
                      update('categoryId', value === NO_CATEGORY_VALUE ? '' : value)
                    }
                    options={categoryOptions}
                    placeholder="Select category"
                    searchPlaceholder="Search categories"
                    emptyText="No category found"
                    triggerClassName={workspaceAccountFormSelectTriggerClassName}
                  />
                </Field>
              </div>
              <Field>
                <FieldLabel htmlFor="installment-tags" className={workspaceFormLabelClassName}>
                  Tags
                </FieldLabel>
                <Input
                  id="installment-tags"
                  value={form.tags}
                  onChange={(event) => update('tags', event.target.value)}
                  placeholder="Separate tags with commas"
                  className={workspaceAccountFormControlClassName}
                />
              </Field>
            </fieldset>
            <Field>
              <FieldLabel htmlFor="installment-notes" className={workspaceFormLabelClassName}>
                Notes
              </FieldLabel>
              <textarea
                id="installment-notes"
                value={form.notes}
                onChange={(event) => update('notes', event.target.value)}
                rows={3}
                placeholder="Optional audit context"
                className="min-h-20 resize-y rounded-[9px] border border-zinc-200 bg-white px-2.5 py-2 text-[13px] leading-5 text-zinc-900 shadow-none outline-none focus-visible:border-zinc-300 focus-visible:ring-2 focus-visible:ring-zinc-300"
              />
            </Field>
            <div className="flex items-center justify-between gap-4 py-1">
              <FieldLabel htmlFor="installment-auto-post" className={workspaceFormLabelClassName}>
                Automatic posting
              </FieldLabel>
              <Switch
                id="installment-auto-post"
                checked={form.autoPost}
                onCheckedChange={(checked) => update('autoPost', checked)}
              />
            </div>
            {(['excludeFromBudget', 'excludeFromEi'] as const).map((key) => (
              <div key={key} className="flex items-center justify-between gap-4 py-1">
                <FieldLabel htmlFor={`installment-${key}`} className={workspaceFormLabelClassName}>
                  {key === 'excludeFromBudget'
                    ? 'Exclude from budget analytics'
                    : 'Exclude from income and expenses'}
                </FieldLabel>
                <Switch
                  id={`installment-${key}`}
                  checked={
                    form[key] ||
                    Boolean(initialValue?.source_transaction_id || initialValue?.conversion_context)
                  }
                  disabled={
                    metadataOnly ||
                    Boolean(initialValue?.source_transaction_id || initialValue?.conversion_context)
                  }
                  onCheckedChange={(checked) => update(key, checked)}
                />
              </div>
            ))}
          </FieldGroup>
        </FieldGroup>
      </fieldset>
    </WorkspaceFormDialog>
  )
}
