import { Pencil, Trash2 } from '@/components/icons/AppIcons'

import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { AccountMaskedLast4 } from '@/components/accounts/AccountLabelWithLast4'
import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { defaultColorForName } from '@/features/categories/categoryTree'
import { SubscriptionBrandMark } from '@/components/subscriptions/SubscriptionBrandMark'
import type { AccountOption } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME } from '@/components/ui/OverviewKpiCard'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import { HashtagIcon, RepeatIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ProposalItemView } from '../../proposals/types'
import { MoneyDisplayParts } from '@/components/common/MoneyParts'
import { type ProposalLedgerDraftCtx, renderSubscriptionDraftControl } from '../shared/controls'
import { initialDraftValueForField } from '../shared/drafts'
import { asRecord, formatCellValue, formatRelativeDueDate, humanizeKey } from '../shared/formatters'
import type { DraftValue, ProposalFieldConfig } from '../shared/types'
import {
  buildSubscriptionDisplayModel,
  subscriptionDetailCurrency,
  subscriptionResultingRaw,
} from './displayModel'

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

export const subscriptionChangeDescriptionNote = (item: ProposalItemView): string | undefined => {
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

export const subscriptionActionLabel = (actionType: string): string => {
  if (actionType === 'create_subscription') return 'Create'
  if (actionType === 'update_subscription') return 'Update'
  if (actionType === 'delete_subscription') return 'Delete'
  return humanizeKey(actionType)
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

const subscriptionStoredIconSource = (item: ProposalItemView): string | null => {
  const details = asRecord(item.current_revision.details)
  const current = asRecord(details.current_subscription)
  const candidates = [
    current.icon_source,
    item.current_revision.payload.icon_source,
    details.icon_source,
  ]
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
  schedule: 'Schedule',
  schedule_change: 'Schedule change',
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
  return formatCellValue(key, value)
}

type SubscriptionDiffRow = {
  key: string
  label: string
  before: string | null
  after: string | null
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

function subscriptionAccountById(
  accountsData: ProposalLedgerDraftCtx['accountsData'],
  accountId: unknown
): AccountOption | null {
  if (typeof accountId !== 'string' || accountId.trim() === '') return null
  const id = accountId.trim()
  return (
    accountsData?.source_accounts.find((account) => account.id === id) ??
    accountsData?.destination_accounts.find((account) => account.id === id) ??
    null
  )
}

const subscriptionAccount = (
  item: ProposalItemView,
  accountsData: ProposalLedgerDraftCtx['accountsData']
): AccountOption | null =>
  subscriptionAccountById(accountsData, subscriptionResultingRaw(item, 'account_id'))

const subscriptionAccountNetwork = (
  item: ProposalItemView,
  account: AccountOption | null
): string | null => {
  const payload = asRecord(item.current_revision.payload)
  const details = asRecord(item.current_revision.details)
  const current = asRecord(details.current_subscription)
  const after = asRecord(details.after)
  const network =
    account?.card_network ??
    payload.account_card_network ??
    details.account_card_network ??
    after.account_card_network ??
    current.account_card_network
  return typeof network === 'string' ? network : null
}

const subscriptionAccountLast4 = (
  item: ProposalItemView,
  account: AccountOption | null
): string | null => {
  const payload = asRecord(item.current_revision.payload)
  const details = asRecord(item.current_revision.details)
  const current = asRecord(details.current_subscription)
  const after = asRecord(details.after)
  const last4 =
    account?.card_last4 ??
    payload.card_last4 ??
    payload.account_card_last4 ??
    details.card_last4 ??
    details.account_card_last4 ??
    after.card_last4 ??
    after.account_card_last4 ??
    current.card_last4 ??
    current.account_card_last4
  return typeof last4 === 'string' ? last4 : null
}

const subscriptionAccountName = (
  displayValue: string | null | undefined,
  account: AccountOption | null
): string | null => {
  if (account?.name?.trim()) return account.name.trim()

  const display = displayValue?.trim()
  if (!display) return null
  return /^••••\s*\d{4}$/.test(display) ? null : display
}

function SubscriptionHeroAmount({
  value,
  lineThrough = false,
}: {
  value: string | null
  lineThrough?: boolean
}) {
  return <MoneyDisplayParts value={value} lineThrough={lineThrough} />
}

/** Changed fields; cadence and automatic posting share the frequency row. */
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
      key !== 'next_due_date' &&
      key !== 'schedule' &&
      key !== 'auto_post'
  )
  return keys
    .map((key) => {
      const beforeValue = subscriptionFieldDisplayValue(key, before, currency)
      const afterValue = subscriptionFieldDisplayValue(key, after, currency)
      return {
        key,
        label: SUBSCRIPTION_DIFF_FIELD_LABEL[key] ?? humanizeKey(key),
        // An explicit change from an empty field reads "None" (struck), not a dash.
        before: beforeValue && beforeValue !== '—' ? beforeValue : 'None',
        after: afterValue,
      }
    })
    .filter(
      (row) => (row.after !== null || row.before !== 'None') && row.before !== (row.after ?? 'None')
    )
}

/** Combined frequency, next due date, and unchanged metadata. */
const buildSubscriptionDiffRows = (
  item: ProposalItemView,
  timezone: string | undefined
): SubscriptionDiffRow[] => {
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
  const schedule = asRecord(subscriptionResultingRaw(item, 'schedule'))
  const frequency = typeof schedule.frequency === 'string' ? schedule.frequency.trim() : ''
  const previousFrequency = asRecord(before.schedule).frequency
  if (frequency || typeof subscriptionResultingRaw(item, 'auto_post') === 'boolean') {
    rows.push({
      key: 'frequency',
      label: 'Frequency',
      before:
        typeof previousFrequency === 'string' && previousFrequency !== frequency
          ? humanizeKey(previousFrequency)
          : null,
      after: frequency ? humanizeKey(frequency) : null,
    })
  }
  if (
    item.action_type !== 'delete_subscription' &&
    subscriptionResultingRaw(item, 'active') !== false
  ) {
    const dueRaw = subscriptionResultingRaw(item, 'next_due_date')
    if (typeof dueRaw === 'string' && dueRaw.trim().length > 0) {
      const parsed = new Date(dueRaw)
      if (!Number.isNaN(parsed.getTime())) {
        rows.push({
          key: 'next_due_date',
          label: 'Next due',
          before: null,
          after: formatRelativeDueDate(dueRaw, timezone),
        })
      }
    }
  }
  const changedSchedule = asRecord(after.schedule)
  if (typeof changedSchedule.subscription_date === 'string') {
    const previousSchedule = asRecord(before.schedule)
    rows.push({
      key: 'schedule_start',
      label: 'Subscription date',
      before:
        typeof previousSchedule.subscription_date === 'string'
          ? previousSchedule.subscription_date
          : null,
      after: changedSchedule.subscription_date,
    })
  }
  for (const key of ['account_id', 'category_id', 'tags']) {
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
export const renderSubscriptionCard = (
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
  status?: React.ReactNode
) => {
  const displayModel = buildSubscriptionDisplayModel(item)
  const name = displayModel.name
  const sourceUrl = subscriptionSourceUrl(item)
  const storedIconUrl = subscriptionStoredIconUrl(item)
  const storedIconSource = subscriptionStoredIconSource(item)
  const isDelete = item.action_type === 'delete_subscription'
  const editable = editableFields.length > 0
  const hero = displayModel.hero
  const billing = displayModel.billing
  const before = asRecord(item.current_revision.details.before)
  const after = asRecord(item.current_revision.details.after)
  const autoPost = subscriptionResultingRaw(item, 'auto_post') === true
  const statusChange =
    typeof after.active === 'boolean'
      ? `${before.active ? 'Active' : 'Paused'} → ${after.active ? 'Active' : 'Paused'}`
      : null
  const bottomRowOrder: Record<string, number> = {
    frequency: 0,
    next_due_date: 1,
    account_id: 2,
    category_id: 3,
    tags: 4,
  }
  const bottomRows = [
    ...buildSubscriptionChangedRows(item),
    ...buildSubscriptionDiffRows(item, ledger.timezone),
  ].sort((a, b) => (bottomRowOrder[a.key] ?? 5) - (bottomRowOrder[b.key] ?? 5))
  const guardrail = subscriptionGuardrailNote(item)
  const editableFieldByKey = new Map(editableFields.map((field) => [field.key, field]))
  const inlineEditableKeys = new Set([
    'name',
    'amount',
    'currency',
    'account_id',
    'category_id',
    'tags',
    'auto_post',
  ])
  const editingExtraFields = isEditing
    ? editableFields.filter(
        (field) => !inlineEditableKeys.has(field.key) && field.key !== 'source_url'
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
          iconSource={storedIconSource}
          iconUrl={storedIconUrl}
          size="lg"
          dimmed={isDelete}
          className="size-12 rounded-2xl text-[13px]"
        />
        <div className="flex shrink-0 flex-col items-end gap-1.5">
          <div className="flex items-start gap-1.5">
            {status ?? (billing ? (
              <span className="invisible flex h-12 flex-col items-center justify-center text-center">
                <span className="rounded-md bg-inverse px-1.5 py-0.5 text-[9px] font-medium leading-none tracking-wide text-inverse-foreground shadow-sm">
                  {billing.month}
                </span>
                <span className="mt-1 text-sm font-semibold leading-none tabular-nums text-foreground">
                  {billing.day}
                </span>
                <span className="mt-1.5 text-[8px] leading-none text-subtle">
                  {billing.weekday}
                </span>
              </span>
            ) : null)}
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
                  'truncate text-[13px] font-medium leading-snug text-muted-foreground',
                  isDelete && 'text-subtle line-through decoration-disabled'
                )}
              >
                {name}
              </h3>
            )}
            <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
              {hero.before ? (
                <span className="text-base tabular-nums text-subtle line-through decoration-disabled">
                  {hero.before}
                </span>
              ) : null}
              {isEditing && amountEdit ? (
                amountEdit
              ) : (
                <span
                  className={cn(
                    'vestry-type-money inline-flex items-baseline gap-1.5 text-foreground',
                    OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME,
                    isDelete && 'text-subtle'
                  )}
                >
                  <SubscriptionHeroAmount value={hero.after} lineThrough={isDelete} />
                </span>
              )}
              {isEditing && currencyEdit ? currencyEdit : null}
              {hero.cadence && hero.after ? (
                <span className="text-sm text-subtle">{hero.cadence}</span>
              ) : null}
            </div>
          </div>

          {statusChange ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge variant="muted" size="sm" className="bg-amber-soft px-2 py-0.5 text-amber-ink">
                {statusChange}
              </Badge>
            </div>
          ) : null}
        </div>

        {/* Bottom meta — set 1.5cm below the middle; no divider of its own */}
        {showBottom ? (
          <div
            className="mt-[1.5cm] flex flex-col divide-y divide-border-soft"
            data-landing-divider-group="subscription-meta"
          >
            {bottomRows.map((row) => {
              const account =
                row.key === 'account_id' ? subscriptionAccount(item, ledger.accountsData) : null
              const accountName = subscriptionAccountName(row.after, account)
              const accountLast4 = subscriptionAccountLast4(item, account)
                ?.replace(/\D/g, '')
                .slice(-4)
              const autoPostEdit =
                row.key === 'frequency' ? renderInlineEditControl('auto_post') : null
              const rowEdit =
                row.key === 'frequency' ? (
                  autoPostEdit ? (
                    <div className="inline-flex items-center gap-2">
                      <span>{row.after}</span>
                      {autoPostEdit}
                    </div>
                  ) : null
                ) : (
                  renderInlineEditControl(
                    row.key,
                    row.key === 'tags'
                      ? 'w-44 [&_button]:h-8 [&_button]:text-[12px]'
                      : 'w-48 [&_button]:h-8 [&_button]:text-[12px] [&_input]:h-8 [&_input]:py-1 [&_input]:text-[12px]'
                  )
                )
              let displayNode: React.ReactNode =
                row.key === 'account_id' && row.after ? (
                  <span className="inline-flex max-w-full items-center gap-1.5 align-middle text-xs">
                    <AccountCardThumbnail
                      account={{
                        id:
                          account?.id ?? String(subscriptionResultingRaw(item, 'account_id') ?? ''),
                        name: accountName ?? '',
                        card_network: subscriptionAccountNetwork(item, account),
                      }}
                      width={24}
                    />
                    {accountName ? (
                      <span className="min-w-0 max-w-[16rem] truncate font-semibold">
                        {accountName}
                      </span>
                    ) : null}
                    <AccountMaskedLast4 last4={accountLast4?.length === 4 ? accountLast4 : null} />
                  </span>
                ) : (
                  row.after
                )
              if (row.key === 'frequency') {
                displayNode = (
                  <span className="inline-flex items-center gap-2">
                    <span>{row.after ?? '—'}</span>
                    {autoPost ? (
                      <Badge
                        variant="muted"
                        size="sm"
                        className="inline-flex items-center gap-1 rounded-full bg-emerald-soft text-emerald-ink"
                        aria-label="Auto-post enabled"
                        title="Automatically posts due charges"
                      >
                        <HugeiconsIcon icon={RepeatIcon} size={12} strokeWidth={1.8} aria-hidden />
                        Recurring
                      </Badge>
                    ) : null}
                  </span>
                )
              } else if (row.key === 'category_id' && row.after) {
                const categoryId = subscriptionResultingRaw(item, 'category_id')
                const category = ledger.categoryOptions.find((option) => option.id === categoryId)
                displayNode = (
                  <span className="inline-flex items-center gap-2">
                    <CategoryTreeMarker
                      color={category?.color || defaultColorForName(category?.name || row.after)}
                    />
                    <span>{row.after}</span>
                  </span>
                )
              } else if (row.key === 'tags' && row.after) {
                displayNode = (
                  <span className="inline-flex items-center gap-1.5">
                    <HugeiconsIcon
                      icon={HashtagIcon}
                      size={14}
                      strokeWidth={1.7}
                      className="shrink-0 text-subtle"
                      aria-hidden
                    />
                    <span>{row.after}</span>
                  </span>
                )
              }
              return (
                <div
                  key={row.key}
                  className="flex flex-row items-baseline gap-4 py-3"
                  data-landing-before-first-divider={row.key === 'frequency' ? 'true' : undefined}
                  data-landing-first-divider-row={row.key === 'next_due_date' ? 'true' : undefined}
                >
                  <span className="w-40 shrink-0 text-[13px] font-normal text-muted-foreground sm:w-44">
                    {row.label}
                  </span>
                  <div className="flex min-w-0 flex-1 items-baseline justify-end gap-2 text-right">
                    {row.before && !rowEdit ? (
                      <span className="truncate text-sm text-subtle line-through decoration-disabled">
                        {row.before}
                      </span>
                    ) : null}
                    {rowEdit ?? (
                      <span
                        className={cn(
                          'min-w-0 flex-1 text-right text-sm text-foreground',
                          row.key === 'amount' && 'tabular-nums font-medium',
                          row.key.endsWith('_date') && 'tabular-nums'
                        )}
                      >
                        {displayNode ?? '—'}
                      </span>
                    )}
                  </div>
                </div>
              )
            })}
            {editingExtraFields.map((field) => (
              <div key={field.key} className="flex flex-row items-baseline gap-4 py-3">
                <span className="w-40 shrink-0 text-[13px] font-normal text-muted-foreground sm:w-44">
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
              <div className="flex items-start gap-2 text-[12px] leading-relaxed text-muted-foreground">
                <Trash2 className="mt-0.5 size-3.5 shrink-0 text-subtle" aria-hidden="true" />
                <span>
                  {guardrail ??
                    'Approval removes this subscription plan. Past transactions and journal entries are kept.'}
                </span>
              </div>
            ) : null}
          </div>
        ) : null}
        {isEditing ? (
          <div className="mt-5 flex flex-wrap items-center justify-between gap-4 border-t border-border-soft pt-4">
            <div className="text-[13px] font-medium text-rose-ink">
              {missingRequiredTag ? 'Please select a tag before saving.' : ''}
            </div>
            <div className="flex flex-wrap items-center justify-end gap-1.5">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-7 gap-1.5 px-1.5 text-[12px] font-normal text-muted-foreground hover:text-strong"
                disabled={savingEdit}
                onClick={cancelEdit}
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant="default"
                size="sm"
                className="h-7 gap-1 rounded-md supports-[corner-shape:squircle]:rounded-[calc(var(--radius-md)*1.8)] px-2.5 text-[12px] font-medium"
                disabled={savingEdit || missingRequiredTag}
                aria-busy={savingEdit}
                onClick={() => void saveEdit(item)}
              >
                Save
              </Button>
            </div>
          </div>
        ) : item.status === 'pending' && canEdit && editable ? (
          <div className="mt-5 flex justify-end">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 gap-1.5 rounded-md supports-[corner-shape:squircle]:rounded-[calc(var(--radius-md)*1.8)] px-2 text-[12px] font-normal text-muted-foreground hover:bg-surface-soft hover:text-foreground"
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
