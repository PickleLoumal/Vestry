import { Pencil, Trash2 } from 'lucide-react'

import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { SubscriptionBrandMark } from '@/components/subscriptions/SubscriptionBrandMark'
import { daysUntil } from '@/components/subscriptions/utils'
import type { AccountOption } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import { Clock03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ProposalItemView } from '../../proposals/types'
import { MoneyDisplayParts } from '../shared/MoneyParts'
import { type ProposalLedgerDraftCtx, renderSubscriptionDraftControl } from '../shared/controls'
import { initialDraftValueForField } from '../shared/drafts'
import { asRecord, formatCellValue, humanizeKey } from '../shared/formatters'
import type { DraftValue, ProposalFieldConfig } from '../shared/types'
import { buildSubscriptionDisplayModel } from './displayModel'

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
  if (actionType === 'pause_subscription') return 'Pause'
  if (actionType === 'resume_subscription') return 'Resume'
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

/** Fields rendered as badges — never duplicated as a bottom diff row. */
const SUBSCRIPTION_BADGE_KEYS = new Set(['frequency', 'auto_post', 'category_id'])

type SubscriptionBadgeState = 'none' | 'new' | 'changed'
type SubscriptionBadge = { key: string; label: string; state: SubscriptionBadgeState }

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
  missingRequiredTag: boolean
) => {
  const displayModel = buildSubscriptionDisplayModel(item)
  const name = displayModel.name
  const sourceUrl = subscriptionSourceUrl(item)
  const storedIconUrl = subscriptionStoredIconUrl(item)
  const isDelete = item.action_type === 'delete_subscription'
  const editable = editableFields.length > 0
  const hero = displayModel.hero
  const billing = displayModel.billing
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
              <span className="invisible flex h-12 flex-col items-center justify-center text-center">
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
                    'inline-flex items-baseline gap-1.5 text-[30px] font-medium leading-none tracking-tight tabular-nums text-zinc-900',
                    isDelete && 'text-zinc-400'
                  )}
                >
                  <SubscriptionHeroAmount value={hero.after} lineThrough={isDelete} />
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
                      'inline-flex items-center gap-1.5 px-2 py-0.5',
                      badge.state === 'new' && 'bg-emerald-50 text-emerald-700',
                      badge.state === 'changed' && 'bg-amber-50 text-amber-700'
                    )}
                  >
                    {badge.key === 'auto_post' ? (
                      <HugeiconsIcon icon={Clock03Icon} size={12} strokeWidth={2} aria-hidden />
                    ) : null}
                    {badge.label}
                  </Badge>
                )
              })}
            </div>
          ) : null}
        </div>

        {/* Bottom meta — set 1.5cm below the middle; no divider of its own */}
        {showBottom ? (
          <div
            className="mt-[1.5cm] flex flex-col divide-y divide-zinc-100"
            data-landing-divider-group="subscription-meta"
          >
            {bottomRows.map((row) => {
              const account =
                row.key === 'account_id' ? subscriptionAccount(item, ledger.accountsData) : null
              const rowEdit = renderInlineEditControl(
                row.key,
                row.key === 'tags'
                  ? 'w-44 [&_button]:h-8 [&_button]:text-[12px]'
                  : 'w-48 [&_button]:h-8 [&_button]:text-[12px] [&_input]:h-8 [&_input]:py-1 [&_input]:text-[12px]'
              )
              const displayNode =
                row.key === 'account_id' && row.after ? (
                  <AccountCardPill
                    value={subscriptionAccountName(row.after, account)}
                    accountName={subscriptionAccountName(row.after, account)}
                    cardLast4={subscriptionAccountLast4(item, account)}
                    network={subscriptionAccountNetwork(item, account)}
                    variant="account"
                    size="sm"
                  />
                ) : (
                  row.after
                )
              return (
                <div
                  key={row.key}
                  className="flex flex-row items-baseline gap-4 py-3"
                  data-landing-before-first-divider={
                    row.key === 'next_due_date' ? 'true' : undefined
                  }
                  data-landing-first-divider-row={row.key === 'account_id' ? 'true' : undefined}
                >
                  <span className="w-40 shrink-0 text-[13px] font-normal text-zinc-500 sm:w-44">
                    {row.label}
                  </span>
                  <div className="flex min-w-0 flex-1 items-baseline justify-end gap-2 text-right">
                    {row.before && !rowEdit ? (
                      <span className="truncate text-sm text-zinc-400 line-through decoration-zinc-300">
                        {row.before}
                      </span>
                    ) : null}
                    {rowEdit ?? (
                      <span
                        className={cn(
                          'min-w-0 flex-1 text-right text-sm text-zinc-900',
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
                <span className="w-40 shrink-0 text-[13px] font-normal text-zinc-500 sm:w-44">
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
