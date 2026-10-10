import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import type { ProposalFieldConfig } from '@/components/tool-permission/ToolPermissionCard/shared/types'
import {
  AccountPicker,
  DatePickerChip,
  TagPicker,
  TransactionActionPicker,
  TypePicker,
} from '@/components/transactions/AccountTransactionCreateForm'
import { CategoryPicker } from '@/components/transactions/CategoryPicker'
import { useTransactionAccounts } from '@/components/transactions/api'
import type { TransactionAccounts, TransactionType } from '@/components/transactions/types'
import {
  BUSINESS_TAG_FALLBACK,
  mergeFormTagsForUpdate,
  resolveBusinessTagOptions,
  resolveFormTagFromTags,
  useTransactionBusinessTags,
} from '@/components/transactions/useTransactionBusinessTags'
import type { CategoryRecord } from '@/features/categories/types'
import { useListCategoriesCategoriesGet } from '@/shared/api'
import currencyCodes from '@/shared/currency-codes.json'
import { Tick02Icon } from '@hugeicons/core-free-icons'
import { createContext, memo, useContext, useId, useMemo } from 'react'

export function hasWorkbookPicker(field: ProposalFieldConfig) {
  return (
    ['type', 'currency', 'settled_currency', 'category_id', 'tags'].includes(field.key) ||
    field.key.endsWith('account_id') ||
    field.kind === 'date' ||
    field.kind === 'boolean' ||
    Boolean(field.options)
  )
}

export type WorkbookCellPickerProps = {
  previousValue?: string
  disabled?: boolean
  field: ProposalFieldConfig
  values: Record<string, string>
  onChange: (patch: Record<string, string>) => void
}

type TypeOptions = {
  accounts?: TransactionAccounts
  categories: CategoryRecord[]
  currencies: string[]
}
export type WorkbookPickerOptions = {
  byType: Record<TransactionType, TypeOptions>
  tagOptions: string[]
}

function typeOptions(
  type: TransactionType,
  accounts: TransactionAccounts | undefined,
  categories: CategoryRecord[]
): TypeOptions {
  return {
    accounts,
    categories: categories.filter((category) => category.type === type),
    currencies: Array.from(
      new Set(
        [...(accounts?.source_accounts ?? []), ...(accounts?.destination_accounts ?? [])].map(
          (account) => account.currency_code
        )
      )
    ),
  }
}

export function workbookPickerOptions(
  accounts: Record<TransactionType, TransactionAccounts | undefined>,
  categories: CategoryRecord[],
  tagOptions: string[]
): WorkbookPickerOptions {
  return {
    byType: {
      expense: typeOptions('expense', accounts.expense, categories),
      income: typeOptions('income', accounts.income, categories),
      transfer: typeOptions('transfer', accounts.transfer, categories),
    },
    tagOptions,
  }
}

// One query owner for a workbook; small standalone change cards still own their queries.
export const WorkbookPickerOptionsContext = createContext<WorkbookPickerOptions | null>(null)

export const WorkbookCellPicker = memo(function WorkbookCellPicker(props: WorkbookCellPickerProps) {
  const options = useContext(WorkbookPickerOptionsContext)
  const type: TransactionType =
    props.values.type === 'income' || props.values.type === 'transfer'
      ? props.values.type
      : 'expense'
  return options ? (
    <PickerContent
      {...props}
      type={type}
      {...options.byType[type]}
      tagOptions={options.tagOptions}
    />
  ) : (
    <StandalonePicker {...props} type={type} />
  )
})

function StandalonePicker(props: WorkbookCellPickerProps & { type: TransactionType }) {
  const accounts = useTransactionAccounts()
  const categories = useListCategoriesCategoriesGet()
  const tags = useTransactionBusinessTags()
  const options = useMemo(
    () =>
      typeOptions(props.type, accounts.data, (categories.data?.items ?? []) as CategoryRecord[]),
    [props.type, accounts.data, categories.data]
  )
  return (
    <PickerContent
      {...props}
      {...options}
      loading={accounts.isPending}
      tagOptions={Array.from(
        new Set([...BUSINESS_TAG_FALLBACK, ...resolveBusinessTagOptions(tags.data)])
      )}
    />
  )
}

/** Uses the transaction dialog's actual pickers; this component only maps cell values. */
function PickerContent({
  previousValue,
  disabled,
  field,
  values,
  onChange,
  type,
  accounts,
  categories,
  tagOptions,
  currencies,
  loading = false,
}: WorkbookCellPickerProps & {
  type: TransactionType
  accounts?: TransactionAccounts
  categories: CategoryRecord[]
  currencies: string[]
  tagOptions: string[]
  loading?: boolean
}) {
  const pickerId = useId()
  const value = values[field.key] ?? ''
  const sourceAccounts = accounts?.source_accounts ?? []
  const destinationAccounts = accounts?.destination_accounts ?? []
  const currentTags = (values.tags ?? '')
    .split(',')
    .map((tag) => tag.trim())
    .filter(Boolean)
  const select = (next: string) => {
    if (next !== value) onChange({ [field.key]: next })
  }

  if (field.key === 'type')
    return (
      <TypePicker
        previousValue={previousValue}
        disabled={disabled}
        value={type}
        onValueChange={select}
      />
    )
  if (field.key === 'currency' || field.key === 'settled_currency')
    return (
      <CurrencyPicker
        previousValue={previousValue}
        disabled={disabled}
        id={pickerId}
        value={value}
        currencyCodes={currencyCodes}
        variant="pill"
        userCurrencyCodes={currencies}
        onValueChange={select}
      />
    )
  if (field.kind === 'date')
    return (
      <DatePickerChip
        previousValue={previousValue}
        disabled={disabled}
        value={value}
        onValueChange={select}
      />
    )
  if (field.key === 'category_id')
    return (
      <CategoryPicker
        previousValue={previousValue}
        disabled={disabled}
        value={value}
        categories={categories}
        onValueChange={select}
      />
    )
  if (field.key === 'tags')
    return (
      <TagPicker
        previousValue={previousValue}
        disabled={disabled}
        value={resolveFormTagFromTags(currentTags, tagOptions)}
        options={tagOptions}
        onValueChange={(next) =>
          select(mergeFormTagsForUpdate(currentTags, next, tagOptions).join(', '))
        }
      />
    )
  if (field.key.endsWith('account_id')) {
    const destination = field.key === 'destination_account_id'
    const choices = destination ? destinationAccounts : sourceAccounts
    return (
      <AccountPicker
        previousValue={previousValue}
        disabled={disabled}
        label={field.label}
        value={value}
        accounts={choices}
        loading={loading}
        disabledAccountId={destination ? values.source_account_id : undefined}
        onValueChange={select}
      />
    )
  }
  const options = field.options ?? ['TRUE', 'FALSE']
  return (
    <TransactionActionPicker
      previousValue={previousValue}
      disabled={disabled}
      label={field.label}
      value={value}
      options={options.map((option) => ({
        value: option,
        label: option,
        description: option,
        icon: Tick02Icon,
      }))}
      onValueChange={select}
    />
  )
}
