import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { InstallmentTimeline } from '@/components/installments/InstallmentTimeline'
import { Pencil } from '@/components/icons/AppIcons'

import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { defaultColorForName } from '@/features/categories/categoryTree'
import { Button } from '@/components/ui/Button'
import { OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME } from '@/components/ui/OverviewKpiCard'
import { Badge } from '@/components/ui/badge'
import { Checkbox } from '@/components/ui/checkbox'
import { Label } from '@/components/ui/label'
import { cn } from '@/lib/utils'
import { Clock03Icon, HashtagIcon, RepeatIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ProposalGroupView, ProposalItemView } from '../../proposals/types'
import { MoneyParts } from '@/components/common/MoneyParts'
import { type ProposalLedgerDraftCtx, renderInstallmentDraftControl } from '../shared/controls'
import { buildDisplayRows, buildInstallmentDisplayRows } from '../shared/displayRows'
import { initialDraftValueForField } from '../shared/drafts'
import {
  amountNumber,
  formatRelativeDueDate,
  humanizeKey,
  itemPrimarySummary,
} from '../shared/formatters'
import type { DraftValue, ProposalFieldConfig, ProposalFieldRow } from '../shared/types'
import { finalInstallmentDueDate } from './helpers'

function renderPromotedInstallmentAccountCard({
  item,
  payload,
  rows,
  ledger,
}: {
  item: ProposalItemView
  payload: Record<string, unknown>
  rows: ProposalFieldRow[]
  ledger: ProposalLedgerDraftCtx
}) {
  const details = item.current_revision.details
  const accountId = typeof payload.account_id === 'string' ? payload.account_id.trim() : ''
  const account =
    ledger.accountsData?.source_accounts.find((option) => option.id === accountId) ??
    ledger.accountsData?.destination_accounts.find((option) => option.id === accountId)
  const accountRowValue = rows.find((row) => row.key === 'account_id')?.value
  const accountName =
    (typeof accountRowValue === 'string' && accountRowValue.trim()) || account?.name || 'Card'
  const accountNetwork =
    account?.card_network ?? payload.account_card_network ?? details.account_card_network

  return (
    <div
      role="group"
      aria-label={`Account: ${accountName}`}
      className="flex w-full min-w-0 items-center gap-2 pt-2"
    >
      <AccountCardThumbnail
        account={{
          id: accountId,
          name: accountName,
          card_network: typeof accountNetwork === 'string' ? accountNetwork : null,
        }}
        width={30}
      />
      <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-foreground">
        {accountName}
      </span>
    </div>
  )
}

function InstallmentCurrencyAmount({
  amount,
  currency,
}: {
  amount: number | string
  currency: string
}) {
  return (
    <MoneyParts
      amount={amount}
      currency={currency}
      options={currencyMoneyOptions(currency)}
      className="inline-block text-right"
      minorClassName="text-[0.72em]"
    />
  )
}

function renderInstallmentMetaValue({
  row,
  payload,
  currency,
  ledger,
}: {
  row: ProposalFieldRow
  payload: Record<string, unknown>
  currency: string
  ledger: ProposalLedgerDraftCtx
}) {
  if (row.key === 'next_due_date') {
    return (
      <time dateTime={row.value} title={row.value}>
        {formatRelativeDueDate(row.value, ledger.timezone)}
      </time>
    )
  }
  if (row.key === 'frequency') {
    return (
      <span className="inline-flex items-center gap-2">
        <span>{humanizeKey(row.value)}</span>
        {typeof payload.installments_total === 'number' ? (
          <Badge
            variant="muted"
            size="sm"
            className="inline-flex items-center gap-1 rounded-full tabular-nums"
            aria-label={`${payload.installments_total} installments`}
          >
            <HugeiconsIcon icon={RepeatIcon} size={12} strokeWidth={1.8} aria-hidden />
            {payload.installments_total}
          </Badge>
        ) : null}
      </span>
    )
  }
  if (row.key === 'category_id') {
    const categoryId = typeof payload.category_id === 'string' ? payload.category_id.trim() : ''
    const category = ledger.categoryOptions.find((option) => option.id === categoryId)
    return (
      <span className="inline-flex items-center gap-2">
        <CategoryTreeMarker
          color={category?.color || defaultColorForName(category?.name || row.value)}
        />
        <span>{row.value}</span>
      </span>
    )
  }
  if (row.key === 'tags') {
    return (
      <span className="inline-flex items-center gap-1.5">
        <HugeiconsIcon
          icon={HashtagIcon}
          size={14}
          strokeWidth={1.7}
          className="shrink-0 text-subtle"
          aria-hidden
        />
        <span>{row.value}</span>
      </span>
    )
  }
  const amountValue = amountNumber(payload[row.key])
  if ((row.key === 'fee_total' || row.key === 'fee_per_period') && amountValue !== null) {
    return (
      <InstallmentCurrencyAmount amount={payload[row.key] as number | string} currency={currency} />
    )
  }

  return row.value
}

export const renderInstallmentCard = (
  _proposalGroup: ProposalGroupView,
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
  _policyTogglePending: { itemId: string; key: string } | null,
  _onTogglePolicyField?: (fieldKey: string) => void | Promise<void>,
  status?: React.ReactNode
) => {
  const payload = item.current_revision.payload as Record<string, unknown>
  const rows = isEditing ? buildDisplayRows(item) : buildInstallmentDisplayRows(item, ledger)

  const name = typeof payload.name === 'string' ? payload.name : itemPrimarySummary(item)
  const totalAmount = amountNumber(payload.total_amount)
  const currency = typeof payload.currency === 'string' ? payload.currency : ''
  const installmentsTotal =
    typeof payload.installments_total === 'number' ? payload.installments_total : null
  const frequency = typeof payload.frequency === 'string' ? payload.frequency : 'monthly'
  const installmentAmount = amountNumber(payload.installment_amount)
  const feePerPeriod = amountNumber(payload.fee_per_period)
  const startDate = typeof payload.start_date === 'string' ? payload.start_date : null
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
  const visiblePolicyTags = policyFields.filter((pf) => payload[pf.key] === true)

  const promotedAccountCard = !isEditing
    ? renderPromotedInstallmentAccountCard({ item, payload, rows, ledger })
    : null

  return (
    <div className="flex flex-col gap-6 pt-2">
      {/* Hero Section */}
      <div className="flex flex-col gap-4">
        <div className="flex items-start justify-between gap-4">
          <div className="flex min-w-0 flex-1 flex-col gap-1.5">
            <h3 className="text-xl font-medium tracking-tight text-foreground">{name}</h3>
            {isEditing && (
              <div className="flex flex-wrap items-center gap-2 mt-1">
                {installmentsTotal && (
                  <Badge
                    variant="secondary"
                    className="rounded-md bg-muted text-secondary-text px-2 py-0.5 text-xs font-normal"
                  >
                    {installmentsTotal} periods
                  </Badge>
                )}
                {frequency && (
                  <Badge
                    variant="secondary"
                    className="rounded-md bg-muted text-secondary-text px-2 py-0.5 text-xs font-normal capitalize"
                  >
                    {frequency}
                  </Badge>
                )}
              </div>
            )}
          </div>
          <div className="flex flex-col items-end gap-2">
            {status}
            {item.status === 'pending' && canEdit && editableFields.length > 0 && !isEditing ? (
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                className="size-6 shrink-0 rounded-md supports-[corner-shape:squircle]:rounded-[calc(var(--radius-md)*1.8)] text-muted-foreground hover:text-foreground [&_svg]:size-3"
                aria-label="Edit installment"
                onClick={() => startEdit(item)}
              >
                <Pencil />
              </Button>
            ) : null}
          </div>
        </div>
        {!isEditing ? (
          <div className="flex flex-col gap-1">
            <span className="text-[13px] font-medium text-muted-foreground">Amount</span>
            <span
              className={cn(
                'vestry-type-money inline-flex items-baseline gap-1.5 text-foreground',
                OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME
              )}
            >
              {totalAmount !== null ? (
                <MoneyParts
                  amount={payload.total_amount as number | string}
                  currency={currency}
                  options={currencyMoneyOptions(currency)}
                />
              ) : (
                '—'
              )}
            </span>
          </div>
        ) : null}
        {!isEditing ? (
          visiblePolicyTags.length > 0 ? (
            <div className="flex flex-wrap gap-2">
              {visiblePolicyTags.map((pf) => (
                <Badge
                  key={pf.key}
                  variant="muted"
                  size="sm"
                  title={pf.tooltip}
                  className="inline-flex items-center gap-1.5 px-2 py-0.5"
                >
                  {pf.key === 'auto_post' ? (
                    <HugeiconsIcon icon={Clock03Icon} size={12} strokeWidth={2} aria-hidden />
                  ) : null}
                  {pf.label}
                </Badge>
              ))}
            </div>
          ) : null
        ) : null}
      </div>

      {/* Detail fields — read mode, directly under title (label left, value right) */}
      {!isEditing && (
        <div
          className="flex flex-col divide-y divide-border-soft"
          data-landing-divider-group="installment-meta"
        >
          {rows
            .filter(
              (r) =>
                ![
                  'name',
                  'total_amount',
                  'currency',
                  'installment_amount',
                  'installments_total',
                  'start_date',
                  'account_id',
                ].includes(r.key) && !policyKeys.includes(r.key)
            )
            .map((row) => {
              const displayValue = row.value
              if (displayValue === '—' || !displayValue) return null
              const displayNode = renderInstallmentMetaValue({
                row,
                payload,
                currency,
                ledger,
              })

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
                  <span
                    className={cn(
                      'min-w-0 flex-1 text-right text-sm text-foreground',
                      (row.key === 'amount' ||
                        row.key.endsWith('_amount') ||
                        row.key.endsWith('_total')) &&
                        'tabular-nums font-medium',
                      row.key.endsWith('_date') && 'tabular-nums'
                    )}
                  >
                    {displayNode}
                  </span>
                </div>
              )
            })}
        </div>
      )}

      {/* Lifecycle Visualization (Read Mode) */}
      {!isEditing && (
        <InstallmentTimeline
          account={promotedAccountCard}
          entries={[
            {
              key: 'first',
              label: 'Period #1',
              tone: 'current',
              connector: 'mixed',
              amount:
                installmentAmount !== null ? (
                  <MoneyParts
                    amount={payload.installment_amount as number | string}
                    currency={currency}
                    options={currencyMoneyOptions(currency)}
                  />
                ) : (
                  '—'
                ),
              fee:
                feePerPeriod && feePerPeriod > 0 ? (
                  <>
                    Includes{' '}
                    <MoneyParts
                      amount={payload.fee_per_period as number | string}
                      currency={currency}
                      options={currencyMoneyOptions(currency)}
                    />{' '}
                    fee
                  </>
                ) : null,
              date: startDate
                ? new Date(startDate).toLocaleDateString(undefined, { dateStyle: 'medium' })
                : '—',
            },
            ...(installmentsTotal && installmentsTotal > 2
              ? [
                  {
                    key: 'middle',
                    label: `Period #2 to #${installmentsTotal - 1}`,
                    tone: 'current' as const,
                    connector: 'dashed' as const,
                    amount:
                      installmentAmount !== null ? (
                        <MoneyParts
                          amount={payload.installment_amount as number | string}
                          currency={currency}
                          options={currencyMoneyOptions(currency)}
                        />
                      ) : (
                        '—'
                      ),
                    fee:
                      feePerPeriod && feePerPeriod > 0 ? (
                        <>
                          Includes{' '}
                          <MoneyParts
                            amount={payload.fee_per_period as number | string}
                            currency={currency}
                            options={currencyMoneyOptions(currency)}
                          />{' '}
                          fee
                        </>
                      ) : null,
                    description: `Regular ${frequency ? frequency.replace('ly', '') : 'monthly'} payments`,
                  },
                ]
              : []),
            ...(installmentsTotal && installmentsTotal >= 2
              ? [
                  {
                    key: 'last',
                    label: `Period #${installmentsTotal}`,
                    tone: installmentsTotal === 2 ? ('current' as const) : ('future' as const),
                    dateFirst: true,
                    date: lastPeriodDue
                      ? lastPeriodDue.toLocaleDateString(undefined, { dateStyle: 'medium' })
                      : '—',
                    amount:
                      installmentAmount !== null ? (
                        <MoneyParts
                          amount={payload.installment_amount as number | string}
                          currency={currency}
                          options={currencyMoneyOptions(currency)}
                        />
                      ) : (
                        '—'
                      ),
                    fee:
                      feePerPeriod && feePerPeriod > 0 ? (
                        <>
                          Includes{' '}
                          <MoneyParts
                            amount={payload.fee_per_period as number | string}
                            currency={currency}
                            options={currencyMoneyOptions(currency)}
                          />{' '}
                          fee
                        </>
                      ) : null,
                    description: 'Pending',
                  },
                ]
              : []),
          ]}
        />
      )}

      {/* Form Grid (Edit Mode) */}
      {isEditing && (
        <div className="flex flex-col gap-6 pt-6 border-t border-border-soft mt-2">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-8 gap-y-6">
            {rows
              .filter((row) => !policyKeys.includes(row.key))
              .map((row) => {
                const isEditableRow = editableFields.some((f) => f.key === row.key)
                const draftValue = draftValues[row.key]

                return (
                  <div key={row.key} className="flex flex-col gap-2">
                    <span className="text-[13px] font-medium text-strong">{row.label}</span>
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
                      <div className="flex h-10 w-full items-center rounded-md border border-border bg-surface-soft px-3 text-sm text-muted-foreground shadow-sm">
                        {row.value}
                      </div>
                    )}
                  </div>
                )
              })}

            <fieldset className="flex flex-col gap-3 sm:col-span-2">
              <legend className="text-[13px] font-medium text-foreground">
                Posting and analytics
              </legend>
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
            </fieldset>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-4 pt-6 mt-2 border-t border-border-soft">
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
                Save changes
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
