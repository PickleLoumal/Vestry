import { Fragment, type ReactNode, useEffect, useMemo, useState } from 'react'

import type { VariantProps } from 'class-variance-authority'
import { Pencil, Trash2 } from 'lucide-react'

import { SubscriptionBrandMark } from '@/components/subscriptions/SubscriptionBrandMark'
import { daysUntil } from '@/components/subscriptions/utils'
import { useAccountsForType } from '@/components/transactions/api'
import { buildCategoryTree } from '@/components/transactions/categoryUi'
import type {
  AccountsForTypeResponse,
  CategoryOption,
  TransactionType,
} from '@/components/transactions/types'
import {
  resolveBusinessTagOptions,
  useTransactionBusinessTags,
} from '@/components/transactions/useTransactionBusinessTags'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/Card'
import { Badge, badgeVariants } from '@/components/ui/badge'
import { Checkbox } from '@/components/ui/checkbox'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Separator } from '@/components/ui/separator'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { FactSpan } from '@/components/widgets/FactSpan'
import { cn } from '@/lib/utils'
import { useListCategoriesCategoriesGet } from '@/shared/api'
import type { FactRow, VerifiedClaim } from '@/shared/api/streaming'
import { ledgerBusinessTagCoveredByOptions } from '@/shared/businessTags'

import { proposalRowDisplayMeta } from './proposalTableDisplay'
import type { ProposalGroupView, ProposalItemView, ToolPermissionState } from './types'

type DraftValue = boolean | string
type ProposalFieldKind = 'boolean' | 'date' | 'number' | 'select' | 'tags' | 'text'
type ProposalFieldConfig = {
  key: string
  label: string
  kind: ProposalFieldKind
  options?: readonly string[]
}
type ProposalFieldRow = ProposalFieldConfig & {
  value: string
}

type PermissionCardProps = {
  permission: ToolPermissionState
  onDecision?: (callId: string, approved: boolean) => Promise<void> | void
  proposalGroup?: never
}

type ProposalCardProps = {
  proposalGroup: ProposalGroupView
  messageId: number
  canAct: boolean
  facts?: FactRow[]
  verifiedClaims?: VerifiedClaim[]
  selectedFactId?: string | null
  onFactSelect?: (factId: string) => void
  onApproveProposalGroup?: (
    messageId: number,
    groupId: string,
    version: number
  ) => Promise<void> | void
  onApproveProposalGroupItem?: (
    messageId: number,
    groupId: string,
    itemId: string,
    version: number,
    patch: Record<string, unknown>,
    supersedePendingSiblings: boolean
  ) => Promise<void> | void
  onRejectProposalGroup?: (
    messageId: number,
    groupId: string,
    version: number
  ) => Promise<void> | void
  onEditProposalGroupItem?: (
    messageId: number,
    groupId: string,
    itemId: string,
    version: number,
    patch: Record<string, unknown>
  ) => Promise<void> | void
  permission?: never
  onDecision?: never
}

export type ToolPermissionCardProps = PermissionCardProps | ProposalCardProps

const PERMISSION_FIELD_ORDER = [
  'type',
  'amount',
  'currency',
  'description',
  'date',
  'source_account_id',
  'destination_account_id',
  'category_id',
  'tags',
] as const

const TRANSACTION_FIELDS: readonly ProposalFieldConfig[] = [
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

const INSTALLMENT_DISPLAY_FIELDS: readonly ProposalFieldConfig[] = [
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

const EDITABLE_FIELDS_BY_ACTION: Record<string, readonly ProposalFieldConfig[]> = {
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

const SUBSCRIPTION_CURRENCY_OPTIONS = ['HKD', 'USD', 'CNY', 'EUR', 'GBP', 'JPY', 'SGD', 'AUD']

const humanizeKey = (key: string): string =>
  key
    .split('_')
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(' ')

const sortArgumentEntries = (entries: [string, unknown][]): [string, unknown][] => {
  const weight = new Map<string, number>(PERMISSION_FIELD_ORDER.map((key, index) => [key, index]))
  return [...entries].sort((a, b) => {
    const wa = weight.get(a[0]) ?? PERMISSION_FIELD_ORDER.length
    const wb = weight.get(b[0]) ?? PERMISSION_FIELD_ORDER.length
    if (wa !== wb) {
      return wa - wb
    }
    return a[0].localeCompare(b[0])
  })
}

const formatCellValue = (key: string, value: unknown): string => {
  if (value === null || value === undefined || value === '') {
    return '—'
  }
  if (typeof value === 'boolean') {
    return value ? 'Yes' : 'No'
  }
  if (Array.isArray(value)) {
    const parts = value.map((item) => String(item).trim()).filter(Boolean)
    return parts.length > 0 ? parts.join(', ') : '—'
  }
  if (typeof value === 'number') {
    if (key === 'amount' || key.endsWith('_amount') || key.endsWith('_total')) {
      return value.toLocaleString(undefined, {
        minimumFractionDigits: 0,
        maximumFractionDigits: 2,
      })
    }
    return String(value)
  }
  return String(value)
}

const displayArgumentEntries = (permission: ToolPermissionState): [string, unknown][] => {
  const raw = permission.arguments ?? {}
  let merged: Record<string, unknown> = { ...raw }
  if (
    permission.toolName === 'propose_transaction' &&
    !Object.prototype.hasOwnProperty.call(merged, 'tags')
  ) {
    merged = { ...merged, tags: null }
  }
  return sortArgumentEntries(Object.entries(merged))
}

const permissionStatusLabel = (status: ToolPermissionState['status']): string => {
  switch (status) {
    case 'pending':
      return 'Pending approval'
    case 'denied':
      return 'Denied'
    case 'passthrough':
      return 'Bypassed'
    case 'allowed':
      return 'Authorized'
  }
}

const permissionStatusBadgeClass = (status: ToolPermissionState['status']): string => {
  switch (status) {
    case 'pending':
      /** Light surface only — chat shell is always white; avoid OS `dark:` flipping pills. */
      return 'border-zinc-200/80 bg-zinc-50 text-zinc-800'
    case 'denied':
      return 'border-border bg-muted/60 text-muted-foreground'
    case 'passthrough':
      return 'border-transparent bg-muted text-muted-foreground'
    case 'allowed':
      return 'border-transparent bg-secondary text-secondary-foreground'
  }
}

const proposalStatusLabel = (status: string): string => {
  if (status === 'approved') return 'Approved'
  if (status === 'rejected') return 'Rejected'
  if (status === 'failed') return 'Failed'
  if (status === 'partially_approved') return 'Partially approved'
  if (status === 'expired') return 'Expired'
  return 'Pending review'
}

type ProposalBadgeVariant = NonNullable<VariantProps<typeof badgeVariants>['variant']>

const proposalStatusBadgeVariant = (status: string): ProposalBadgeVariant => {
  if (status === 'approved') return 'secondary'
  if (status === 'rejected' || status === 'failed' || status === 'expired') return 'muted'
  if (status === 'partially_approved') return 'partial'
  return 'warning'
}

const proposalKindLabel = (group: ProposalGroupView): string => {
  if (group.kind === 'transaction_batch') {
    return group.items.length > 1 ? 'Transaction batch' : 'Transaction proposal'
  }
  if (group.kind === 'budget_plan') return 'Budget plan'
  if (group.kind === 'create_subscription') return 'Subscription proposal'
  if (group.kind === 'subscription_change') return 'Subscription changes'
  if (group.kind === 'create_installment') return 'Installment proposal'
  if (group.kind === 'savings_transfer') return 'Savings transfer proposal'
  return humanizeKey(group.kind)
}

/** Same bucket rules as `buildCategoryTree` (transfer → expense categories in UI). */
const transactionCategoryBucket = (txnType: string): 'income' | 'expense' =>
  String(txnType ?? '')
    .trim()
    .toLowerCase() === 'income'
    ? 'income'
    : 'expense'

const editableFieldsForItem = (item: ProposalItemView): readonly ProposalFieldConfig[] =>
  EDITABLE_FIELDS_BY_ACTION[item.action_type] ?? []

const asRecord = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}

const itemPrimarySummary = (item: ProposalItemView): string => {
  const payload = item.current_revision.payload
  const named = payload.description ?? payload.name ?? item.current_revision.summary
  return typeof named === 'string' && named.trim().length > 0
    ? named.trim()
    : item.current_revision.summary || humanizeKey(item.action_type)
}

const itemAmountSummary = (item: ProposalItemView): string | null => {
  const payload = item.current_revision.payload
  const amountKeys = ['amount', 'total_amount', 'installment_amount'] as const
  for (const key of amountKeys) {
    const value = payload[key]
    if (typeof value === 'number') {
      const currency = typeof payload.currency === 'string' ? payload.currency.trim() : ''
      return `${formatCellValue(key, value)}${currency ? ` ${currency}` : ''}`
    }
  }
  return null
}

type InvoiceLineMeta = {
  description: string
  descriptionNote?: string
  /** Budget / ledger tags shown in the line-item column (expense & income only). */
  tagLabels: string[]
  tagsApplicable: boolean
  typeLabel: string
  dateLabel: string
  amountDisplay: string
  amountNumeric: number | null
  currency: string | null
  transactionType: TransactionType | 'other'
}

type InvoiceSectionSubtotal = {
  transactionType: 'income' | 'expense'
  amount: number
  currency: string
}

type InvoiceLineView = {
  item: ProposalItemView
  line: InvoiceLineMeta
}

const groupInvoiceLinesByDirectionalSection = (lines: InvoiceLineView[]): InvoiceLineView[] => {
  const sectionOrder: Array<'income' | 'expense'> = []
  const sections: Record<'income' | 'expense', InvoiceLineView[]> = {
    income: [],
    expense: [],
  }

  for (const row of lines) {
    if (row.line.transactionType !== 'income' && row.line.transactionType !== 'expense') {
      return lines
    }
    const type = row.line.transactionType
    if (sections[type].length === 0) {
      sectionOrder.push(type)
    }
    sections[type].push(row)
  }

  if (sectionOrder.length < 2) {
    return lines
  }

  return sectionOrder.flatMap((type) => sections[type])
}

const invoiceTypeBadgeClass = (transactionType: InvoiceLineMeta['transactionType']): string => {
  switch (transactionType) {
    case 'income':
      return 'border-emerald-200 bg-emerald-50 text-emerald-700'
    case 'expense':
      return 'border-rose-200 bg-rose-50 text-rose-700'
    case 'transfer':
      return 'border-zinc-200 bg-zinc-50 text-zinc-700'
    default:
      return 'border-border bg-background text-muted-foreground'
  }
}

const invoiceAmountClass = (transactionType: InvoiceLineMeta['transactionType']): string => {
  switch (transactionType) {
    case 'income':
      return 'text-emerald-600'
    case 'expense':
      return 'text-rose-600'
    default:
      return 'text-foreground'
  }
}

const signedAmountDisplay = (
  amount: number,
  currency: string,
  transactionType: TransactionType
): string => {
  const sign = transactionType === 'income' ? '+' : transactionType === 'expense' ? '-' : ''
  return `${sign}${formatCellValue('amount', amount)} ${currency}`
}

/** Prefer backend-resolved display names for account/category; hide the raw `*_display` helper keys. */
const SUBSCRIPTION_DISPLAY_KEY_BY_ID: Record<string, string> = {
  account_id: 'account_display',
  category_id: 'category_display',
}

const formatSubscriptionDetailFields = (value: unknown): string => {
  const record = asRecord(value)
  const entries = Object.entries(record).filter(
    ([key]) => key !== 'id' && key !== 'account_display' && key !== 'category_display'
  )
  return entries
    .map(([key, fieldValue]) => {
      const displayKey = SUBSCRIPTION_DISPLAY_KEY_BY_ID[key]
      if (displayKey) {
        const display = record[displayKey]
        if (typeof display === 'string' && display.trim().length > 0) {
          return `${humanizeKey(key)} ${display.trim()}`
        }
      }
      return `${humanizeKey(key)} ${formatCellValue(key, fieldValue)}`
    })
    .join(' · ')
}

const subscriptionChangeDescriptionNote = (item: ProposalItemView): string | undefined => {
  const details = item.current_revision.details as Record<string, unknown>
  const current = asRecord(details.current_subscription)
  const parts: string[] = []
  const currentName =
    typeof current.name === 'string' && current.name.trim() ? current.name.trim() : ''
  const currentFields = formatSubscriptionDetailFields(current)
  if (currentName) {
    parts.push(`Current: ${currentName}`)
  } else if (currentFields) {
    parts.push(`Current: ${currentFields}`)
  }
  const before = formatSubscriptionDetailFields(details.before)
  if (before) {
    parts.push(`Before: ${before}`)
  }
  const after = formatSubscriptionDetailFields(details.after)
  if (after) {
    parts.push(`After: ${after}`)
  }
  if (typeof details.guardrail === 'string' && details.guardrail.trim()) {
    parts.push(details.guardrail.trim())
  }
  return parts.length > 0 ? parts.join(' · ') : undefined
}

const subscriptionActionLabel = (actionType: string): string => {
  if (actionType === 'create_subscription') return 'Create'
  if (actionType === 'update_subscription') return 'Update'
  if (actionType === 'pause_subscription') return 'Pause'
  if (actionType === 'resume_subscription') return 'Resume'
  if (actionType === 'delete_subscription') return 'Delete'
  return humanizeKey(actionType)
}

/** Resolve the human-readable subscription name (never the raw UUID summary). */
const subscriptionDisplayName = (item: ProposalItemView): string => {
  const details = asRecord(item.current_revision.details)
  const current = asRecord(details.current_subscription)
  const candidates = [current.name, item.current_revision.payload.name, details.name]
  for (const candidate of candidates) {
    if (typeof candidate === 'string' && candidate.trim().length > 0) {
      return candidate.trim()
    }
  }
  return itemPrimarySummary(item)
}

/** Source URL used to resolve the subscription brand icon (favicon / App Store). */
const subscriptionSourceUrl = (item: ProposalItemView): string | null => {
  const details = asRecord(item.current_revision.details)
  const current = asRecord(details.current_subscription)
  const candidates = [
    current.source_url,
    item.current_revision.payload.source_url,
    details.source_url,
  ]
  for (const candidate of candidates) {
    if (typeof candidate === 'string' && candidate.trim().length > 0) {
      return candidate.trim()
    }
  }
  return null
}

const subscriptionStoredIconUrl = (item: ProposalItemView): string | null => {
  const details = asRecord(item.current_revision.details)
  const current = asRecord(details.current_subscription)
  const candidates = [current.icon_url, item.current_revision.payload.icon_url, details.icon_url]
  for (const candidate of candidates) {
    if (typeof candidate === 'string' && candidate.trim().length > 0) {
      return candidate.trim()
    }
  }
  return null
}

const SUBSCRIPTION_DIFF_FIELD_LABEL: Record<string, string> = {
  name: 'Name',
  amount: 'Amount',
  currency: 'Currency',
  frequency: 'Billing cycle',
  billing_anchor_date: 'Billing date',
  account_id: 'Account',
  category_id: 'Category',
  tags: 'Tags',
  auto_post: 'Auto-post',
  active: 'Status',
  source_url: 'Source',
}

/** Keys that are display helpers or internal markers — never shown as their own diff row. */
const SUBSCRIPTION_DIFF_HIDDEN_KEYS = new Set([
  'id',
  'account_display',
  'category_display',
  'deleted',
])

const subscriptionDetailCurrency = (item: ProposalItemView): string => {
  const details = asRecord(item.current_revision.details)
  const current = asRecord(details.current_subscription)
  const after = asRecord(details.after)
  const before = asRecord(details.before)
  for (const source of [current, after, before]) {
    if (typeof source.currency === 'string' && source.currency.trim().length > 0) {
      return source.currency.trim()
    }
  }
  const payloadCurrency = item.current_revision.payload.currency
  return typeof payloadCurrency === 'string' && payloadCurrency.trim().length > 0
    ? payloadCurrency.trim()
    : ''
}

/** Format a single subscription field for display, resolving UUIDs to names. */
const subscriptionFieldDisplayValue = (
  key: string,
  record: Record<string, unknown>,
  currency: string
): string | null => {
  if (key === 'active') {
    const value = record[key]
    if (value === null || value === undefined) return null
    return value ? 'Active' : 'Paused'
  }
  if (key === 'account_id' || key === 'category_id') {
    const display = record[`${key.replace('_id', '')}_display`]
    if (typeof display === 'string' && display.trim().length > 0) {
      return display.trim()
    }
  }
  const value = record[key]
  if (value === null || value === undefined || value === '') return null
  if (key === 'amount') {
    return `${formatCellValue('amount', value)}${currency ? ` ${currency}` : ''}`
  }
  if (key === 'frequency' && typeof value === 'string' && value.trim().length > 0) {
    return value.charAt(0).toUpperCase() + value.slice(1)
  }
  return formatCellValue(key, value)
}

type SubscriptionDiffRow = {
  key: string
  label: string
  before: string | null
  after: string | null
}

/** Short cadence suffix for the amount line (monthly → /month). */
const subscriptionCadenceSuffix = (frequency: unknown): string => {
  const raw = typeof frequency === 'string' ? frequency.trim().toLowerCase() : ''
  const map: Record<string, string> = {
    weekly: '/week',
    monthly: '/month',
    quarterly: '/quarter',
    yearly: '/year',
  }
  return map[raw] ?? (raw ? `/${raw}` : '')
}

/** Resulting (post-change) value for a field, with after → current → payload fallback. */
const subscriptionResultingRaw = (item: ProposalItemView, key: string): unknown => {
  const details = asRecord(item.current_revision.details)
  const after = asRecord(details.after)
  const current = asRecord(details.current_subscription)
  const payload = asRecord(item.current_revision.payload)
  for (const source of [after, current, payload, details]) {
    if (Object.prototype.hasOwnProperty.call(source, key) && source[key] !== undefined) {
      return source[key]
    }
  }
  return undefined
}

const subscriptionResultingDisplay = (item: ProposalItemView, key: string): string | null => {
  const details = asRecord(item.current_revision.details)
  const after = asRecord(details.after)
  const current = asRecord(details.current_subscription)
  const displayKey = `${key.replace('_id', '')}_display`
  for (const source of [after, current, details]) {
    const display = source[displayKey]
    if (typeof display === 'string' && display.trim().length > 0) {
      return display.trim()
    }
  }
  return null
}

/** Hero amount line: old value (struck) when amount changed, plus the resulting value. */
const subscriptionHeroAmount = (
  item: ProposalItemView
): { before: string | null; after: string | null; cadence: string } => {
  const details = asRecord(item.current_revision.details)
  const before = asRecord(details.before)
  const after = asRecord(details.after)
  const currency = subscriptionDetailCurrency(item)
  const cadence = subscriptionCadenceSuffix(subscriptionResultingRaw(item, 'frequency'))
  const fmt = (value: unknown): string | null =>
    typeof value === 'number'
      ? `${formatCellValue('amount', value)}${currency ? ` ${currency}` : ''}`
      : null
  const resulting = fmt(subscriptionResultingRaw(item, 'amount'))
  const amountChanged =
    item.action_type === 'update_subscription' &&
    Object.prototype.hasOwnProperty.call(after, 'amount')
  return {
    before: amountChanged ? fmt(before.amount) : null,
    after: resulting,
    cadence,
  }
}

/** Three-line date chip values from the resulting billing anchor date. */
const subscriptionBillingDate = (
  item: ProposalItemView
): { month: string; day: string; weekday: string } | null => {
  const raw = subscriptionResultingRaw(item, 'billing_anchor_date')
  if (typeof raw !== 'string' || raw.trim().length === 0) {
    return null
  }
  const parsed = new Date(raw)
  if (Number.isNaN(parsed.getTime())) {
    return null
  }
  return {
    month: parsed.toLocaleDateString('en-US', { month: 'short' }).toUpperCase(),
    day: String(parsed.getUTCDate()),
    weekday: parsed.toLocaleDateString('en-US', { weekday: 'short', timeZone: 'UTC' }),
  }
}

/** Fields rendered as badges — never duplicated as a bottom diff row. */
const SUBSCRIPTION_BADGE_KEYS = new Set(['frequency', 'auto_post', 'category_id'])

type SubscriptionBadgeState = 'none' | 'new' | 'changed'
type SubscriptionBadge = { key: string; label: string; state: SubscriptionBadgeState }

/** Whether a badge field is newly set (green) or modified (amber) in this update. */
const subscriptionBadgeState = (item: ProposalItemView, key: string): SubscriptionBadgeState => {
  if (item.action_type !== 'update_subscription') {
    return 'none'
  }
  const details = asRecord(item.current_revision.details)
  const after = asRecord(details.after)
  if (!Object.prototype.hasOwnProperty.call(after, key)) {
    return 'none'
  }
  const before = asRecord(details.before)
  return before[key] ? 'changed' : 'new'
}

/** Conditional context badges: frequency, auto-post, category, plus a status transition. */
const subscriptionBadges = (item: ProposalItemView): SubscriptionBadge[] => {
  const badges: SubscriptionBadge[] = []
  const frequency = subscriptionResultingRaw(item, 'frequency')
  if (typeof frequency === 'string' && frequency.trim().length > 0) {
    badges.push({
      key: 'frequency',
      label: frequency.charAt(0).toUpperCase() + frequency.slice(1),
      state: subscriptionBadgeState(item, 'frequency'),
    })
  }
  if (subscriptionResultingRaw(item, 'auto_post') === true) {
    badges.push({
      key: 'auto_post',
      label: 'Auto-post',
      state: subscriptionBadgeState(item, 'auto_post'),
    })
  }
  const category = subscriptionResultingDisplay(item, 'category_id')
  if (category) {
    badges.push({
      key: 'category',
      label: category,
      state: subscriptionBadgeState(item, 'category_id'),
    })
  }
  if (item.action_type === 'pause_subscription') {
    badges.push({ key: 'status', label: 'Active → Paused', state: 'none' })
  } else if (item.action_type === 'resume_subscription') {
    badges.push({ key: 'status', label: 'Paused → Active', state: 'none' })
  }
  return badges
}

/** Changed-field rows (old → new) for an update; badge fields and the hero/status are excluded. */
const buildSubscriptionChangedRows = (item: ProposalItemView): SubscriptionDiffRow[] => {
  if (item.action_type !== 'update_subscription') {
    return []
  }
  const details = asRecord(item.current_revision.details)
  const before = asRecord(details.before)
  const after = asRecord(details.after)
  const currency = subscriptionDetailCurrency(item)
  const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])].filter(
    (key) =>
      !SUBSCRIPTION_DIFF_HIDDEN_KEYS.has(key) &&
      key !== 'amount' &&
      key !== 'active' &&
      !SUBSCRIPTION_BADGE_KEYS.has(key)
  )
  return keys
    .map((key) => {
      const beforeValue = subscriptionFieldDisplayValue(key, before, currency)
      return {
        key,
        label: SUBSCRIPTION_DIFF_FIELD_LABEL[key] ?? humanizeKey(key),
        // An explicit change from an empty field reads "None" (struck), not a dash.
        before: beforeValue && beforeValue !== '—' ? beforeValue : 'None',
        after: subscriptionFieldDisplayValue(key, after, currency),
      }
    })
    .filter((row) => row.after !== null || row.before !== 'None')
}

/** Human relative label for a due date (e.g. "Today", "In 5 days", "2 weeks ago"). */
const formatRelativeDueDate = (iso: string): string => {
  const days = daysUntil(iso.slice(0, 10))
  if (days === 0) return 'Today'
  if (days === 1) return 'Tomorrow'
  if (days === -1) return 'Yesterday'
  const abs = Math.abs(days)
  const span =
    abs < 14
      ? `${abs} days`
      : abs < 60
        ? `${Math.round(abs / 7)} weeks`
        : abs < 365
          ? `${Math.round(abs / 30)} months`
          : `${Math.round(abs / 365)} years`
  return days > 0 ? `In ${span}` : `${span} ago`
}

/** Static current-value facts (account · tags) for fields that did not change. */
const buildSubscriptionFactRows = (item: ProposalItemView): SubscriptionDiffRow[] => {
  const details = asRecord(item.current_revision.details)
  const before = asRecord(details.before)
  const after = asRecord(details.after)
  const changed = new Set([...Object.keys(before), ...Object.keys(after)])
  const currency = subscriptionDetailCurrency(item)
  const source =
    item.action_type === 'create_subscription'
      ? { ...asRecord(item.current_revision.payload), ...details }
      : asRecord(details.current_subscription)
  const rows: SubscriptionDiffRow[] = []
  if (item.action_type !== 'delete_subscription' && item.action_type !== 'pause_subscription') {
    const dueRaw =
      subscriptionResultingRaw(item, 'next_due_date') ??
      subscriptionResultingRaw(item, 'billing_anchor_date')
    if (typeof dueRaw === 'string' && dueRaw.trim().length > 0) {
      const parsed = new Date(dueRaw)
      if (!Number.isNaN(parsed.getTime())) {
        rows.push({
          key: 'next_due_date',
          label: 'Next due',
          before: null,
          after: formatRelativeDueDate(dueRaw),
        })
      }
    }
  }
  for (const key of ['account_id', 'tags']) {
    if (item.action_type === 'update_subscription' && changed.has(key)) {
      continue
    }
    if (key === 'account_id') {
      const display = subscriptionResultingDisplay(item, 'account_id')
      if (!display) {
        continue
      }
      rows.push({ key, label: 'Account', before: null, after: display })
      continue
    }
    const value = subscriptionFieldDisplayValue(key, source, currency)
    if (value) {
      rows.push({
        key,
        label: SUBSCRIPTION_DIFF_FIELD_LABEL[key] ?? humanizeKey(key),
        before: null,
        after: value,
      })
    }
  }
  return rows
}

const subscriptionGuardrailNote = (item: ProposalItemView): string | null => {
  const details = asRecord(item.current_revision.details)
  return typeof details.guardrail === 'string' && details.guardrail.trim().length > 0
    ? details.guardrail.trim()
    : null
}

const buildInvoiceLineMeta = (item: ProposalItemView): InvoiceLineMeta => {
  const payload = item.current_revision.payload as Record<string, unknown>
  if (item.action_type === 'create_transaction') {
    const meta = proposalRowDisplayMeta(item)
    const amt = typeof payload.amount === 'number' ? payload.amount : null
    const cur =
      typeof payload.currency === 'string' && payload.currency.trim().length > 0
        ? payload.currency.trim()
        : 'HKD'
    const noteParts = [meta.categoryDisplay, meta.accountsDisplay].filter((x) => x && x !== '—')
    const txnType = String(payload.type ?? 'expense')
      .trim()
      .toLowerCase()
    const tagsApplicable = txnType !== 'transfer'
    let tagLabels: string[] = []
    if (tagsApplicable && meta.tagsDisplay.trim() && meta.tagsDisplay !== '—') {
      tagLabels = meta.tagsDisplay
        .split(',')
        .map((part) => part.trim())
        .filter(Boolean)
    }
    return {
      description: itemPrimarySummary(item),
      descriptionNote: noteParts.length > 0 ? noteParts.join(' · ') : undefined,
      tagLabels,
      tagsApplicable,
      typeLabel: meta.typeDisplay,
      dateLabel: meta.dateDisplay,
      amountDisplay: amt !== null ? signedAmountDisplay(amt, cur, txnType as TransactionType) : '—',
      amountNumeric: amt,
      currency: cur,
      transactionType:
        txnType === 'income' || txnType === 'expense' || txnType === 'transfer' ? txnType : 'other',
    }
  }
  if (item.action_type.endsWith('_subscription')) {
    const details = item.current_revision.details as Record<string, unknown>
    const current = asRecord(details.current_subscription)
    const after = asRecord(details.after)
    const patch = asRecord(payload.patch)
    const currency =
      typeof payload.currency === 'string'
        ? payload.currency
        : typeof after.currency === 'string'
          ? after.currency
          : typeof current.currency === 'string'
            ? current.currency
            : 'HKD'
    const amount =
      typeof payload.amount === 'number'
        ? payload.amount
        : typeof after.amount === 'number'
          ? after.amount
          : typeof patch.amount === 'number'
            ? patch.amount
            : null
    const dateLabel =
      typeof payload.billing_anchor_date === 'string'
        ? payload.billing_anchor_date
        : typeof after.billing_anchor_date === 'string'
          ? after.billing_anchor_date
          : typeof patch.billing_anchor_date === 'string'
            ? patch.billing_anchor_date
            : '—'
    return {
      description:
        item.action_type === 'create_subscription'
          ? itemPrimarySummary(item)
          : item.current_revision.summary,
      descriptionNote: subscriptionChangeDescriptionNote(item),
      tagLabels: [],
      tagsApplicable: false,
      typeLabel: subscriptionActionLabel(item.action_type),
      dateLabel,
      amountDisplay: amount !== null ? `${formatCellValue('amount', amount)} ${currency}` : '—',
      amountNumeric: amount,
      currency,
      transactionType: 'other',
    }
  }
  const fallback = itemAmountSummary(item)
  return {
    description: itemPrimarySummary(item),
    tagLabels: [],
    tagsApplicable: false,
    typeLabel: '—',
    dateLabel: '—',
    amountDisplay: fallback ?? '—',
    amountNumeric: null,
    currency: null,
    transactionType: 'other',
  }
}

const initialDraftValueForField = (
  item: ProposalItemView,
  field: ProposalFieldConfig
): DraftValue => {
  const payload = item.current_revision.payload
  const details = item.current_revision.details
  if (item.action_type === 'update_subscription') {
    const patch = asRecord(payload.patch)
    const after = asRecord(details.after)
    const current = asRecord(details.current_subscription)
    const value = Object.prototype.hasOwnProperty.call(patch, field.key)
      ? patch[field.key]
      : Object.prototype.hasOwnProperty.call(after, field.key)
        ? after[field.key]
        : Object.prototype.hasOwnProperty.call(current, field.key)
          ? current[field.key]
          : subscriptionResultingRaw(item, field.key)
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
  if (field.kind === 'tags') {
    const tagDraft = Array.isArray(payload.tags)
      ? payload.tags
          .map((entry) => String(entry).trim())
          .filter(Boolean)
          .join(', ')
      : ''
    return tagDraft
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

const comparableDraftValue = (
  field: ProposalFieldConfig,
  value: DraftValue | undefined
): string => {
  if (field.kind === 'boolean') {
    return value ? 'true' : 'false'
  }
  return String(value ?? '').trim()
}

const parseDraftValue = (field: ProposalFieldConfig, value: DraftValue | undefined): unknown => {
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
  return text
}

const buildEditPatch = (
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
  if (item.action_type === 'update_subscription') {
    return Object.keys(patch).length > 0
      ? { patch: { ...asRecord(item.current_revision.payload.patch), ...patch } }
      : null
  }
  return Object.keys(patch).length > 0 ? patch : null
}

const normalizedTagValues = (value: unknown): string[] => {
  if (Array.isArray(value)) {
    return value.map((entry) => String(entry).trim()).filter(Boolean)
  }
  if (typeof value === 'string') {
    return value
      .split(',')
      .map((entry) => entry.trim())
      .filter(Boolean)
  }
  return []
}

const ALLOWED_INSTALLMENT_FREQUENCIES = new Set(['weekly', 'monthly', 'yearly'])

function normalizeInstallmentFrequency(frequency: string): 'weekly' | 'monthly' | 'yearly' {
  const n = frequency.trim().toLowerCase()
  if (ALLOWED_INSTALLMENT_FREQUENCIES.has(n)) return n as 'weekly' | 'monthly' | 'yearly'
  return 'monthly'
}

function parseLocalDateOnly(iso: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso.trim())
  if (!m) return null
  const y = Number(m[1])
  const mo = Number(m[2])
  const d = Number(m[3])
  if (!Number.isFinite(y) || !Number.isFinite(mo) || !Number.isFinite(d)) return null
  const dt = new Date(y, mo - 1, d)
  if (dt.getFullYear() !== y || dt.getMonth() !== mo - 1 || dt.getDate() !== d) return null
  return dt
}

function addMonthsLocal(d: Date, months: number): Date {
  const year = d.getFullYear()
  const month = d.getMonth()
  const day = d.getDate()
  const totalMonths = month + months
  const newYear = year + Math.floor(totalMonths / 12)
  const newMonth = ((totalMonths % 12) + 12) % 12
  const dim = new Date(newYear, newMonth + 1, 0).getDate()
  return new Date(newYear, newMonth, Math.min(day, dim))
}

/** Mirrors `vestry.application.services.installments.advance_due_date` for proposal preview. */
function advanceInstallmentDueDate(current: Date, frequency: string): Date {
  const norm = normalizeInstallmentFrequency(frequency)
  if (norm === 'weekly') {
    const n = new Date(current)
    n.setDate(n.getDate() + 7)
    return n
  }
  if (norm === 'yearly') {
    return addMonthsLocal(current, 12)
  }
  return addMonthsLocal(current, 1)
}

function finalInstallmentDueDate(
  startDateIso: string | null,
  frequency: string,
  installmentsTotal: number | null
): Date | null {
  if (!startDateIso || !installmentsTotal || installmentsTotal < 1) return null
  const first = parseLocalDateOnly(startDateIso)
  if (!first) return null
  let due = first
  for (let i = 1; i < installmentsTotal; i++) {
    due = advanceInstallmentDueDate(due, frequency)
  }
  return due
}

const itemRequiresBudgetTag = (item: ProposalItemView, tagOptions: string[]): boolean => {
  if (
    (item.action_type !== 'create_transaction' && item.action_type !== 'create_installment') ||
    item.status !== 'pending'
  ) {
    return false
  }
  const type = String(item.current_revision.payload.type ?? '')
    .trim()
    .toLowerCase()
  if (item.action_type === 'create_transaction' && type === 'transfer') {
    return false
  }
  return !normalizedTagValues(item.current_revision.payload.tags).some((tag) =>
    ledgerBusinessTagCoveredByOptions(tag, tagOptions)
  )
}

const renderInstallmentCard = (
  proposalGroup: ProposalGroupView,
  item: ProposalItemView,
  isEditing: boolean,
  editableFields: readonly ProposalFieldConfig[],
  draftValues: Record<string, DraftValue>,
  setDraftValues: React.Dispatch<React.SetStateAction<Record<string, DraftValue>>>,
  startEdit: (item: ProposalItemView) => void,
  cancelEdit: () => void,
  saveEdit: (item: ProposalItemView) => Promise<void>,
  savingEdit: boolean,
  canEdit: boolean,
  ledger: ProposalLedgerDraftCtx,
  missingRequiredTag: boolean,
  policyTogglePending: { itemId: string; key: string } | null,
  onTogglePolicyField?: (fieldKey: string) => void | Promise<void>
) => {
  const payload = item.current_revision.payload as Record<string, unknown>
  const rows = isEditing ? buildDisplayRows(item) : buildInstallmentDisplayRows(item, ledger)

  const name = typeof payload.name === 'string' ? payload.name : itemPrimarySummary(item)
  const totalAmount = typeof payload.total_amount === 'number' ? payload.total_amount : null
  const currency = typeof payload.currency === 'string' ? payload.currency : 'HKD'
  const installmentsTotal =
    typeof payload.installments_total === 'number' ? payload.installments_total : null
  const frequency = typeof payload.frequency === 'string' ? payload.frequency : 'monthly'
  const installmentAmount =
    typeof payload.installment_amount === 'number' ? payload.installment_amount : null
  const feePerPeriod = typeof payload.fee_per_period === 'number' ? payload.fee_per_period : null
  const startDate = typeof payload.start_date === 'string' ? payload.start_date : null
  const conversionContext = payload.conversion_context as Record<string, unknown> | undefined
  const lastPeriodDue = finalInstallmentDueDate(startDate, frequency, installmentsTotal)

  const policyFields = [
    { key: 'auto_post', label: 'Auto Post', tooltip: 'Future due charges post automatically' },
    {
      key: 'exclude_from_budget',
      label: 'Exclude from Budget',
      tooltip: 'Future installment charges excluded from budget analytics',
    },
    {
      key: 'exclude_from_ei',
      label: 'Exclude from EI',
      tooltip: 'Future installment charges excluded from EI analytics',
    },
  ]
  const policyKeys = policyFields.map((pf) => pf.key)

  return (
    <div className="flex flex-col gap-6 pt-2">
      {/* Hero Section */}
      <div className="flex flex-col gap-4">
        <div className="flex items-start justify-between gap-4">
          <div className="flex flex-col gap-1.5">
            <h3 className="text-xl font-semibold tracking-tight text-zinc-900">{name}</h3>
            {isEditing && (
              <div className="flex flex-wrap items-center gap-2 mt-1">
                {installmentsTotal && (
                  <Badge
                    variant="secondary"
                    className="rounded-md bg-zinc-100 text-zinc-600 px-2 py-0.5 text-xs font-normal"
                  >
                    {installmentsTotal} periods
                  </Badge>
                )}
                {frequency && (
                  <Badge
                    variant="secondary"
                    className="rounded-md bg-zinc-100 text-zinc-600 px-2 py-0.5 text-xs font-normal capitalize"
                  >
                    {frequency}
                  </Badge>
                )}
              </div>
            )}
          </div>
          <div className="flex flex-col items-end gap-2">
            {item.status === 'pending' && canEdit && editableFields.length > 0 && !isEditing ? (
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                className="size-6 shrink-0 rounded-md text-muted-foreground hover:text-foreground [&_svg]:size-3"
                aria-label="Edit installment"
                onClick={() => startEdit(item)}
              >
                <Pencil />
              </Button>
            ) : null}
          </div>
        </div>
      </div>

      {/* Detail fields — read mode, directly under title (label left, value right) */}
      {!isEditing && (
        <div className="flex flex-col divide-y divide-zinc-100">
          {rows
            .filter(
              (r) =>
                ![
                  'name',
                  'total_amount',
                  'currency',
                  'installments_total',
                  'frequency',
                  'installment_amount',
                  'start_date',
                ].includes(r.key) && !policyKeys.includes(r.key)
            )
            .map((row) => {
              const displayValue = row.value
              if (displayValue === '—' || !displayValue) return null

              return (
                <div key={row.key} className="flex flex-row items-baseline gap-4 py-3">
                  <span className="w-40 shrink-0 text-[13px] font-medium text-zinc-500 sm:w-44">
                    {row.label}
                  </span>
                  <span
                    className={cn(
                      'min-w-0 flex-1 text-right text-sm text-zinc-900',
                      (row.key === 'amount' ||
                        row.key.endsWith('_amount') ||
                        row.key.endsWith('_total') ||
                        row.key.endsWith('_date')) &&
                        'tabular-nums font-medium'
                    )}
                  >
                    {displayValue}
                  </span>
                </div>
              )
            })}
        </div>
      )}

      {/* Policy options — read mode: clickable toggles when editable; edit mode: Checkbox row in form grid */}
      {!isEditing ? (
        <div className="flex flex-wrap gap-2">
          {policyFields.map((pf) => {
            const on = Boolean(payload[pf.key])
            const fieldEditable = editableFields.some((f) => f.key === pf.key)
            const interactive =
              Boolean(onTogglePolicyField) && canEdit && item.status === 'pending' && fieldEditable
            const thisItemPolicyBusy =
              policyTogglePending !== null && policyTogglePending.itemId === item.item_id
            const busy = thisItemPolicyBusy || savingEdit
            const badgeClass = cn(
              badgeVariants({ variant: on ? 'partial' : 'muted', size: 'sm' }),
              'px-3 py-1',
              on && 'border-transparent bg-zinc-900 text-white hover:bg-zinc-900/90',
              interactive && !busy && 'cursor-pointer',
              interactive && !busy && !on && 'hover:opacity-90',
              busy && 'pointer-events-none'
            )
            if (interactive && onTogglePolicyField) {
              return (
                <button
                  key={pf.key}
                  type="button"
                  className={cn(
                    badgeClass,
                    // badgeVariants 自带 focus:ring-2；点击后按钮仍获焦会留下粗环，这里去掉
                    'border-0 bg-clip-padding outline-none focus:ring-0 focus:ring-offset-0 focus-visible:ring-0 focus-visible:ring-offset-0'
                  )}
                  title={pf.tooltip}
                  aria-pressed={on}
                  disabled={busy}
                  onClick={() => {
                    void onTogglePolicyField(pf.key)
                  }}
                >
                  {pf.label}
                </button>
              )
            }
            return (
              <Badge
                key={pf.key}
                variant={on ? 'partial' : 'muted'}
                size="sm"
                title={pf.tooltip}
                className={cn('px-3 py-1', on && 'border-transparent bg-zinc-900 text-white')}
              >
                {pf.label}
              </Badge>
            )
          })}
        </div>
      ) : null}

      {/* Lifecycle Visualization (Read Mode) */}
      {!isEditing && (
        <div className="flex flex-col gap-8 py-4">
          <h4 className="text-[13px] font-medium text-zinc-900">Installment schedule</h4>

          <div className="relative flex flex-col gap-8">
            {/* Period #1 */}
            <div className="relative z-10 flex items-stretch gap-4">
              <div className="relative flex w-5 shrink-0 flex-col items-center">
                <div className="h-[6px] shrink-0" />
                <div className="relative z-10 flex size-[10px] shrink-0 items-center justify-center rounded-full bg-background ring-4 ring-white border border-zinc-900" />
                {installmentsTotal && installmentsTotal >= 2 ? (
                  <div className="absolute top-[16px] -bottom-[38px] flex w-px flex-col">
                    <div className="min-h-0 flex-[4] bg-zinc-900" />
                    <div className="min-h-0 flex-[1] border-l border-dashed border-zinc-300" />
                  </div>
                ) : null}
              </div>
              <div className="min-w-0 flex-1 flex flex-col gap-1 pb-1">
                <span className="text-[13px] font-medium text-zinc-900">Period #1</span>
                <span className="text-[15px] font-medium tabular-nums text-zinc-900">
                  {installmentAmount ? formatCellValue('amount', installmentAmount) : '—'}{' '}
                  {currency}
                </span>
                {feePerPeriod && feePerPeriod > 0 ? (
                  <span className="text-[11px] text-zinc-500 mt-0.5">
                    Includes {formatCellValue('amount', feePerPeriod)} {currency} fee
                  </span>
                ) : null}
                <span className="text-xs text-zinc-500 mt-0.5">
                  {startDate
                    ? new Date(startDate).toLocaleDateString(undefined, { dateStyle: 'medium' })
                    : '—'}
                </span>
              </div>
            </div>

            {/* Period #2 to N-1 (if > 2) */}
            {installmentsTotal && installmentsTotal > 2 ? (
              <div className="relative z-10 flex items-stretch gap-4">
                <div className="relative flex w-5 shrink-0 flex-col items-center">
                  <div className="h-[6px] shrink-0" />
                  <div className="relative z-10 flex size-[10px] shrink-0 items-center justify-center rounded-full bg-background ring-4 ring-white border border-zinc-900" />
                  <div className="absolute top-[16px] -bottom-[38px] flex w-px flex-col">
                    <div className="min-h-0 flex-1 border-l border-dashed border-zinc-300" />
                  </div>
                </div>
                <div className="min-w-0 flex-1 flex flex-col gap-1 pb-1">
                  <span className="text-[13px] font-medium text-zinc-900">
                    Period #2 to #{installmentsTotal - 1}
                  </span>
                  <span className="text-[15px] font-medium tabular-nums text-zinc-900">
                    {installmentAmount ? formatCellValue('amount', installmentAmount) : '—'}{' '}
                    {currency}
                  </span>
                  {feePerPeriod && feePerPeriod > 0 ? (
                    <span className="text-[11px] text-zinc-500 mt-0.5">
                      Includes {formatCellValue('amount', feePerPeriod)} {currency} fee
                    </span>
                  ) : null}
                  <span className="text-xs text-zinc-500 mt-0.5">
                    Regular {frequency ? frequency.replace('ly', '') : 'monthly'} payments
                  </span>
                </div>
              </div>
            ) : null}

            {/* Period #N */}
            {installmentsTotal && installmentsTotal >= 2 ? (
              <div className="relative z-10 flex items-start gap-4">
                <div className="relative flex w-5 shrink-0 flex-col items-center">
                  <div className="h-[6px] shrink-0" />
                  <div
                    className={cn(
                      'relative z-10 flex size-[10px] shrink-0 items-center justify-center rounded-full ring-4 ring-white',
                      installmentsTotal === 2
                        ? 'bg-background border border-zinc-900'
                        : 'bg-background border border-dashed border-zinc-300'
                    )}
                  />
                </div>
                <div className="min-w-0 flex-1 flex flex-col gap-1">
                  <span className="text-[13px] font-medium text-zinc-900">
                    Period #{installmentsTotal}
                  </span>
                  <span className="text-[11px] text-zinc-500 mb-0.5">
                    {lastPeriodDue
                      ? lastPeriodDue.toLocaleDateString(undefined, { dateStyle: 'medium' })
                      : '—'}
                  </span>
                  <span className="text-[15px] font-medium tabular-nums text-zinc-900">
                    {installmentAmount ? formatCellValue('amount', installmentAmount) : '—'}{' '}
                    {currency}
                  </span>
                  {feePerPeriod && feePerPeriod > 0 ? (
                    <span className="text-[11px] text-zinc-500 mt-0.5">
                      Includes {formatCellValue('amount', feePerPeriod)} {currency} fee
                    </span>
                  ) : null}
                  <span className="text-xs text-zinc-500 mt-0.5">Pending</span>
                </div>
              </div>
            ) : null}
          </div>

          <div className="flex justify-between items-center border-t border-zinc-100 pt-4">
            <span className="text-[13px] font-medium text-zinc-900">Total amount</span>
            <span className="text-base font-semibold tabular-nums text-zinc-900">
              {totalAmount ? formatCellValue('amount', totalAmount) : '—'} {currency}
            </span>
          </div>
        </div>
      )}

      {/* Form Grid (Edit Mode) */}
      {isEditing && (
        <div className="flex flex-col gap-6 pt-6 border-t border-zinc-100 mt-2">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-8 gap-y-6">
            {rows
              .filter((row) => !policyKeys.includes(row.key))
              .map((row) => {
                const isEditableRow = editableFields.some((f) => f.key === row.key)
                const draftValue = draftValues[row.key]

                return (
                  <div key={row.key} className="flex flex-col gap-2">
                    <label className="text-[13px] font-medium text-zinc-700">{row.label}</label>
                    {isEditableRow ? (
                      renderInstallmentDraftControl(
                        row,
                        draftValue ?? initialDraftValueForField(item, row),
                        (next) =>
                          setDraftValues((current) => ({
                            ...current,
                            [row.key]: next,
                          })),
                        savingEdit,
                        ledger
                      )
                    ) : (
                      <div className="flex h-10 w-full items-center rounded-md border border-zinc-200 bg-zinc-50 px-3 text-sm text-zinc-500 shadow-sm">
                        {row.value}
                      </div>
                    )}
                  </div>
                )
              })}

            <div
              className="flex flex-col gap-3 sm:col-span-2"
              role="group"
              aria-label="Posting and analytics options"
            >
              <span className="text-[13px] font-medium text-foreground">Posting and analytics</span>
              <div className="flex flex-wrap gap-2">
                {policyFields.map((pf) => {
                  const row = rows.find((r) => r.key === pf.key)
                  if (!row) {
                    return null
                  }
                  const isEditableRow = editableFields.some((f) => f.key === pf.key)
                  const draftValue = draftValues[row.key]
                  const checked = Boolean(
                    isEditableRow
                      ? (draftValue ?? initialDraftValueForField(item, row))
                      : payload[row.key]
                  )
                  const id = `installment-policy-edit-${item.item_id}-${pf.key}`
                  return (
                    <div
                      key={pf.key}
                      title={pf.tooltip}
                      className={cn(
                        'inline-flex items-center gap-2.5 rounded-full border px-3.5 py-2 transition-colors',
                        checked
                          ? 'border-border bg-background text-foreground shadow-sm'
                          : 'border-transparent bg-muted/60 text-muted-foreground',
                        isEditableRow && !savingEdit && 'hover:border-border'
                      )}
                    >
                      <Checkbox
                        id={id}
                        checked={checked}
                        disabled={!isEditableRow || savingEdit}
                        onCheckedChange={(state) => {
                          if (isEditableRow) {
                            setDraftValues((current) => ({ ...current, [pf.key]: state === true }))
                          }
                        }}
                      />
                      <Label
                        htmlFor={id}
                        className={cn(
                          'cursor-default text-xs font-medium text-inherit',
                          isEditableRow && !savingEdit && 'cursor-pointer'
                        )}
                      >
                        {pf.label}
                      </Label>
                    </div>
                  )
                })}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-4 pt-6 mt-2 border-t border-zinc-100">
            <div className="text-[13px] font-medium text-rose-500">
              {missingRequiredTag ? 'Please select a tag before saving.' : ''}
            </div>
            <div className="flex flex-wrap items-center justify-end gap-1.5">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-7 gap-1.5 px-1.5 text-[12px] font-normal text-zinc-500 hover:text-zinc-800"
                disabled={savingEdit}
                onClick={cancelEdit}
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant="default"
                size="sm"
                className="h-7 gap-1 rounded-md px-2.5 text-[12px] font-medium"
                disabled={savingEdit || missingRequiredTag}
                aria-busy={savingEdit}
                onClick={() => void saveEdit(item)}
              >
                {savingEdit ? 'Saving…' : 'Save changes'}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Conversion Context */}
      {!isEditing && conversionContext && (
        <div className="border-t border-zinc-100 pt-5 mt-2">
          <p className="text-xs text-zinc-500 flex items-center gap-2">
            <span className="size-1.5 rounded-full bg-zinc-300" />
            Converted from statement
            {typeof conversionContext.statement_note === 'string' ? (
              <span className="text-zinc-700 font-medium">{conversionContext.statement_note}</span>
            ) : (
              ''
            )}
            {typeof conversionContext.statement_amount === 'number' ? (
              <span className="tabular-nums bg-zinc-100 px-1.5 py-0.5 rounded text-zinc-600">
                {formatCellValue('amount', conversionContext.statement_amount)}
              </span>
            ) : (
              ''
            )}
          </p>
        </div>
      )}
    </div>
  )
}

const renderSubscriptionCard = (
  item: ProposalItemView,
  isEditing: boolean,
  editableFields: readonly ProposalFieldConfig[],
  draftValues: Record<string, DraftValue>,
  setDraftValues: React.Dispatch<React.SetStateAction<Record<string, DraftValue>>>,
  startEdit: (item: ProposalItemView) => void,
  cancelEdit: () => void,
  saveEdit: (item: ProposalItemView) => Promise<void>,
  savingEdit: boolean,
  canEdit: boolean,
  ledger: ProposalLedgerDraftCtx,
  missingRequiredTag: boolean
) => {
  const name = subscriptionDisplayName(item)
  const sourceUrl = subscriptionSourceUrl(item)
  const storedIconUrl = subscriptionStoredIconUrl(item)
  const isDelete = item.action_type === 'delete_subscription'
  const editable = editableFields.length > 0
  const hero = subscriptionHeroAmount(item)
  const billing = subscriptionBillingDate(item)
  const badges = subscriptionBadges(item)
  const bottomRowOrder: Record<string, number> = { next_due_date: 0, account_id: 1, tags: 2 }
  const bottomRows = [
    ...buildSubscriptionChangedRows(item),
    ...buildSubscriptionFactRows(item),
  ].sort((a, b) => (bottomRowOrder[a.key] ?? 3) - (bottomRowOrder[b.key] ?? 3))
  const guardrail = subscriptionGuardrailNote(item)
  const editableFieldByKey = new Map(editableFields.map((field) => [field.key, field]))
  const inlineEditableKeys = new Set([
    'name',
    'amount',
    'currency',
    'frequency',
    'account_id',
    'category_id',
    'tags',
    'auto_post',
  ])
  const editingExtraFields = isEditing
    ? editableFields.filter(
        (field) =>
          !inlineEditableKeys.has(field.key) &&
          field.key !== 'source_url' &&
          field.key !== 'active' &&
          field.key !== 'billing_anchor_date'
      )
    : []
  const showBottom =
    bottomRows.length > 0 || editingExtraFields.length > 0 || (isDelete && Boolean(guardrail))
  const editValue = (field: ProposalFieldConfig) =>
    draftValues[field.key] ?? initialDraftValueForField(item, field)
  const updateDraftValue = (field: ProposalFieldConfig, next: DraftValue) =>
    setDraftValues((current) => ({
      ...current,
      [field.key]: next,
    }))
  const renderInlineEditControl = (
    key: string,
    className?: string,
    fieldOverride?: ProposalFieldConfig
  ) => {
    const field = fieldOverride ?? editableFieldByKey.get(key)
    if (!isEditing || !field) return null
    return (
      <div className={cn('min-w-0', className)}>
        {renderSubscriptionDraftControl(
          field,
          editValue(field),
          (next) => updateDraftValue(field, next),
          savingEdit,
          ledger
        )}
      </div>
    )
  }
  const amountEdit = renderInlineEditControl(
    'amount',
    'w-32 [&_input]:h-9 [&_input]:py-1 [&_input]:text-[20px] [&_input]:font-semibold'
  )
  const currencyEdit = renderInlineEditControl(
    'currency',
    'w-24 [&_button]:h-9 [&_button]:text-[13px]'
  )
  const nameEdit = renderInlineEditControl(
    'name',
    'max-w-[16rem] [&_input]:h-8 [&_input]:py-1 [&_input]:text-[13px]'
  )

  return (
    <div className="flex flex-col gap-[1.5cm] pt-1">
      {/* Top row — brand icon (left) · date chip + status (right) */}
      <div className="flex items-start justify-between gap-4">
        <SubscriptionBrandMark
          name={name}
          sourceUrl={sourceUrl}
          iconUrl={storedIconUrl}
          size="lg"
          dimmed={isDelete}
          className="size-12 rounded-2xl text-[13px]"
        />
        <div className="flex shrink-0 flex-col items-end gap-1.5">
          <div className="flex items-start gap-1.5">
            {billing ? (
              <span className="flex h-12 flex-col items-center justify-center text-center">
                <span className="rounded-md bg-zinc-900 px-1.5 py-0.5 text-[9px] font-medium leading-none tracking-wide text-white shadow-sm">
                  {billing.month}
                </span>
                <span className="mt-1 text-sm font-semibold leading-none tabular-nums text-zinc-900">
                  {billing.day}
                </span>
                <span className="mt-1.5 text-[8px] leading-none text-zinc-400">
                  {billing.weekday}
                </span>
              </span>
            ) : null}
          </div>
        </div>
      </div>

      <div className="flex flex-col">
        {/* Middle — name, amount, badges */}
        <div className="flex flex-col gap-3">
          {/* Line 1 (name) + Line 2 (amount hero) */}
          <div className="flex flex-col gap-1.5">
            {isEditing && nameEdit ? (
              nameEdit
            ) : (
              <h3
                className={cn(
                  'truncate text-[13px] font-medium leading-snug text-zinc-500',
                  isDelete && 'text-zinc-400 line-through decoration-zinc-300'
                )}
              >
                {name}
              </h3>
            )}
            <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
              {hero.before ? (
                <span className="text-base tabular-nums text-zinc-400 line-through decoration-zinc-300">
                  {hero.before}
                </span>
              ) : null}
              {isEditing && amountEdit ? (
                amountEdit
              ) : (
                <span
                  className={cn(
                    'text-[28px] font-semibold leading-none tracking-tight tabular-nums text-zinc-900',
                    isDelete && 'text-zinc-400 line-through decoration-zinc-300'
                  )}
                >
                  {hero.after ?? '—'}
                </span>
              )}
              {isEditing && currencyEdit ? currencyEdit : null}
              {hero.cadence && hero.after ? (
                <span className="text-sm text-zinc-400">{hero.cadence}</span>
              ) : null}
            </div>
          </div>

          {/* Line 3 — context badges */}
          {badges.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5">
              {badges.map((badge) => {
                const badgeFieldKey =
                  badge.key === 'category'
                    ? 'category_id'
                    : badge.key === 'auto_post'
                      ? 'auto_post'
                      : badge.key === 'frequency'
                        ? 'frequency'
                        : null
                const badgeEdit = badgeFieldKey
                  ? renderInlineEditControl(
                      badgeFieldKey,
                      badgeFieldKey === 'auto_post'
                        ? 'rounded-md bg-zinc-50 px-2 py-1 text-[11px]'
                        : 'w-40 [&_button]:h-7 [&_button]:text-[11px]'
                    )
                  : null
                return badgeEdit ? (
                  <div key={badge.key}>{badgeEdit}</div>
                ) : (
                  <Badge
                    key={badge.key}
                    variant="muted"
                    size="sm"
                    className={cn(
                      'rounded-md px-2 py-0.5 text-[11px] font-normal',
                      badge.state === 'new' && 'bg-emerald-50 text-emerald-700',
                      badge.state === 'changed' && 'bg-amber-50 text-amber-700'
                    )}
                  >
                    {badge.label}
                  </Badge>
                )
              })}
            </div>
          ) : null}
        </div>

        {/* Bottom meta — set 1.5cm below the middle; no divider of its own */}
        {showBottom ? (
          <div className="mt-[1.5cm] flex flex-col gap-2.5">
            {bottomRows.map((row) => {
              const rowEdit = renderInlineEditControl(
                row.key,
                row.key === 'tags'
                  ? 'w-44 [&_button]:h-8 [&_button]:text-[12px]'
                  : 'w-48 [&_button]:h-8 [&_button]:text-[12px] [&_input]:h-8 [&_input]:py-1 [&_input]:text-[12px]'
              )
              return (
                <div
                  key={row.key}
                  className="flex items-center gap-3 border-b border-zinc-100 pb-2.5"
                >
                  <span className="w-20 shrink-0 text-[12px] font-medium text-zinc-400 sm:w-24">
                    {row.label}
                  </span>
                  <div className="flex min-w-0 flex-1 items-center justify-end gap-2 text-right">
                    {row.before && !rowEdit ? (
                      <span className="truncate text-[13px] text-zinc-400 line-through decoration-zinc-300">
                        {row.before}
                      </span>
                    ) : null}
                    {rowEdit ?? (
                      <span className="truncate text-[13px] font-medium text-zinc-700">
                        {row.after ?? '—'}
                      </span>
                    )}
                  </div>
                </div>
              )
            })}
            {editingExtraFields.map((field) => (
              <div
                key={field.key}
                className="flex items-center gap-3 border-b border-zinc-100 pb-2.5"
              >
                <span className="w-20 shrink-0 text-[12px] font-medium text-zinc-400 sm:w-24">
                  {field.label}
                </span>
                <div className="flex min-w-0 flex-1 items-center justify-end text-right">
                  {renderInlineEditControl(
                    field.key,
                    field.key === 'source_url'
                      ? 'w-full max-w-[24rem] [&_input]:h-8 [&_input]:py-1 [&_input]:text-[12px]'
                      : 'w-48 [&_button]:h-8 [&_button]:text-[12px] [&_input]:h-8 [&_input]:py-1 [&_input]:text-[12px]',
                    field
                  )}
                </div>
              </div>
            ))}
            {isDelete ? (
              <div className="flex items-start gap-2 text-[12px] leading-relaxed text-zinc-500">
                <Trash2 className="mt-0.5 size-3.5 shrink-0 text-zinc-400" aria-hidden="true" />
                <span>
                  {guardrail ??
                    'Approval removes this subscription plan. Past transactions and journal entries are kept.'}
                </span>
              </div>
            ) : null}
          </div>
        ) : null}
        {isEditing ? (
          <div className="mt-5 flex flex-wrap items-center justify-between gap-4 border-t border-zinc-100 pt-4">
            <div className="text-[13px] font-medium text-rose-500">
              {missingRequiredTag ? 'Please select a tag before saving.' : ''}
            </div>
            <div className="flex flex-wrap items-center justify-end gap-1.5">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-7 gap-1.5 px-1.5 text-[12px] font-normal text-zinc-500 hover:text-zinc-800"
                disabled={savingEdit}
                onClick={cancelEdit}
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant="default"
                size="sm"
                className="h-7 gap-1 rounded-md px-2.5 text-[12px] font-medium"
                disabled={savingEdit || missingRequiredTag}
                aria-busy={savingEdit}
                onClick={() => void saveEdit(item)}
              >
                {savingEdit ? 'Saving…' : 'Save'}
              </Button>
            </div>
          </div>
        ) : item.status === 'pending' && canEdit && editable ? (
          <div className="mt-5 flex justify-end">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 gap-1.5 rounded-md px-2 text-[12px] font-normal text-zinc-500 hover:bg-zinc-50 hover:text-zinc-900"
              aria-label="Edit subscription"
              onClick={() => startEdit(item)}
            >
              <Pencil className="size-3" />
              Edit
            </Button>
          </div>
        ) : null}
      </div>
    </div>
  )
}

const buildDisplayRows = (item: ProposalItemView): ProposalFieldRow[] => {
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
            : 'HKD',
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

const buildInstallmentDisplayRows = (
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
    if (field.key === 'account_id') {
      value =
        (typeof details.account_display === 'string' && details.account_display.trim()) ||
        accountOptions.find((account) => account.id === payload.account_id)?.name ||
        payload.account_id
    } else if (field.key === 'category_id') {
      value =
        (typeof details.category_display === 'string' && details.category_display.trim()) ||
        ledger?.categoryOptions.find((category) => category.id === payload.category_id)
          ?.full_path ||
        ledger?.categoryOptions.find((category) => category.id === payload.category_id)?.name ||
        payload.category_id
    } else if (field.key === 'tags') {
      value =
        (typeof details.tags_display === 'string' && details.tags_display.trim()) ||
        (Array.isArray(payload.tags) ? payload.tags.join(', ') : payload.tags)
    } else if (field.kind === 'boolean') {
      value = Boolean(value) ? 'Yes' : 'No'
    }
    return {
      ...field,
      value: typeof value === 'string' ? value : formatCellValue(field.key, value),
    }
  }).filter((row) => row.value !== '—')
}

const renderDraftInput = (
  field: ProposalFieldConfig,
  value: DraftValue,
  onChange: (next: DraftValue) => void,
  disabled: boolean
) => {
  if (field.kind === 'boolean') {
    return (
      <label className="inline-flex items-center gap-2 text-sm text-foreground">
        <input
          type="checkbox"
          className="h-4 w-4 rounded border-zinc-300"
          checked={Boolean(value)}
          onChange={(event) => onChange(event.target.checked)}
          disabled={disabled}
        />
        {Boolean(value) ? 'Enabled' : 'Disabled'}
      </label>
    )
  }

  if (field.kind === 'select') {
    return (
      <ProposalDraftSelect
        value={String(value)}
        onChange={(v) => onChange(v)}
        disabled={disabled}
        allowEmpty
        options={(field.options ?? []).map((option) => ({ value: option, label: option }))}
      />
    )
  }

  return (
    <input
      type={field.kind === 'date' ? 'date' : 'text'}
      inputMode={field.kind === 'number' ? 'decimal' : undefined}
      className={cn(
        'w-full rounded-md border border-zinc-300 bg-background px-3 py-2 text-sm text-foreground',
        field.kind === 'number' && 'tabular-nums'
      )}
      value={String(value)}
      onChange={(event) => onChange(event.target.value)}
      disabled={disabled}
      placeholder={field.kind === 'tags' ? 'comma,separated,tags' : undefined}
    />
  )
}

const draftControlClass =
  'w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground'

/** Radix Select forbids empty string as item value — use sentinel for “no selection”. */
const PROPOSAL_SELECT_EMPTY = '__vestry_proposal_select_none__'

type ProposalDraftSelectOption = { value: string; label: string }

function ProposalDraftSelect(props: {
  value: string
  onChange: (next: string) => void
  disabled?: boolean
  allowEmpty?: boolean
  placeholder?: string
  emptyLabel?: string
  options: readonly ProposalDraftSelectOption[]
}) {
  const {
    value,
    onChange,
    disabled,
    allowEmpty = true,
    placeholder = '—',
    emptyLabel = '—',
    options,
  } = props
  const trimmed = String(value ?? '').trim()
  const orphan =
    trimmed !== '' && !options.some((o) => o.value === trimmed)
      ? [{ value: trimmed, label: 'Current value' as const }]
      : []
  const merged = [...options, ...orphan]

  const selectedValue =
    trimmed === ''
      ? allowEmpty
        ? PROPOSAL_SELECT_EMPTY
        : (merged[0]?.value ?? PROPOSAL_SELECT_EMPTY)
      : trimmed

  return (
    <Select
      value={selectedValue}
      onValueChange={(v) => onChange(v === PROPOSAL_SELECT_EMPTY ? '' : v)}
      disabled={disabled}
    >
      <SelectTrigger className="w-full">
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent position="popper">
        <SelectGroup>
          {allowEmpty ? <SelectItem value={PROPOSAL_SELECT_EMPTY}>{emptyLabel}</SelectItem> : null}
          {merged.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              {o.label}
            </SelectItem>
          ))}
        </SelectGroup>
      </SelectContent>
    </Select>
  )
}

type ProposalLedgerDraftCtx = {
  transactionType: TransactionType
  accountsData: AccountsForTypeResponse | undefined
  categoryOptions: CategoryOption[]
  tagOptions: string[]
}

/** Ledger-backed selects for transaction proposal edits (accounts / categories / tags). */
function renderCreateTransactionDraftControl(
  field: ProposalFieldConfig,
  value: DraftValue,
  onChange: (next: DraftValue) => void,
  disabled: boolean,
  ledger: ProposalLedgerDraftCtx
) {
  if (field.kind === 'select' && field.key === 'type') {
    const opts = (field.options ?? []).map((opt) => ({ value: opt, label: opt }))
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={(v) => onChange(v)}
        disabled={disabled}
        allowEmpty
        options={opts}
      />
    )
  }

  if (field.key === 'source_account_id') {
    const opts = ledger.accountsData?.source_accounts ?? []
    const v = String(value ?? '')
    return (
      <ProposalDraftSelect
        value={v}
        onChange={onChange}
        disabled={disabled}
        options={opts.map((a) => ({
          value: a.id,
          label: `${a.name} (${a.currency_code})`,
        }))}
      />
    )
  }

  if (field.key === 'destination_account_id') {
    if (ledger.transactionType !== 'transfer') {
      return (
        <input
          type="text"
          className={draftControlClass}
          value=""
          disabled
          readOnly
          aria-label="Not used for this transaction type"
        />
      )
    }
    const opts = ledger.accountsData?.destination_accounts ?? []
    const v = String(value ?? '')
    return (
      <ProposalDraftSelect
        value={v}
        onChange={onChange}
        disabled={disabled}
        options={opts.map((a) => ({
          value: a.id,
          label: `${a.name} (${a.currency_code})`,
        }))}
      />
    )
  }

  if (field.key === 'category_id') {
    const opts = ledger.categoryOptions
    const v = String(value ?? '')
    return (
      <ProposalDraftSelect
        value={v}
        onChange={onChange}
        disabled={disabled}
        options={opts.map((c) => ({
          value: c.id,
          label: c.full_path ?? c.name,
        }))}
      />
    )
  }

  if (field.key === 'tags') {
    const opts = ledger.tagOptions
    const raw = String(value ?? '').trim()
    const primary =
      raw
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)[0] ?? ''
    return (
      <ProposalDraftSelect
        value={primary}
        onChange={onChange}
        disabled={disabled}
        placeholder="Select tag"
        emptyLabel="Select tag"
        options={opts.map((t) => ({ value: t, label: t }))}
      />
    )
  }

  return renderDraftInput(field, value, onChange, disabled)
}

function renderInstallmentDraftControl(
  field: ProposalFieldConfig,
  value: DraftValue,
  onChange: (next: DraftValue) => void,
  disabled: boolean,
  ledger: ProposalLedgerDraftCtx
) {
  if (field.kind === 'select') {
    const opts = (field.options ?? []).map((opt) => ({ value: opt, label: opt }))
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={(v) => onChange(v)}
        disabled={disabled}
        options={opts}
      />
    )
  }

  if (field.key === 'account_id') {
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={onChange}
        disabled={disabled}
        options={(ledger.accountsData?.source_accounts ?? []).map((a) => ({
          value: a.id,
          label: `${a.name} (${a.currency_code})`,
        }))}
      />
    )
  }

  if (field.key === 'category_id') {
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={onChange}
        disabled={disabled}
        options={ledger.categoryOptions.map((c) => ({
          value: c.id,
          label: c.full_path ?? c.name,
        }))}
      />
    )
  }

  if (field.key === 'tags') {
    const raw = String(value ?? '').trim()
    const primary =
      raw
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)[0] ?? ''
    return (
      <ProposalDraftSelect
        value={primary}
        onChange={onChange}
        disabled={disabled}
        placeholder="Select tag"
        emptyLabel="Select tag"
        options={ledger.tagOptions.map((t) => ({ value: t, label: t }))}
      />
    )
  }

  return renderDraftInput(field, value, onChange, disabled)
}

/** Ledger-backed account/category selects for subscription proposal edits. */
function renderSubscriptionDraftControl(
  field: ProposalFieldConfig,
  value: DraftValue,
  onChange: (next: DraftValue) => void,
  disabled: boolean,
  ledger: ProposalLedgerDraftCtx
) {
  if (field.key === 'currency') {
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={onChange}
        disabled={disabled}
        options={SUBSCRIPTION_CURRENCY_OPTIONS.map((currency) => ({
          value: currency,
          label: currency,
        }))}
      />
    )
  }

  if (field.key === 'account_id') {
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={onChange}
        disabled={disabled}
        options={(ledger.accountsData?.source_accounts ?? []).map((a) => ({
          value: a.id,
          label: `${a.name} (${a.currency_code})`,
        }))}
      />
    )
  }

  if (field.key === 'category_id') {
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={onChange}
        disabled={disabled}
        options={ledger.categoryOptions.map((c) => ({
          value: c.id,
          label: c.full_path ?? c.name,
        }))}
      />
    )
  }

  if (field.key === 'tags') {
    const raw = String(value ?? '').trim()
    const primary =
      raw
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)[0] ?? ''
    return (
      <ProposalDraftSelect
        value={primary}
        onChange={onChange}
        disabled={disabled}
        placeholder="Select tag"
        emptyLabel="Select tag"
        options={ledger.tagOptions.map((t) => ({ value: t, label: t }))}
      />
    )
  }

  return renderDraftInput(field, value, onChange, disabled)
}

const PermissionRequestCard = ({ permission, onDecision }: PermissionCardProps) => {
  const argumentEntries = displayArgumentEntries(permission)
  const [pendingAction, setPendingAction] = useState<'approve' | 'reject' | null>(null)
  const isPending = permission.status === 'pending'

  const args = permission.arguments ?? {}
  const amountRaw = args.amount
  const currencyRaw = args.currency
  const hasTotal =
    typeof amountRaw === 'number' &&
    typeof currencyRaw === 'string' &&
    currencyRaw.trim().length > 0

  const handleDecision = async (approved: boolean) => {
    if (!onDecision) {
      return
    }
    setPendingAction(approved ? 'approve' : 'reject')
    try {
      await onDecision(permission.callId, approved)
    } finally {
      setPendingAction(null)
    }
  }

  return (
    <Card className="overflow-hidden rounded-xl border-border shadow-sm">
      <CardHeader className="flex flex-col gap-3 space-y-0 border-b border-border bg-muted/25 p-5 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <CardTitle className="text-base font-semibold leading-snug tracking-tight text-foreground">
            Authorization request
          </CardTitle>
        </div>
        <Badge
          variant="outline"
          className={cn(
            'shrink-0 text-[11px] font-medium',
            permissionStatusBadgeClass(permission.status)
          )}
        >
          {permissionStatusLabel(permission.status)}
        </Badge>
      </CardHeader>

      <CardContent className="p-0">
        {permission.reason ? (
          <div className="border-b border-border px-5 py-4">
            <p className="text-[11px] font-medium text-muted-foreground">Notes</p>
            <p className="mt-1 text-sm leading-relaxed text-foreground">{permission.reason}</p>
          </div>
        ) : null}

        <Table>
          <TableHeader>
            <TableRow className="border-border hover:bg-transparent">
              <TableHead className="h-9 w-[38%] px-5 py-2 text-xs font-medium text-muted-foreground">
                Field
              </TableHead>
              <TableHead className="h-9 px-5 py-2 text-xs font-medium text-muted-foreground">
                Value
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {argumentEntries.length === 0 ? (
              <TableRow className="border-border hover:bg-transparent">
                <TableCell
                  colSpan={2}
                  className="px-5 py-6 text-center text-sm text-muted-foreground"
                >
                  No parameters on this request.
                </TableCell>
              </TableRow>
            ) : (
              argumentEntries.map(([key, value]) => (
                <TableRow key={key} className="border-border">
                  <TableCell className="px-5 py-2.5 align-top text-xs font-medium text-muted-foreground">
                    {humanizeKey(key)}
                  </TableCell>
                  <TableCell
                    className={cn(
                      'max-w-[min(28rem,55vw)] px-5 py-2.5 text-sm break-words text-foreground',
                      (key === 'amount' || key.endsWith('_amount')) && 'tabular-nums'
                    )}
                  >
                    {formatCellValue(key, value)}
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
          {hasTotal ? (
            <tfoot>
              <TableRow className="border-t-2 border-border bg-muted/20 hover:bg-muted/20">
                <TableHead
                  scope="row"
                  className="h-11 px-5 py-3 text-left text-xs font-semibold text-foreground"
                >
                  Total
                </TableHead>
                <TableCell className="px-5 py-3 text-sm font-semibold tabular-nums text-foreground">
                  {formatCellValue('amount', amountRaw)} {String(currencyRaw).trim()}
                </TableCell>
              </TableRow>
            </tfoot>
          ) : null}
        </Table>

        {permission.matchedRule ? (
          <>
            <Separator />
            <p className="px-5 py-3 text-[11px] leading-relaxed text-muted-foreground">
              Policy match · {permission.matchedRule}
            </p>
          </>
        ) : null}
      </CardContent>

      {isPending && onDecision ? (
        <CardFooter className="flex flex-col gap-3 border-t border-border bg-muted/10 p-5 sm:flex-row sm:items-center sm:justify-end">
          <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:justify-end">
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="w-full sm:w-auto"
              disabled={pendingAction !== null}
              aria-busy={pendingAction === 'reject'}
              onClick={() => {
                void handleDecision(false)
              }}
            >
              {pendingAction === 'reject' ? 'Declining…' : 'Decline'}
            </Button>
            <Button
              type="button"
              variant="default"
              size="sm"
              className="w-full sm:w-auto"
              disabled={pendingAction !== null}
              aria-busy={pendingAction === 'approve'}
              onClick={() => {
                void handleDecision(true)
              }}
            >
              {pendingAction === 'approve' ? 'Authorizing…' : 'Authorize'}
            </Button>
          </div>
        </CardFooter>
      ) : null}
    </Card>
  )
}

type BudgetPlanScope = '' | 'this_month' | 'from_month'

type InlineFactRenderCtx = {
  factLookup: ReadonlyMap<string, FactRow>
  claimLookup: ReadonlyMap<string, VerifiedClaim>
  selectedFactId?: string | null
  onFactSelect?: (factId: string) => void
}

const INLINE_FACT_REF_RE = /(?:\[ref:([A-Za-z0-9_:-]+)\]|\{\{FACT:([^}]+)\}\})/g

const renderInlineFactRefs = (
  text: string,
  ctx: InlineFactRenderCtx,
  keyPrefix: string
): ReactNode => {
  const nodes: ReactNode[] = []
  let cursor = 0

  for (const [index, match] of Array.from(text.matchAll(INLINE_FACT_REF_RE)).entries()) {
    const factId = (match[1] ?? match[2] ?? '').trim()
    const tokenIndex = match.index ?? 0
    if (tokenIndex > cursor) {
      nodes.push(text.slice(cursor, tokenIndex))
    }
    const fact = ctx.factLookup.get(factId)
    if (fact) {
      nodes.push(
        <FactSpan
          key={`${keyPrefix}-fact-${index}-${factId}`}
          fact={fact}
          verification={ctx.claimLookup.get(factId) ?? null}
          selected={ctx.selectedFactId === fact.id}
          onSelect={ctx.onFactSelect}
        />
      )
    } else {
      nodes.push(match[0])
    }
    cursor = tokenIndex + match[0].length
  }

  if (cursor < text.length) {
    nodes.push(text.slice(cursor))
  }
  return nodes.length > 0 ? nodes : text
}

const budgetPlanScopeLabel = (scope: BudgetPlanScope): string => {
  if (scope === 'this_month') return 'Only this month'
  if (scope === 'from_month') return 'From this month onward'
  return 'Choose scope'
}

const readNumber = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) ? value : null

const readTrimmedString = (...values: unknown[]): string => {
  for (const value of values) {
    if (typeof value === 'string' && value.trim()) {
      return value.trim()
    }
  }
  return ''
}

type BudgetPlanAllocationRow = {
  key: string
  label: string
  amount: number
  previousAmount: number | null
  delta: number | null
}

const budgetPlanAllocationRows = (
  value: unknown,
  key: 'category_id' | 'tag',
  labelById?: ReadonlyMap<string, string>,
  previousByKey?: ReadonlyMap<string, number>
): BudgetPlanAllocationRow[] => {
  if (!Array.isArray(value)) return []
  return value
    .map((row) => {
      if (!row || typeof row !== 'object' || Array.isArray(row)) return null
      const obj = row as Record<string, unknown>
      const rawLabel = typeof obj[key] === 'string' ? obj[key].trim() : ''
      const amount = readNumber(obj.amount)
      if (!rawLabel || amount === null) return null
      const previousAmount = previousByKey?.get(rawLabel) ?? null
      return {
        key: rawLabel,
        label: labelById?.get(rawLabel) ?? rawLabel,
        amount,
        previousAmount,
        delta: previousAmount === null ? null : amount - previousAmount,
      }
    })
    .filter((row): row is BudgetPlanAllocationRow => row !== null)
}

const buildBudgetPlanScenarioMeta = (item: ProposalItemView) => {
  const payload = item.current_revision.payload as Record<string, unknown>
  const details = item.current_revision.details as Record<string, unknown>
  const currency = readTrimmedString(payload.currency, details.currency) || 'HKD'

  return {
    payload,
    title:
      readTrimmedString(payload.title, item.current_revision.summary) ||
      `Scenario ${item.display_order}`,
    rationale: readTrimmedString(payload.rationale, details.rationale),
    totalAmount: readNumber(payload.total_amount) ?? readNumber(details.total_amount),
    currency,
    month: readTrimmedString(payload.month, details.month),
    categoryBuffer: readNumber(details.category_buffer),
    tagBuffer: readNumber(details.tag_buffer),
    details,
  }
}

const budgetPlanPreviousAmountByKey = (
  value: unknown,
  key: 'category_id' | 'tag'
): ReadonlyMap<string, number> => {
  if (!Array.isArray(value)) return new Map()
  return new Map(
    value.flatMap((row) => {
      if (!row || typeof row !== 'object' || Array.isArray(row)) return []
      const obj = row as Record<string, unknown>
      const rawKey = typeof obj[key] === 'string' ? obj[key].trim() : ''
      const amount = readNumber(obj.amount)
      return rawKey && amount !== null ? [[rawKey, amount] as const] : []
    })
  )
}

const formatBudgetPlanDelta = (delta: number | null, currency: string): string => {
  if (delta === null || Math.abs(delta) < 0.005) return '—'
  const sign = delta > 0 ? '+' : '-'
  return `${sign}${formatCellValue('amount', Math.abs(delta))} ${currency}`
}

const budgetPlanDeltaClassName = (delta: number | null): string =>
  cn(
    'tabular-nums',
    delta === null || Math.abs(delta) < 0.005
      ? 'text-muted-foreground/60'
      : delta > 0
        ? 'text-emerald-700'
        : 'text-rose-700'
  )

const renderBudgetPlanAllocationTable = (
  rows: BudgetPlanAllocationRow[],
  currency: string,
  emptyLabel: string
) => {
  if (rows.length === 0) {
    return <div className="px-3 py-2 text-[12px] text-muted-foreground">{emptyLabel}</div>
  }

  return (
    <table className="w-full table-fixed border-collapse text-[12px]">
      <colgroup>
        <col className="w-auto" />
        <col className="w-[7.5rem]" />
        <col className="w-[7.75rem]" />
      </colgroup>
      <thead>
        <tr className="border-b border-border/60 text-[10px] font-normal tracking-normal text-muted-foreground/70">
          <th scope="col" className="px-3 py-1.5 text-left align-middle">
            Allocation
          </th>
          <th scope="col" className="px-3 py-1.5 text-right align-middle">
            Change
          </th>
          <th scope="col" className="px-3 py-1.5 text-right align-middle">
            Target
          </th>
        </tr>
      </thead>
      <tbody className="divide-y divide-border/60">
        {rows.map((row) => (
          <tr key={row.key}>
            <td className="min-w-0 truncate px-3 py-2 align-middle text-muted-foreground">
              {row.label}
            </td>
            <td
              className={cn(
                'px-3 py-2 text-right align-middle',
                budgetPlanDeltaClassName(row.delta)
              )}
            >
              {formatBudgetPlanDelta(row.delta, currency)}
            </td>
            <td className="px-3 py-2 text-right align-middle tabular-nums text-foreground">
              {formatCellValue('amount', row.amount)} {currency}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

const renderBudgetPlanScenarioCard = (
  item: ProposalItemView,
  selectedScope: BudgetPlanScope,
  setSelectedScope: (scope: BudgetPlanScope) => void,
  approveScenario: (item: ProposalItemView) => Promise<void>,
  pendingItemId: string | null,
  canApproveItem: boolean,
  categoryLabelById: ReadonlyMap<string, string>,
  inlineFactCtx: InlineFactRenderCtx
) => {
  const {
    payload,
    title,
    rationale,
    totalAmount,
    currency,
    month,
    categoryBuffer,
    tagBuffer,
    details,
  } = buildBudgetPlanScenarioMeta(item)
  const previousCategoryByKey = budgetPlanPreviousAmountByKey(
    details.previous_category_allocations,
    'category_id'
  )
  const previousTagByKey = budgetPlanPreviousAmountByKey(details.previous_tag_allocations, 'tag')
  const categoryRows = budgetPlanAllocationRows(
    payload.allocations,
    'category_id',
    categoryLabelById,
    previousCategoryByKey
  )
  const tagRows = budgetPlanAllocationRows(
    payload.tag_allocations,
    'tag',
    undefined,
    previousTagByKey
  )
  const isPending = item.status === 'pending'
  const approving = pendingItemId === item.item_id

  return (
    <div
      key={item.item_id}
      className={cn(
        'flex flex-col gap-4 border-t border-border/70 py-5 first:border-t-0 first:pt-2',
        item.status !== 'pending' && 'opacity-70'
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <h3 className="text-[15px] font-semibold leading-snug text-foreground">{title}</h3>
          </div>
          {rationale ? (
            <p className="mt-1 max-w-[44rem] text-[12px] leading-relaxed text-muted-foreground">
              {renderInlineFactRefs(rationale, inlineFactCtx, `${item.item_id}-rationale`)}
            </p>
          ) : null}
        </div>
        <div className="text-right">
          <p className="text-[10px] text-muted-foreground">{month || 'Month'}</p>
          <p className="tabular-nums text-[16px] font-semibold text-foreground">
            {totalAmount !== null ? `${formatCellValue('amount', totalAmount)} ${currency}` : '—'}
          </p>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
            <span>Category allocations</span>
            <span className="tabular-nums">
              Buffer {categoryBuffer !== null ? formatCellValue('amount', categoryBuffer) : '—'}{' '}
              {currency}
            </span>
          </div>
          <div className="overflow-hidden rounded-md border border-border/70">
            {renderBudgetPlanAllocationTable(categoryRows, currency, 'No category allocations')}
          </div>
        </div>

        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
            <span>Tag allocations</span>
            <span className="tabular-nums">
              Buffer {tagBuffer !== null ? formatCellValue('amount', tagBuffer) : '—'} {currency}
            </span>
          </div>
          <div className="overflow-hidden rounded-md border border-border/70">
            {renderBudgetPlanAllocationTable(tagRows.slice(0, 6), currency, 'No tag allocations')}
          </div>
        </div>
      </div>

      {isPending ? (
        <div className="flex flex-wrap items-end justify-end gap-2">
          <label className="flex min-w-[13rem] flex-col gap-1 text-[11px] font-medium text-muted-foreground">
            <span>Scope</span>
            <select
              className="h-8 rounded-md border border-input bg-background px-2 text-[12px] font-normal text-foreground shadow-sm outline-none focus:border-ring focus:ring-2 focus:ring-ring/30"
              aria-label={`Scope for ${title}`}
              value={selectedScope}
              disabled={!canApproveItem || approving}
              onChange={(event) => setSelectedScope(event.target.value as BudgetPlanScope)}
            >
              <option value="">{budgetPlanScopeLabel('')}</option>
              <option value="this_month">{budgetPlanScopeLabel('this_month')}</option>
              <option value="from_month">{budgetPlanScopeLabel('from_month')}</option>
            </select>
          </label>
          <Button
            type="button"
            size="sm"
            className="h-8 gap-1 rounded-md px-3 text-[12px] font-medium"
            disabled={!canApproveItem || approving || selectedScope === ''}
            aria-busy={approving}
            aria-label={`Approve ${title}`}
            onClick={() => {
              void approveScenario(item)
            }}
          >
            {approving ? 'Approving…' : 'Approve'}
          </Button>
        </div>
      ) : null}
    </div>
  )
}

const budgetPlanScenarioTitle = (item: ProposalItemView): string => {
  const payload = item.current_revision.payload as Record<string, unknown>
  return (
    readTrimmedString(payload.title, item.current_revision.summary) ||
    `Scenario ${item.display_order}`
  )
}

const ProposalGroupCard = ({
  proposalGroup,
  messageId,
  canAct,
  facts = [],
  verifiedClaims = [],
  selectedFactId = null,
  onFactSelect,
  onApproveProposalGroup,
  onApproveProposalGroupItem,
  onRejectProposalGroup,
  onEditProposalGroupItem,
}: ProposalCardProps) => {
  const [pendingAction, setPendingAction] = useState<'approve' | 'reject' | null>(null)
  const [pendingBudgetItemId, setPendingBudgetItemId] = useState<string | null>(null)
  const [budgetPlanScopes, setBudgetPlanScopes] = useState<Record<string, BudgetPlanScope>>({})
  const [activeBudgetItemId, setActiveBudgetItemId] = useState<string | null>(null)
  const [editingItemId, setEditingItemId] = useState<string | null>(null)
  const [draftValues, setDraftValues] = useState<Record<string, DraftValue>>({})
  const [initialDraftValues, setInitialDraftValues] = useState<Record<string, DraftValue>>({})
  const [savingEdit, setSavingEdit] = useState(false)
  const [installmentPolicyTogglePending, setInstallmentPolicyTogglePending] = useState<{
    itemId: string
    key: string
  } | null>(null)

  const items = useMemo(
    () => [...proposalGroup.items].sort((a, b) => a.display_order - b.display_order),
    [proposalGroup.items]
  )
  const invoiceLines = useMemo(
    () => items.map((item) => ({ item, line: buildInvoiceLineMeta(item) })),
    [items]
  )
  const isPendingGroup = proposalGroup.status === 'pending'
  const isInstallmentGroup =
    proposalGroup.kind === 'create_installment' || proposalGroup.kind === 'settle_installment'
  const isBudgetPlanGroup = proposalGroup.kind === 'budget_plan'
  const isSubscriptionGroup =
    proposalGroup.kind === 'subscription_change' || proposalGroup.kind === 'create_subscription'
  const activeBudgetItem = useMemo(() => {
    if (!isBudgetPlanGroup || items.length === 0) {
      return null
    }
    return items.find((item) => item.item_id === activeBudgetItemId) ?? items[0]
  }, [activeBudgetItemId, isBudgetPlanGroup, items])
  const hasPendingItems = items.some((item) => item.status === 'pending')
  const canEdit = canAct && isPendingGroup && !!onEditProposalGroupItem
  const groupApproveLabel = items.length > 1 ? 'Approve all' : 'Approve'
  const groupRejectLabel = items.length > 1 ? 'Reject all' : 'Reject'
  const factLookup = useMemo(() => new Map(facts.map((fact) => [fact.id, fact])), [facts])
  const claimLookup = useMemo(
    () => new Map(verifiedClaims.map((claim) => [claim.fact_id, claim])),
    [verifiedClaims]
  )
  const inlineFactCtx = useMemo(
    (): InlineFactRenderCtx => ({
      factLookup,
      claimLookup,
      selectedFactId,
      onFactSelect,
    }),
    [claimLookup, factLookup, onFactSelect, selectedFactId]
  )

  const startEdit = (item: ProposalItemView) => {
    const nextDraftEntries = editableFieldsForItem(item).map(
      (field) => [field.key, initialDraftValueForField(item, field)] as const
    )
    const nextDraft = Object.fromEntries(nextDraftEntries)
    setEditingItemId(item.item_id)
    setDraftValues(nextDraft)
    setInitialDraftValues(nextDraft)
  }

  const cancelEdit = () => {
    setEditingItemId(null)
    setDraftValues({})
    setInitialDraftValues({})
  }

  const toggleInstallmentPolicyField = async (item: ProposalItemView, fieldKey: string) => {
    if (
      !onEditProposalGroupItem ||
      savingEdit ||
      installmentPolicyTogglePending !== null ||
      pendingAction !== null
    ) {
      return
    }
    if (!canEdit || item.status !== 'pending') {
      return
    }
    if (!editableFieldsForItem(item).some((f) => f.key === fieldKey)) {
      return
    }
    const payload = item.current_revision.payload as Record<string, unknown>
    const next = !Boolean(payload[fieldKey])
    setInstallmentPolicyTogglePending({ itemId: item.item_id, key: fieldKey })
    try {
      await onEditProposalGroupItem(
        messageId,
        proposalGroup.group_id,
        item.item_id,
        proposalGroup.version,
        { [fieldKey]: next }
      )
    } finally {
      setInstallmentPolicyTogglePending(null)
    }
  }

  const saveEdit = async (item: ProposalItemView) => {
    if (!onEditProposalGroupItem || savingEdit || installmentPolicyTogglePending !== null) {
      return
    }
    if (item.item_id === editingItemId && editingItemMissingRequiredTag) {
      return
    }
    const patch = buildEditPatch(item, draftValues, initialDraftValues)
    if (!patch) {
      cancelEdit()
      return
    }

    setSavingEdit(true)
    try {
      await onEditProposalGroupItem(
        messageId,
        proposalGroup.group_id,
        item.item_id,
        proposalGroup.version,
        patch
      )
      cancelEdit()
    } finally {
      setSavingEdit(false)
    }
  }

  const handleGroupDecision = async (approved: boolean) => {
    if (
      !canAct ||
      pendingAction !== null ||
      savingEdit ||
      installmentPolicyTogglePending !== null
    ) {
      return
    }
    if (approved && hasMissingRequiredTags) {
      return
    }
    const handler = approved ? onApproveProposalGroup : onRejectProposalGroup
    if (!handler) {
      return
    }

    setPendingAction(approved ? 'approve' : 'reject')
    try {
      await handler(messageId, proposalGroup.group_id, proposalGroup.version)
    } finally {
      setPendingAction(null)
    }
  }

  const handleBudgetPlanApprove = async (item: ProposalItemView) => {
    if (
      !canAct ||
      pendingAction !== null ||
      pendingBudgetItemId !== null ||
      savingEdit ||
      !onApproveProposalGroupItem
    ) {
      return
    }
    const scope = budgetPlanScopes[item.item_id]
    if (scope !== 'this_month' && scope !== 'from_month') {
      return
    }
    setPendingBudgetItemId(item.item_id)
    try {
      await onApproveProposalGroupItem(
        messageId,
        proposalGroup.group_id,
        item.item_id,
        proposalGroup.version,
        { scope },
        true
      )
    } finally {
      setPendingBudgetItemId(null)
    }
  }

  const invoiceDate =
    typeof proposalGroup.created_at === 'string' && proposalGroup.created_at.trim().length > 0
      ? new Date(proposalGroup.created_at).toLocaleDateString(undefined, { dateStyle: 'medium' })
      : null
  const invoiceTotals = useMemo(() => {
    if (invoiceLines.length === 0) {
      return null
    }
    let sum = 0
    let income = 0
    let expense = 0
    let currency: string | null = null
    let supportsDirectionalSummary = true
    for (const { line } of invoiceLines) {
      if (line.amountNumeric === null || line.currency === null) {
        return null
      }
      if (currency === null) {
        currency = line.currency
      } else if (currency !== line.currency) {
        return null
      }
      sum += line.amountNumeric
      if (line.transactionType === 'income') {
        income += line.amountNumeric
      } else if (line.transactionType === 'expense') {
        expense += line.amountNumeric
      } else {
        supportsDirectionalSummary = false
      }
    }
    return {
      sum,
      income,
      expense,
      net: income - expense,
      currency,
      showDirectionalSummary: supportsDirectionalSummary && income > 0 && expense > 0,
    }
  }, [invoiceLines])
  const visibleInvoiceLines = useMemo(
    () =>
      invoiceTotals?.showDirectionalSummary
        ? groupInvoiceLinesByDirectionalSection(invoiceLines)
        : invoiceLines,
    [invoiceLines, invoiceTotals]
  )
  const invoiceSectionSubtotals = useMemo(() => {
    const subtotals = new Map<number, InvoiceSectionSubtotal>()
    if (!invoiceTotals?.showDirectionalSummary || !invoiceTotals.currency) {
      return subtotals
    }

    const lastIndexByType = new Map<'income' | 'expense', number>()
    let income = 0
    let expense = 0

    visibleInvoiceLines.forEach(({ line }, index) => {
      if (line.amountNumeric === null) {
        return
      }
      if (line.transactionType === 'income') {
        income += line.amountNumeric
        lastIndexByType.set('income', index)
      } else if (line.transactionType === 'expense') {
        expense += line.amountNumeric
        lastIndexByType.set('expense', index)
      }
    })

    const incomeIndex = lastIndexByType.get('income')
    if (incomeIndex !== undefined) {
      subtotals.set(incomeIndex, {
        transactionType: 'income',
        amount: income,
        currency: invoiceTotals.currency,
      })
    }
    const expenseIndex = lastIndexByType.get('expense')
    if (expenseIndex !== undefined) {
      subtotals.set(expenseIndex, {
        transactionType: 'expense',
        amount: expense,
        currency: invoiceTotals.currency,
      })
    }

    return subtotals
  }, [visibleInvoiceLines, invoiceTotals])

  const editingItem = useMemo(
    () => (editingItemId ? (items.find((i) => i.item_id === editingItemId) ?? null) : null),
    [items, editingItemId]
  )

  const ledgerEditActive =
    Boolean(editingItemId) && editingItem?.action_type === 'create_transaction'
  const installmentLedgerEditActive =
    Boolean(editingItemId) && editingItem?.action_type === 'create_installment'
  const subscriptionLedgerEditActive =
    Boolean(editingItemId) &&
    (editingItem?.action_type === 'create_subscription' ||
      editingItem?.action_type === 'update_subscription')
  const ledgerLookupActive =
    ledgerEditActive ||
    installmentLedgerEditActive ||
    subscriptionLedgerEditActive ||
    isInstallmentGroup
  const categoryLookupActive = ledgerLookupActive || isBudgetPlanGroup

  const draftTxnType = useMemo((): TransactionType => {
    if (installmentLedgerEditActive || !ledgerEditActive || !editingItem) {
      return 'expense'
    }
    const fromDraft = String(draftValues.type ?? '')
      .trim()
      .toLowerCase()
    if (fromDraft === 'income' || fromDraft === 'transfer' || fromDraft === 'expense') {
      return fromDraft
    }
    const payload = editingItem.current_revision.payload as Record<string, unknown>
    const fromPayload = String(payload.type ?? 'expense')
      .trim()
      .toLowerCase()
    if (fromPayload === 'income' || fromPayload === 'transfer') {
      return fromPayload
    }
    return 'expense'
  }, [installmentLedgerEditActive, ledgerEditActive, editingItem, draftValues.type])

  const { data: accountsData } = useAccountsForType(draftTxnType, { enabled: ledgerLookupActive })
  const { data: categoriesRes } = useListCategoriesCategoriesGet({
    query: { enabled: categoryLookupActive },
  })
  const { data: businessTagsData } = useTransactionBusinessTags()

  const categories = useMemo((): CategoryOption[] => {
    if (
      categoriesRes &&
      'items' in categoriesRes &&
      Array.isArray((categoriesRes as { items: unknown }).items)
    ) {
      return (categoriesRes as { items: CategoryOption[] }).items
    }
    return []
  }, [categoriesRes])

  const categoryOptions = useMemo(() => {
    if (!categoryLookupActive) {
      return []
    }
    const { categoryById } = buildCategoryTree(categories, draftTxnType)
    return Array.from(categoryById.values()).sort((a, b) =>
      (a.full_path ?? a.name).localeCompare(b.full_path ?? b.name, 'zh-Hans')
    )
  }, [categoryLookupActive, categories, draftTxnType])

  const categoryLabelById = useMemo(() => {
    return new Map(
      categoryOptions.map((category) => [
        category.id,
        (category.full_path ?? category.name).trim() || category.id,
      ])
    )
  }, [categoryOptions])

  const tagOptions = useMemo(() => resolveBusinessTagOptions(businessTagsData), [businessTagsData])
  const missingRequiredTagItems = useMemo(
    () => items.filter((item) => itemRequiresBudgetTag(item, tagOptions)),
    [items, tagOptions]
  )
  const hasMissingRequiredTags = missingRequiredTagItems.length > 0
  const showProposalFooter =
    Boolean(proposalGroup.summary) || hasMissingRequiredTags || !isBudgetPlanGroup
  const editingItemMissingRequiredTag = useMemo(() => {
    if (!ledgerLookupActive || !editingItem) {
      return false
    }
    // Subscriptions never require a business tag at save time.
    if (subscriptionLedgerEditActive) {
      return false
    }
    if (ledgerEditActive && draftTxnType === 'transfer') {
      return false
    }
    return !normalizedTagValues(draftValues.tags ?? initialDraftValues.tags ?? '').some((tag) =>
      ledgerBusinessTagCoveredByOptions(tag, tagOptions)
    )
  }, [
    draftTxnType,
    draftValues.tags,
    editingItem,
    initialDraftValues.tags,
    ledgerEditActive,
    ledgerLookupActive,
    subscriptionLedgerEditActive,
    tagOptions,
  ])

  const proposalLedgerDraftCtx = useMemo(
    (): ProposalLedgerDraftCtx => ({
      transactionType: draftTxnType,
      accountsData,
      categoryOptions,
      tagOptions,
    }),
    [draftTxnType, accountsData, categoryOptions, tagOptions]
  )

  useEffect(() => {
    if (!isBudgetPlanGroup || items.length === 0) {
      return
    }
    if (!activeBudgetItemId || !items.some((item) => item.item_id === activeBudgetItemId)) {
      setActiveBudgetItemId(items[0].item_id)
    }
  }, [activeBudgetItemId, isBudgetPlanGroup, items])

  // Drop account IDs that are invalid for the loaded `/accounts/for-type?transaction_type=` payload.
  useEffect(() => {
    if (!ledgerLookupActive || !accountsData) {
      return
    }
    setDraftValues((current) => {
      let changed = false
      const next = { ...current }
      const accountKey =
        installmentLedgerEditActive || subscriptionLedgerEditActive
          ? 'account_id'
          : 'source_account_id'
      const src = String(next[accountKey] ?? '').trim()
      if (src !== '' && !accountsData.source_accounts.some((a) => a.id === src)) {
        next[accountKey] = ''
        changed = true
      }
      if (draftTxnType === 'transfer') {
        const dest = String(next.destination_account_id ?? '').trim()
        if (dest !== '' && !accountsData.destination_accounts.some((a) => a.id === dest)) {
          next.destination_account_id = ''
          changed = true
        }
      }
      return changed ? next : current
    })
  }, [
    ledgerLookupActive,
    installmentLedgerEditActive,
    subscriptionLedgerEditActive,
    draftTxnType,
    accountsData,
  ])

  // When the category tree changes (e.g. income ↔ expense), clear orphan category_id so the
  // select is not stuck on the synthetic "Current value" row.
  useEffect(() => {
    if (!ledgerLookupActive) {
      return
    }
    if (categoryOptions.length === 0) {
      return
    }
    setDraftValues((current) => {
      const cat = String(current.category_id ?? '').trim()
      if (cat === '' || categoryOptions.some((c) => c.id === cat)) {
        return current
      }
      return { ...current, category_id: '' }
    })
  }, [ledgerLookupActive, categoryOptions])

  return (
    <Card className="overflow-hidden rounded-[18px] border-transparent bg-card shadow-[0_0_0_1px_rgba(0,0,0,0.025),0_10px_24px_rgba(0,0,0,0.04)]">
      {!isSubscriptionGroup ? (
        <CardHeader className="flex flex-col gap-0 p-0">
          <div className="flex items-start justify-between gap-4 px-6 pb-5 pt-6">
            <div className="flex min-w-0 flex-col gap-1">
              <CardTitle className="text-balance text-lg font-semibold leading-snug tracking-tight text-foreground">
                Proposal
              </CardTitle>
            </div>
            <Badge
              variant={proposalStatusBadgeVariant(proposalGroup.status)}
              size="sm"
              className="shrink-0"
            >
              {proposalStatusLabel(proposalGroup.status)}
            </Badge>
          </div>
        </CardHeader>
      ) : null}

      {showProposalFooter && !isSubscriptionGroup ? (
        <CardFooter className="flex flex-col items-stretch gap-2 bg-background p-0 px-6 pb-[22px] pt-0 text-[11px] text-zinc-500">
          <div className="flex min-w-0 flex-1 flex-col gap-0.5">
            {proposalGroup.summary ? (
              <>
                <p className="text-[10px] font-medium text-zinc-500">Memo</p>
                <p className="max-w-[58rem] text-pretty text-[12px] leading-relaxed text-zinc-600">
                  {renderInlineFactRefs(proposalGroup.summary, inlineFactCtx, 'proposal-summary')}
                </p>
              </>
            ) : isBudgetPlanGroup ? null : (
              <span className="tabular-nums text-[10px] text-zinc-500">
                Version {proposalGroup.version}
              </span>
            )}
            {hasMissingRequiredTags ? (
              <span className="text-[10px] text-zinc-500">
                Select a tag for each proposal before approving.
              </span>
            ) : null}
          </div>
        </CardFooter>
      ) : null}

      <CardContent className="flex flex-col gap-0 p-0">
        <div className={cn('overflow-x-auto px-6 pb-5', isSubscriptionGroup && 'pb-30 pt-5')}>
          {isBudgetPlanGroup ? (
            <div className="flex flex-col gap-4">
              {items.length > 1 ? (
                <div
                  className="flex flex-wrap items-center gap-1.5"
                  role="tablist"
                  aria-label="Budget plan scenarios"
                >
                  {items.map((item) => {
                    const active = item.item_id === activeBudgetItem?.item_id
                    return (
                      <button
                        key={item.item_id}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        className={cn(
                          'h-7 rounded-md border px-2.5 text-[11px] transition-colors',
                          active
                            ? 'border-foreground bg-foreground text-background'
                            : 'border-border bg-background text-muted-foreground hover:bg-muted/60 hover:text-foreground'
                        )}
                        onClick={() => setActiveBudgetItemId(item.item_id)}
                      >
                        {budgetPlanScenarioTitle(item)}
                      </button>
                    )
                  })}
                </div>
              ) : null}
              <div className="relative pb-6">
                {items.length > 1 ? (
                  <>
                    <div className="absolute inset-x-4 bottom-3 top-3 rounded-lg border border-border/25 bg-muted/30" />
                    <div className="absolute inset-x-8 bottom-0 top-6 rounded-lg border border-border/20 bg-muted/15" />
                  </>
                ) : null}
                <div className="relative z-10 rounded-lg border border-border/55 bg-card px-4 shadow-[0_1px_2px_rgba(0,0,0,0.025)]">
                  {activeBudgetItem
                    ? renderBudgetPlanScenarioCard(
                        activeBudgetItem,
                        budgetPlanScopes[activeBudgetItem.item_id] ?? '',
                        (scope) =>
                          setBudgetPlanScopes((current) => ({
                            ...current,
                            [activeBudgetItem.item_id]: scope,
                          })),
                        handleBudgetPlanApprove,
                        pendingBudgetItemId,
                        canAct && isPendingGroup && Boolean(onApproveProposalGroupItem),
                        categoryLabelById,
                        inlineFactCtx
                      )
                    : null}
                </div>
              </div>
            </div>
          ) : isInstallmentGroup ? (
            <div className="flex flex-col gap-4">
              {items.map((item) => (
                <Fragment key={item.item_id}>
                  {renderInstallmentCard(
                    proposalGroup,
                    item,
                    editingItemId === item.item_id,
                    editableFieldsForItem(item),
                    draftValues,
                    setDraftValues,
                    startEdit,
                    cancelEdit,
                    saveEdit,
                    savingEdit,
                    canEdit,
                    proposalLedgerDraftCtx,
                    editingItemId === item.item_id && editingItemMissingRequiredTag,
                    installmentPolicyTogglePending,
                    canEdit && onEditProposalGroupItem
                      ? (fieldKey) => {
                          void toggleInstallmentPolicyField(item, fieldKey)
                        }
                      : undefined
                  )}
                </Fragment>
              ))}
            </div>
          ) : isSubscriptionGroup ? (
            <div className="flex flex-col">
              {items.map((item, index) => (
                <Fragment key={item.item_id}>
                  {index > 0 ? <Separator className="my-5 bg-zinc-100" decorative /> : null}
                  {renderSubscriptionCard(
                    item,
                    editingItemId === item.item_id,
                    editableFieldsForItem(item),
                    draftValues,
                    setDraftValues,
                    startEdit,
                    cancelEdit,
                    saveEdit,
                    savingEdit,
                    canEdit,
                    proposalLedgerDraftCtx,
                    editingItemId === item.item_id && editingItemMissingRequiredTag
                  )}
                </Fragment>
              ))}
            </div>
          ) : (
            <table className="w-full min-w-[36rem] border-separate border-spacing-0 text-sm">
              <caption className="sr-only">{proposalKindLabel(proposalGroup)} line items</caption>
              <thead>
                <tr>
                  <th colSpan={1} className="pb-[50px] pt-[19px] text-left align-top font-normal">
                    <p className="text-[11px] text-zinc-500">No. of transactions</p>
                    <p className="mt-0.5 text-[13px] tabular-nums leading-snug text-zinc-900">
                      {items.length}
                    </p>
                  </th>
                  <th colSpan={1} className="pb-[50px] pt-[19px] text-left align-top font-normal">
                    <p className="text-[11px] text-zinc-500">Date</p>
                    <p className="mt-0.5 text-[13px] tabular-nums leading-snug text-zinc-900">
                      {invoiceDate ?? '—'}
                    </p>
                  </th>
                  <th colSpan={3} className="pb-[50px] pt-[19px] text-left align-top font-normal" />
                </tr>
                <tr>
                  <th
                    scope="col"
                    className="pb-3 pt-0 text-left text-[11px] font-normal text-muted-foreground"
                  >
                    Item description
                  </th>
                  <th
                    scope="col"
                    className="whitespace-nowrap pb-3 pt-0 text-left text-[11px] font-normal text-muted-foreground"
                  >
                    Type
                  </th>
                  <th
                    scope="col"
                    className="whitespace-nowrap pb-3 pt-0 text-left text-[11px] font-normal text-muted-foreground"
                  >
                    Date
                  </th>
                  <th
                    scope="col"
                    className="whitespace-nowrap pb-3 pt-0 text-right text-[11px] font-normal text-muted-foreground"
                  >
                    Total
                  </th>
                  <th scope="col" className="w-[1%] pb-3 pt-0 whitespace-nowrap text-right">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
                <tr aria-hidden="true">
                  <td colSpan={5} className="p-0 pt-1 pb-3 align-middle leading-none">
                    <div className="h-px w-full bg-border/60" />
                  </td>
                </tr>
              </thead>
              <tbody>
                {visibleInvoiceLines.map(({ item, line }, index) => {
                  const rows = buildDisplayRows(item)
                  const isEditing = editingItemId === item.item_id
                  const editableFields = editableFieldsForItem(item)
                  const sectionSubtotal = invoiceSectionSubtotals.get(index)
                  return (
                    <Fragment key={item.item_id}>
                      <tr className="border-b border-border/60 align-top">
                        <td className="min-w-[10rem] py-3.5 pr-3">
                          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                            <span className="min-w-0 font-medium leading-snug text-foreground">
                              {line.description}
                            </span>
                            {line.tagsApplicable ? (
                              line.tagLabels.length > 0 ? (
                                line.tagLabels.map((tag) => (
                                  <Badge
                                    key={tag}
                                    variant="outline"
                                    className="shrink-0 rounded-md border-border px-2 py-0 text-[11px] font-normal text-muted-foreground"
                                  >
                                    {tag}
                                  </Badge>
                                ))
                              ) : (
                                <span className="shrink-0 text-[11px] text-muted-foreground">
                                  Not tagged
                                </span>
                              )
                            ) : null}
                          </div>
                          {line.descriptionNote ? (
                            <div className="mt-1 text-xs leading-snug text-muted-foreground">
                              {line.descriptionNote}
                            </div>
                          ) : null}
                        </td>
                        <td className="py-3.5 pr-3">
                          <Badge
                            variant="outline"
                            className={cn(
                              'rounded-md px-2 py-0 text-[11px] font-normal',
                              invoiceTypeBadgeClass(line.transactionType)
                            )}
                          >
                            {line.typeLabel}
                          </Badge>
                        </td>
                        <td className="whitespace-nowrap py-3.5 pr-3 tabular-nums text-muted-foreground">
                          {line.dateLabel}
                        </td>
                        <td
                          className={cn(
                            'py-3.5 pr-0 text-right tabular-nums font-normal',
                            invoiceAmountClass(line.transactionType)
                          )}
                        >
                          {line.amountDisplay}
                        </td>
                        <td className="py-3.5 pr-0 pl-2 text-right align-top">
                          <div className="flex items-start justify-end">
                            {item.status === 'pending' &&
                            canEdit &&
                            editableFields.length > 0 &&
                            !isEditing ? (
                              <Button
                                type="button"
                                variant="ghost"
                                size="icon-xs"
                                className="size-5 shrink-0 rounded-md text-muted-foreground hover:text-foreground [&_svg]:size-2.5"
                                aria-label="Edit line item"
                                onClick={() => startEdit(item)}
                              >
                                <Pencil />
                              </Button>
                            ) : null}
                          </div>
                        </td>
                      </tr>
                      {isEditing ? (
                        <tr>
                          <td
                            colSpan={5}
                            className="border-b border-border/60 bg-muted/10 px-4 py-4"
                          >
                            <div className="flex flex-col gap-4">
                              <dl className="grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)] gap-x-4 gap-y-3 text-left">
                                {rows.map((row) => {
                                  const isEditableRow =
                                    isEditing &&
                                    editableFields.some((field) => field.key === row.key)
                                  const draftValue = draftValues[row.key]
                                  return (
                                    <Fragment key={row.key}>
                                      <dt className="py-1 text-xs font-medium text-muted-foreground">
                                        {row.label}
                                      </dt>
                                      <dd
                                        className={cn(
                                          'min-w-0 break-words py-1 text-sm text-foreground',
                                          (row.key === 'amount' || row.key.endsWith('_amount')) &&
                                            'tabular-nums'
                                        )}
                                      >
                                        {isEditableRow
                                          ? item.action_type === 'create_transaction'
                                            ? renderCreateTransactionDraftControl(
                                                row,
                                                draftValue ?? initialDraftValueForField(item, row),
                                                (next) => {
                                                  if (row.key === 'type') {
                                                    setDraftValues((current) => {
                                                      const prevType = String(current.type ?? '')
                                                        .trim()
                                                        .toLowerCase()
                                                      const nextType = String(next)
                                                        .trim()
                                                        .toLowerCase()
                                                      const patch: Record<string, DraftValue> = {
                                                        ...current,
                                                        type: next,
                                                      }
                                                      if (nextType !== 'transfer') {
                                                        patch.destination_account_id = ''
                                                      }
                                                      if (
                                                        transactionCategoryBucket(prevType) !==
                                                        transactionCategoryBucket(nextType)
                                                      ) {
                                                        patch.category_id = ''
                                                      }
                                                      return patch
                                                    })
                                                  } else {
                                                    setDraftValues((current) => ({
                                                      ...current,
                                                      [row.key]: next,
                                                    }))
                                                  }
                                                },
                                                savingEdit,
                                                proposalLedgerDraftCtx
                                              )
                                            : item.action_type === 'create_subscription' ||
                                                item.action_type === 'update_subscription'
                                              ? renderSubscriptionDraftControl(
                                                  row,
                                                  draftValue ??
                                                    initialDraftValueForField(item, row),
                                                  (next) =>
                                                    setDraftValues((current) => ({
                                                      ...current,
                                                      [row.key]: next,
                                                    })),
                                                  savingEdit,
                                                  proposalLedgerDraftCtx
                                                )
                                              : renderDraftInput(
                                                  row,
                                                  draftValue ??
                                                    initialDraftValueForField(item, row),
                                                  (next) =>
                                                    setDraftValues((current) => ({
                                                      ...current,
                                                      [row.key]: next,
                                                    })),
                                                  savingEdit
                                                )
                                          : row.value}
                                      </dd>
                                    </Fragment>
                                  )
                                })}
                              </dl>
                              {editingItemMissingRequiredTag ? (
                                <p className="text-xs text-muted-foreground">
                                  Select a tag before saving this transaction.
                                </p>
                              ) : null}
                              <div className="flex flex-wrap justify-end gap-1.5 pt-2">
                                <Button
                                  type="button"
                                  variant="ghost"
                                  size="sm"
                                  className="h-7 gap-1.5 px-1.5 text-[12px] font-normal text-zinc-500 hover:text-zinc-800"
                                  disabled={savingEdit}
                                  onClick={cancelEdit}
                                >
                                  Cancel
                                </Button>
                                <Button
                                  type="button"
                                  variant="default"
                                  size="sm"
                                  className="h-7 gap-1 rounded-md px-2.5 text-[12px] font-medium"
                                  disabled={savingEdit || editingItemMissingRequiredTag}
                                  aria-busy={savingEdit}
                                  onClick={() => {
                                    void saveEdit(item)
                                  }}
                                >
                                  {savingEdit ? 'Saving…' : 'Save'}
                                </Button>
                              </div>
                            </div>
                          </td>
                        </tr>
                      ) : null}
                      {sectionSubtotal ? (
                        <>
                          <tr aria-hidden="true">
                            <td colSpan={5} className="p-0 pt-4 pb-3 align-middle leading-none">
                              <div className="h-px w-full bg-border/60" />
                            </td>
                          </tr>
                          <tr>
                            <td colSpan={3} className="m-0 pt-0" />
                            <td colSpan={2} className="m-0 pt-0 text-right align-baseline">
                              <span className="text-[11px] font-normal text-muted-foreground">
                                Subtotal:{' '}
                              </span>
                              <span
                                className={cn(
                                  'tabular-nums text-base font-normal',
                                  invoiceAmountClass(sectionSubtotal.transactionType)
                                )}
                              >
                                {formatCellValue('amount', sectionSubtotal.amount)}{' '}
                                {sectionSubtotal.currency}
                              </span>
                            </td>
                          </tr>
                          {index < visibleInvoiceLines.length - 1 ? (
                            <tr aria-hidden="true">
                              <td colSpan={5} className="p-0 align-middle leading-none">
                                <div data-section-subtotal-gap className="min-h-[1.25rem]" />
                              </td>
                            </tr>
                          ) : null}
                        </>
                      ) : null}
                    </Fragment>
                  )
                })}
              </tbody>
              <tfoot>
                {invoiceTotals && !invoiceTotals.showDirectionalSummary ? (
                  <>
                    <tr aria-hidden="true">
                      <td colSpan={5} className="p-0 pt-4 pb-3 align-middle leading-none">
                        <div className="h-px w-full bg-border/60" />
                      </td>
                    </tr>
                    <tr>
                      <td colSpan={3} className="m-0 pt-0" />
                      <td colSpan={2} className="m-0 pt-0 text-right align-baseline">
                        <span className="text-[11px] font-normal text-muted-foreground">
                          Subtotal:{' '}
                        </span>
                        <span className="tabular-nums text-base font-normal text-foreground">
                          {formatCellValue('amount', invoiceTotals.sum)} {invoiceTotals.currency}
                        </span>
                      </td>
                    </tr>
                  </>
                ) : null}
                <tr aria-hidden="true">
                  <td colSpan={5} className="p-0 align-top leading-none">
                    <div
                      data-invoice-footer-spacer
                      className="min-h-[4.5rem] px-6 pt-8 pb-2"
                      aria-hidden="true"
                    />
                  </td>
                </tr>
              </tfoot>
            </table>
          )}
        </div>
      </CardContent>

      {isPendingGroup && hasPendingItems ? (
        <div className="flex flex-wrap items-center justify-end gap-1.5 bg-background px-6 pb-[22px] pt-2">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 gap-1.5 px-1.5 text-[12px] font-normal text-zinc-500 hover:text-zinc-800"
            disabled={!canAct || pendingAction !== null || savingEdit || !onRejectProposalGroup}
            aria-disabled={installmentPolicyTogglePending !== null}
            aria-busy={pendingAction === 'reject'}
            onClick={() => {
              void handleGroupDecision(false)
            }}
          >
            {pendingAction === 'reject' ? 'Rejecting…' : groupRejectLabel}
          </Button>
          {!isBudgetPlanGroup ? (
            <Button
              type="button"
              size="sm"
              className="h-7 gap-1 rounded-md px-2.5 text-[12px] font-medium"
              disabled={
                !canAct ||
                pendingAction !== null ||
                savingEdit ||
                hasMissingRequiredTags ||
                !onApproveProposalGroup
              }
              aria-disabled={installmentPolicyTogglePending !== null}
              aria-busy={pendingAction === 'approve'}
              onClick={() => {
                void handleGroupDecision(true)
              }}
            >
              {pendingAction === 'approve' ? 'Approving…' : groupApproveLabel}
            </Button>
          ) : null}
        </div>
      ) : !isPendingGroup && isSubscriptionGroup ? (
        <div className="flex items-center justify-end bg-background px-6 pb-[22px] pt-2">
          <Badge
            variant={proposalStatusBadgeVariant(proposalGroup.status)}
            size="sm"
            className="shrink-0"
          >
            {proposalStatusLabel(proposalGroup.status)}
          </Badge>
        </div>
      ) : null}
    </Card>
  )
}

export const ToolPermissionCard = (props: ToolPermissionCardProps) => {
  if ('proposalGroup' in props) {
    return <ProposalGroupCard {...props} />
  }
  return <PermissionRequestCard {...props} />
}
