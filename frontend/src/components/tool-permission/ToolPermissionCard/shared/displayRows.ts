import { proposalRowDisplayMeta } from '../../proposalTableDisplay'
import type { ProposalItemView } from '../../proposals/types'
import type { ProposalLedgerDraftCtx } from './controls'
import { INSTALLMENT_DISPLAY_FIELDS, editableFieldsForItem } from './fieldConfig'
import { asRecord, formatCellValue } from './formatters'
import type { ProposalFieldRow } from './types'

export const buildDisplayRows = (item: ProposalItemView): ProposalFieldRow[] => {
  const payload = item.current_revision.payload
  if (item.action_type === 'create_transaction') {
    const meta = proposalRowDisplayMeta(item)
    return [
      {
        key: 'description',
        label: 'Description',
        kind: 'text',
        value:
          typeof payload.description === 'string' && payload.description.trim().length > 0
            ? payload.description
            : item.current_revision.summary,
      },
      { key: 'type', label: 'Type', kind: 'select', value: meta.typeDisplay },
      {
        key: 'amount',
        label: 'Amount',
        kind: 'number',
        value: formatCellValue('amount', payload.amount),
      },
      {
        key: 'currency',
        label: 'Currency',
        kind: 'text',
        value:
          typeof payload.currency === 'string' && payload.currency.trim().length > 0
            ? payload.currency
            : '',
      },
      {
        key: 'settled_amount',
        label: 'Settled amount',
        kind: 'number',
        value: formatCellValue('amount', payload.settled_amount),
      },
      {
        key: 'settled_currency',
        label: 'Settled currency',
        kind: 'text',
        value:
          typeof payload.settled_currency === 'string' && payload.settled_currency.trim().length > 0
            ? payload.settled_currency
            : '',
      },
      { key: 'date', label: 'Date', kind: 'date', value: meta.dateDisplay },
      {
        key: 'source_account_id',
        label: 'Source Account',
        kind: 'text',
        value:
          typeof item.current_revision.details.source_account_display === 'string' &&
          item.current_revision.details.source_account_display.trim().length > 0
            ? item.current_revision.details.source_account_display
            : formatCellValue('source_account_id', payload.source_account_id),
      },
      {
        key: 'destination_account_id',
        label: 'Destination Account',
        kind: 'text',
        value:
          typeof item.current_revision.details.destination_account_display === 'string' &&
          item.current_revision.details.destination_account_display.trim().length > 0
            ? item.current_revision.details.destination_account_display
            : formatCellValue('destination_account_id', payload.destination_account_id),
      },
      {
        key: 'category_id',
        label: 'Category',
        kind: 'text',
        value: meta.categoryDisplay,
      },
      { key: 'tags', label: 'Tags', kind: 'tags', value: meta.tagsDisplay },
    ]
  }
  if (item.action_type === 'update_subscription') {
    const details = item.current_revision.details as Record<string, unknown>
    const patch = asRecord(payload.patch)
    const after = asRecord(details.after)
    const changedKeys = new Set([...Object.keys(patch), ...Object.keys(after)])
    const fields = editableFieldsForItem(item).filter((field) => changedKeys.has(field.key))
    return fields.map((field) => {
      const raw = Object.prototype.hasOwnProperty.call(patch, field.key)
        ? patch[field.key]
        : after[field.key]
      if (field.key === 'account_id' || field.key === 'category_id') {
        const display = after[`${field.key.replace('_id', '')}_display`]
        if (typeof display === 'string' && display.trim().length > 0) {
          return { ...field, value: display.trim() }
        }
      }
      return { ...field, value: formatCellValue(field.key, raw) }
    })
  }

  if (item.action_type === 'create_subscription') {
    const details = item.current_revision.details as Record<string, unknown>
    return editableFieldsForItem(item).map((field) => {
      if (field.key === 'account_id' || field.key === 'category_id') {
        const display = details[`${field.key.replace('_id', '')}_display`]
        if (typeof display === 'string' && display.trim().length > 0) {
          return { ...field, value: display.trim() }
        }
      }
      return { ...field, value: formatCellValue(field.key, payload[field.key]) }
    })
  }

  return editableFieldsForItem(item).map((field) => ({
    ...field,
    value: formatCellValue(field.key, payload[field.key]),
  }))
}

export const buildInstallmentDisplayRows = (
  item: ProposalItemView,
  ledger?: ProposalLedgerDraftCtx
): ProposalFieldRow[] => {
  const payload = item.current_revision.payload as Record<string, unknown>
  const details = item.current_revision.details as Record<string, unknown>
  const accountOptions = [
    ...(ledger?.accountsData?.source_accounts ?? []),
    ...(ledger?.accountsData?.destination_accounts ?? []),
  ]

  return INSTALLMENT_DISPLAY_FIELDS.map((field) => {
    let value: unknown = payload[field.key]
    const storedDisplay = details[`${field.key.replace('_id', '')}_display`]
    // Older revisions stored the unresolved ID as a display label. It must not
    // override a name resolved from the ledger when replaying the proposal.
    const displayLabel =
      typeof storedDisplay === 'string' &&
      storedDisplay.trim() &&
      storedDisplay.trim() !== String(payload[field.key] ?? '').trim()
        ? storedDisplay.trim()
        : null
    if (field.key === 'account_id') {
      value =
        displayLabel ||
        accountOptions.find((account) => account.id === payload.account_id)?.name ||
        payload.account_id
    } else if (field.key === 'category_id') {
      value =
        displayLabel ||
        ledger?.categoryOptions.find((category) => category.id === payload.category_id)
          ?.full_path ||
        ledger?.categoryOptions.find((category) => category.id === payload.category_id)?.name ||
        payload.category_id
    } else if (field.key === 'next_due_date') {
      value = details.next_due_date
    } else if (field.key === 'tags') {
      value =
        (typeof details.tags_display === 'string' && details.tags_display.trim()) ||
        (Array.isArray(payload.tags) ? payload.tags.join(', ') : payload.tags)
    } else if (field.kind === 'boolean') {
      value = value ? 'Yes' : 'No'
    }
    return {
      ...field,
      value: typeof value === 'string' ? value : formatCellValue(field.key, value),
    }
  }).filter((row) => row.value !== '—')
}
