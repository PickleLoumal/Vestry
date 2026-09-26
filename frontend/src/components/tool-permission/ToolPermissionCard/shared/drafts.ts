import type { ProposalItemView } from '../../proposals/types'
import { editableFieldsForItem } from './fieldConfig'
import { asRecord } from './formatters'
import type { DraftValue, ProposalFieldConfig } from './types'
import { subscriptionResultingRaw } from '../subscription/displayModel'

export const initialDraftValueForField = (
  item: ProposalItemView,
  field: ProposalFieldConfig
): DraftValue => {
  const payload = item.current_revision.payload
  const details = item.current_revision.details
  if (item.action_type === 'category_change') {
    const change = asRecord(payload.change)
    const after = asRecord(details.after)
    const value =
      field.key === 'category_type'
        ? (change.category_type ?? after.type)
        : Object.prototype.hasOwnProperty.call(change, field.key)
          ? change[field.key]
          : after[field.key]
    return value == null ? '' : String(value)
  }
  if (item.action_type === 'update_subscription') {
    const patch = asRecord(payload.patch)
    const after = asRecord(details.after)
    const current = asRecord(details.current_subscription)
    const value = Object.prototype.hasOwnProperty.call(payload, field.key)
      ? payload[field.key]
      : Object.prototype.hasOwnProperty.call(patch, field.key)
        ? patch[field.key]
        : Object.prototype.hasOwnProperty.call(after, field.key)
          ? after[field.key]
          : Object.prototype.hasOwnProperty.call(current, field.key)
            ? current[field.key]
            : subscriptionResultingRaw(item, field.key)
    if (field.kind === 'json') {
      return value === null || value === undefined ? '' : JSON.stringify(value, null, 2)
    }
    if (field.kind === 'boolean') {
      return Boolean(value)
    }
    if (field.kind === 'tags') {
      return Array.isArray(value)
        ? value
            .map((entry) => String(entry).trim())
            .filter(Boolean)
            .join(', ')
        : ''
    }
    if (typeof value === 'number') {
      return String(value)
    }
    return value === null || value === undefined ? '' : String(value)
  }
  if (field.kind === 'boolean') {
    return Boolean(payload[field.key])
  }
  if (field.kind === 'json') {
    const value = payload[field.key]
    return value === null || value === undefined ? '' : JSON.stringify(value, null, 2)
  }
  if (field.kind === 'tags') {
    return Array.isArray(payload.tags)
      ? payload.tags
          .map((entry) => String(entry).trim())
          .filter(Boolean)
          .join(', ')
      : ''
  }
  if (item.action_type === 'create_transaction') {
    if (field.key === 'source_account_id') {
      const id = payload.source_account_id
      if (id != null && String(id).trim() !== '') {
        return String(id)
      }
      const display = details.source_account_display
      return typeof display === 'string' ? display : ''
    }
    if (field.key === 'destination_account_id') {
      const id = payload.destination_account_id
      if (id != null && String(id).trim() !== '') {
        return String(id)
      }
      const display = details.destination_account_display
      return typeof display === 'string' ? display : ''
    }
    if (field.key === 'category_id') {
      const id = payload.category_id
      if (id != null && String(id).trim() !== '') {
        return String(id)
      }
      const display = details.category_display
      return typeof display === 'string' && display !== '—' ? display : ''
    }
  }
  const value = payload[field.key]
  if (typeof value === 'number') {
    return String(value)
  }
  return value === null || value === undefined ? '' : String(value)
}

export const comparableDraftValue = (
  field: ProposalFieldConfig,
  value: DraftValue | undefined
): string => {
  if (field.kind === 'boolean') {
    return value ? 'true' : 'false'
  }
  return String(value ?? '').trim()
}

export const parseDraftValue = (
  field: ProposalFieldConfig,
  value: DraftValue | undefined
): unknown => {
  if (field.kind === 'boolean') {
    return Boolean(value)
  }
  const text = String(value ?? '').trim()
  if (field.kind === 'number') {
    if (text === '') return null
    const parsed = Number.parseFloat(text.replace(/,/g, ''))
    return Number.isNaN(parsed) ? null : parsed
  }
  if (field.kind === 'tags') {
    return text
      .split(',')
      .map((part) => part.trim())
      .filter(Boolean)
  }
  if (field.kind === 'json') {
    if (text === '') return null
    try {
      return JSON.parse(text)
    } catch {
      return text
    }
  }
  return text
}

export const buildEditPatch = (
  item: ProposalItemView,
  draftValues: Record<string, DraftValue>,
  initialDraftValues: Record<string, DraftValue>
): Record<string, unknown> | null => {
  const patch: Record<string, unknown> = {}
  for (const field of editableFieldsForItem(item)) {
    const draftValue = comparableDraftValue(field, draftValues[field.key])
    const initialValue = comparableDraftValue(field, initialDraftValues[field.key])
    if (draftValue === initialValue) {
      continue
    }
    patch[field.key] = parseDraftValue(field, draftValues[field.key])
  }
  if (item.action_type === 'category_change') {
    if (patch.parent_id === '') patch.parent_id = null
    return Object.keys(patch).length > 0 ? { change: patch } : null
  }
  if (item.action_type === 'update_subscription') {
    return Object.keys(patch).length > 0 ? patch : null
  }
  return Object.keys(patch).length > 0 ? patch : null
}
