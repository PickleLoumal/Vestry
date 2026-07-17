import { AccountCardPill, formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { CardNetworkLogo } from '@/components/accounts/CardNetworkLogo'
import { resolveCardNetwork } from '@/components/accounts/cardNetwork'
import { Shimmer } from '@/components/ai-elements/shimmer'
import { VestryLogo } from '@/components/brand/VestryLogo'
import { VestryThinkingLogo } from '@/components/brand/VestryThinkingLogo'
import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { CurrencyAmountInput } from '@/components/common/CurrencyAmountInput'
import { CurrencyFlag } from '@/components/common/CurrencyFlag'
import { MoneyParts } from '@/components/common/MoneyParts'
import { convertMoneyAmount } from '@/components/subscriptions/currency'
import { Button } from '@/components/ui/Button'
import { Calendar } from '@/components/ui/calendar'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogTitle,
} from '@/components/ui/dialog'
import { Popover, PopoverAnchor, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Spinner } from '@/components/ui/spinner'
import type { CategoryRecord } from '@/features/categories/types'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { cn } from '@/lib/utils'
import type { MarketQuote } from '@/shared/api/generated/model'
import { ledgerBusinessTagCoveredByOptions, longBusinessTagLabel } from '@/shared/businessTags'
import currencyCodes from '@/shared/currency-codes.json'
import {
  Calendar03Icon,
  Cancel01Icon,
  InvoiceIcon,
  Layers02Icon,
  Tag01Icon,
  Tick02Icon,
  Wallet01Icon,
} from '@hugeicons/core-free-icons'
import {
  ArrowDownLeft01Icon,
  ArrowLeftRightIcon,
  ArrowRight01Icon,
  ArrowUpRight01Icon,
} from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ButtonHTMLAttributes, ComponentProps, FormEvent, ReactNode } from 'react'
import { forwardRef, useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'

import {
  useAccountsForType,
  useBookkeepingSuggestions,
  useCreateTransaction,
  useUpdateTransaction,
} from './api'
import type { AccountOption, TransactionResponse, TransactionType } from './types'
import {
  BUSINESS_TAG_FALLBACK,
  mergeFormTagsForUpdate,
  resolveBusinessTagOptions,
  resolveFormTagFromTags,
  useTransactionBusinessTags,
} from './useTransactionBusinessTags'

const CURRENCIES = currencyCodes as string[]
type HugeiconDefinition = ComponentProps<typeof HugeiconsIcon>['icon']

const TYPE_META: Record<
  TransactionType,
  { label: string; icon: HugeiconDefinition; description: string }
> = {
  expense: {
    label: 'Expense',
    icon: ArrowUpRight01Icon,
    description: 'Money leaving an account',
  },
  income: {
    label: 'Income',
    icon: ArrowDownLeft01Icon,
    description: 'Money entering an account',
  },
  transfer: {
    label: 'Transfer',
    icon: ArrowLeftRightIcon,
    description: 'Money moving between accounts',
  },
}

function normalizeInitialTag(tag: string | null | undefined): string {
  const normalized = tag?.trim() ?? ''
  if (!normalized || normalized === 'all' || normalized === '__untagged__') return ''
  return normalized
}

function editableTransactionAmount(transaction: TransactionResponse): number {
  return transaction.original_amount ?? transaction.amount
}

function editableTransactionCurrency(transaction: TransactionResponse): string {
  return (transaction.original_currency || transaction.currency || 'HKD').toUpperCase()
}

const SOURCE_LINKED_ENTRY_KINDS = new Set([
  'subscription_charge',
  'installment_charge',
  'installment_adjustment',
])

function sourceLinkedEntryKind(transaction: TransactionResponse): string | null {
  const kind = (transaction.entry_kind ?? '').trim().toLowerCase()
  return SOURCE_LINKED_ENTRY_KINDS.has(kind) ? kind : null
}

function matchAccountId(
  options: AccountOption[],
  id: string | null | undefined,
  name: string | null | undefined
): string {
  if (id && options.some((account) => account.id === id)) return id
  return options.find((account) => account.name === name)?.id ?? ''
}

function resolveExistingBusinessTag(tags: string[] | undefined, options: string[]): string {
  const tag = (tags ?? []).find((candidate) =>
    ledgerBusinessTagCoveredByOptions(candidate, options)
  )
  return tag ? resolveFormTagFromTags([tag], options) : ''
}

function isPositiveAmount(value: string): boolean {
  const parsed = Number(value)
  return Number.isFinite(parsed) && parsed > 0
}

function isActionableConfidence(value: string): boolean {
  return value === 'high' || value === 'medium'
}

function useDebouncedValue<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value)

  useEffect(() => {
    const timeout = window.setTimeout(() => setDebounced(value), delayMs)
    return () => window.clearTimeout(timeout)
  }, [delayMs, value])

  return debounced
}

function updateDecimalInput(value: string, update: (next: string) => void) {
  const normalized = value.replace(/[\uFF0E，]/g, '.')
  if (normalized === '' || /^\d*\.?\d*$/.test(normalized)) update(normalized)
}

function formatDateChipLabel(value: string): string {
  if (value === getLocalDateKey()) return 'Today'
  const [year, month, day] = value.split('-').map(Number)
  if (!year || !month || !day) return 'Date'
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    year: year === new Date().getFullYear() ? undefined : 'numeric',
  }).format(new Date(year, month - 1, day))
}

function parseLocalDateKey(value: string): Date | undefined {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return undefined
  const date = dateFromLocalDateKey(value)
  return getLocalDateKey(date) === value ? date : undefined
}

function validLocalDate(year: number, month: number, day: number): Date | undefined {
  if (year < 1000 || year > 9999 || month < 1 || month > 12 || day < 1 || day > 31) {
    return undefined
  }
  const date = new Date(year, month - 1, day)
  if (date.getFullYear() !== year || date.getMonth() !== month - 1 || date.getDate() !== day) {
    return undefined
  }
  return date
}

export function parseTransactionDateInput(value: string): Date | undefined {
  const normalized = value.trim()
  const separated = normalized.match(/^(\d{1,4})([./-])(\d{1,2})\2(\d{1,4})$/)
  if (separated) {
    const [, first, , middle, last] = separated
    if (first.length === 4) {
      return validLocalDate(Number(first), Number(middle), Number(last))
    }
    if (last.length === 4) {
      return validLocalDate(Number(last), Number(middle), Number(first))
    }
    return undefined
  }

  if (/^\d{8}$/.test(normalized)) {
    const yearFirst = validLocalDate(
      Number(normalized.slice(0, 4)),
      Number(normalized.slice(4, 6)),
      Number(normalized.slice(6, 8))
    )
    if (yearFirst) return yearFirst
    return validLocalDate(
      Number(normalized.slice(4, 8)),
      Number(normalized.slice(2, 4)),
      Number(normalized.slice(0, 2))
    )
  }

  return undefined
}

function getRelativeLocalDateKey(dayOffset: number): string {
  const date = new Date()
  date.setDate(date.getDate() + dayOffset)
  return getLocalDateKey(date)
}

function formatDateMenuLabel(value: string): string {
  const date = parseLocalDateKey(value)
  if (!date) return value
  return new Intl.DateTimeFormat('en-US', {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
  }).format(date)
}

function getPreviousMonthStart(): Date {
  const today = new Date()
  return new Date(today.getFullYear(), today.getMonth() - 1, 1)
}

function categoryMatchesType(category: CategoryRecord, type: TransactionType): boolean {
  if (type === 'transfer') return false
  if (String(category.type).trim().toLowerCase() !== type) return false
  return type !== 'expense' || category.is_budgetable !== false
}

type AttributeChipProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'value'> & {
  icon: HugeiconDefinition
  label: string
  value?: string | null
  open: boolean
}

const AttributeChip = forwardRef<HTMLButtonElement, AttributeChipProps>(
  ({ icon, label, value, open, disabled, className, children, ...buttonProps }, ref) => (
    <button
      ref={ref}
      type="button"
      aria-label={`${label}: ${value || `Choose ${label.toLowerCase()}`}`}
      {...buttonProps}
      disabled={disabled}
      className={cn(
        "relative inline-flex h-[26px] max-w-[16rem] items-center gap-1.5 rounded-full border-0 bg-white px-2.5 text-[12px] text-zinc-500 shadow-[0_0_0_1px_rgba(0,0,0,0.055),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_rgba(0,0,0,0.025)] after:absolute after:-inset-y-[7px] after:inset-x-0 after:content-['']",
        'transition-[color,background-color,box-shadow,transform] duration-150 ease-out hover:bg-zinc-50/70 hover:text-zinc-900 hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.08),0_2px_4px_rgba(0,0,0,0.04)] active:scale-[0.96]',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 focus-visible:ring-offset-1',
        open &&
          'bg-zinc-50/80 text-zinc-900 shadow-[0_0_0_1px_rgba(0,0,0,0.1),0_2px_5px_rgba(0,0,0,0.05)]',
        disabled && 'cursor-not-allowed opacity-50',
        className
      )}
    >
      {children ?? (
        <>
          <HugeiconsIcon icon={icon} size={14} strokeWidth={1.7} className="shrink-0" aria-hidden />
          <span className={cn('truncate', value && 'font-medium text-zinc-800')}>
            {value || label}
          </span>
        </>
      )}
    </button>
  )
)
AttributeChip.displayName = 'AttributeChip'

const POPOVER_CLASS =
  'z-[60] w-[min(22rem,calc(100vw-2rem))] overflow-hidden rounded-[16px] border border-zinc-100 bg-white p-0 shadow-[0_24px_65px_-34px_rgba(24,24,27,0.48)]'

type TransactionPickerPopoverContentProps = ComponentProps<typeof PopoverContent>

function TransactionPickerPopoverContent({
  className,
  onTouchMoveCapture,
  onWheelCapture,
  ...props
}: TransactionPickerPopoverContentProps) {
  return (
    <PopoverContent
      {...props}
      className={cn(POPOVER_CLASS, className)}
      onWheelCapture={(event) => {
        event.stopPropagation()
        onWheelCapture?.(event)
      }}
      onTouchMoveCapture={(event) => {
        event.stopPropagation()
        onTouchMoveCapture?.(event)
      }}
    />
  )
}

function SuggestionCandidate({
  label,
  onSelect,
  disabled,
  children,
}: {
  label: string
  onSelect: () => void
  disabled?: boolean
  children: ReactNode
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onSelect}
      disabled={disabled}
      className="relative inline-flex h-[26px] max-w-[18rem] items-center gap-1.5 rounded-full border border-dashed border-zinc-300 bg-white px-2.5 text-[12px] font-normal text-zinc-600 transition-[color,background-color,border-color,transform] duration-150 ease-out after:absolute after:-inset-y-[7px] after:inset-x-0 after:content-[''] hover:border-zinc-400 hover:bg-zinc-50/70 hover:text-zinc-900 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 focus-visible:ring-offset-1 disabled:cursor-not-allowed disabled:opacity-50"
    >
      {children}
    </button>
  )
}

function TypePicker({
  value,
  onValueChange,
  disabled,
}: {
  value: TransactionType
  onValueChange: (value: TransactionType) => void
  disabled?: boolean
}) {
  const [open, setOpen] = useState(false)
  const selected = TYPE_META[value]

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <AttributeChip
          icon={selected.icon}
          label="Type"
          value={selected.label}
          open={open}
          disabled={disabled}
        />
      </PopoverTrigger>
      <TransactionPickerPopoverContent align="start" sideOffset={8}>
        <Command loop tabIndex={0} aria-label="Choose transaction type">
          <CommandList className="max-h-none p-1.5">
            <CommandGroup className="p-0">
              {(Object.keys(TYPE_META) as TransactionType[]).map((type) => {
                const option = TYPE_META[type]
                return (
                  <CommandItem
                    key={type}
                    value={`${option.label} ${option.description}`}
                    onSelect={() => {
                      onValueChange(type)
                      setOpen(false)
                    }}
                    className="min-h-11 rounded-xl px-3 py-2 data-[selected='true']:bg-zinc-50"
                  >
                    <HugeiconsIcon
                      icon={option.icon}
                      size={15}
                      strokeWidth={1.7}
                      className="shrink-0 text-zinc-500"
                      aria-hidden
                    />
                    <span className="min-w-0">
                      <span className="block text-[13px] font-medium text-zinc-900">
                        {option.label}
                      </span>
                      <span className="block truncate text-[11px] text-zinc-400">
                        {option.description}
                      </span>
                    </span>
                    {type === value ? (
                      <HugeiconsIcon
                        icon={Tick02Icon}
                        size={14}
                        strokeWidth={2}
                        className="ml-auto text-zinc-700"
                        aria-label="Selected"
                      />
                    ) : null}
                  </CommandItem>
                )
              })}
            </CommandGroup>
          </CommandList>
        </Command>
      </TransactionPickerPopoverContent>
    </Popover>
  )
}

function AccountPickerNetworkMark({
  account,
  compact = false,
}: {
  account: AccountOption
  compact?: boolean
}) {
  const network = resolveCardNetwork(account.card_network, account.name)
  const markClassName = compact ? 'size-3.5' : 'size-4'

  if (network === 'generic') {
    return (
      <HugeiconsIcon
        icon={Wallet01Icon}
        size={compact ? 13 : 16}
        strokeWidth={1.7}
        className="shrink-0 text-zinc-400"
        data-account-picker-fallback-icon
        aria-hidden
      />
    )
  }

  return (
    <CardNetworkLogo
      network={network}
      tone="brand"
      className={cn('shrink-0 object-contain', markClassName)}
    />
  )
}

function AccountPicker({
  label,
  value,
  accounts,
  onValueChange,
  disabledAccountId,
  disabled,
  loading,
  placeholder = label,
}: {
  label: string
  value: string
  accounts: AccountOption[]
  onValueChange: (value: string) => void
  disabledAccountId?: string
  disabled?: boolean
  loading?: boolean
  placeholder?: string
}) {
  const [open, setOpen] = useState(false)
  const selected = accounts.find((account) => account.id === value)
  const selectedMaskedLast4 = formatMaskedCardLast4(selected?.card_last4)

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <AttributeChip
          icon={Wallet01Icon}
          label={loading ? 'Loading accounts…' : placeholder}
          value={selected?.name}
          open={open}
          disabled={disabled || loading}
          aria-label={`${label}: ${selected?.name || `Choose ${label.toLowerCase()}`}`}
        >
          {selected ? (
            <span className="flex min-w-0 max-w-[18rem] items-center gap-1.5 text-left">
              <AccountPickerNetworkMark account={selected} compact />
              <span className="min-w-0 max-w-[11rem] truncate text-left font-medium text-zinc-800">
                {selected.name}
              </span>
              {selectedMaskedLast4 ? (
                <span className="shrink-0 text-zinc-400">{selectedMaskedLast4}</span>
              ) : null}
            </span>
          ) : null}
        </AttributeChip>
      </PopoverTrigger>
      <TransactionPickerPopoverContent align="start" sideOffset={8}>
        <Command>
          <CommandInput
            placeholder={`Search ${label.toLowerCase()}…`}
            className="h-11 text-[13px]"
          />
          <CommandList className="max-h-72 touch-pan-y overscroll-contain p-1.5">
            <CommandEmpty className="py-8 text-[12px] text-zinc-400">
              No accounts found.
            </CommandEmpty>
            <CommandGroup className="p-0">
              {accounts.map((account) => {
                const accountDisabled = account.id === disabledAccountId
                const maskedLast4 = formatMaskedCardLast4(account.card_last4)
                return (
                  <CommandItem
                    key={account.id}
                    value={`${account.name} ${account.currency_code} ${account.card_last4 ?? ''}`}
                    disabled={accountDisabled}
                    onSelect={() => {
                      onValueChange(account.id)
                      setOpen(false)
                    }}
                    title={accountDisabled ? 'Already selected as source' : undefined}
                    className="min-h-11 rounded-xl px-3 py-2 text-left data-[selected='true']:bg-zinc-50"
                  >
                    <AccountPickerNetworkMark account={account} />
                    <span
                      data-account-picker-identity
                      className="flex min-w-0 flex-1 items-baseline justify-start gap-1.5 text-left"
                    >
                      <span className="truncate text-left text-[13px] font-medium text-zinc-900">
                        {account.name}
                      </span>
                      {maskedLast4 ? (
                        <span className="shrink-0 text-[11px] tabular-nums text-zinc-400">
                          {maskedLast4}
                        </span>
                      ) : null}
                    </span>
                    <MoneyParts
                      amount={account.current_balance}
                      currency={account.currency_code}
                      options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                      className="ml-auto shrink-0 text-[12px] text-zinc-500"
                      integerClassName="font-medium text-zinc-700"
                      minorClassName="text-zinc-400"
                      currencyClassName="text-zinc-400"
                    />
                  </CommandItem>
                )
              })}
            </CommandGroup>
          </CommandList>
        </Command>
      </TransactionPickerPopoverContent>
    </Popover>
  )
}

function TransferMoneyPanel({
  amount,
  amountInputRef,
  amountInvalid,
  receivedAmount,
  receivedAmountInvalid,
  sourceCurrency,
  destinationCurrency,
  destinationAccount,
  sourceAccounts,
  destinationAccounts,
  sourceAccountId,
  destinationAccountId,
  accountsLoading,
  disabled,
  crossCurrency,
  marketExchangeRate,
  fxRatesLoading,
  onAmountChange,
  onReceivedAmountChange,
  onSourceAccountChange,
  onDestinationAccountChange,
  onSwap,
  canSwap,
}: {
  amount: string
  amountInputRef: ComponentProps<'input'>['ref']
  amountInvalid: boolean
  receivedAmount: string
  receivedAmountInvalid: boolean
  sourceCurrency: string
  destinationCurrency: string
  destinationAccount?: AccountOption
  sourceAccounts: AccountOption[]
  destinationAccounts: AccountOption[]
  sourceAccountId: string
  destinationAccountId: string
  accountsLoading: boolean
  disabled: boolean
  crossCurrency: boolean
  marketExchangeRate: number | null
  fxRatesLoading: boolean
  onAmountChange: (value: string) => void
  onReceivedAmountChange: (value: string) => void
  onSourceAccountChange: (value: string) => void
  onDestinationAccountChange: (value: string) => void
  onSwap: () => void
  canSwap: boolean
}) {
  const destinationAmount = crossCurrency ? receivedAmount : amount
  const exchangeRateLabel = crossCurrency
    ? marketExchangeRate !== null
      ? `1 ${sourceCurrency} = ${new Intl.NumberFormat('en-US', {
          maximumFractionDigits: 4,
        }).format(marketExchangeRate)} ${destinationCurrency}`
      : fxRatesLoading
        ? 'Loading rate…'
        : 'Rate unavailable'
    : null

  return (
    <div
      data-testid="transfer-money-panel"
      className="rounded-[18px] border border-zinc-200 bg-white"
    >
      <section className="min-h-[112px] px-4 py-3.5">
        <div className="flex min-w-0 items-center gap-1.5 text-[12px] font-normal text-zinc-500">
          <span className="shrink-0">From</span>
          <AccountPicker
            label="From account"
            value={sourceAccountId}
            accounts={sourceAccounts}
            onValueChange={onSourceAccountChange}
            disabledAccountId={destinationAccountId || undefined}
            loading={accountsLoading}
            disabled={disabled}
            placeholder="Account"
          />
        </div>
        <div className="mt-4 flex min-w-0 items-center gap-4">
          <div className="flex min-w-0 flex-1 items-baseline gap-1.5">
            <input
              ref={amountInputRef}
              id="new-transaction-amount"
              type="text"
              inputMode="decimal"
              aria-label="Amount"
              aria-invalid={amountInvalid}
              value={amount}
              onChange={(event) => onAmountChange(event.target.value)}
              placeholder="0.00"
              required
              disabled={disabled}
              className="min-w-0 flex-1 border-0 bg-transparent p-0 text-[30px] font-light leading-none tabular-nums tracking-[-0.045em] text-zinc-950 outline-none placeholder:text-zinc-300 [font-family:var(--font-family-sans)]"
            />
            <span className="inline-flex shrink-0 items-center gap-1.5 text-[14px] font-normal text-zinc-400">
              <CurrencyFlag code={sourceCurrency} variant="small" className="size-3" />
              {sourceCurrency}
            </span>
          </div>
        </div>
      </section>

      <div data-testid="transfer-money-divider" className="flex items-center gap-2 px-4">
        <span className="h-px min-w-0 flex-1 bg-zinc-100" aria-hidden />
        <button
          type="button"
          aria-label="Swap source and destination accounts"
          title="Swap source and destination accounts"
          disabled={disabled || !canSwap}
          onClick={onSwap}
          className="relative inline-flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-full border-0 bg-zinc-100 px-2.5 text-[11px] font-normal tabular-nums text-zinc-500 transition-[color,background-color,transform] duration-150 after:absolute after:-inset-y-1.5 after:inset-x-0 after:content-[''] hover:bg-zinc-200 hover:text-zinc-900 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 disabled:cursor-default disabled:text-zinc-300 disabled:opacity-100"
        >
          <HugeiconsIcon
            icon={ArrowLeftRightIcon}
            size={13}
            strokeWidth={1.5}
            className="text-zinc-400"
            aria-hidden
          />
          {exchangeRateLabel ? <span>{exchangeRateLabel}</span> : null}
        </button>
        <span className="h-px min-w-0 flex-1 bg-zinc-100" aria-hidden />
      </div>

      <section className="min-h-[120px] px-4 pt-3.5 pb-8">
        <div className="flex min-w-0 items-center gap-1.5 text-[12px] font-normal text-zinc-500">
          <span className="shrink-0">To</span>
          <AccountPicker
            label="To account"
            value={destinationAccountId}
            accounts={destinationAccounts}
            onValueChange={onDestinationAccountChange}
            disabledAccountId={sourceAccountId || undefined}
            loading={accountsLoading}
            disabled={disabled || !sourceAccountId}
            placeholder="Account"
          />
        </div>
        <div className="mt-4 flex min-w-0 items-center gap-4">
          <div className="flex min-w-0 flex-1 items-baseline gap-1.5">
            <input
              id="new-transaction-received-amount"
              type="text"
              inputMode="decimal"
              aria-label="Received amount"
              aria-invalid={receivedAmountInvalid}
              value={destinationAmount}
              onChange={(event) =>
                crossCurrency
                  ? onReceivedAmountChange(event.target.value)
                  : onAmountChange(event.target.value)
              }
              placeholder="0.00"
              disabled={disabled || !destinationAccount}
              className="min-w-0 flex-1 border-0 bg-transparent p-0 text-[30px] font-light leading-none tabular-nums tracking-[-0.045em] text-zinc-950 outline-none placeholder:text-zinc-300 disabled:text-zinc-400 [font-family:var(--font-family-sans)]"
            />
            <span className="inline-flex shrink-0 items-center gap-1.5 text-[14px] font-normal text-zinc-400">
              {destinationCurrency ? (
                <CurrencyFlag code={destinationCurrency} variant="small" className="size-3" />
              ) : null}
              {destinationCurrency || '—'}
            </span>
          </div>
        </div>
      </section>
    </div>
  )
}

type CategoryCascadeGroup = { parent: CategoryRecord; items: CategoryRecord[] }

type CategoryPickerModel = {
  groups: CategoryCascadeGroup[]
  rootLeaves: CategoryRecord[]
  leaves: CategoryRecord[]
}

function compareCategories(a: CategoryRecord, b: CategoryRecord): number {
  const sortOrder =
    (a.sort_order ?? Number.MAX_SAFE_INTEGER) - (b.sort_order ?? Number.MAX_SAFE_INTEGER)
  if (sortOrder !== 0) return sortOrder
  return (a.full_path || a.name).localeCompare(b.full_path || b.name, 'zh-Hans')
}

function buildCategoryPickerModel(categories: CategoryRecord[]): CategoryPickerModel {
  const categoryById = new Map(categories.map((category) => [category.id, category]))
  const groups = new Map<string, CategoryCascadeGroup>()
  const rootLeaves: CategoryRecord[] = []
  const leaves: CategoryRecord[] = []

  for (const category of categories) {
    if (!category.is_leaf) continue
    leaves.push(category)
    const parent = category.parent_id ? categoryById.get(category.parent_id) : null
    if (!parent) {
      rootLeaves.push(category)
      continue
    }
    const group = groups.get(parent.id) ?? { parent, items: [] }
    group.items.push(category)
    groups.set(parent.id, group)
  }

  return {
    groups: Array.from(groups.values())
      .map((group) => ({
        ...group,
        items: group.items.sort(compareCategories),
      }))
      .sort((a, b) => compareCategories(a.parent, b.parent)),
    rootLeaves: rootLeaves.sort(compareCategories),
    leaves: leaves.sort(compareCategories),
  }
}

function CategoryLeafPickerItem({
  category,
  selectedId,
  showFullPath,
  onSelect,
}: {
  category: CategoryRecord
  selectedId: string
  showFullPath: boolean
  onSelect: (categoryId: string) => void
}) {
  const path = category.full_path || category.name

  return (
    <CommandItem
      value={`${path} ${category.name}`}
      aria-label={path}
      onSelect={() => onSelect(category.id)}
      className="min-h-10 rounded-xl px-3 py-2 data-[selected='true']:bg-zinc-50"
    >
      <CategoryTreeMarker color={category.color || '#A1A1AA'} group={false} />
      <span className="min-w-0 flex-1 truncate text-[13px] text-zinc-800">
        {showFullPath ? path : category.name}
      </span>
      {category.id === selectedId ? (
        <HugeiconsIcon
          icon={Tick02Icon}
          size={14}
          strokeWidth={2}
          className="shrink-0 text-zinc-700"
          aria-label="Selected"
        />
      ) : null}
    </CommandItem>
  )
}

function CategoryCascadeItem({
  group,
  selectedId,
  open,
  onOpenChange,
  onSelect,
}: {
  group: CategoryCascadeGroup
  selectedId: string
  open: boolean
  onOpenChange: (open: boolean) => void
  onSelect: (categoryId: string) => void
}) {
  const submenuRef = useRef<HTMLDivElement>(null)
  const parentLabel = group.parent.full_path || group.parent.name

  const openAndFocusSubmenu = () => {
    onOpenChange(true)
    window.setTimeout(() => submenuRef.current?.focus(), 0)
  }

  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverAnchor asChild>
        <CommandItem
          value={`${parentLabel} ${group.parent.name}`}
          aria-label={group.parent.name}
          aria-haspopup="listbox"
          aria-expanded={open}
          onFocus={() => onOpenChange(true)}
          onMouseEnter={() => onOpenChange(true)}
          onSelect={openAndFocusSubmenu}
          className="min-h-10 rounded-xl px-3 py-2 data-[selected='true']:bg-zinc-50"
        >
          <CategoryTreeMarker color={group.parent.color || '#A1A1AA'} group />
          <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-zinc-800">
            {group.parent.name}
          </span>
          <HugeiconsIcon
            icon={ArrowRight01Icon}
            size={13}
            strokeWidth={1.8}
            className="shrink-0 text-zinc-400"
            aria-hidden
          />
        </CommandItem>
      </PopoverAnchor>
      <TransactionPickerPopoverContent
        align="start"
        side="right"
        sideOffset={8}
        collisionPadding={16}
        onOpenAutoFocus={(event) => event.preventDefault()}
        onCloseAutoFocus={(event) => event.preventDefault()}
        className="w-[min(20rem,calc(100vw-2rem))]"
      >
        <Command
          ref={submenuRef}
          loop
          tabIndex={0}
          aria-label={`Choose ${group.parent.name} subcategory`}
        >
          <CommandList className="max-h-72 touch-pan-y overscroll-contain p-1.5">
            <CommandGroup className="p-0">
              {group.items.map((category) => (
                <CategoryLeafPickerItem
                  key={category.id}
                  category={category}
                  selectedId={selectedId}
                  showFullPath={false}
                  onSelect={onSelect}
                />
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </TransactionPickerPopoverContent>
    </Popover>
  )
}

function CategoryPicker({
  value,
  categories,
  onValueChange,
  disabled,
}: {
  value: string
  categories: CategoryRecord[]
  onValueChange: (value: string) => void
  disabled?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const [activeGroupId, setActiveGroupId] = useState<string | null>(null)
  const selected = categories.find((category) => category.is_leaf && category.id === value)
  const model = useMemo(() => buildCategoryPickerModel(categories), [categories])
  const normalizedSearch = search.trim().toLocaleLowerCase()
  const searchResults = normalizedSearch
    ? model.leaves.filter((category) =>
        `${category.full_path || category.name} ${category.name}`
          .toLocaleLowerCase()
          .includes(normalizedSearch)
      )
    : []

  const closePicker = () => {
    setOpen(false)
    setSearch('')
    setActiveGroupId(null)
  }

  const selectLeaf = (categoryId: string) => {
    onValueChange(categoryId)
    closePicker()
  }

  const handleOpenChange = (nextOpen: boolean) => {
    setOpen(nextOpen)
    if (!nextOpen) {
      setSearch('')
      setActiveGroupId(null)
    }
  }

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger asChild>
        <AttributeChip
          icon={Layers02Icon}
          label="Category"
          value={selected?.full_path || selected?.name}
          open={open}
          disabled={disabled}
        />
      </PopoverTrigger>
      <TransactionPickerPopoverContent align="start" sideOffset={8}>
        <Command shouldFilter={false}>
          <CommandInput
            value={search}
            onValueChange={(nextSearch) => {
              setSearch(nextSearch)
              setActiveGroupId(null)
            }}
            placeholder="Search categories…"
            className="h-11 text-[13px]"
          />
          <CommandList className="max-h-80 touch-pan-y overscroll-contain p-1.5">
            <CommandEmpty className="py-8 text-[12px] text-zinc-400">
              No leaf categories found.
            </CommandEmpty>
            {normalizedSearch ? (
              <CommandGroup className="p-0">
                {searchResults.map((category) => (
                  <CategoryLeafPickerItem
                    key={category.id}
                    category={category}
                    selectedId={value}
                    showFullPath
                    onSelect={selectLeaf}
                  />
                ))}
              </CommandGroup>
            ) : (
              <CommandGroup className="p-0">
                <CommandItem
                  value="No category"
                  onSelect={() => {
                    onValueChange('')
                    closePicker()
                  }}
                  className="h-10 rounded-xl px-3 data-[selected='true']:bg-zinc-50"
                >
                  <span className="size-2 shrink-0 rounded-full border border-zinc-300" />
                  <span className="text-[13px] text-zinc-600">No category</span>
                  {!value ? (
                    <HugeiconsIcon
                      icon={Tick02Icon}
                      size={14}
                      strokeWidth={2}
                      className="ml-auto text-zinc-700"
                      aria-label="Selected"
                    />
                  ) : null}
                </CommandItem>
                {model.rootLeaves.map((category) => (
                  <CategoryLeafPickerItem
                    key={category.id}
                    category={category}
                    selectedId={value}
                    showFullPath
                    onSelect={selectLeaf}
                  />
                ))}
                {model.groups.map((group) => (
                  <CategoryCascadeItem
                    key={group.parent.id}
                    group={group}
                    selectedId={value}
                    open={activeGroupId === group.parent.id}
                    onOpenChange={(nextOpen) => setActiveGroupId(nextOpen ? group.parent.id : null)}
                    onSelect={selectLeaf}
                  />
                ))}
              </CommandGroup>
            )}
          </CommandList>
        </Command>
      </TransactionPickerPopoverContent>
    </Popover>
  )
}

function TagPicker({
  value,
  options,
  onValueChange,
  disabled,
}: {
  value: string
  options: string[]
  onValueChange: (value: string) => void
  disabled?: boolean
}) {
  const [open, setOpen] = useState(false)

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <AttributeChip
          icon={Tag01Icon}
          label="Ledger tag"
          value={value}
          open={open}
          disabled={disabled}
        />
      </PopoverTrigger>
      <TransactionPickerPopoverContent align="start" sideOffset={8}>
        <Command>
          <CommandInput placeholder="Search ledger tags…" className="h-11 text-[13px]" />
          <CommandList className="max-h-72 touch-pan-y overscroll-contain p-1.5">
            <CommandEmpty className="py-8 text-[12px] text-zinc-400">No tags found.</CommandEmpty>
            <CommandGroup className="p-0">
              {['', ...options].map((tag) => (
                <CommandItem
                  key={tag || '__none__'}
                  value={tag || 'No tag'}
                  onSelect={() => {
                    onValueChange(tag)
                    setOpen(false)
                  }}
                  className="h-10 rounded-xl px-3 data-[selected='true']:bg-zinc-50"
                >
                  <span
                    className={cn(
                      'size-2 shrink-0 rounded-full',
                      tag ? 'bg-zinc-400' : 'border border-zinc-300'
                    )}
                  />
                  <span className="text-[13px] text-zinc-700">{tag || 'No tag'}</span>
                  {tag === value ? (
                    <HugeiconsIcon
                      icon={Tick02Icon}
                      size={14}
                      strokeWidth={2}
                      className="ml-auto text-zinc-700"
                      aria-label="Selected"
                    />
                  ) : null}
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </TransactionPickerPopoverContent>
    </Popover>
  )
}

function DatePickerChip({
  value,
  onValueChange,
  disabled,
}: {
  value: string
  onValueChange: (value: string) => void
  disabled?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [customOpen, setCustomOpen] = useState(false)
  const [draftInput, setDraftInput] = useState(value)
  const [calendarMonth, setCalendarMonth] = useState(getPreviousMonthStart)
  const parsedDraftDate = parseTransactionDateInput(draftInput)
  const draftIsInvalid = draftInput.trim().length > 0 && !parsedDraftDate
  const todayKey = getRelativeLocalDateKey(0)
  const dateShortcuts = [
    { label: 'Today', value: todayKey },
    { label: 'Yesterday', value: getRelativeLocalDateKey(-1) },
    { label: 'Tomorrow', value: getRelativeLocalDateKey(1) },
  ]

  const openCustomPicker = () => {
    setDraftInput(value)
    setCalendarMonth(getPreviousMonthStart())
    setOpen(false)
    setCustomOpen(true)
  }

  const selectShortcut = (nextValue: string) => {
    onValueChange(nextValue)
    setOpen(false)
  }

  const saveCustomDate = () => {
    if (!parsedDraftDate) return
    onValueChange(getLocalDateKey(parsedDraftDate))
    setCustomOpen(false)
  }

  const updateCustomDateInput = (nextInput: string) => {
    setDraftInput(nextInput)
    const parsedDate = parseTransactionDateInput(nextInput)
    if (parsedDate) {
      const visibleMonthIndex = calendarMonth.getFullYear() * 12 + calendarMonth.getMonth()
      const parsedMonthIndex = parsedDate.getFullYear() * 12 + parsedDate.getMonth()
      if (parsedMonthIndex < visibleMonthIndex || parsedMonthIndex > visibleMonthIndex + 1) {
        setCalendarMonth(new Date(parsedDate.getFullYear(), parsedDate.getMonth() - 1, 1))
      }
    }
  }

  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <AttributeChip
            icon={Calendar03Icon}
            label="Date"
            value={formatDateChipLabel(value)}
            open={open}
            disabled={disabled}
          />
        </PopoverTrigger>
        <TransactionPickerPopoverContent align="start" sideOffset={8} className="w-72">
          <Command>
            <CommandInput
              placeholder="Try: today, yesterday, Jul 16"
              className="h-11 text-[13px]"
            />
            <CommandList className="max-h-none p-1.5">
              <CommandEmpty className="py-8 text-[12px] text-zinc-400">
                No date option found.
              </CommandEmpty>
              <CommandGroup className="p-0">
                <CommandItem
                  value="Custom date calendar"
                  onSelect={openCustomPicker}
                  className="h-10 rounded-xl px-3 data-[selected='true']:bg-zinc-100"
                >
                  <HugeiconsIcon
                    icon={Calendar03Icon}
                    size={16}
                    strokeWidth={1.8}
                    className="shrink-0 text-zinc-800"
                    aria-hidden
                  />
                  <span className="text-[13px] font-medium text-zinc-900">Custom…</span>
                </CommandItem>
                {dateShortcuts.map((shortcut) => (
                  <CommandItem
                    key={shortcut.label}
                    value={`${shortcut.label} ${formatDateMenuLabel(shortcut.value)}`}
                    onSelect={() => selectShortcut(shortcut.value)}
                    className="h-10 rounded-xl px-3 data-[selected='true']:bg-zinc-100"
                  >
                    <HugeiconsIcon
                      icon={Calendar03Icon}
                      size={16}
                      strokeWidth={1.7}
                      className="shrink-0 text-zinc-500"
                      aria-hidden
                    />
                    <span className="text-[13px] text-zinc-800">{shortcut.label}</span>
                    <span className="ml-auto text-[12px] tabular-nums text-zinc-400">
                      {formatDateMenuLabel(shortcut.value)}
                    </span>
                    {shortcut.value === value ? (
                      <HugeiconsIcon
                        icon={Tick02Icon}
                        size={14}
                        strokeWidth={2}
                        className="shrink-0 text-zinc-700"
                        aria-label="Selected"
                      />
                    ) : null}
                  </CommandItem>
                ))}
              </CommandGroup>
            </CommandList>
          </Command>
        </TransactionPickerPopoverContent>
      </Popover>

      <Dialog open={customOpen} onOpenChange={setCustomOpen}>
        <DialogContent
          className="max-h-[calc(100vh-2rem)] max-w-[56rem] gap-0 overflow-y-auto rounded-[22px] p-0 tracking-[-0.01em] [font-family:var(--font-family-sans)]"
          overlayClassName="bg-zinc-950/30 backdrop-blur-[1px]"
        >
          <div className="flex items-center justify-between border-b border-zinc-100 px-6 py-5">
            <DialogTitle className="text-[18px] font-medium tracking-[-0.02em] text-zinc-900">
              Set transaction date
            </DialogTitle>
            <DialogClose asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label="Close custom date picker"
                className="rounded-full text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900"
              >
                <HugeiconsIcon icon={Cancel01Icon} size={18} strokeWidth={1.7} aria-hidden />
              </Button>
            </DialogClose>
          </div>

          <div className="px-6 pb-6 pt-5 sm:px-8 sm:pb-7">
            <DialogDescription className="text-[14px] text-zinc-500">
              <span className="font-medium text-zinc-800">Transaction date</span>
              {' — '}Choose when this transaction occurred
            </DialogDescription>
            <label htmlFor="custom-transaction-date" className="sr-only">
              Transaction date
            </label>
            <input
              id="custom-transaction-date"
              type="text"
              value={draftInput}
              onChange={(event) => updateCustomDateInput(event.target.value)}
              placeholder="YYYY-MM-DD or DD-MM-YYYY"
              autoComplete="off"
              spellCheck={false}
              aria-invalid={draftIsInvalid}
              aria-describedby="custom-transaction-date-hint"
              className={cn(
                'mt-4 h-11 w-full rounded-xl border bg-white px-3 text-[13px] tabular-nums text-zinc-800 outline-none focus-visible:ring-2',
                draftIsInvalid
                  ? 'border-red-300 focus-visible:ring-red-300/35'
                  : 'border-zinc-200 focus-visible:ring-zinc-400/35'
              )}
            />
            <p
              id="custom-transaction-date-hint"
              className={cn('mt-2 text-[11px]', draftIsInvalid ? 'text-red-500' : 'text-zinc-400')}
            >
              {draftIsInvalid
                ? 'Enter a real date in YYYY-MM-DD or DD-MM-YYYY order.'
                : 'Use /, . or - as separators; 8 digits also work.'}
            </p>

            <div className="mt-7 overflow-x-auto" data-testid="transaction-date-calendar">
              <Calendar
                mode="single"
                month={calendarMonth}
                onMonthChange={setCalendarMonth}
                selected={parsedDraftDate}
                onSelect={(nextDate) => {
                  if (nextDate) setDraftInput(getLocalDateKey(nextDate))
                }}
                numberOfMonths={2}
                weekStartsOn={1}
                showOutsideDays={false}
                className="w-full min-w-[680px] p-0 [--cell-size:2.75rem] [font-family:var(--font-family-sans)]"
                classNames={{
                  root: 'w-full',
                  months: 'relative grid w-full grid-cols-2 gap-10',
                  month: 'flex w-full flex-col gap-4',
                  month_caption: 'flex h-[--cell-size] w-full items-center justify-start',
                  caption_label: 'select-none text-[15px] font-medium text-zinc-800',
                  table: 'w-full border-collapse',
                  weekday: 'flex-1 select-none text-[12px] font-normal text-zinc-400',
                  nav: 'absolute right-0 top-0 z-10 flex items-center gap-1',
                }}
              />
            </div>

            <DialogFooter className="mt-7 flex-row justify-end gap-2 space-x-0">
              <DialogClose asChild>
                <Button type="button" variant="outline" className="rounded-full px-4 font-normal">
                  Cancel
                </Button>
              </DialogClose>
              <Button
                type="button"
                onClick={saveCustomDate}
                disabled={!parsedDraftDate}
                className="rounded-full bg-[#504B04] px-4 text-white hover:bg-[#504B04]/90"
              >
                Save date
              </Button>
            </DialogFooter>
          </div>
        </DialogContent>
      </Dialog>
    </>
  )
}

export interface AccountTransactionCreateFormProps {
  categories: CategoryRecord[]
  transaction?: TransactionResponse | null
  initialCategoryId?: string | null
  initialTag?: string | null
  fxRates?: MarketQuote[]
  fxRatesLoading?: boolean
  onCancel: () => void
  onCreated: () => void
  onSubmittingChange?: (isSubmitting: boolean) => void
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: the form owns the conditional expense, income, transfer, and FX draft states.
export function AccountTransactionCreateForm({
  categories,
  transaction,
  initialCategoryId,
  initialTag,
  fxRates,
  fxRatesLoading = false,
  onCancel,
  onCreated,
  onSubmittingChange,
}: AccountTransactionCreateFormProps) {
  const isEdit = transaction != null
  const transactionType =
    transaction?.type === 'expense' ||
    transaction?.type === 'income' ||
    transaction?.type === 'transfer'
      ? transaction.type
      : null
  const startingCategoryId = transaction?.category_id ?? initialCategoryId
  const initialCategory = categories.find(
    (category) => category.id === startingCategoryId && category.is_leaf
  )
  const initialType: TransactionType =
    transactionType ??
    (initialCategory?.type === 'income' || initialCategory?.type === 'expense'
      ? initialCategory.type
      : 'expense')
  const initialCategoryIsValid =
    initialCategory != null && categoryMatchesType(initialCategory, initialType)
  const initialFormTag = transaction
    ? resolveExistingBusinessTag(transaction.tags, [...BUSINESS_TAG_FALLBACK])
    : normalizeInitialTag(initialTag)

  const [type, setType] = useState<TransactionType>(initialType)
  const [amount, setAmount] = useState(() =>
    transaction ? String(editableTransactionAmount(transaction)) : ''
  )
  const [currency, setCurrency] = useState(() =>
    transaction ? editableTransactionCurrency(transaction) : 'HKD'
  )
  const [currencyTouched, setCurrencyTouched] = useState(isEdit)
  const [description, setDescription] = useState(() => transaction?.description ?? '')
  const [date, setDate] = useState(() => transaction?.date ?? getLocalDateKey())
  const [sourceAccountId, setSourceAccountId] = useState(() => transaction?.source_account_id ?? '')
  const [destinationAccountId, setDestinationAccountId] = useState(
    () => transaction?.destination_account_id ?? ''
  )
  const [categoryId, setCategoryId] = useState(
    initialCategoryIsValid ? (startingCategoryId ?? '') : ''
  )
  const [formTag, setFormTag] = useState(initialFormTag)
  const [receivedAmount, setReceivedAmount] = useState(() =>
    transaction?.settled_amount != null ? String(transaction.settled_amount) : ''
  )
  const [receivedAmountTouched, setReceivedAmountTouched] = useState(
    transaction?.settled_amount != null
  )
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [submitAttempted, setSubmitAttempted] = useState(false)
  const submittingRef = useRef(false)
  const amountRef = useRef<HTMLInputElement>(null)
  const [sourceTouched, setSourceTouched] = useState(isEdit)
  const [categoryTouched, setCategoryTouched] = useState(initialCategoryIsValid)
  const [tagTouched, setTagTouched] = useState(Boolean(initialFormTag))

  const suggestionAmount = isPositiveAmount(amount) ? Number(amount) : null
  const trimmedDescription = description.trim()
  const suggestionInputKey =
    type !== 'transfer' && suggestionAmount != null && trimmedDescription.length >= 2
      ? JSON.stringify([type, suggestionAmount, trimmedDescription])
      : ''
  const debouncedSuggestionInputKey = useDebouncedValue(suggestionInputKey, 400)
  const suggestionsReady =
    suggestionInputKey !== '' && suggestionInputKey === debouncedSuggestionInputKey

  const accountsQuery = useAccountsForType(type)
  const suggestionsQuery = useBookkeepingSuggestions({
    query: trimmedDescription,
    amount: suggestionAmount,
    type,
    enabled: suggestionsReady && !accountsQuery.isError,
  })
  const suggestionsMatching = suggestionsReady && suggestionsQuery.isFetching
  const accountsData = accountsQuery.data
  const accountsLoading = accountsQuery.isLoading
  const accountsError = accountsQuery.isError
  const createTransaction = useCreateTransaction()
  const updateTransaction = useUpdateTransaction()
  const transactionPending = isEdit ? updateTransaction.isPending : createTransaction.isPending
  const { data: businessTagsData } = useTransactionBusinessTags()
  const tagOptions = useMemo(() => {
    const resolved = resolveBusinessTagOptions(businessTagsData)
    return Array.from(
      new Set([...BUSINESS_TAG_FALLBACK, ...resolved, ...(formTag ? [formTag] : [])])
    )
  }, [businessTagsData, formTag])

  const sourceAccounts = accountsData?.source_accounts ?? []
  const destinationAccounts = accountsData?.destination_accounts ?? []
  const selectedSourceAccount = sourceAccounts.find((account) => account.id === sourceAccountId)
  const selectedDestinationAccount = destinationAccounts.find(
    (account) => account.id === destinationAccountId
  )
  const categoryRows = useMemo(
    () => categories.filter((category) => categoryMatchesType(category, type)),
    [categories, type]
  )

  useEffect(() => {
    if (!transaction || type !== transactionType) return
    setSourceAccountId(
      (current) =>
        current ||
        matchAccountId(sourceAccounts, transaction.source_account_id, transaction.source_account)
    )
    if (type === 'transfer') {
      setDestinationAccountId(
        (current) =>
          current ||
          matchAccountId(
            destinationAccounts,
            transaction.destination_account_id,
            transaction.destination_account
          )
      )
    }
  }, [destinationAccounts, sourceAccounts, transaction, transactionType, type])

  useEffect(() => {
    if (!transaction || categoryTouched || type !== transactionType) return
    const existingCategory = categoryRows.find(
      (category) => category.id === transaction.category_id && category.is_leaf
    )
    if (!existingCategory) return
    setCategoryId(existingCategory.id)
    setCategoryTouched(true)
  }, [categoryRows, categoryTouched, transaction, transactionType, type])

  useEffect(() => {
    if (!transaction || tagTouched) return
    const existingTag = resolveExistingBusinessTag(transaction.tags, tagOptions)
    if (!existingTag) return
    setFormTag(existingTag)
    setTagTouched(true)
  }, [tagOptions, tagTouched, transaction])
  const currencyOptions = useMemo(
    () => (CURRENCIES.includes(currency) ? CURRENCIES : [currency, ...CURRENCIES]),
    [currency]
  )
  const userCurrencyCodes = useMemo(
    () =>
      Array.from(
        new Set(
          [...sourceAccounts, ...destinationAccounts]
            .map((account) => account.currency_code?.trim().toUpperCase())
            .filter(Boolean)
        )
      ),
    [sourceAccounts, destinationAccounts]
  )
  const sourceCurrency = selectedSourceAccount?.currency_code?.toUpperCase() ?? currency
  const destinationCurrency = selectedDestinationAccount?.currency_code?.toUpperCase() ?? ''
  const isCrossCurrencyTransfer =
    type === 'transfer' &&
    Boolean(selectedSourceAccount && selectedDestinationAccount) &&
    sourceCurrency !== destinationCurrency
  const canSwapTransferAccounts = Boolean(
    selectedSourceAccount &&
      selectedDestinationAccount &&
      sourceAccounts.some((account) => account.id === selectedDestinationAccount.id) &&
      destinationAccounts.some((account) => account.id === selectedSourceAccount.id)
  )
  const marketExchangeRate = useMemo(
    () =>
      isCrossCurrencyTransfer
        ? convertMoneyAmount(1, sourceCurrency, destinationCurrency, fxRates)
        : null,
    [destinationCurrency, fxRates, isCrossCurrencyTransfer, sourceCurrency]
  )

  useEffect(() => {
    if (!isCrossCurrencyTransfer || receivedAmountTouched) return
    if (!isPositiveAmount(amount) || marketExchangeRate === null) {
      setReceivedAmount('')
      return
    }
    const convertedAmount = (Number(amount) * marketExchangeRate).toFixed(2)
    setReceivedAmount((current) => (current === convertedAmount ? current : convertedAmount))
  }, [amount, isCrossCurrencyTransfer, marketExchangeRate, receivedAmountTouched])

  const amountInvalid = !isPositiveAmount(amount)
  const receivedAmountInvalid = isCrossCurrencyTransfer && !isPositiveAmount(receivedAmount)
  const descriptionInvalid = !description.trim()
  const sourceInvalid = !sourceAccountId
  const destinationInvalid =
    type === 'transfer' && (!destinationAccountId || destinationAccountId === sourceAccountId)
  const hasNoAccounts = !accountsLoading && !accountsError && sourceAccounts.length === 0
  const suggestion =
    suggestionsReady && !suggestionsQuery.isError ? suggestionsQuery.data : undefined
  const suggestedAccount =
    !sourceAccountId &&
    !sourceTouched &&
    suggestion &&
    isActionableConfidence(suggestion.top_account_confidence)
      ? sourceAccounts.find((account) => account.id === suggestion.top_account?.id)
      : undefined
  const suggestedCategory =
    !categoryId &&
    !categoryTouched &&
    suggestion &&
    isActionableConfidence(suggestion.top_category_confidence)
      ? categoryRows.find((category) => category.id === suggestion.top_category?.id)
      : undefined
  const suggestedTag =
    !formTag && !tagTouched && suggestion && isActionableConfidence(suggestion.tag_confidence)
      ? (suggestion.suggested_tags
          .map((tag) => longBusinessTagLabel(tag.trim()))
          .find((tag) => tagOptions.includes(tag)) ?? '')
      : ''

  function selectType(nextType: TransactionType) {
    setType(nextType)
    setSourceAccountId('')
    setDestinationAccountId('')
    setReceivedAmount('')
    setReceivedAmountTouched(false)
    setCategoryId('')
    setSubmitError(null)
    setCurrency('HKD')
    setCurrencyTouched(false)
    setSourceTouched(false)
    setCategoryTouched(false)
    setTagTouched(false)
    if (nextType === 'transfer') setFormTag('')
  }

  function selectSourceAccount(nextAccountId: string) {
    setSourceTouched(true)
    const account = sourceAccounts.find((item) => item.id === nextAccountId)
    setSourceAccountId(nextAccountId)
    if (destinationAccountId === nextAccountId) setDestinationAccountId('')
    setReceivedAmount('')
    setReceivedAmountTouched(false)
    setSubmitError(null)
    if (account?.currency_code && (type === 'transfer' || !currencyTouched)) {
      setCurrency(account.currency_code.toUpperCase())
    }
  }

  function selectDestinationAccount(nextAccountId: string) {
    setDestinationAccountId(nextAccountId)
    setReceivedAmount('')
    setReceivedAmountTouched(false)
    setSubmitError(null)
  }

  function swapTransferAccounts() {
    if (!selectedSourceAccount || !selectedDestinationAccount || !canSwapTransferAccounts) return
    const previousAmount = amount
    setSourceTouched(true)
    setSourceAccountId(selectedDestinationAccount.id)
    setDestinationAccountId(selectedSourceAccount.id)
    setCurrency(selectedDestinationAccount.currency_code.toUpperCase())
    if (isCrossCurrencyTransfer) {
      setAmount(receivedAmount)
      setReceivedAmount(previousAmount)
    } else {
      setReceivedAmount('')
    }
    setSubmitError(null)
  }

  function validationMessage(): string | null {
    if (amountInvalid) return 'Enter an amount greater than zero.'
    if (descriptionInvalid) return 'Add a transaction description.'
    if (!date) return 'Choose a transaction date.'
    if (sourceInvalid) return 'Choose an account.'
    if (destinationInvalid) return 'Choose a different destination account.'
    if (receivedAmountInvalid) {
      return `Enter the amount received in ${destinationCurrency}.`
    }
    return null
  }

  // biome-ignore lint/complexity/noExcessiveCognitiveComplexity: submit maps the validated conditional draft into one API request.
  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSubmitAttempted(true)
    setSubmitError(null)

    const invalidMessage = validationMessage()
    if (invalidMessage) {
      setSubmitError(invalidMessage)
      if (amountInvalid) amountRef.current?.focus()
      return
    }
    if (submittingRef.current) return

    submittingRef.current = true
    onSubmittingChange?.(true)
    try {
      const numericAmount = Number(amount)
      const numericReceivedAmount = Number(receivedAmount)
      const request = {
        type,
        amount: numericAmount,
        currency: type === 'transfer' ? sourceCurrency : currency,
        ...(isCrossCurrencyTransfer
          ? {
              original_amount: numericAmount,
              original_currency: sourceCurrency,
              settled_amount: numericReceivedAmount,
              settled_currency: destinationCurrency,
            }
          : {}),
        description: description.trim(),
        date,
        source_account_id: sourceAccountId,
        ...(type === 'transfer'
          ? { destination_account_id: destinationAccountId }
          : transaction
            ? { destination_account_id: null }
            : {}),
        category_id: type === 'transfer' ? null : categoryId || null,
        tags: transaction
          ? mergeFormTagsForUpdate(transaction.tags, type !== 'transfer' ? formTag : '', tagOptions)
          : type !== 'transfer' && formTag
            ? [formTag]
            : [],
      }

      const initialAmount = transaction ? editableTransactionAmount(transaction) : numericAmount
      const initialCurrency = transaction ? editableTransactionCurrency(transaction) : currency
      const originalMoneyChanged =
        transaction != null &&
        (Math.abs(numericAmount - initialAmount) > 0.000001 || currency !== initialCurrency)
      const settlementCurrency = (
        type === 'transfer'
          ? selectedDestinationAccount?.currency_code
          : selectedSourceAccount?.currency_code
      )?.toUpperCase()
      const isForeignOriginalCurrency = Boolean(
        settlementCurrency && currency !== settlementCurrency
      )
      const editMoneyPatch =
        transaction && originalMoneyChanged
          ? {
              entry_kind:
                sourceLinkedEntryKind(transaction) ?? (isForeignOriginalCurrency ? null : type),
              original_amount: numericAmount,
              original_currency: currency,
              settled_amount: null,
              settled_currency: null,
              executed_fx_rate: null,
              fx_fee_amount: null,
              fx_fee_currency: null,
              fx_rate_source: null,
            }
          : {}
      const editOnlyPatch = transaction
        ? {
            ...editMoneyPatch,
            ...(isCrossCurrencyTransfer
              ? {
                  original_amount: numericAmount,
                  original_currency: sourceCurrency,
                  settled_amount: numericReceivedAmount,
                  settled_currency: destinationCurrency,
                }
              : {}),
            exclude_from_ei: transaction.exclude_from_ei ?? false,
          }
        : {}
      const result = transaction
        ? await updateTransaction.mutateAsync({ id: transaction.id, ...request, ...editOnlyPatch })
        : await createTransaction.mutateAsync(request)

      if (!result.success) {
        setSubmitError(
          result.message ||
            (transaction
              ? 'The transaction could not be updated.'
              : 'The transaction could not be added.')
        )
        return
      }

      toast.success(transaction ? 'Transaction updated' : 'Transaction added', {
        description: description.trim(),
      })
      onCreated()
    } catch (error) {
      setSubmitError(
        error instanceof Error
          ? error.message
          : transaction
            ? 'The transaction could not be updated.'
            : 'The transaction could not be added.'
      )
    } finally {
      submittingRef.current = false
      onSubmittingChange?.(false)
    }
  }

  const chipRow: ReactNode = (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-3" aria-label="Transaction details">
      <TypePicker value={type} onValueChange={selectType} disabled={transactionPending} />
      {type !== 'transfer' ? (
        <AccountPicker
          label="Account"
          value={sourceAccountId}
          accounts={sourceAccounts}
          onValueChange={selectSourceAccount}
          loading={accountsLoading}
          disabled={transactionPending}
        />
      ) : null}
      {type !== 'transfer' ? (
        <CategoryPicker
          value={categoryId}
          categories={categoryRows}
          onValueChange={(value) => {
            setCategoryTouched(true)
            setCategoryId(value)
            setSubmitError(null)
          }}
          disabled={transactionPending}
        />
      ) : null}
      <DatePickerChip
        value={date}
        onValueChange={(value) => {
          setDate(value)
          setSubmitError(null)
        }}
        disabled={transactionPending}
      />
      {type !== 'transfer' ? (
        <TagPicker
          value={formTag}
          options={tagOptions}
          onValueChange={(value) => {
            setTagTouched(true)
            setFormTag(value)
          }}
          disabled={transactionPending}
        />
      ) : null}
    </div>
  )

  return (
    <form
      onSubmit={(event) => void handleSubmit(event)}
      noValidate
      className="flex min-h-0 flex-1 flex-col text-[16px] font-normal tracking-[-0.01em] [font-family:var(--font-family-sans)]"
      data-testid={isEdit ? 'transaction-edit-form' : 'transaction-create-form'}
      data-mode={isEdit ? 'edit' : 'create'}
      data-transaction-type={type}
    >
      <header className="flex h-14 shrink-0 items-center justify-between px-5">
        <div className="flex min-w-0 items-center gap-1.5 text-[13px] text-zinc-500">
          <span className="inline-flex h-[26px] items-center gap-1.5 rounded-full border-0 bg-white px-2.5 shadow-[0_0_0_1px_rgba(0,0,0,0.055),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_rgba(0,0,0,0.025)]">
            <HugeiconsIcon icon={InvoiceIcon} size={14} strokeWidth={1.7} aria-hidden />
            Transactions
          </span>
          <HugeiconsIcon
            icon={ArrowRight01Icon}
            size={12}
            strokeWidth={1.8}
            className="shrink-0 text-zinc-300"
            aria-hidden
          />
          <DialogTitle className="truncate text-[13px] font-medium leading-none tracking-normal text-zinc-800">
            {isEdit ? 'Edit transaction' : 'New transaction'}
          </DialogTitle>
          <DialogDescription className="sr-only">
            {isEdit
              ? 'Update this expense, income entry, or transfer.'
              : 'Add an expense, income entry, or transfer to the ledger.'}
          </DialogDescription>
        </div>
        <button
          type="button"
          onClick={onCancel}
          aria-label={isEdit ? 'Close edit transaction' : 'Close new transaction'}
          disabled={transactionPending}
          className="flex size-8 shrink-0 items-center justify-center rounded-lg text-zinc-400 transition-[color,background-color,transform] duration-150 hover:bg-zinc-100 hover:text-zinc-800 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
        </button>
      </header>

      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-5 pb-3 sm:pb-4">
        <div className="flex min-h-0 flex-1 flex-col pt-3">
          {type === 'transfer' ? (
            <TransferMoneyPanel
              amount={amount}
              amountInputRef={amountRef}
              amountInvalid={submitAttempted && amountInvalid}
              receivedAmount={receivedAmount}
              receivedAmountInvalid={submitAttempted && receivedAmountInvalid}
              sourceCurrency={sourceCurrency}
              destinationCurrency={destinationCurrency}
              destinationAccount={selectedDestinationAccount}
              sourceAccounts={sourceAccounts}
              destinationAccounts={destinationAccounts}
              sourceAccountId={sourceAccountId}
              destinationAccountId={destinationAccountId}
              accountsLoading={accountsLoading}
              disabled={transactionPending}
              crossCurrency={isCrossCurrencyTransfer}
              marketExchangeRate={marketExchangeRate}
              fxRatesLoading={fxRatesLoading}
              canSwap={canSwapTransferAccounts}
              onAmountChange={(value) => {
                updateDecimalInput(value, setAmount)
                setSubmitError(null)
              }}
              onReceivedAmountChange={(value) => {
                updateDecimalInput(value, setReceivedAmount)
                setReceivedAmountTouched(true)
                setSubmitError(null)
              }}
              onSourceAccountChange={selectSourceAccount}
              onDestinationAccountChange={selectDestinationAccount}
              onSwap={swapTransferAccounts}
            />
          ) : (
            <CurrencyAmountInput
              id="new-transaction"
              currency={currency}
              currencyOptions={currencyOptions}
              userCurrencyCodes={userCurrencyCodes}
              amount={amount}
              amountInputRef={amountRef}
              amountAriaInvalid={submitAttempted && amountInvalid}
              amountInputClassName="font-normal tracking-[-0.01em] [font-family:var(--font-family-sans)]"
              currencyLabelClassName="font-normal tracking-[-0.01em] [font-family:var(--font-family-sans)]"
              onCurrencyChange={(value) => {
                setCurrency(value)
                setCurrencyTouched(true)
                setSubmitError(null)
              }}
              onAmountChange={(value) => {
                updateDecimalInput(value, setAmount)
                setSubmitError(null)
              }}
              disabled={transactionPending}
              required
              className={cn(
                'h-[4.5rem] rounded-[20px] border-zinc-100 shadow-[0_20px_55px_-38px_rgba(24,24,27,0.5)]',
                submitAttempted && amountInvalid && 'border-red-300 focus-within:border-red-300'
              )}
            />
          )}
          <textarea
            aria-label="Description"
            aria-invalid={submitAttempted && descriptionInvalid}
            value={description}
            onChange={(event) => {
              setDescription(event.target.value)
              setSubmitError(null)
            }}
            placeholder="What is this transaction for?"
            maxLength={500}
            disabled={transactionPending}
            className={cn(
              'min-h-24 w-full flex-1 resize-none border-0 bg-transparent p-0 text-[15px] font-normal leading-[1.5] tracking-[-0.01em] text-zinc-900 outline-none [font-family:var(--font-family-sans)] placeholder:text-zinc-300 disabled:opacity-50',
              type === 'transfer' ? 'mt-4' : 'mt-6'
            )}
          />
        </div>

        <div className="shrink-0 pt-4">
          <div className="mb-3 flex min-h-[26px] flex-wrap items-center gap-2 text-[12px]">
            <span
              data-testid="vestry-intelligence-logo"
              data-matching={suggestionsMatching ? 'true' : 'false'}
              className="inline-flex size-[14px] shrink-0 items-center justify-center overflow-visible text-zinc-400"
              aria-hidden
            >
              {suggestionsMatching ? (
                <VestryThinkingLogo
                  className="size-[20px] max-w-none shrink-0 text-zinc-300"
                  ariaLabel="Quick suggestions matching"
                />
              ) : (
                <VestryLogo
                  variant="muted"
                  className="size-full"
                  imageClassName="origin-center -translate-x-[3%] scale-[1.42]"
                />
              )}
            </span>
            {suggestionsMatching ? (
              <Shimmer
                as="span"
                duration={1.8}
                spread={1.6}
                textSwapOnChange={false}
                className="text-[13px] font-normal"
              >
                Quick suggestions
              </Shimmer>
            ) : (
              <span className="text-[13px] font-normal text-zinc-500">Quick suggestions</span>
            )}
            {suggestedAccount ? (
              <SuggestionCandidate
                label={`Use suggested account: ${suggestedAccount.name}`}
                onSelect={() => selectSourceAccount(suggestedAccount.id)}
                disabled={transactionPending}
              >
                <AccountCardPill
                  accountName={suggestedAccount.name}
                  cardLast4={suggestedAccount.card_last4}
                  network={suggestedAccount.card_network}
                  variant="account"
                  size="sm"
                  className="max-w-[15rem] border-0 bg-transparent p-0"
                  textClassName="max-w-[9rem]"
                />
              </SuggestionCandidate>
            ) : null}
            {suggestedCategory ? (
              <SuggestionCandidate
                label={`Use suggested category: ${suggestedCategory.full_path || suggestedCategory.name}`}
                onSelect={() => {
                  setCategoryTouched(true)
                  setCategoryId(suggestedCategory.id)
                  setSubmitError(null)
                }}
                disabled={transactionPending}
              >
                <HugeiconsIcon icon={Layers02Icon} size={14} strokeWidth={1.7} aria-hidden />
                <span className="truncate">
                  {suggestedCategory.full_path || suggestedCategory.name}
                </span>
              </SuggestionCandidate>
            ) : null}
            {suggestedTag ? (
              <SuggestionCandidate
                label={`Use suggested ledger tag: ${suggestedTag}`}
                onSelect={() => {
                  setTagTouched(true)
                  setFormTag(suggestedTag)
                }}
                disabled={transactionPending}
              >
                <HugeiconsIcon icon={Tag01Icon} size={14} strokeWidth={1.7} aria-hidden />
                <span className="truncate">{suggestedTag}</span>
              </SuggestionCandidate>
            ) : null}
          </div>
          {chipRow}
          {accountsError ? (
            <div className="mt-3 flex items-center gap-2 text-[12px] text-red-600" role="alert">
              <span>Accounts could not be loaded.</span>
              <button
                type="button"
                onClick={() => void accountsQuery.refetch()}
                className="font-medium underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-300"
              >
                Retry
              </button>
            </div>
          ) : hasNoAccounts ? (
            <output className="mt-3 block text-[12px] text-zinc-500">
              Add an account before creating a transaction.
            </output>
          ) : null}
        </div>
      </div>

      <footer className="flex min-h-16 shrink-0 flex-wrap items-center justify-end gap-3 bg-white px-5 py-3">
        {submitError ? (
          <p role="alert" className="mr-auto min-w-0 truncate text-[12px] text-red-600">
            {submitError}
          </p>
        ) : null}
        <Button
          type="submit"
          size="sm"
          className="h-8 shrink-0 px-3.5"
          disabled={transactionPending || accountsLoading || accountsError || hasNoAccounts}
          aria-busy={transactionPending}
        >
          {transactionPending ? (
            <>
              <Spinner data-icon="inline-start" />
              {isEdit ? 'Saving…' : 'Adding…'}
            </>
          ) : isEdit ? (
            'Save changes'
          ) : (
            'Add transaction'
          )}
        </Button>
      </footer>
    </form>
  )
}
