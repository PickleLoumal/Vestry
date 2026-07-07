import { Pencil } from 'lucide-react'

import { AccountCardPill, formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { CardNetworkLogo } from '@/components/accounts/CardNetworkLogo'
import { resolveCardNetwork } from '@/components/accounts/cardNetwork'
import type { AccountOption } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { Badge } from '@/components/ui/badge'
import { Checkbox } from '@/components/ui/checkbox'
import { Label } from '@/components/ui/label'
import { cn } from '@/lib/utils'
import { ChevronDown, Clock03Icon, CreditCardIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ProposalGroupView, ProposalItemView } from '../../proposals/types'
import { MoneyParts } from '../shared/MoneyParts'
import { type ProposalLedgerDraftCtx, renderInstallmentDraftControl } from '../shared/controls'
import { buildDisplayRows, buildInstallmentDisplayRows } from '../shared/displayRows'
import { initialDraftValueForField } from '../shared/drafts'
import { formatCellValue, itemPrimarySummary } from '../shared/formatters'
import type { DraftValue, ProposalFieldConfig, ProposalFieldRow } from '../shared/types'
import { finalInstallmentDueDate } from './helpers'

function installmentAccountById(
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
  const account = installmentAccountById(ledger.accountsData, payload.account_id)
  const accountName =
    (typeof details.account_display === 'string' && details.account_display.trim()) ||
    account?.name ||
    (rows.find((r) => r.key === 'account_id')?.value as string | undefined) ||
    'Card'
  const accountNetwork =
    account?.card_network ?? payload.account_card_network ?? details.account_card_network
  const cardLast4 = account?.card_last4 ?? payload.card_last4 ?? details.card_last4
  const network = resolveCardNetwork(
    typeof accountNetwork === 'string' ? accountNetwork : null,
    accountName
  )
  const maskedLast4 = typeof cardLast4 === 'string' ? formatMaskedCardLast4(cardLast4) : null

  return (
    <div className="flex min-h-10 w-full items-center justify-between gap-3 rounded-full border border-zinc-100 px-3 py-2 shadow-[0_1px_2px_rgba(0,0,0,0.02)]">
      <div className="flex min-w-0 items-center gap-2.5">
        <div className="flex h-5 shrink-0 items-center justify-start">
          {network !== 'generic' ? (
            <CardNetworkLogo
              network={network}
              surface="light"
              className={cn(
                'w-auto',
                network === 'visa' && 'h-3.5',
                network === 'mastercard' && 'h-5',
                network === 'unionpay' && 'h-[18px]'
              )}
            />
          ) : (
            <HugeiconsIcon
              icon={CreditCardIcon}
              size={16}
              strokeWidth={1.8}
              className="text-zinc-400"
              aria-hidden
            />
          )}
        </div>
        <span className="flex min-w-0 items-baseline gap-2 text-[15px] font-medium leading-5 text-zinc-900">
          <span className="min-w-0 truncate">{accountName}</span>
          {maskedLast4 ? (
            <span className="shrink-0 tabular-nums font-normal text-zinc-400">{maskedLast4}</span>
          ) : null}
        </span>
      </div>
      <div className="shrink-0 select-none text-zinc-400">
        <HugeiconsIcon icon={ChevronDown} size={16} strokeWidth={1.8} aria-hidden />
      </div>
    </div>
  )
}

function InstallmentCurrencyAmount({
  amount,
  currency,
}: {
  amount: number
  currency: string
}) {
  return (
    <MoneyParts
      amount={amount}
      currency={currency}
      className="inline-block text-right"
      minorClassName="text-[0.72em]"
    />
  )
}

function installmentReadRowsWithFrequency(
  rows: ProposalFieldRow[],
  frequency: string
): ProposalFieldRow[] {
  if (rows.some((row) => row.key === 'frequency')) return rows
  const frequencyRow: ProposalFieldRow = {
    key: 'frequency',
    label: 'Frequency',
    kind: 'select',
    value: frequency,
  }
  const installmentsIndex = rows.findIndex((row) => row.key === 'installments_total')
  if (installmentsIndex < 0) return [...rows, frequencyRow]
  return [...rows.slice(0, installmentsIndex), frequencyRow, ...rows.slice(installmentsIndex)]
}

function renderInstallmentMetaValue({
  row,
  item,
  payload,
  currency,
}: {
  row: ProposalFieldRow
  item: ProposalItemView
  payload: Record<string, unknown>
  currency: string
}) {
  if (row.key === 'account_id') {
    const accountNetwork =
      payload.account_card_network ?? item.current_revision.details.account_card_network
    return (
      <AccountCardPill
        value={row.value}
        network={typeof accountNetwork === 'string' ? accountNetwork : null}
        size="sm"
      />
    )
  }

  const amountValue = payload[row.key]
  if (
    (row.key === 'fee_total' || row.key === 'fee_per_period') &&
    typeof amountValue === 'number'
  ) {
    return <InstallmentCurrencyAmount amount={amountValue} currency={currency} />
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
  _onTogglePolicyField?: (fieldKey: string) => void | Promise<void>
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
  const visiblePolicyTags = policyFields.filter((pf) => payload[pf.key] === true)

  const promotedAccountCard = !isEditing
    ? renderPromotedInstallmentAccountCard({ item, payload, rows, ledger })
    : null
  const readRows = isEditing ? rows : installmentReadRowsWithFrequency(rows, frequency)

  return (
    <div className="flex flex-col gap-6 pt-2">
      {/* Hero Section */}
      <div className="flex flex-col gap-4">
        <div className="flex items-start justify-between gap-4">
          <div className="flex min-w-0 flex-1 flex-col gap-1.5">
            <h3 className="text-xl font-medium tracking-tight text-zinc-900">{name}</h3>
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
        {!isEditing ? (
          <div className="flex flex-col gap-1">
            <span className="text-[13px] font-medium text-zinc-500">Amount</span>
            <span className="inline-flex items-baseline gap-1.5 text-[30px] font-medium leading-none tracking-tight tabular-nums text-zinc-900">
              {totalAmount !== null ? <MoneyParts amount={totalAmount} currency={currency} /> : '—'}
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
          className="flex flex-col divide-y divide-zinc-100"
          data-landing-divider-group="installment-meta"
        >
          {readRows
            .filter(
              (r) =>
                ![
                  'name',
                  'total_amount',
                  'currency',
                  'installment_amount',
                  'start_date',
                  'account_id',
                ].includes(r.key) && !policyKeys.includes(r.key)
            )
            .map((row) => {
              const displayValue = row.value
              if (displayValue === '—' || !displayValue) return null
              const displayNode = renderInstallmentMetaValue({ row, item, payload, currency })

              return (
                <div
                  key={row.key}
                  className="flex flex-row items-baseline gap-4 py-3"
                  data-landing-before-first-divider={row.key === 'frequency' ? 'true' : undefined}
                  data-landing-first-divider-row={
                    row.key === 'installments_total' ? 'true' : undefined
                  }
                >
                  <span className="w-40 shrink-0 text-[13px] font-normal text-zinc-500 sm:w-44">
                    {row.label}
                  </span>
                  <span
                    className={cn(
                      'min-w-0 flex-1 text-right text-sm text-zinc-900',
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
        <div className="flex flex-col py-4">
          <h4 className="text-[13px] font-medium text-zinc-900">Installment schedule</h4>

          {promotedAccountCard ? <div className="mt-3">{promotedAccountCard}</div> : null}

          <div className="relative mt-8 flex flex-col gap-8">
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
                  {installmentAmount !== null ? (
                    <MoneyParts amount={installmentAmount} currency={currency} />
                  ) : (
                    '—'
                  )}
                </span>
                {feePerPeriod && feePerPeriod > 0 ? (
                  <span className="text-[11px] text-zinc-500 mt-0.5 tabular-nums">
                    Includes <MoneyParts amount={feePerPeriod} currency={currency} /> fee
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
                    {installmentAmount !== null ? (
                      <MoneyParts amount={installmentAmount} currency={currency} />
                    ) : (
                      '—'
                    )}
                  </span>
                  {feePerPeriod && feePerPeriod > 0 ? (
                    <span className="text-[11px] text-zinc-500 mt-0.5 tabular-nums">
                      Includes <MoneyParts amount={feePerPeriod} currency={currency} /> fee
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
                    {installmentAmount !== null ? (
                      <MoneyParts amount={installmentAmount} currency={currency} />
                    ) : (
                      '—'
                    )}
                  </span>
                  {feePerPeriod && feePerPeriod > 0 ? (
                    <span className="text-[11px] text-zinc-500 mt-0.5 tabular-nums">
                      Includes <MoneyParts amount={feePerPeriod} currency={currency} /> fee
                    </span>
                  ) : null}
                  <span className="text-xs text-zinc-500 mt-0.5">Pending</span>
                </div>
              </div>
            ) : null}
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
                    <span className="text-[13px] font-medium text-zinc-700">{row.label}</span>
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
