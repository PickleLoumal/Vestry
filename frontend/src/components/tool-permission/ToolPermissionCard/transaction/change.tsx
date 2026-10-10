import {
  WorkbookCellPicker,
  hasWorkbookPicker,
} from '@/components/ledger-spreadsheet/WorkbookCellPicker'
import { MoneyParts } from '@/components/common/MoneyParts'
import {
  TRANSACTION_DESCRIPTION_CLASS,
  TransactionFormLayout,
} from '@/components/transactions/TransactionFormLayout'
import { badgeVariants } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import type { ProposalItemView } from '../../proposals/types'
import { editableFieldsForItem } from '../shared/fieldConfig'
import { asRecord, formatCellValue } from '../shared/formatters'
import { proposalStatusBadgeVariant, proposalStatusLabel } from '../shared/statusLabels'

export function TransactionChangeProposal({
  item,
  status,
  onPatch,
  disabled = false,
}: {
  item: ProposalItemView
  status: string
  onPatch?: (patch: Record<string, unknown>) => Promise<void>
  disabled?: boolean
}) {
  const details = item.current_revision.details
  const before = asRecord(details.before)
  const after = asRecord(details.after)
  const fields = editableFieldsForItem(item)
  const values = Object.fromEntries(
    Object.entries(after).map(([key, value]) => [
      key,
      Array.isArray(value) ? value.join(', ') : value == null ? '' : String(value),
    ])
  )
  const select = (patch: Record<string, string>) => {
    const parsed = Object.fromEntries(
      Object.entries(patch).map(([key, value]) => [
        key,
        key === 'tags'
          ? value
              .split(',')
              .map((tag) => tag.trim())
              .filter(Boolean)
          : value === '' &&
              ['category_id', 'destination_account_id', 'settled_currency'].includes(key)
            ? null
            : fields.find((field) => field.key === key)?.kind === 'boolean'
              ? value === 'TRUE'
              : value,
      ])
    )
    void onPatch?.(parsed)
  }
  const changed = new Set(
    Array.isArray(details.changed_fields) ? details.changed_fields.map(String) : []
  )
  const display = (side: 'before' | 'after', key: string, removed = false) => {
    const row = asRecord(details[side])
    const labels = asRecord(details[`${side}_display`])
    const displayKey: Record<string, string> = {
      source_account_id: 'source_account_display',
      destination_account_id: 'destination_account_display',
      category_id: 'category_display',
      tags: 'tags_display',
    }
    if (['amount', 'settled_amount', 'fx_fee_amount'].includes(key) && row[key] != null) {
      const currencyKey = key === 'amount' ? 'currency' : key.replace('amount', 'currency')
      return (
        <MoneyParts
          amount={String(row[key])
            .replace(/(\.\d*?)0+$/, '$1')
            .replace(/\.$/, '')}
          currency={String(row[currencyKey] ?? row.currency ?? '')}
          options={{ minimumFractionDigits: 0 }}
          minorClassName={key === 'amount' ? 'text-[1em]' : undefined}
          currencyClassName={key === 'amount' ? 'text-[14px] font-normal' : undefined}
          lineThrough={removed}
          className={removed ? 'text-subtle' : undefined}
        />
      )
    }
    const text = displayKey[key]
      ? String(labels[displayKey[key]] || '—')
      : formatCellValue(key, row[key])
    return removed ? <del className="text-subtle decoration-disabled">{text}</del> : text
  }
  const change = (key: string) => (
    <span className="inline-flex max-w-full flex-wrap items-baseline gap-x-2 gap-y-1 break-words">
      {display('before', key, true)}
      {display('after', key)}
    </span>
  )
  const amountChanged = changed.has('amount') || changed.has('currency')
  const type = String(after.type ?? before.type ?? 'expense')
  const chipKeys = [
    'currency',
    'source_account_id',
    ...(type === 'transfer' ? ['destination_account_id'] : ['category_id']),
    'date',
    ...(type === 'transfer' ? [] : ['tags']),
  ]
  const attributes = [
    ...new Set([
      ...chipKeys,
      ...fields
        .filter(
          (field) => changed.has(field.key) && hasWorkbookPicker(field) && field.key !== 'type'
        )
        .map((field) => field.key),
    ]),
  ].flatMap((key) => fields.filter((field) => field.key === key))
  const otherChanges = fields.filter(
    (field) =>
      changed.has(field.key) &&
      !['description', 'amount'].includes(field.key) &&
      !hasWorkbookPicker(field)
  )
  const renderPicker = (field: (typeof fields)[number]) => {
    const displayKey: Record<string, string> = {
      source_account_id: 'source_account_display',
      destination_account_id: 'destination_account_display',
      category_id: 'category_display',
      tags: 'tags_display',
    }
    const previousValue = changed.has(field.key)
      ? String(
          asRecord(details.before_display)[displayKey[field.key]] ??
            formatCellValue(field.key, before[field.key])
        )
      : undefined
    return (
      <WorkbookCellPicker
        key={field.key}
        field={field}
        values={values}
        previousValue={previousValue}
        disabled={!onPatch || disabled}
        onChange={select}
      />
    )
  }
  return (
    <section aria-label="Transaction change">
      <TransactionFormLayout
        header={
          <>
            {fields.filter((field) => field.key === 'type').map(renderPicker)}
            {status !== 'pending' ? (
              <output
                className={cn(
                  badgeVariants({ variant: proposalStatusBadgeVariant(status), size: 'sm' }),
                  'shrink-0'
                )}
                aria-label={proposalStatusLabel(status)}
              >
                {proposalStatusLabel(status)}
              </output>
            ) : null}
          </>
        }
        footer={
          <div
            className="flex w-full flex-nowrap items-center gap-2 text-[12px]"
            aria-label="Transaction details"
          >
            {attributes.map(renderPicker)}
          </div>
        }
      >
        <div
          className="my-4 flex min-h-14 flex-wrap items-baseline justify-center gap-x-3 gap-y-1 text-[32px] font-normal tracking-tight tabular-nums"
          aria-label="Amount"
        >
          {amountChanged ? change('amount') : display('before', 'amount')}
        </div>
        {otherChanges.map((field) => (
          <div key={field.key} className="flex items-baseline gap-2 text-[13px]">
            <span className="text-muted-foreground">{field.label}</span>
            {change(field.key)}
          </div>
        ))}
        <div className={cn(TRANSACTION_DESCRIPTION_CLASS, 'mt-6 break-words')}>
          {changed.has('description') ? change('description') : display('before', 'description')}
        </div>
      </TransactionFormLayout>
    </section>
  )
}
