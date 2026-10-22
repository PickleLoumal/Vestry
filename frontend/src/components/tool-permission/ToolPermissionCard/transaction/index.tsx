import { Fragment } from 'react'

import { Pencil } from '@/components/icons/AppIcons'

import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import type { AccountOption, TransactionType } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import { longBusinessTagLabel } from '@/shared/businessTags'
import { proposalRowDisplayMeta } from '../../proposalTableDisplay'
import type { ProposalGroupView, ProposalItemView } from '../../proposals/types'
import { MoneyDisplayParts } from '@/components/common/MoneyParts'
import {
  type ProposalLedgerDraftCtx,
  renderCreateTransactionDraftControl,
  renderDraftInput,
  renderSubscriptionDraftControl,
} from '../shared/controls'
import { buildDisplayRows } from '../shared/displayRows'
import { initialDraftValueForField } from '../shared/drafts'
import { editableFieldsForItem } from '../shared/fieldConfig'
import {
  amountNumber,
  asRecord,
  formatCellValue,
  itemAmountSummary,
  itemPrimarySummary,
} from '../shared/formatters'
import { proposalKindLabel } from '../shared/statusLabels'
import type { DraftValue } from '../shared/types'
import { subscriptionChangeDescriptionNote } from '../subscription'

export type InvoiceLineMeta = {
  description: string
  descriptionNote?: string
  accountDisplay?: string
  accountNetwork?: unknown
  /** Budget / ledger tags shown in the line-item column (expense & income only). */
  tagLabels: string[]
  tagsApplicable: boolean
  dateLabel: string
  amountDisplay: string
  settledDisplay?: string
  amountNumeric: number | null
  currency: string | null
  transactionType: TransactionType | 'other'
}

export type InvoiceSectionSubtotal = {
  transactionType: 'income' | 'expense'
  amount: number
  currency: string
}

export type InvoiceCurrencyTotal = {
  currency: string
  sum: number
  income: number
  expense: number
}

export type InvoiceLineView = {
  item: ProposalItemView
  line: InvoiceLineMeta
}

export const groupInvoiceLinesByDirectionalSection = (
  lines: InvoiceLineView[]
): InvoiceLineView[] => {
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

const invoiceCurrencyTotalDisplayMeta = (
  total: InvoiceCurrencyTotal
): { amount: number; className: string } => {
  if (total.income > 0 && total.expense === 0) {
    return { amount: total.income, className: 'text-foreground' }
  }
  if (total.expense > 0 && total.income === 0) {
    return { amount: total.expense, className: 'text-foreground' }
  }
  return { amount: total.sum, className: 'text-foreground' }
}

const signedAmountDisplay = (
  amount: number | string,
  currency: string,
  transactionType: TransactionType
): string => {
  const sign = transactionType === 'income' ? '+' : transactionType === 'expense' ? '-' : ''
  return `${sign}${formatCellValue('amount', amount)} ${currency}`
}

function AmountWithCurrency({ value }: { value: string }) {
  return <MoneyDisplayParts value={value} className="inline-block text-right" />
}

function accountById(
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

function cleanAccountFallback(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const trimmed = value.trim()
  if (!trimmed || trimmed === '—') return null
  return trimmed.replace(/^(from|to):\s*/i, '')
}

function transactionAccountName(account: AccountOption | null, fallback: unknown): string | null {
  const accountName = account?.name?.trim()
  return accountName || cleanAccountFallback(fallback)
}

function transactionAccountNetwork(
  account: AccountOption | null,
  fallback: unknown
): string | null {
  const network = account?.card_network ?? fallback
  return typeof network === 'string' ? network : null
}

function transactionAccountMention(accountId: unknown, name: string, network: string | null) {
  return (
    <span className="inline-flex min-w-0 max-w-full items-center gap-1.5 align-middle text-[10px] font-medium leading-none text-foreground">
      <AccountCardThumbnail
        account={{
          id: typeof accountId === 'string' ? accountId.trim() : '',
          name,
          card_network: network,
        }}
        width={22}
      />
      <span className="min-w-0 max-w-[16rem] truncate font-semibold">{name}</span>
    </span>
  )
}

function transactionAccountNode(
  item: ProposalItemView,
  accountsData: ProposalLedgerDraftCtx['accountsData']
): React.ReactNode {
  const payload = item.current_revision.payload as Record<string, unknown>
  const details = item.current_revision.details as Record<string, unknown>
  const sourceAccount = accountById(accountsData, payload.source_account_id)
  const destinationAccount = accountById(accountsData, payload.destination_account_id)
  const sourceName = transactionAccountName(
    sourceAccount,
    details.source_account_display ?? details.accounts_display
  )
  const destinationName = transactionAccountName(
    destinationAccount,
    details.destination_account_display
  )
  const transactionType = String(payload.type ?? '')
    .trim()
    .toLowerCase()

  if (transactionType === 'transfer' && sourceName && destinationName) {
    return (
      <span className="inline-flex min-w-0 items-center gap-1.5">
        {transactionAccountMention(
          payload.source_account_id,
          sourceName,
          transactionAccountNetwork(sourceAccount, details.source_account_card_network)
        )}
        <span className="text-disabled">→</span>
        {transactionAccountMention(
          payload.destination_account_id,
          destinationName,
          transactionAccountNetwork(destinationAccount, details.destination_account_card_network)
        )}
      </span>
    )
  }

  if (!sourceName) return null
  return transactionAccountMention(
    payload.source_account_id,
    sourceName,
    transactionAccountNetwork(sourceAccount, details.source_account_card_network)
  )
}

function hashTagLabel(tag: string): string {
  const raw = tag.trim().toLowerCase()
  if (raw === 'everyday') return '#Daily'
  const long = longBusinessTagLabel(tag)
  const normalized = long.trim().toLowerCase()
  if (normalized === 'daily expenses') return '#Daily'
  if (normalized === 'fixed expenses') return '#Fixed'
  if (normalized === 'unexpected expenses') return '#Unexpected'
  const cleaned = tag.trim().replace(/^#/, '')
  return cleaned ? `#${cleaned}` : '#'
}

export const buildInvoiceLineMeta = (item: ProposalItemView): InvoiceLineMeta => {
  const payload = item.current_revision.payload as Record<string, unknown>
  if (item.action_type === 'create_transaction') {
    const meta = proposalRowDisplayMeta(item)
    const amt = amountNumber(payload.amount)
    const cur =
      typeof payload.currency === 'string' && payload.currency.trim().length > 0
        ? payload.currency.trim()
        : ''
    const noteParts = [meta.categoryDisplay].filter((x) => x && x !== '—')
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
    const settledAmt = amountNumber(payload.settled_amount)
    const settledCur =
      typeof payload.settled_currency === 'string' && payload.settled_currency.trim().length > 0
        ? payload.settled_currency.trim()
        : ''
    const showSettled =
      settledAmt !== null &&
      settledCur.length > 0 &&
      (settledCur !== cur || (amt !== null && settledAmt !== amt))
    return {
      description: itemPrimarySummary(item),
      descriptionNote: noteParts.length > 0 ? noteParts.join(' · ') : undefined,
      tagLabels,
      tagsApplicable,
      dateLabel: meta.dateDisplay,
      amountDisplay:
        amt !== null
          ? signedAmountDisplay(payload.amount as number | string, cur, txnType as TransactionType)
          : '—',
      settledDisplay: showSettled
        ? signedAmountDisplay(
            payload.settled_amount as number | string,
            settledCur,
            txnType as TransactionType
          )
        : undefined,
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
            : ''
    const amountValue = [payload.amount, after.amount, patch.amount].find(
      (value) => amountNumber(value) !== null
    )
    const amount = amountNumber(amountValue)
    const schedule = asRecord(payload.schedule)
    const dateLabel =
      typeof details.after_next_due_date === 'string'
        ? details.after_next_due_date
        : typeof current.next_due_date === 'string'
          ? current.next_due_date
          : typeof schedule.effective_from === 'string'
            ? schedule.effective_from
            : '—'
    return {
      description:
        item.action_type === 'create_subscription'
          ? itemPrimarySummary(item)
          : item.current_revision.summary,
      descriptionNote: subscriptionChangeDescriptionNote(item),
      tagLabels: [],
      tagsApplicable: false,
      dateLabel,
      amountDisplay:
        amount !== null ? `${formatCellValue('amount', amountValue)} ${currency}` : '—',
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
    dateLabel: '—',
    amountDisplay: fallback ?? '—',
    amountNumeric: null,
    currency: null,
    transactionType: 'other',
  }
}

export type TransactionProposalTableProps = {
  proposalGroup: ProposalGroupView
  items: ProposalItemView[]
  compact?: boolean
  invoiceDate: string | null
  visibleInvoiceLines: InvoiceLineView[]
  invoiceTotals: {
    sum: number
    income: number
    expense: number
    net: number
    currency: string | null
    showDirectionalSummary: boolean
  } | null
  invoiceCurrencyTotals: readonly InvoiceCurrencyTotal[]
  invoiceSectionSubtotals: ReadonlyMap<number, InvoiceSectionSubtotal>
  editingItemId: string | null
  canEdit: boolean
  draftValues: Record<string, DraftValue>
  savingEdit: boolean
  editingItemMissingRequiredTag: boolean
  proposalLedgerDraftCtx: ProposalLedgerDraftCtx
  startEdit: (item: ProposalItemView) => void
  cancelEdit: () => void
  saveEdit: (item: ProposalItemView) => Promise<void>
  setDraftValues: React.Dispatch<React.SetStateAction<Record<string, DraftValue>>>
  transactionCategoryBucket: (txnType: string) => 'income' | 'expense'
}

export function TransactionProposalTable({
  proposalGroup,
  items,
  compact = false,
  invoiceDate,
  visibleInvoiceLines,
  invoiceTotals,
  invoiceCurrencyTotals,
  invoiceSectionSubtotals,
  editingItemId,
  canEdit,
  draftValues,
  savingEdit,
  editingItemMissingRequiredTag,
  proposalLedgerDraftCtx,
  startEdit,
  cancelEdit,
  saveEdit,
  setDraftValues,
  transactionCategoryBucket,
}: TransactionProposalTableProps) {
  const showActionsColumn = canEdit
  const tableColumnSpan = showActionsColumn ? 4 : 3

  return (
    <table
      className={cn(
        'w-full border-separate border-spacing-0 text-sm',
        compact ? 'table-fixed' : 'min-w-[36rem]'
      )}
    >
      <caption className="sr-only">{proposalKindLabel(proposalGroup)} line items</caption>
      {compact ? (
        <colgroup>
          {showActionsColumn ? (
            <>
              <col className="w-[56%]" />
              <col className="w-[20%]" />
              <col className="w-[20%]" />
              <col className="w-[4%]" />
            </>
          ) : (
            <>
              <col className="w-[58%]" />
              <col className="w-[20%]" />
              <col className="w-[22%]" />
            </>
          )}
        </colgroup>
      ) : null}
      <thead>
        <tr>
          <th colSpan={1} className="pb-[50px] pt-[19px] text-left align-top font-normal">
            <p className="text-[11px] text-muted-foreground">No. of transactions</p>
            <p className="mt-0.5 text-[13px] tabular-nums leading-snug text-foreground">
              {items.length}
            </p>
          </th>
          <th colSpan={1} className="pb-[50px] pt-[19px] text-left align-top font-normal">
            <p className="text-[11px] text-muted-foreground">Date</p>
            <p className="mt-0.5 text-[13px] tabular-nums leading-snug text-foreground">
              {invoiceDate ?? '—'}
            </p>
          </th>
          <th
            colSpan={showActionsColumn ? 2 : 1}
            className="pb-[50px] pt-[19px] text-left align-top font-normal"
          />
        </tr>
        <tr>
          <th
            scope="col"
            className="pb-3 pt-0 text-left text-[11px] font-normal text-muted-foreground"
          >
            Description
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
            Amount
          </th>
          {showActionsColumn ? (
            <th scope="col" className="w-[1%] pb-3 pt-0 whitespace-nowrap text-right">
              <span className="sr-only">Actions</span>
            </th>
          ) : null}
        </tr>
        <tr>
          <td colSpan={tableColumnSpan} className="p-0 pt-1 pb-3 align-middle leading-none">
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
          const accountNode =
            item.action_type === 'create_transaction'
              ? transactionAccountNode(item, proposalLedgerDraftCtx.accountsData)
              : null
          return (
            <Fragment key={item.item_id}>
              <tr className="border-b border-border/60 align-top">
                <td className={cn('py-3.5 pr-3', !compact && 'min-w-[10rem]')}>
                  <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="min-w-0 font-medium leading-snug text-foreground">
                      {line.description}
                    </span>
                    {line.tagsApplicable ? (
                      line.tagLabels.length > 0 ? (
                        line.tagLabels.map((tag) => (
                          <span
                            key={tag}
                            className="vestry-type-xs inline-flex shrink-0 items-center rounded-sm bg-surface-soft px-1.5 py-px text-[10px] font-normal leading-none text-muted-foreground"
                          >
                            {hashTagLabel(tag)}
                          </span>
                        ))
                      ) : (
                        <span className="shrink-0 text-[11px] text-muted-foreground">
                          Not tagged
                        </span>
                      )
                    ) : null}
                  </div>
                  {line.descriptionNote ? (
                    <div className="mt-1 flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5 text-xs leading-snug text-muted-foreground">
                      <span>{line.descriptionNote}</span>
                    </div>
                  ) : null}
                </td>
                <td className="whitespace-nowrap py-3.5 pr-3 tabular-nums text-muted-foreground">
                  {line.dateLabel}
                </td>
                <td
                  className={cn(
                    'py-3.5 pr-0 text-right tabular-nums font-normal',
                    compact && 'break-words text-[13px] leading-snug',
                    'text-foreground'
                  )}
                >
                  <div className="flex flex-col items-end gap-1">
                    <AmountWithCurrency value={line.amountDisplay} />
                    {line.settledDisplay ? (
                      <span className="text-[11px] tabular-nums text-muted-foreground">
                        <AmountWithCurrency value={line.settledDisplay} />
                      </span>
                    ) : null}
                    {accountNode ? (
                      <span className="flex min-w-0 max-w-full justify-end">{accountNode}</span>
                    ) : null}
                  </div>
                </td>
                {showActionsColumn ? (
                  <td className="py-3.5 pr-0 pl-2 text-right align-top">
                    <div className="flex items-start justify-end">
                      {item.status === 'pending' && editableFields.length > 0 && !isEditing ? (
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-xs"
                          className="size-5 shrink-0 rounded-md supports-[corner-shape:squircle]:rounded-[calc(var(--radius-md)*1.8)] text-muted-foreground hover:text-foreground [&_svg]:size-2.5"
                          aria-label="Edit line item"
                          onClick={() => startEdit(item)}
                        >
                          <Pencil />
                        </Button>
                      ) : null}
                    </div>
                  </td>
                ) : null}
              </tr>
              {isEditing ? (
                <tr>
                  <td
                    colSpan={tableColumnSpan}
                    className="border-b border-border/60 bg-muted/10 px-4 py-4"
                  >
                    <div className="flex flex-col gap-4">
                      <dl className="grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)] gap-x-4 gap-y-3 text-left">
                        {rows.map((row) => {
                          const isEditableRow =
                            isEditing && editableFields.some((field) => field.key === row.key)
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
                                    : item.action_type === 'create_subscription' ||
                                        item.action_type === 'update_subscription'
                                      ? renderSubscriptionDraftControl(
                                          row,
                                          draftValue ?? initialDraftValueForField(item, row),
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
                      <div className="flex flex-wrap justify-end gap-1.5 pt-2">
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
                          disabled={savingEdit || editingItemMissingRequiredTag}
                          aria-busy={savingEdit}
                          onClick={() => {
                            void saveEdit(item)
                          }}
                        >
                          Save
                        </Button>
                      </div>
                    </div>
                  </td>
                </tr>
              ) : null}
              {sectionSubtotal ? (
                <>
                  <tr>
                    <td
                      colSpan={tableColumnSpan}
                      className="p-0 pt-4 pb-3 align-middle leading-none"
                    >
                      <div className="h-px w-full bg-border/60" />
                    </td>
                  </tr>
                  <tr>
                    <td colSpan={tableColumnSpan - 1} className="m-0 pt-0" />
                    <td className="m-0 pt-0 text-right align-baseline">
                      <span className="text-[11px] font-normal text-muted-foreground">
                        Subtotal:{' '}
                      </span>
                      <span className="tabular-nums text-base font-normal text-foreground">
                        <AmountWithCurrency
                          value={`${formatCellValue('amount', sectionSubtotal.amount)} ${
                            sectionSubtotal.currency
                          }`}
                        />
                      </span>
                    </td>
                  </tr>
                  {index < visibleInvoiceLines.length - 1 ? (
                    <tr>
                      <td colSpan={tableColumnSpan} className="p-0 align-middle leading-none">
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
            <tr>
              <td colSpan={tableColumnSpan} className="p-0 pt-4 pb-3 align-middle leading-none">
                <div className="h-px w-full bg-border/60" />
              </td>
            </tr>
            <tr>
              <td colSpan={tableColumnSpan - 1} className="m-0 pt-0" />
              <td className="m-0 pt-0 text-right align-baseline">
                <span className="text-[11px] font-normal text-muted-foreground">Subtotal: </span>
                <span className="tabular-nums text-base font-normal text-foreground">
                  <AmountWithCurrency
                    value={`${formatCellValue('amount', invoiceTotals.sum)} ${
                      invoiceTotals.currency
                    }`}
                  />
                </span>
              </td>
            </tr>
          </>
        ) : null}
        {!invoiceTotals && invoiceCurrencyTotals.length > 0 ? (
          <>
            <tr>
              <td colSpan={tableColumnSpan} className="p-0 pt-4 pb-3 align-middle leading-none">
                <div className="h-px w-full bg-border/60" />
              </td>
            </tr>
            <tr>
              <td colSpan={tableColumnSpan - 1} className="m-0 pt-0" />
              <td className="m-0 pt-0 text-right align-baseline">
                <span className="text-[11px] font-normal text-muted-foreground">Subtotal: </span>
                <span className="inline-flex flex-wrap items-baseline justify-end gap-x-3 gap-y-1">
                  {invoiceCurrencyTotals.map((total) => {
                    const displayMeta = invoiceCurrencyTotalDisplayMeta(total)
                    return (
                      <span
                        key={total.currency}
                        className={cn('tabular-nums text-base font-normal', displayMeta.className)}
                      >
                        <AmountWithCurrency
                          value={`${formatCellValue('amount', displayMeta.amount)} ${
                            total.currency
                          }`}
                        />
                      </span>
                    )
                  })}
                </span>
              </td>
            </tr>
          </>
        ) : null}
        <tr>
          <td colSpan={tableColumnSpan} className="p-0 align-top leading-none">
            <div
              data-invoice-footer-spacer
              className="min-h-[4.5rem] px-6 pt-8 pb-2"
              aria-hidden="true"
            />
          </td>
        </tr>
      </tfoot>
    </table>
  )
}
