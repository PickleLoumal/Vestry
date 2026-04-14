import { Fragment, useEffect, useMemo, useState } from 'react'

import type { VariantProps } from 'class-variance-authority'
import { Pencil } from 'lucide-react'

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
import { cn } from '@/lib/utils'
import { ledgerBusinessTagCoveredByOptions } from '@/shared/businessTags'
import { useListCategoriesCategoriesGet } from '@/shared/api'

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
  onApproveProposalGroup?: (
    messageId: number,
    groupId: string,
    version: number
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
  { key: 'start_date', label: 'Start Date', kind: 'date' },
  { key: 'settle_date', label: 'Settle Date', kind: 'date' },
  { key: 'first_due_date', label: 'First Due Date', kind: 'date' },
  { key: 'first_payment_date', label: 'First Payment Date', kind: 'date' },
  { key: 'next_due_date', label: 'Next Due Date', kind: 'date' },
  { key: 'account_id', label: 'Account', kind: 'text' },
  { key: 'category_id', label: 'Category', kind: 'text' },
  { key: 'fee_total', label: 'Fee Total', kind: 'number' },
  { key: 'fee_per_period', label: 'Fee Per Period', kind: 'number' },
  { key: 'auto_post', label: 'Auto Post', kind: 'boolean' },
  { key: 'exclude_from_budget', label: 'Exclude From Budget', kind: 'boolean' },
  { key: 'exclude_from_ei', label: 'Exclude From EI', kind: 'boolean' },
  { key: 'notes', label: 'Notes', kind: 'text' },
]

const EDITABLE_FIELDS_BY_ACTION: Record<string, readonly ProposalFieldConfig[]> = {
  create_transaction: TRANSACTION_FIELDS,
  create_budget: [
    { key: 'period_type', label: 'Period Type', kind: 'select', options: ['week', 'month', 'year'] },
    { key: 'period_value', label: 'Period Value', kind: 'text' },
    { key: 'amount', label: 'Amount', kind: 'number' },
    { key: 'currency', label: 'Currency', kind: 'text' },
    { key: 'comparison_amount_base', label: 'Comparison Amount', kind: 'number' },
    { key: 'comparison_currency', label: 'Comparison Currency', kind: 'text' },
    { key: 'comparison_policy', label: 'Comparison Policy', kind: 'text' },
    { key: 'category_id', label: 'Category', kind: 'text' },
  ],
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
    { key: 'next_billing_date', label: 'Next Billing Date', kind: 'date' },
    { key: 'category_id', label: 'Category', kind: 'text' },
    { key: 'account_id', label: 'Account', kind: 'text' },
    { key: 'auto_post', label: 'Auto Post', kind: 'boolean' },
    { key: 'active', label: 'Active', kind: 'boolean' },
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
    { key: 'next_due_date', label: 'Next Due Date', kind: 'date' },
    { key: 'account_id', label: 'Account', kind: 'text' },
    { key: 'category_id', label: 'Category', kind: 'text' },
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
  if (group.kind === 'create_budget') return 'Budget proposal'
  if (group.kind === 'create_subscription') return 'Subscription proposal'
  if (group.kind === 'create_installment') return 'Installment proposal'
  if (group.kind === 'savings_transfer') return 'Savings transfer proposal'
  return humanizeKey(group.kind)
}

/** Same bucket rules as `buildCategoryTree` (transfer → expense categories in UI). */
const transactionCategoryBucket = (txnType: string): 'income' | 'expense' =>
  String(txnType ?? '').trim().toLowerCase() === 'income' ? 'income' : 'expense'

const editableFieldsForItem = (item: ProposalItemView): readonly ProposalFieldConfig[] =>
  EDITABLE_FIELDS_BY_ACTION[item.action_type] ?? []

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

const signedAmountDisplay = (amount: number, currency: string, transactionType: TransactionType): string => {
  const sign = transactionType === 'income' ? '+' : transactionType === 'expense' ? '-' : ''
  return `${sign}${formatCellValue('amount', amount)} ${currency}`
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
    const txnType = String(payload.type ?? 'expense').trim().toLowerCase()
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
  if (field.kind === 'boolean') {
    return Boolean(payload[field.key])
  }
  if (field.kind === 'tags') {
    const tagDraft = Array.isArray(payload.tags)
      ? payload.tags.map((entry) => String(entry).trim()).filter(Boolean).join(', ')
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

const comparableDraftValue = (field: ProposalFieldConfig, value: DraftValue | undefined): string => {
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

const itemRequiresBudgetTag = (item: ProposalItemView, tagOptions: string[]): boolean => {
  if (item.action_type !== 'create_transaction' || item.status !== 'pending') {
    return false
  }
  const type = String(item.current_revision.payload.type ?? '').trim().toLowerCase()
  if (type === 'transfer') {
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
  canEdit: boolean
) => {
  const payload = item.current_revision.payload as Record<string, unknown>
  const details = item.current_revision.details as Record<string, unknown>
  const rows = isEditing ? buildDisplayRows(item) : buildInstallmentDisplayRows(item)

  const name = typeof payload.name === 'string' ? payload.name : itemPrimarySummary(item)
  const totalAmount = typeof payload.total_amount === 'number' ? payload.total_amount : null
  const currency = typeof payload.currency === 'string' ? payload.currency : 'HKD'
  const installmentsTotal = typeof payload.installments_total === 'number' ? payload.installments_total : null
  const frequency = typeof payload.frequency === 'string' ? payload.frequency : 'monthly'
  const installmentAmount = typeof payload.installment_amount === 'number' ? payload.installment_amount : null
  const conversionContext = payload.conversion_context as Record<string, unknown> | undefined

  const policyFields = [
    { key: 'auto_post', label: 'Auto Post', tooltip: 'Future due charges post automatically' },
    { key: 'exclude_from_budget', label: 'Exclude from Budget', tooltip: 'Future installment charges excluded from budget analytics' },
    { key: 'exclude_from_ei', label: 'Exclude from EI', tooltip: 'Future installment charges excluded from EI analytics' },
  ]

  return (
    <div className="flex flex-col gap-6 pt-2">
      {/* Hero Section */}
      <div className="flex flex-col gap-4">
        <div className="flex items-start justify-between gap-4">
          <div className="flex flex-col gap-1">
            <h3 className="text-base font-medium leading-snug text-foreground">{name}</h3>
            <div className="flex flex-wrap items-center gap-2">
              {installmentsTotal && (
                <Badge variant="secondary" className="rounded-full bg-zinc-100 text-zinc-700 px-2 py-0 text-[11px] font-normal">
                  {installmentsTotal} periods
                </Badge>
              )}
              {frequency && (
                <Badge variant="secondary" className="rounded-full bg-zinc-100 text-zinc-700 px-2 py-0 text-[11px] font-normal capitalize">
                  {frequency}
                </Badge>
              )}
              {installmentAmount && (
                <Badge variant="secondary" className="rounded-full bg-zinc-100 text-zinc-700 px-2 py-0 text-[11px] font-normal">
                  {formatCellValue('amount', installmentAmount)} / period
                </Badge>
              )}
            </div>
          </div>
          <div className="flex flex-col items-end gap-1">
            <span className="tabular-nums text-base font-medium text-foreground">
              {totalAmount ? formatCellValue('amount', totalAmount) : '—'} {currency}
            </span>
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

      {/* Policy Pills */}
      <div className="flex flex-wrap gap-2 mb-6">
        {policyFields.map(pf => {
          const isEditableRow = isEditing && editableFields.some(f => f.key === pf.key)
          const val = isEditableRow ? draftValues[pf.key] : payload[pf.key]
          const checked = Boolean(val)

          return (
            <label
              key={pf.key}
              title={pf.tooltip}
              className={cn(
                "inline-flex items-center gap-2 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors",
                checked
                  ? "border-zinc-200 bg-white text-zinc-900 shadow-sm"
                  : "border-transparent bg-zinc-100 text-zinc-500",
                isEditableRow ? "cursor-pointer hover:bg-zinc-50" : "cursor-default"
              )}
            >
              <input
                type="checkbox"
                className={cn(
                  "size-3.5 rounded-sm border-zinc-300 text-zinc-900 focus:ring-zinc-900 cursor-inherit",
                  !isEditableRow && "opacity-70"
                )}
                checked={checked}
                disabled={!isEditableRow}
                onChange={(e) => {
                  if (isEditableRow) {
                    setDraftValues((current) => ({ ...current, [pf.key]: e.target.checked }))
                  }
                }}
              />
              {pf.label}
            </label>
          )
        })}
      </div>

      {/* Details List (HSBC Style) */}
      <div className={cn("flex flex-col", isEditing && "rounded-xl border border-zinc-200 bg-zinc-50/50 p-4")}>
        <div className="flex flex-col divide-y divide-zinc-100">
          {rows.map((row) => {
            const isEditableRow = isEditing && editableFields.some((field) => field.key === row.key)
            const draftValue = draftValues[row.key]
            
            // Hide fields already in hero or pills
            if (!isEditing && ['name', 'total_amount', 'currency', 'installments_total', 'frequency', 'installment_amount', 'auto_post', 'exclude_from_budget', 'exclude_from_ei'].includes(row.key)) {
              return null
            }
            // Even in editing, hide policy pills from the list because they are rendered above
            if (isEditing && ['auto_post', 'exclude_from_budget', 'exclude_from_ei'].includes(row.key)) {
              return null
            }

            let displayValue = row.value
            if (!isEditing) {
              if (row.key === 'account_id' && typeof details.account_display === 'string' && details.account_display) {
                displayValue = details.account_display
              } else if (row.key === 'category_id' && typeof details.category_display === 'string' && details.category_display) {
                displayValue = details.category_display
              }
            }

            return (
              <div key={row.key} className={cn("flex items-center justify-between gap-4 py-3", isEditing && "py-2 border-none")}>
                <span className="text-sm text-zinc-500 shrink-0">{row.label}</span>
                <div className={cn("text-sm text-zinc-900 flex-1 text-right", (row.key === 'amount' || row.key.endsWith('_amount') || row.key.endsWith('_total')) && 'tabular-nums font-medium')}>
                  {isEditableRow
                    ? renderDraftInput(
                        row,
                        draftValue ?? initialDraftValueForField(item, row),
                        (next) =>
                          setDraftValues((current) => ({
                            ...current,
                            [row.key]: next,
                          })),
                        savingEdit
                      )
                    : displayValue}
                </div>
              </div>
            )
          })}
        </div>
        
        {isEditing && (
          <div className="flex flex-wrap justify-end gap-2 pt-4 mt-2 border-t border-zinc-200">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={savingEdit}
              onClick={cancelEdit}
              className="rounded-full"
            >
              Cancel
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={savingEdit}
              aria-busy={savingEdit}
              onClick={() => {
                void saveEdit(item)
              }}
              className="rounded-full"
            >
              {savingEdit ? 'Saving…' : 'Save'}
            </Button>
          </div>
        )}
      </div>

      {/* Conversion Context */}
      {!isEditing && conversionContext && (
        <div className="border-t border-border/60 pt-4">
          <p className="text-[11px] text-zinc-500">
            Converted from statement
            {typeof conversionContext.statement_note === 'string' ? ` (${conversionContext.statement_note})` : ''}
            {typeof conversionContext.statement_amount === 'number' ? ` · ${formatCellValue('amount', conversionContext.statement_amount)}` : ''}
          </p>
        </div>
      )}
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
      { key: 'amount', label: 'Amount', kind: 'number', value: formatCellValue('amount', payload.amount) },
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

  return editableFieldsForItem(item).map((field) => ({
    ...field,
    value: formatCellValue(field.key, payload[field.key]),
  }))
}

const buildInstallmentDisplayRows = (item: ProposalItemView): ProposalFieldRow[] => {
  const payload = item.current_revision.payload as Record<string, unknown>
  const details = item.current_revision.details as Record<string, unknown>

  return INSTALLMENT_DISPLAY_FIELDS.map((field) => {
    let value: unknown = payload[field.key]
    if (field.key === 'account_id') {
      value =
        (typeof details.account_display === 'string' && details.account_display.trim()) ||
        payload.account_id
    } else if (field.key === 'category_id') {
      value =
        (typeof details.category_display === 'string' && details.category_display.trim()) ||
        payload.category_id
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
    trimmed === '' ? (allowEmpty ? PROPOSAL_SELECT_EMPTY : (merged[0]?.value ?? PROPOSAL_SELECT_EMPTY)) : trimmed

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
          {allowEmpty ? (
            <SelectItem value={PROPOSAL_SELECT_EMPTY}>{emptyLabel}</SelectItem>
          ) : null}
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
    const primary = raw.split(',').map((s) => s.trim()).filter(Boolean)[0] ?? ''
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
                <TableCell colSpan={2} className="px-5 py-6 text-center text-sm text-muted-foreground">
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

const ProposalGroupCard = ({
  proposalGroup,
  messageId,
  canAct,
  onApproveProposalGroup,
  onRejectProposalGroup,
  onEditProposalGroupItem,
}: ProposalCardProps) => {
  const [pendingAction, setPendingAction] = useState<'approve' | 'reject' | null>(null)
  const [editingItemId, setEditingItemId] = useState<string | null>(null)
  const [draftValues, setDraftValues] = useState<Record<string, DraftValue>>({})
  const [initialDraftValues, setInitialDraftValues] = useState<Record<string, DraftValue>>({})
  const [savingEdit, setSavingEdit] = useState(false)

  const items = useMemo(
    () => [...proposalGroup.items].sort((a, b) => a.display_order - b.display_order),
    [proposalGroup.items]
  )
  const invoiceLines = useMemo(
    () => items.map((item) => ({ item, line: buildInvoiceLineMeta(item) })),
    [items]
  )
  const isPendingGroup = proposalGroup.status === 'pending'
  const isInstallmentGroup = proposalGroup.kind === 'create_installment' || proposalGroup.kind === 'settle_installment'
  const hasPendingItems = items.some((item) => item.status === 'pending')
  const canEdit = canAct && isPendingGroup && !!onEditProposalGroupItem
  const groupApproveLabel = items.length > 1 ? 'Approve all' : 'Approve'
  const groupRejectLabel = items.length > 1 ? 'Reject all' : 'Reject'

  const startEdit = (item: ProposalItemView) => {
    const nextDraftEntries = editableFieldsForItem(item).map((field) => [
      field.key,
      initialDraftValueForField(item, field),
    ] as const)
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

  const saveEdit = async (item: ProposalItemView) => {
    if (!onEditProposalGroupItem || savingEdit) {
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
    if (!canAct || pendingAction !== null || savingEdit) {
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

  const invoiceDate =
    typeof proposalGroup.created_at === 'string' && proposalGroup.created_at.trim().length > 0
      ? new Date(proposalGroup.created_at).toLocaleDateString(undefined, { dateStyle: 'medium' })
      : null
  const invoiceTotals = useMemo(() => {
    if (items.length === 0) {
      return null
    }
    let sum = 0
    let income = 0
    let expense = 0
    let currency: string | null = null
    let supportsDirectionalSummary = true
    for (const item of items) {
      const line = buildInvoiceLineMeta(item)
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
  }, [items])
  const invoiceSectionSubtotals = useMemo(() => {
    const subtotals = new Map<number, InvoiceSectionSubtotal>()
    if (!invoiceTotals?.showDirectionalSummary || !invoiceTotals.currency) {
      return subtotals
    }

    const lastIndexByType = new Map<'income' | 'expense', number>()
    let income = 0
    let expense = 0

    invoiceLines.forEach(({ line }, index) => {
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
  }, [invoiceLines, invoiceTotals])

  const editingItem = useMemo(
    () => (editingItemId ? items.find((i) => i.item_id === editingItemId) ?? null : null),
    [items, editingItemId]
  )

  const ledgerEditActive =
    Boolean(editingItemId) && editingItem?.action_type === 'create_transaction'

  const draftTxnType = useMemo((): TransactionType => {
    if (!ledgerEditActive || !editingItem) {
      return 'expense'
    }
    const fromDraft = String(draftValues.type ?? '').trim().toLowerCase()
    if (fromDraft === 'income' || fromDraft === 'transfer' || fromDraft === 'expense') {
      return fromDraft
    }
    const payload = editingItem.current_revision.payload as Record<string, unknown>
    const fromPayload = String(payload.type ?? 'expense').trim().toLowerCase()
    if (fromPayload === 'income' || fromPayload === 'transfer') {
      return fromPayload
    }
    return 'expense'
  }, [ledgerEditActive, editingItem, draftValues.type])

  const { data: accountsData } = useAccountsForType(draftTxnType, { enabled: ledgerEditActive })
  const { data: categoriesRes } = useListCategoriesCategoriesGet({
    query: { enabled: ledgerEditActive },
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
    if (!ledgerEditActive) {
      return []
    }
    const { categoryById } = buildCategoryTree(categories, draftTxnType)
    return Array.from(categoryById.values()).sort((a, b) =>
      (a.full_path ?? a.name).localeCompare(b.full_path ?? b.name, 'zh-Hans')
    )
  }, [ledgerEditActive, categories, draftTxnType])

  const tagOptions = useMemo(
    () => resolveBusinessTagOptions(businessTagsData),
    [businessTagsData]
  )
  const missingRequiredTagItems = useMemo(
    () => items.filter((item) => itemRequiresBudgetTag(item, tagOptions)),
    [items, tagOptions]
  )
  const hasMissingRequiredTags = missingRequiredTagItems.length > 0
  const editingItemMissingRequiredTag = useMemo(() => {
    if (!ledgerEditActive || !editingItem || draftTxnType === 'transfer') {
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

  // Drop account IDs that are invalid for the loaded `/accounts/for-type?transaction_type=` payload.
  useEffect(() => {
    if (!ledgerEditActive || !accountsData) {
      return
    }
    setDraftValues((current) => {
      let changed = false
      const next = { ...current }
      const src = String(next.source_account_id ?? '').trim()
      if (src !== '' && !accountsData.source_accounts.some((a) => a.id === src)) {
        next.source_account_id = ''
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
  }, [ledgerEditActive, draftTxnType, accountsData])

  // When the category tree changes (e.g. income ↔ expense), clear orphan category_id so the
  // select is not stuck on the synthetic "Current value" row.
  useEffect(() => {
    if (!ledgerEditActive) {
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
  }, [ledgerEditActive, categoryOptions])

  return (
    <Card className="overflow-hidden rounded-lg border-border bg-card shadow-none">
      <CardHeader className="flex flex-col gap-0 p-0">
        <div className="flex items-start justify-between gap-4 px-6 pb-[26px] pt-[26px]">
          <div className="flex min-w-0 flex-col gap-1">
            <CardTitle className="text-lg font-semibold leading-snug tracking-tight text-foreground">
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

      <CardFooter className="flex flex-col items-stretch gap-2 bg-background p-0 px-6 pt-0 pb-[22px] text-[11px] text-zinc-500">
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          {proposalGroup.summary ? (
            <>
              <p className="text-[10px] font-medium text-zinc-500">Memo</p>
              <p className="text-[11px] leading-snug text-zinc-500">{proposalGroup.summary}</p>
            </>
          ) : (
            <span className="tabular-nums text-[10px] text-zinc-500">
              Version {proposalGroup.version}
            </span>
          )}
          {hasMissingRequiredTags ? (
            <span className="text-[10px] text-zinc-500">
              Select a tag for each transaction before approving.
            </span>
          ) : null}
        </div>
      </CardFooter>

      <CardContent className="flex flex-col gap-0 p-0">
        <div className="overflow-x-auto px-6 pb-5">
          {isInstallmentGroup ? (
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
                    canEdit
                  )}
                </Fragment>
              ))}
            </div>
          ) : (
            <table className="w-full min-w-[36rem] border-separate border-spacing-0 text-sm">
              <caption className="sr-only">
                {proposalKindLabel(proposalGroup)} line items
              </caption>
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
                <th colSpan={3} className="pb-[50px] pt-[19px] text-left align-top font-normal">
                  <p className="text-[11px] text-zinc-500">Invoice no.</p>
                  <p className="mt-0.5 break-all font-mono text-[13px] leading-snug text-zinc-900">
                    {proposalGroup.group_id}
                  </p>
                </th>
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
              {invoiceLines.map(({ item, line }, index) => {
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
                              <span className="shrink-0 text-[11px] text-muted-foreground">Not tagged</span>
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
                          {item.status === 'pending' && canEdit && editableFields.length > 0 && !isEditing ? (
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
                        <td colSpan={5} className="border-b border-border/60 bg-muted/10 px-4 py-4">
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
                                                    const prevType = String(current.type ?? '').trim().toLowerCase()
                                                    const nextType = String(next).trim().toLowerCase()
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
                                          : renderDraftInput(
                                              row,
                                              draftValue ?? initialDraftValueForField(item, row),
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
                            <div className="flex flex-wrap justify-end gap-2 pt-2">
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                disabled={savingEdit}
                                onClick={cancelEdit}
                              >
                                Cancel
                              </Button>
                              <Button
                                type="button"
                                size="sm"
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
                        {index < invoiceLines.length - 1 ? (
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
                      <span className="text-[11px] font-normal text-muted-foreground">Subtotal: </span>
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
            aria-busy={pendingAction === 'reject'}
            onClick={() => {
              void handleGroupDecision(false)
            }}
          >
            {pendingAction === 'reject' ? 'Rejecting…' : groupRejectLabel}
          </Button>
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
            aria-busy={pendingAction === 'approve'}
            onClick={() => {
              void handleGroupDecision(true)
            }}
          >
            {pendingAction === 'approve' ? 'Approving…' : groupApproveLabel}
          </Button>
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
