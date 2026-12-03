import { useRef, useState, type ReactElement } from 'react'
import { toast } from 'sonner'
import { AccountPicker, TagPicker, sourceLinkedEntryKind } from './AccountTransactionCreateForm'
import { CategoryPicker } from './CategoryPicker'
import { useTransactionAccounts, useUpdateTransaction } from './api'
import { BUDGET_TAGS, transactionRequiresBudgetTag } from '@/shared/businessTags'
import { useCategories } from '@/features/categories/hooks'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { CurrencyAmountInput } from '@/components/common/CurrencyAmountInput'
import { Popover, PopoverTrigger, type PopoverMotionOptions } from '@/components/ui/popover'
import { VestrySelectionMenuContent } from '@/components/ui/vestry-selection-menu'
import currencyCodes from '@/shared/currency-codes.json'
import type { TransactionMetaField } from './TransactionCard'
import type { TransactionResponse, TransactionCreateRequest } from './types'

export interface TransactionMetaEditorProps {
  transaction: TransactionResponse
  field: TransactionMetaField
  trigger: ReactElement
  open: boolean
  motion?: PopoverMotionOptions
  onClose: () => void
}

/** Mounted only for the clicked pill. All option/search/cascade UI stays owned by Add transaction. */
export default function TransactionMetaEditor({
  transaction,
  field,
  trigger,
  open,
  motion,
  onClose,
}: TransactionMetaEditorProps) {
  const update = useUpdateTransaction()
  const saving = useRef(false)
  const [amount, setAmount] = useState(String(transaction.original_amount ?? transaction.amount))
  const [currency, setCurrency] = useState(transaction.original_currency || transaction.currency)
  const [received, setReceived] = useState(String(transaction.settled_amount ?? transaction.amount))
  const [error, setError] = useState<string | null>(null)
  const close = (open: boolean) => {
    if (!open) onClose()
  }
  async function save(patch: Partial<TransactionCreateRequest>) {
    if (saving.current || update.isPending) return
    saving.current = true
    try {
      const result = await update.mutateAsync({ id: transaction.id, ...patch })
      if (!result.success) throw new Error(result.message || 'Could not update transaction.')
      onClose()
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not update transaction.'
      setError(message)
      toast.error(message)
    } finally {
      saving.current = false
    }
  }
  const pickerProps = { transaction, trigger, open, motion, close, save, pending: update.isPending }
  if (field === 'category') return <CategoryField {...pickerProps} />
  if (field === 'source' || field === 'destination')
    return <AccountField {...pickerProps} destination={field === 'destination'} />
  if (field.startsWith('tag:')) return <TagField {...pickerProps} tag={field.slice(4)} />
  const crossCurrencyTransfer =
    transaction.type === 'transfer' &&
    Boolean(transaction.settled_currency && transaction.settled_currency !== currency)
  return (
    <Popover open={open} onOpenChange={close} motion={motion}>
      <PopoverTrigger asChild>{trigger}</PopoverTrigger>
      <VestrySelectionMenuContent
        align="end"
        sideOffset={8}
        className="w-[280px] pt-2 pb-1"
        aria-label="Edit original amount"
      >
        {() => (
          <form
            className="space-y-2"
            onSubmit={(event) => {
              event.preventDefault()
              const value = Number(amount)
              if (
                !Number.isFinite(value) ||
                value <= 0 ||
                (crossCurrencyTransfer &&
                  (!Number.isFinite(Number(received)) || Number(received) <= 0))
              ) {
                setError('Enter an amount greater than zero.')
                return
              }
              void save({
                amount: value,
                currency,
                entry_kind: sourceLinkedEntryKind(transaction),
                original_amount: value,
                original_currency: currency,
                settled_amount: crossCurrencyTransfer ? Number(received) : null,
                settled_currency: crossCurrencyTransfer ? transaction.settled_currency : null,
                executed_fx_rate: null,
                fx_fee_amount: null,
                fx_fee_currency: null,
                fx_rate_source: null,
              })
            }}
          >
            <CurrencyAmountInput
              id={`inline-${transaction.id}`}
              currency={currency}
              amount={amount}
              onAmountChange={setAmount}
              size="sm"
              amountAriaLabel="Original amount"
              disabled={update.isPending}
            />
            <CurrencyPicker
              id={`inline-currency-${transaction.id}`}
              value={currency}
              currencyCodes={currencyCodes}
              onValueChange={setCurrency}
              variant="pill"
              disabled={update.isPending || transaction.type === 'transfer'}
            />
            {crossCurrencyTransfer ? (
              <CurrencyAmountInput
                id={`inline-received-${transaction.id}`}
                currency={transaction.settled_currency ?? currency}
                amount={received}
                onAmountChange={setReceived}
                size="sm"
                amountAriaLabel="Received amount"
                disabled={update.isPending}
              />
            ) : null}
            {error ? (
              <p role="alert" className="text-xs text-muted-foreground">
                {error}
              </p>
            ) : null}
            <button
              type="submit"
              disabled={update.isPending}
              className="w-full rounded-md px-2 py-1 text-sm hover:bg-surface-soft disabled:opacity-50"
            >
              {update.isPending ? 'Saving…' : 'Save'}
            </button>
          </form>
        )}
      </VestrySelectionMenuContent>
    </Popover>
  )
}

type FieldProps = Pick<
  TransactionMetaEditorProps,
  'transaction' | 'trigger' | 'open' | 'motion'
> & {
  close: (open: boolean) => void
  save: (patch: Partial<TransactionCreateRequest>) => Promise<void>
  pending: boolean
}
function CategoryField({ transaction, trigger, open, motion, close, save, pending }: FieldProps) {
  const categories = useCategories()
  return (
    <CategoryPicker
      value={transaction.category_id ?? ''}
      categories={(categories.data?.items ?? []).filter(
        (category) => category.type === transaction.type
      )}
      trigger={trigger}
      open={open}
      motion={motion}
      closeOnSelect={false}
      onOpenChange={close}
      allowClear={false}
      disabled={pending}
      onValueChange={(id) => void save({ category_id: id })}
    />
  )
}
function AccountField({
  transaction,
  trigger,
  open,
  motion,
  close,
  save,
  pending,
  destination,
}: FieldProps & { destination: boolean }) {
  const accounts = useTransactionAccounts()
  return (
    <AccountPicker
      label={destination ? 'Destination account' : 'Account'}
      value={
        (destination ? transaction.destination_account_id : transaction.source_account_id) ?? ''
      }
      accounts={
        (destination ? accounts.data?.destination_accounts : accounts.data?.source_accounts) ?? []
      }
      disabledAccountId={
        (destination ? transaction.source_account_id : transaction.destination_account_id) ??
        undefined
      }
      loading={accounts.isPending}
      disabled={pending}
      trigger={trigger}
      open={open}
      motion={motion}
      closeOnSelect={false}
      onOpenChange={close}
      onValueChange={(id) =>
        void save(destination ? { destination_account_id: id } : { source_account_id: id })
      }
    />
  )
}
function TagField({
  transaction,
  trigger,
  open,
  motion,
  close,
  save,
  pending,
  tag,
}: FieldProps & { tag: string }) {
  const labels = transaction.tags ?? []
  const editingBudgetTag = BUDGET_TAGS.includes(tag)
  const choices = editingBudgetTag
    ? (transactionRequiresBudgetTag(transaction.type) ? BUDGET_TAGS : ['', ...BUDGET_TAGS])
    : Array.from(new Set(['', ...labels.filter((label) => !BUDGET_TAGS.includes(label)),
        ...(labels.some((label) => BUDGET_TAGS.includes(label)) ? [] : BUDGET_TAGS)]))
  return (
    <TagPicker
      value={tag}
      options={choices}
      trigger={trigger}
      open={open}
      motion={motion}
      closeOnSelect={false}
      onOpenChange={close}
      disabled={pending}
      onValueChange={(value) =>
        void save({
          tags: Array.from(
            new Set(
              (transaction.tags ?? []).flatMap((current) =>
                current === tag ? (value ? [value] : []) : [current]
              )
            )
          ),
        })
      }
    />
  )
}
