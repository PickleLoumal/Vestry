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
import { useAccountsForType } from '@/components/transactions/api'
import type { TransactionType } from '@/components/transactions/types'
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
import { useId } from 'react'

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

/** Uses the transaction dialog's actual pickers; this component only maps cell values. */
export function WorkbookCellPicker({
  previousValue,
  disabled,
  field,
  values,
  onChange,
}: WorkbookCellPickerProps) {
  const pickerId = useId()
  const type: TransactionType =
    values.type === 'income' || values.type === 'transfer' ? values.type : 'expense'
  const accounts = useAccountsForType(type)
  const categories = useListCategoriesCategoriesGet()
  const tags = useTransactionBusinessTags()
  const value = values[field.key] ?? ''
  const sourceAccounts = accounts.data?.source_accounts ?? []
  const destinationAccounts = accounts.data?.destination_accounts ?? []
  const tagOptions = Array.from(
    new Set([...BUSINESS_TAG_FALLBACK, ...resolveBusinessTagOptions(tags.data)])
  )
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
        userCurrencyCodes={[...sourceAccounts, ...destinationAccounts].map(
          (account) => account.currency_code
        )}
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
        categories={((categories.data?.items ?? []) as CategoryRecord[]).filter(
          (category) => category.type === type
        )}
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
        loading={accounts.isPending}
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
