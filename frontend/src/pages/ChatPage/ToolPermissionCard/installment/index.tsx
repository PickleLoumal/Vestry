import { Pencil } from 'lucide-react'

import { AccountCardPill, formatAccountCardPillLabel } from '@/components/accounts/AccountCardPill'
import { CardNetworkLogo } from '@/components/accounts/CardNetworkLogo'
import { resolveCardNetwork } from '@/components/accounts/cardNetwork'
import { Button } from '@/components/ui/Button'
import { Badge, badgeVariants } from '@/components/ui/badge'
import { Checkbox } from '@/components/ui/checkbox'
import { Label } from '@/components/ui/label'
import { cn } from '@/lib/utils'
import { ArrowRight01Icon, CreditCardIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ProposalGroupView, ProposalItemView } from '../../proposals/types'
import { type ProposalLedgerDraftCtx, renderInstallmentDraftControl } from '../shared/controls'
import { buildDisplayRows, buildInstallmentDisplayRows } from '../shared/displayRows'
import { initialDraftValueForField } from '../shared/drafts'
import { formatCellValue, itemPrimarySummary } from '../shared/formatters'
import type { DraftValue, ProposalFieldConfig } from '../shared/types'
import { finalInstallmentDueDate } from './helpers'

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

  const promotedAccountCard = !isEditing
    ? (() => {
        const details = item.current_revision.details
        const accountName =
          (typeof details.account_display === 'string' && details.account_display.trim()) ||
          (rows.find((r) => r.key === 'account_id')?.value as string | undefined) ||
          'Card'
        const accountNetwork = payload.account_card_network ?? details.account_card_network
        const cardLast4 = payload.card_last4 ?? details.card_last4
        const network = resolveCardNetwork(
          typeof accountNetwork === 'string' ? accountNetwork : null,
          accountName
        )
        const maskedLabel = formatAccountCardPillLabel({
          value: accountName,
          cardLast4: typeof cardLast4 === 'string' ? cardLast4 : null,
        })
        const showMasked = Boolean(maskedLabel?.startsWith('••••'))

        return (
          <div className="mb-1.5 flex items-center justify-between gap-3 rounded-[20px] border border-zinc-100 bg-white p-3 shadow-[0_1px_3px_rgba(0,0,0,0.02)]">
            <div className="flex min-w-0 items-center gap-3.5">
              <div className="flex h-10 w-14 shrink-0 items-center justify-center rounded-lg border border-zinc-200/60 bg-zinc-50">
                {network !== 'generic' ? (
                  <CardNetworkLogo
                    network={network}
                    surface="light"
                    className={network === 'visa' ? 'h-4 w-auto' : 'h-6 w-auto'}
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
              <div className="flex min-w-0 flex-col text-left">
                <span className="truncate text-base font-semibold leading-tight text-zinc-900">
                  {accountName}
                </span>
                {showMasked ? (
                  <span className="mt-0.5 truncate text-[13px] leading-tight text-zinc-400 tabular-nums">
                    {maskedLabel}
                  </span>
                ) : null}
              </div>
            </div>
            <div className="shrink-0 select-none text-zinc-300">
              <HugeiconsIcon icon={ArrowRight01Icon} size={16} strokeWidth={1.8} aria-hidden />
            </div>
          </div>
        )
      })()
    : null

  return (
    <div className="flex flex-col gap-6 pt-2">
      {/* Hero Section */}
      <div className="flex flex-col gap-4">
        {promotedAccountCard}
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
              {totalAmount !== null ? (
                <>
                  <span>{formatCellValue('amount', totalAmount)}</span>
                  <span className="text-[0.78em] font-medium tracking-normal">{currency}</span>
                </>
              ) : (
                '—'
              )}
            </span>
          </div>
        ) : null}
        {!isEditing ? (
          <div className="flex flex-wrap gap-2">
            {policyFields
              .filter((pf) => pf.key !== 'auto_post')
              .map((pf) => {
                const on = Boolean(payload[pf.key])
                const fieldEditable = editableFields.some((f) => f.key === pf.key)
                const interactive =
                  Boolean(onTogglePolicyField) &&
                  canEdit &&
                  item.status === 'pending' &&
                  fieldEditable
                const thisItemPolicyBusy =
                  policyTogglePending !== null && policyTogglePending.itemId === item.item_id
                const busy = thisItemPolicyBusy || savingEdit
                const badgeClass = cn(
                  badgeVariants({ variant: on ? 'partial' : 'muted', size: 'sm' }),
                  'px-2 py-0.5',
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
                    className={cn('px-2 py-0.5', on && 'border-transparent bg-zinc-900 text-white')}
                  >
                    {pf.label}
                  </Badge>
                )
              })}
          </div>
        ) : null}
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
                  'account_id',
                ].includes(r.key) && !policyKeys.includes(r.key)
            )
            .map((row) => {
              const displayValue = row.value
              if (displayValue === '—' || !displayValue) return null
              const accountNetwork =
                payload.account_card_network ?? item.current_revision.details.account_card_network
              const displayNode =
                row.key === 'account_id' ? (
                  <AccountCardPill
                    value={displayValue}
                    network={typeof accountNetwork === 'string' ? accountNetwork : null}
                    size="sm"
                  />
                ) : (
                  displayValue
                )

              return (
                <div key={row.key} className="flex flex-row items-baseline gap-4 py-3">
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

          {(() => {
            const autoPostOn = Boolean(payload.auto_post)
            const autoPostField = policyFields.find((f) => f.key === 'auto_post')
            const autoPostEditable =
              autoPostField && editableFields.some((f) => f.key === 'auto_post')
            const autoPostInteractive =
              Boolean(onTogglePolicyField) &&
              canEdit &&
              item.status === 'pending' &&
              autoPostEditable
            const autoPostBusy =
              policyTogglePending !== null &&
              policyTogglePending.itemId === item.item_id &&
              policyTogglePending.key === 'auto_post'
            const busy = autoPostBusy || savingEdit

            const cardContent = (
              <div className="flex flex-col gap-1 text-left">
                <span className="text-[15px] font-semibold text-zinc-900 leading-none">
                  {autoPostOn ? 'Automatic Posting' : 'Manual Posting'}
                </span>
                <span className="text-[13px] text-zinc-500 leading-relaxed mt-1">
                  {autoPostOn
                    ? 'Future installment charges will automatically post to your ledger on their due dates.'
                    : 'You will need to manually review and approve each installment before it posts to your ledger.'}
                </span>
              </div>
            )

            const cardClass = cn(
              'rounded-2xl border p-5 flex flex-col gap-1.5 transition-all text-left w-full',
              autoPostOn
                ? 'border-zinc-100 bg-white shadow-[0_1px_3px_rgba(0,0,0,0.02)]'
                : 'border-dashed border-zinc-200 bg-zinc-50/50 opacity-75',
              autoPostInteractive &&
                !busy &&
                'cursor-pointer hover:border-zinc-300 hover:opacity-100',
              busy && 'pointer-events-none opacity-50'
            )

            return autoPostInteractive ? (
              <button
                type="button"
                className={cn(
                  cardClass,
                  'border-0 bg-clip-padding outline-none focus:ring-0 focus:ring-offset-0 focus-visible:ring-0 focus-visible:ring-offset-0'
                )}
                title={autoPostField?.tooltip}
                aria-pressed={autoPostOn}
                aria-label="Auto Post"
                disabled={busy}
                onClick={() => {
                  if (onTogglePolicyField) {
                    void onTogglePolicyField('auto_post')
                  }
                }}
              >
                {cardContent}
              </button>
            ) : (
              <div className={cardClass} title={autoPostField?.tooltip}>
                {cardContent}
              </div>
            )
          })()}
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
