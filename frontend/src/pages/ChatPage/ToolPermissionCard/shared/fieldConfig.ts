import type { ProposalItemView } from '../../proposals/types'
import type { ProposalFieldConfig } from './types'

export const TRANSACTION_FIELDS: readonly ProposalFieldConfig[] = [
  { key: 'description', label: 'Description', kind: 'text' },
  { key: 'type', label: 'Type', kind: 'select', options: ['expense', 'income', 'transfer'] },
  { key: 'amount', label: 'Amount', kind: 'number' },
  { key: 'currency', label: 'Currency', kind: 'text' },
  { key: 'date', label: 'Date', kind: 'date' },
  { key: 'source_account_id', label: 'Source Account', kind: 'text' },
  { key: 'destination_account_id', label: 'Destination Account', kind: 'text' },
  { key: 'category_id', label: 'Category', kind: 'text' },
  { key: 'tags', label: 'Tags', kind: 'tags' },
]

export const INSTALLMENT_DISPLAY_FIELDS: readonly ProposalFieldConfig[] = [
  { key: 'installments_total', label: 'Installments', kind: 'number' },
  { key: 'start_date', label: 'Start Date', kind: 'date' },
  { key: 'settle_date', label: 'Settle Date', kind: 'date' },
  { key: 'first_due_date', label: 'First Due Date', kind: 'date' },
  { key: 'first_payment_date', label: 'First Payment Date', kind: 'date' },
  { key: 'next_due_date', label: 'Next Due Date', kind: 'date' },
  { key: 'account_id', label: 'Account', kind: 'text' },
  { key: 'category_id', label: 'Category', kind: 'text' },
  { key: 'tags', label: 'Tags', kind: 'tags' },
  { key: 'fee_total', label: 'Fee Total', kind: 'number' },
  { key: 'fee_per_period', label: 'Fee Per Period', kind: 'number' },
  { key: 'auto_post', label: 'Auto Post', kind: 'boolean' },
  { key: 'exclude_from_budget', label: 'Exclude From Budget', kind: 'boolean' },
  { key: 'exclude_from_ei', label: 'Exclude From EI', kind: 'boolean' },
  { key: 'notes', label: 'Notes', kind: 'text' },
]

export const EDITABLE_FIELDS_BY_ACTION: Record<string, readonly ProposalFieldConfig[]> = {
  create_transaction: TRANSACTION_FIELDS,
  create_subscription: [
    { key: 'name', label: 'Name', kind: 'text' },
    { key: 'amount', label: 'Amount', kind: 'number' },
    { key: 'currency', label: 'Currency', kind: 'text' },
    {
      key: 'frequency',
      label: 'Frequency',
      kind: 'select',
      options: ['weekly', 'monthly', 'quarterly', 'yearly'],
    },
    { key: 'billing_anchor_date', label: 'Billing Anchor Date', kind: 'date' },
    { key: 'account_id', label: 'Account', kind: 'text' },
    { key: 'category_id', label: 'Category', kind: 'text' },
    { key: 'tags', label: 'Tags', kind: 'tags' },
    { key: 'auto_post', label: 'Auto Post', kind: 'boolean' },
    { key: 'active', label: 'Active', kind: 'boolean' },
    { key: 'source_url', label: 'Source URL', kind: 'text' },
  ],
  update_subscription: [
    { key: 'name', label: 'Name', kind: 'text' },
    { key: 'source_url', label: 'Source URL', kind: 'text' },
    { key: 'amount', label: 'Amount', kind: 'number' },
    { key: 'currency', label: 'Currency', kind: 'text' },
    {
      key: 'frequency',
      label: 'Frequency',
      kind: 'select',
      options: ['weekly', 'monthly', 'quarterly', 'yearly'],
    },
    { key: 'billing_anchor_date', label: 'Billing Anchor Date', kind: 'date' },
    { key: 'category_id', label: 'Category', kind: 'text' },
    { key: 'account_id', label: 'Account', kind: 'text' },
    { key: 'tags', label: 'Tags', kind: 'tags' },
    { key: 'auto_post', label: 'Auto Post', kind: 'boolean' },
  ],
  create_installment: [
    { key: 'name', label: 'Name', kind: 'text' },
    { key: 'total_amount', label: 'Total Amount', kind: 'number' },
    { key: 'currency', label: 'Currency', kind: 'text' },
    {
      key: 'frequency',
      label: 'Frequency',
      kind: 'select',
      options: ['weekly', 'monthly', 'quarterly', 'yearly'],
    },
    { key: 'installments_total', label: 'Installments', kind: 'number' },
    { key: 'installment_amount', label: 'Installment Amount', kind: 'number' },
    { key: 'start_date', label: 'Start Date', kind: 'date' },
    { key: 'account_id', label: 'Account', kind: 'text' },
    { key: 'category_id', label: 'Category', kind: 'text' },
    { key: 'tags', label: 'Tags', kind: 'tags' },
    { key: 'original_amount', label: 'Original Amount', kind: 'number' },
    { key: 'fee_total', label: 'Fee Total', kind: 'number' },
    { key: 'fee_per_period', label: 'Fee Per Period', kind: 'number' },
    { key: 'source_transaction_id', label: 'Source Transaction', kind: 'text' },
    { key: 'auto_post', label: 'Auto Post', kind: 'boolean' },
    { key: 'exclude_from_budget', label: 'Exclude From Budget', kind: 'boolean' },
    { key: 'exclude_from_ei', label: 'Exclude From EI', kind: 'boolean' },
    { key: 'notes', label: 'Notes', kind: 'text' },
  ],
  savings_transfer: [
    { key: 'piggy_bank_id', label: 'Goal', kind: 'text' },
    { key: 'amount', label: 'Amount', kind: 'number' },
    { key: 'direction', label: 'Direction', kind: 'select', options: ['add', 'remove'] },
    { key: 'from_account_id', label: 'From Account', kind: 'text' },
    { key: 'to_account_id', label: 'To Account', kind: 'text' },
  ],
}

export const editableFieldsForItem = (item: ProposalItemView): readonly ProposalFieldConfig[] =>
  EDITABLE_FIELDS_BY_ACTION[item.action_type] ?? []
