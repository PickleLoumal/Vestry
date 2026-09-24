import type { ProposalItemView } from '../../proposals/types'
import type { ProposalFieldConfig } from './types'

export const TRANSACTION_FIELDS: readonly ProposalFieldConfig[] = [
  { key: 'description', label: 'Description', kind: 'text' },
  { key: 'type', label: 'Type', kind: 'select', options: ['expense', 'income', 'transfer'] },
  { key: 'amount', label: 'Amount', kind: 'number' },
  { key: 'currency', label: 'Currency', kind: 'text' },
  { key: 'settled_amount', label: 'Settled amount', kind: 'number' },
  { key: 'settled_currency', label: 'Settled currency', kind: 'text' },
  { key: 'date', label: 'Date', kind: 'date' },
  { key: 'source_account_id', label: 'Source Account', kind: 'text' },
  { key: 'destination_account_id', label: 'Destination Account', kind: 'text' },
  { key: 'category_id', label: 'Category', kind: 'text' },
  { key: 'tags', label: 'Tags', kind: 'tags' },
]

export const INSTALLMENT_DISPLAY_FIELDS: readonly ProposalFieldConfig[] = [
  { key: 'installments_total', label: 'Installments', kind: 'number' },
  { key: 'installments_paid', label: 'Already Paid', kind: 'number' },
  { key: 'start_date', label: 'Start Date', kind: 'date' },
  { key: 'origin', label: 'Origin', kind: 'text' },
  { key: 'start_date', label: 'First Due Date', kind: 'date' },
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
  category_change: [
    { key: 'name', label: 'Name', kind: 'text' },
    { key: 'category_type', label: 'Type', kind: 'select', options: ['expense', 'income'] },
    { key: 'parent_id', label: 'Parent category', kind: 'text' },
  ],
  create_transaction: TRANSACTION_FIELDS,
  revise_transaction: [
    ...TRANSACTION_FIELDS,
    { key: 'exclude_from_budget', label: 'Exclude from budget', kind: 'boolean' },
    { key: 'exclude_from_ei', label: 'Exclude from income / expenses', kind: 'boolean' },
  ],
  create_subscription: [
    { key: 'name', label: 'Name', kind: 'text' },
    { key: 'amount', label: 'Amount', kind: 'number' },
    { key: 'currency', label: 'Currency', kind: 'text' },
    { key: 'as_of', label: 'Business Date', kind: 'date' },
    { key: 'schedule', label: 'Schedule', kind: 'json' },
    { key: 'account_id', label: 'Account', kind: 'text' },
    { key: 'category_id', label: 'Category', kind: 'text' },
    { key: 'tags', label: 'Tags', kind: 'tags' },
    { key: 'auto_post', label: 'Auto Post', kind: 'boolean' },
    { key: 'source_url', label: 'Source URL', kind: 'text' },
  ],
  update_subscription: [
    { key: 'patch', label: 'Metadata changes', kind: 'json' },
    { key: 'schedule_change', label: 'Schedule change', kind: 'json' },
    { key: 'active', label: 'Active', kind: 'boolean' },
  ],
  create_installment: [
    { key: 'name', label: 'Name', kind: 'text' },
    {
      key: 'amount_basis',
      label: 'Amount Basis',
      kind: 'select',
      options: [
        'repayment_total',
        'repayment_per_period',
        'principal_total',
        'principal_per_period',
      ],
    },
    { key: 'amount', label: 'Source Amount', kind: 'number' },
    {
      key: 'fee_basis',
      label: 'Fee Basis',
      kind: 'select',
      options: ['none', 'total', 'per_period'],
    },
    { key: 'fee_amount', label: 'Source Fee', kind: 'number' },
    { key: 'currency', label: 'Currency', kind: 'text' },
    {
      key: 'frequency',
      label: 'Frequency',
      kind: 'select',
      options: ['weekly', 'monthly', 'quarterly', 'yearly'],
    },
    { key: 'installments_total', label: 'Installments', kind: 'number' },
    { key: 'installments_paid', label: 'Already Paid', kind: 'number' },
    { key: 'regular_payment_amount', label: 'Confirmed Regular Payment', kind: 'number' },
    { key: 'start_date', label: 'Start Date', kind: 'date' },
    { key: 'account_id', label: 'Account', kind: 'text' },
    { key: 'category_id', label: 'Category', kind: 'text' },
    { key: 'tags', label: 'Tags', kind: 'tags' },
    { key: 'source_transaction_id', label: 'Source Transaction', kind: 'text' },
    { key: 'auto_post', label: 'Auto Post', kind: 'boolean' },
    { key: 'exclude_from_budget', label: 'Exclude From Budget', kind: 'boolean' },
    { key: 'exclude_from_ei', label: 'Exclude From EI', kind: 'boolean' },
    { key: 'notes', label: 'Notes', kind: 'text' },
  ],
  create_goal: [{ key: 'definition', label: 'Definition', kind: 'json' }],
  revise_goal_definition: [{ key: 'definition', label: 'Definition', kind: 'json' }],
  transition_goal_lifecycle: [
    {
      key: 'to_state',
      label: 'Lifecycle',
      kind: 'select',
      options: ['active', 'paused', 'archived'],
    },
    { key: 'reason', label: 'Reason', kind: 'text' },
  ],
  contribute_goal_funds: [
    { key: 'source_account_id', label: 'Source account', kind: 'text' },
    { key: 'amount', label: 'Amount', kind: 'number' },
    { key: 'settled_amount', label: 'Settled amount', kind: 'number' },
    { key: 'executed_fx_rate', label: 'FX rate', kind: 'number' },
    { key: 'fx_fee_amount', label: 'FX fee', kind: 'number' },
  ],
  release_goal_funds: [
    { key: 'destination_account_id', label: 'Destination account', kind: 'text' },
    { key: 'amount', label: 'Amount', kind: 'number' },
    { key: 'settled_amount', label: 'Settled amount', kind: 'number' },
    { key: 'executed_fx_rate', label: 'FX rate', kind: 'number' },
    { key: 'fx_fee_amount', label: 'FX fee', kind: 'number' },
  ],
  bind_goal_funding: [
    {
      key: 'funding_mode',
      label: 'Funding mode',
      kind: 'select',
      options: ['existing', 'virtual'],
    },
    { key: 'existing_account_id', label: 'Existing account', kind: 'text' },
  ],
  rebind_goal_funding: [
    {
      key: 'funding_mode',
      label: 'Funding mode',
      kind: 'select',
      options: ['existing', 'virtual'],
    },
    { key: 'existing_account_id', label: 'Existing account', kind: 'text' },
    { key: 'reason', label: 'Reason', kind: 'text' },
  ],
  unbind_goal_funding: [{ key: 'reason', label: 'Reason', kind: 'text' }],
  archive_goal: [
    { key: 'replacement_account_ids', label: 'Replacement accounts', kind: 'json' },
    { key: 'fx_overrides', label: 'FX overrides', kind: 'json' },
  ],
}

export const editableFieldsForItem = (item: ProposalItemView): readonly ProposalFieldConfig[] =>
  item.action_type === 'category_change' &&
  (item.current_revision.payload.change as { action?: string })?.action === 'delete'
    ? []
    : (EDITABLE_FIELDS_BY_ACTION[item.action_type] ?? [])
