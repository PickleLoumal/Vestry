import { AccountAssignmentPicker } from '@/components/accounts/AccountAssignmentPicker'
import { AccountCardPill, formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { AccountIdentityMenuContent } from '@/components/accounts/AccountIdentityPicker'
import { AccountNetworkMark } from '@/components/accounts/AccountNetworkMark'
import {
  VESTRY_ACCOUNT_PILL_ICON_SIZE,
  vestryAccountLogoPaintedHeight,
} from '@/components/accounts/VestryAccountPill'
import { Shimmer } from '@/components/ai-elements/shimmer'
import { CurrencyAmountInput } from '@/components/common/CurrencyAmountInput'
import { CurrencyFlag } from '@/components/common/CurrencyFlag'
import {
  ArrowDownLeft01Icon,
  ArrowLeftRightIcon,
  ArrowRight01Icon,
  ArrowUpRight01Icon,
} from '@/components/common/sharpArrowIcons'
import { convertMoneyAmount } from '@/components/subscriptions/currency'
import { CategoryPicker } from '@/components/transactions/CategoryPicker'
import { Button } from '@/components/ui/Button'
import { Calendar } from '@/components/ui/calendar'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogTitle,
} from '@/components/ui/dialog'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Spinner } from '@/components/ui/spinner'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import type { CategoryRecord } from '@/features/categories/types'
import {
  dateFromLocalDateKey,
  formatCalendarDateKey,
  getLocalDateKey,
} from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { cn } from '@/lib/utils'
import type { MarketQuote } from '@/shared/api/generated/model'
import {
  ledgerBusinessTagCoveredByOptions,
  longBusinessTagLabel,
  shortBusinessTagLabel,
} from '@/shared/businessTags'
import currencyCodes from '@/shared/currency-codes.json'
import {
  Alert02Icon,
  BulbChargingIcon,
  Calendar03Icon,
  Cancel01Icon,
  HashtagIcon,
  Layers01Icon,
  Tick02Icon,
  TransactionIcon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { AnimatePresence, LayoutGroup, motion, useReducedMotion } from 'framer-motion'
import type {
  ButtonHTMLAttributes,
  ComponentProps,
  FormEvent,
  ReactElement,
  ReactNode,
} from 'react'
import {
  cloneElement,
  forwardRef,
  isValidElement,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'

import {
  useAccountsForType,
  useBookkeepingSuggestions,
  useCreateTransaction,
  useUpdateTransaction,
} from './api'
import type {
  AccountOption,
  TransactionCreateRequest,
  TransactionCreateResponse,
  TransactionResponse,
  TransactionType,
} from './types'
import {
  BUSINESS_TAG_FALLBACK,
  mergeFormTagsForUpdate,
  resolveBusinessTagOptions,
  resolveFormTagFromTags,
  useTransactionBusinessTags,
} from './useTransactionBusinessTags'

const CURRENCIES = currencyCodes as string[]
type HugeiconDefinition = ComponentProps<typeof HugeiconsIcon>['icon']

/** Matches Chat empty-state suggestion pill layout timing. */
const CHIP_LAYOUT_EASE = [0.23, 1, 0.32, 1] as const
const CHIP_LAYOUT_TRANSITION = {
  layout: { duration: 0.2, ease: CHIP_LAYOUT_EASE },
  opacity: { duration: 0.15, ease: CHIP_LAYOUT_EASE },
  scale: { duration: 0.15, ease: CHIP_LAYOUT_EASE },
} as const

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

function mergeAccountOptions(accounts: AccountOption[], additional: AccountOption[]) {
  const merged = new Map(accounts.map((account) => [account.id, account]))
  for (const account of additional) merged.set(account.id, account)
  return Array.from(merged.values())
}

function editableTransactionAmount(transaction: TransactionResponse): number {
  return transaction.original_amount ?? transaction.amount
}

function editableTransactionCurrency(
  transaction: TransactionResponse,
  reportingCurrency: string | null
): string {
  return (
    transaction.original_currency ||
    transaction.currency ||
    reportingCurrency ||
    ''
  ).toUpperCase()
}

const SOURCE_LINKED_ENTRY_KINDS = new Set([
  'subscription_charge',
  'installment_charge',
  'installment_adjustment',
])

export function sourceLinkedEntryKind(transaction: TransactionResponse): string | null {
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

function formatDateChipLabel(value: string, timeZone: string): string {
  const todayKey = getLocalDateKey(new Date(), timeZone)
  if (value === todayKey) return 'Today'
  const [year, month, day] = value.split('-').map(Number)
  if (!year || !month || !day) return 'Date'
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    year: year === Number(todayKey.slice(0, 4)) ? undefined : 'numeric',
  }).format(new Date(year, month - 1, day))
}

function parseLocalDateKey(value: string): Date | undefined {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return undefined
  const date = dateFromLocalDateKey(value)
  return formatCalendarDateKey(date) === value ? date : undefined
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

function getRelativeLocalDateKey(dayOffset: number, timeZone: string): string {
  const today = dateFromLocalDateKey(getLocalDateKey(new Date(), timeZone))
  today.setDate(today.getDate() + dayOffset)
  return formatCalendarDateKey(today)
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
        "relative inline-flex h-[26px] items-center gap-1.5 rounded-full border-0 bg-white px-2.5 text-[12px] text-zinc-500 shadow-[0_0_0_1px_rgba(0,0,0,0.055),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_rgba(0,0,0,0.025)] after:absolute after:-inset-y-[7px] after:inset-x-0 after:content-['']",
        'transition-[color,background-color,box-shadow,transform,max-width] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] hover:bg-zinc-50/70 hover:text-zinc-900 hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.08),0_2px_4px_rgba(0,0,0,0.04)] active:scale-[0.96] motion-reduce:transition-none',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 focus-visible:ring-offset-1',
        // Closed: share the row (chat shuffle pill). Open/editing: expand to full label.
        open
          ? 'min-w-max max-w-none shrink-0 bg-zinc-50/80 text-zinc-900 shadow-[0_0_0_1px_rgba(0,0,0,0.1),0_2px_5px_rgba(0,0,0,0.05)]'
          : 'min-w-0 max-w-[min(10.5rem,100%)]',
        disabled && 'cursor-not-allowed opacity-50',
        className
      )}
    >
      {children ?? (
        <>
          <HugeiconsIcon icon={icon} size={14} strokeWidth={1.7} className="shrink-0" aria-hidden />
          <span
            className={cn(
              value && 'font-medium text-zinc-800',
              open ? 'whitespace-nowrap' : 'min-w-0 truncate'
            )}
          >
            {value || label}
          </span>
        </>
      )}
    </button>
  )
)
AttributeChip.displayName = 'AttributeChip'

function DetailsChipSlot({
  shrink = false,
  withPresence = false,
  className,
  children,
  prefersReducedMotion,
}: {
  shrink?: boolean
  /** Enter/exit scale+fade — use for chips that mount/unmount with type changes. */
  withPresence?: boolean
  className?: string
  children: ReactNode
  prefersReducedMotion: boolean | null
}) {
  return (
    <motion.div
      // Position-only: size morph on open (max-width expand) looked like a stretch.
      // Width easing stays on AttributeChip CSS; layout only slides siblings.
      layout={prefersReducedMotion ? false : 'position'}
      initial={withPresence && !prefersReducedMotion ? { opacity: 0, scale: 0.96 } : false}
      animate={{ opacity: 1, scale: 1 }}
      exit={withPresence && !prefersReducedMotion ? { opacity: 0, scale: 0.96 } : undefined}
      transition={{
        ...CHIP_LAYOUT_TRANSITION,
        layout: {
          duration: prefersReducedMotion ? 0 : CHIP_LAYOUT_TRANSITION.layout.duration,
          ease: CHIP_LAYOUT_EASE,
        },
      }}
      className={cn(
        // Radix PopoverTrigger sets data-state=open on the chip — lift the width cap while editing.
        shrink
          ? 'min-w-0 max-w-[10.5rem] shrink has-[[data-state=open]]:max-w-none has-[[data-state=open]]:shrink-0'
          : 'shrink-0',
        className
      )}
    >
      {children}
    </motion.div>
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

function TitleSuggestionPill({
  title,
  disabled,
  onAccept,
  onDismiss,
}: {
  title: string
  disabled?: boolean
  onAccept: () => void
  onDismiss: () => void
}) {
  return (
    <span
      data-testid="transaction-title-suggestion"
      className="inline-flex h-[26px] min-w-0 max-w-[16rem] items-center gap-1 rounded-full border border-dashed border-zinc-300 bg-white pl-2.5 pr-1 text-[12px] font-medium text-zinc-700"
    >
      <span className="min-w-0 truncate">{title}</span>
      <span className="ml-0.5 flex shrink-0 items-center">
        <button
          type="button"
          aria-label={`Use suggested title: ${title}`}
          title={`Use suggested title: ${title}`}
          disabled={disabled}
          onClick={onAccept}
          className="grid size-5 place-items-center rounded-full text-zinc-400 transition-[background-color,color,transform] hover:bg-zinc-100 hover:text-zinc-900 active:scale-[0.94] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 disabled:pointer-events-none disabled:opacity-40"
        >
          <HugeiconsIcon icon={Tick02Icon} size={12} strokeWidth={2} aria-hidden />
        </button>
        <button
          type="button"
          aria-label="Dismiss suggested title"
          title="Dismiss suggested title"
          disabled={disabled}
          onClick={onDismiss}
          className="grid size-5 place-items-center rounded-full text-zinc-400 transition-[background-color,color,transform] hover:bg-zinc-100 hover:text-zinc-900 active:scale-[0.94] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 disabled:pointer-events-none disabled:opacity-40"
        >
          <HugeiconsIcon icon={Cancel01Icon} size={11} strokeWidth={2} aria-hidden />
        </button>
      </span>
    </span>
  )
}

export type TransactionActionPickerOption<T extends string> = {
  value: T
  label: string
  description: string
  icon: HugeiconDefinition
}

export function TransactionActionPicker<T extends string>({
  label,
  menuAriaLabel,
  value,
  options,
  onValueChange,
  disabled,
}: {
  label: string
  menuAriaLabel?: string
  value: T
  options: TransactionActionPickerOption<T>[]
  onValueChange: (value: T) => void
  disabled?: boolean
}) {
  const [open, setOpen] = useState(false)
  const selected = options.find((option) => option.value === value) ?? options[0]

  if (!selected) return null

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <AttributeChip
          icon={selected.icon}
          label={label}
          value={selected.label}
          open={open}
          disabled={disabled}
        />
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align="start"
        side="bottom"
        sideOffset={8}
        aria-label={menuAriaLabel ?? `Choose ${label.toLowerCase()}`}
        className="z-[60] w-[220px] overflow-hidden pt-1 pb-1"
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMoveCapture={(event) => event.stopPropagation()}
      >
        {options.map((option) => (
          <VestrySelectionMenuOption
            key={option.value}
            icon={
              <HugeiconsIcon
                icon={option.icon}
                size={15}
                strokeWidth={1.7}
                className="text-zinc-500"
                aria-hidden
              />
            }
            label={option.label}
            selected={option.value === value}
            onSelect={() => {
              onValueChange(option.value)
              setOpen(false)
            }}
          />
        ))}
      </VestrySelectionMenuContent>
    </Popover>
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
  const options = (Object.keys(TYPE_META) as TransactionType[]).map((type) => ({
    value: type,
    ...TYPE_META[type],
  }))

  return (
    <TransactionActionPicker
      label="Type"
      menuAriaLabel="Choose transaction type"
      value={value}
      options={options}
      onValueChange={onValueChange}
      disabled={disabled}
    />
  )
}

export function AccountPicker({
  label,
  value,
  accounts,
  onValueChange,
  disabledAccountId,
  disabled,
  loading,
  placeholder = label,
  readOnly = false,
}: {
  label: string
  value: string
  accounts: AccountOption[]
  onValueChange: (value: string) => void
  disabledAccountId?: string
  disabled?: boolean
  loading?: boolean
  placeholder?: string
  readOnly?: boolean
}) {
  const [open, setOpen] = useState(false)
  const selected = accounts.find((account) => account.id === value)

  return (
    <Popover
      open={readOnly ? false : open}
      onOpenChange={(nextOpen) => {
        if (!readOnly) setOpen(nextOpen)
      }}
    >
      <PopoverTrigger asChild>
        <AccountPickerTrigger
          account={selected ?? null}
          label={label}
          placeholder={loading ? 'Loading accounts…' : placeholder}
          open={open}
          disabled={disabled || loading || readOnly}
          className={readOnly ? 'pointer-events-none cursor-default opacity-100' : undefined}
        />
      </PopoverTrigger>
      <AccountIdentityMenuContent
        open={open}
        value={value}
        accounts={accounts}
        disabledAccountId={disabledAccountId}
        className="z-[60]"
        listTestId="account-picker-list"
        onSelect={(account) => {
          onValueChange(account.id)
          setOpen(false)
        }}
      />
    </Popover>
  )
}

type AccountPickerTriggerProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'children'> & {
  account: AccountOption | null
  label?: string
  placeholder?: string
  open?: boolean
}

const FOOTER_ACCOUNT_MARK_SCALE = 0.9

export const AccountPickerTrigger = forwardRef<HTMLButtonElement, AccountPickerTriggerProps>(
  (
    {
      account,
      label = 'Account',
      placeholder = 'Choose an account',
      open = false,
      disabled,
      className,
      ...buttonProps
    },
    ref
  ) => {
    const maskedLast4 = formatMaskedCardLast4(account?.card_last4)

    return (
      <AttributeChip
        ref={ref}
        icon={WalletCardsIcon}
        label={placeholder}
        value={account?.name}
        open={open}
        disabled={disabled}
        className={className}
        {...buttonProps}
        aria-label={`${label}: ${account?.name || `Choose ${label.toLowerCase()}`}`}
      >
        {account ? (
          <>
            <AccountNetworkMark
              account={account}
              iconSize={VESTRY_ACCOUNT_PILL_ICON_SIZE.inline * FOOTER_ACCOUNT_MARK_SCALE}
              paintedHeight={vestryAccountLogoPaintedHeight('inline') * FOOTER_ACCOUNT_MARK_SCALE}
            />
            <span
              className={cn(
                'text-left font-medium text-zinc-800',
                open ? 'whitespace-nowrap' : 'min-w-0 truncate'
              )}
            >
              {account.name}
            </span>
            {maskedLast4 ? (
              <span className="shrink-0 font-light tracking-[0.035em] text-zinc-400/75 tabular-nums">
                {maskedLast4}
              </span>
            ) : null}
          </>
        ) : null}
      </AttributeChip>
    )
  }
)
AccountPickerTrigger.displayName = 'AccountPickerTrigger'

function TransferAccountPicker({
  variant,
  label,
  value,
  accounts,
  onValueChange,
  disabledAccountId,
  disabled,
  loading,
  placeholder,
  readOnly = false,
}: {
  variant: 'transaction' | 'assignment'
  label: string
  value: string
  accounts: AccountOption[]
  onValueChange: (value: string) => void
  disabledAccountId?: string
  disabled?: boolean
  loading?: boolean
  placeholder: string
  readOnly?: boolean
}) {
  const selected = accounts.find((account) => account.id === value)

  if (variant === 'assignment') {
    return (
      <AccountAssignmentPicker
        label={selected?.name ?? placeholder}
        ariaLabel={`${label}: ${selected?.name || `Choose ${label.toLowerCase()}`}`}
        filled={Boolean(selected)}
        account={selected ?? null}
        accounts={loading ? null : accounts}
        disabledAccountId={disabledAccountId}
        disabled={disabled || loading || readOnly}
        onSelect={(option) => onValueChange(option.id)}
      />
    )
  }

  return (
    <AccountPicker
      label={label}
      value={value}
      accounts={accounts}
      onValueChange={onValueChange}
      disabledAccountId={disabledAccountId}
      disabled={disabled}
      loading={loading}
      placeholder={placeholder}
      readOnly={readOnly}
    />
  )
}

export function TransferMoneyPanel({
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
  amountReadOnly = false,
  receivedAmountReadOnly = false,
  sourceAccountLocked = false,
  destinationAccountLocked = false,
  accountPickerVariant = 'transaction',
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
  amountReadOnly?: boolean
  receivedAmountReadOnly?: boolean
  sourceAccountLocked?: boolean
  destinationAccountLocked?: boolean
  accountPickerVariant?: 'transaction' | 'assignment'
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
          <TransferAccountPicker
            variant={accountPickerVariant}
            label="From account"
            value={sourceAccountId}
            accounts={sourceAccounts}
            onValueChange={onSourceAccountChange}
            disabledAccountId={destinationAccountId || undefined}
            loading={accountsLoading}
            disabled={disabled}
            placeholder="Account"
            readOnly={sourceAccountLocked}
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
              readOnly={amountReadOnly}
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
          <TransferAccountPicker
            variant={accountPickerVariant}
            label="To account"
            value={destinationAccountId}
            accounts={destinationAccounts}
            onValueChange={onDestinationAccountChange}
            disabledAccountId={sourceAccountId || undefined}
            loading={accountsLoading}
            disabled={disabled || !sourceAccountId}
            placeholder="Account"
            readOnly={destinationAccountLocked}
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
              readOnly={receivedAmountReadOnly}
              className="min-w-0 flex-1 border-0 bg-transparent p-0 text-[30px] font-light leading-none tabular-nums tracking-[-0.045em] text-zinc-950 outline-none placeholder:text-zinc-300 read-only:text-zinc-400 disabled:text-zinc-400 [font-family:var(--font-family-sans)]"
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
  const [search, setSearch] = useState('')
  const displayValue = value ? shortBusinessTagLabel(value) : value
  const normalizedSearch = search.trim().toLowerCase()
  const tagChoices = useMemo(() => ['', ...options], [options])
  const filteredTags = useMemo(() => {
    if (!normalizedSearch) return tagChoices
    return tagChoices.filter((tag) => {
      const optionLabel = tag ? shortBusinessTagLabel(tag) : 'No tag'
      return `${tag} ${optionLabel}`.toLowerCase().includes(normalizedSearch)
    })
  }, [normalizedSearch, tagChoices])

  return (
    <Popover
      open={open}
      onOpenChange={(nextOpen) => {
        setOpen(nextOpen)
        if (!nextOpen) setSearch('')
      }}
    >
      <PopoverTrigger asChild>
        <AttributeChip
          icon={HashtagIcon}
          label="Ledger tag"
          value={displayValue}
          open={open}
          disabled={disabled}
        />
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align="start"
        side="bottom"
        sideOffset={8}
        className="z-[60] w-[200px] overflow-hidden pt-1 pb-1"
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMoveCapture={(event) => event.stopPropagation()}
      >
        <input
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search ledger tags…"
          aria-label="Search ledger tags"
          className="h-8 w-full shrink-0 border-0 bg-transparent px-0.5 text-[13px] tracking-[-0.01em] text-zinc-900 outline-none placeholder:text-zinc-400 focus-visible:outline-none"
        />
        <div className="mb-1 h-px shrink-0 bg-zinc-200/80" aria-hidden />
        {filteredTags.length === 0 ? (
          <p className="px-0.5 py-3 text-[12px] text-zinc-400">No tags found.</p>
        ) : (
          filteredTags.map((tag) => {
            const optionLabel = tag ? shortBusinessTagLabel(tag) : 'No tag'
            return (
              <VestrySelectionMenuOption
                key={tag || '__none__'}
                icon={
                  <span
                    className={cn(
                      'size-2 rounded-full',
                      tag ? 'bg-zinc-400' : 'border border-zinc-300'
                    )}
                    aria-hidden
                  />
                }
                label={optionLabel}
                selected={tag === value}
                onSelect={() => {
                  onValueChange(tag)
                  setOpen(false)
                }}
              />
            )
          })
        )}
      </VestrySelectionMenuContent>
    </Popover>
  )
}

export function DatePickerChip({
  value,
  onValueChange,
  disabled,
  trigger,
}: {
  value: string
  onValueChange: (value: string) => void
  disabled?: boolean
  /** Custom PopoverTrigger (asChild). Defaults to the add-transaction date chip. */
  trigger?: ReactElement
}) {
  const timezone = useProfileTimezone()
  const [open, setOpen] = useState(false)
  const [customOpen, setCustomOpen] = useState(false)
  const [draftInput, setDraftInput] = useState(value)
  const [calendarMonth, setCalendarMonth] = useState(getPreviousMonthStart)
  const parsedDraftDate = parseTransactionDateInput(draftInput)
  const draftIsInvalid = draftInput.trim().length > 0 && !parsedDraftDate
  const todayKey = getRelativeLocalDateKey(0, timezone)
  const dateShortcuts = [
    { label: 'Today', value: todayKey },
    { label: 'Yesterday', value: getRelativeLocalDateKey(-1, timezone) },
    { label: 'Tomorrow', value: getRelativeLocalDateKey(1, timezone) },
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
    onValueChange(formatCalendarDateKey(parsedDraftDate))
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

  const defaultTrigger = (
    <AttributeChip
      icon={Calendar03Icon}
      label="Date"
      value={formatDateChipLabel(value, timezone)}
      open={open}
      disabled={disabled}
    />
  )
  const triggerNode =
    trigger && isValidElement(trigger)
      ? cloneElement(trigger as ReactElement<{ disabled?: boolean }>, {
          disabled: disabled || Boolean((trigger.props as { disabled?: boolean }).disabled),
        })
      : defaultTrigger

  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>{triggerNode}</PopoverTrigger>
        <VestrySelectionMenuContent
          align="start"
          side="bottom"
          sideOffset={8}
          className="z-[60] w-[220px] overflow-hidden pt-1 pb-1"
          onWheelCapture={(event) => event.stopPropagation()}
          onTouchMoveCapture={(event) => event.stopPropagation()}
        >
          <VestrySelectionMenuOption
            icon={
              <HugeiconsIcon
                icon={Calendar03Icon}
                size={15}
                strokeWidth={1.8}
                className="text-zinc-800"
                aria-hidden
              />
            }
            label={<span className="font-medium text-zinc-900">Custom…</span>}
            selected={false}
            showCheck={false}
            onSelect={openCustomPicker}
          />
          {dateShortcuts.map((shortcut) => (
            <VestrySelectionMenuOption
              key={shortcut.label}
              icon={
                <HugeiconsIcon
                  icon={Calendar03Icon}
                  size={15}
                  strokeWidth={1.7}
                  className="text-zinc-500"
                  aria-hidden
                />
              }
              label={shortcut.label}
              value={formatDateMenuLabel(shortcut.value)}
              selected={shortcut.value === value}
              onSelect={() => selectShortcut(shortcut.value)}
            />
          ))}
        </VestrySelectionMenuContent>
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
                  if (nextDate) setDraftInput(formatCalendarDateKey(nextDate))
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
                className="rounded-full bg-zinc-900 px-4 text-white hover:bg-zinc-800"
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
  /** Preselect the type for a create draft; ignored when editing an existing row. */
  initialType?: TransactionType | null
  initialTag?: string | null
  initialSourceAccountId?: string | null
  initialDestinationAccountId?: string | null
  initialDescription?: string | null
  additionalAccounts?: AccountOption[]
  lockType?: boolean
  lockSourceAccount?: boolean
  lockDestinationAccount?: boolean
  fxRates?: MarketQuote[]
  fxRatesLoading?: boolean
  onCancel: () => void
  onCreated: () => void
  createRequest?: (request: TransactionCreateRequest) => Promise<TransactionCreateResponse>
  onSubmittingChange?: (isSubmitting: boolean) => void
  /**
   * `dialog` — modal chrome with close control (Transactions page).
   * `panel` — persistent sidebar (Account detail / CSV-style split); no in-panel close.
   */
  presentation?: 'dialog' | 'panel'
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: the form owns the conditional expense, income, transfer, and FX draft states.
export function AccountTransactionCreateForm({
  categories,
  transaction,
  initialCategoryId,
  initialType: requestedType,
  initialTag,
  initialSourceAccountId,
  initialDestinationAccountId,
  initialDescription,
  additionalAccounts = [],
  lockType = false,
  lockSourceAccount = false,
  lockDestinationAccount = false,
  fxRates,
  fxRatesLoading = false,
  onCancel,
  onCreated,
  createRequest,
  onSubmittingChange,
  presentation = 'dialog',
}: AccountTransactionCreateFormProps) {
  const timezone = useProfileTimezone()
  const { currency: reportingCurrency } = useReportingCurrency()
  const isPanel = presentation === 'panel'
  const isEdit = transaction != null
  const subscriptionAccountingLocked = Boolean(transaction?.subscription_id)
  const prefersReducedMotion = useReducedMotion()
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
    requestedType ??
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
    transaction
      ? editableTransactionCurrency(transaction, reportingCurrency)
      : reportingCurrency || ''
  )
  const [currencyTouched, setCurrencyTouched] = useState(isEdit)
  const [description, setDescription] = useState(
    () => transaction?.description ?? initialDescription ?? ''
  )
  const [date, setDate] = useState(() => transaction?.date ?? getLocalDateKey(new Date(), timezone))
  const [sourceAccountId, setSourceAccountId] = useState(
    () => transaction?.source_account_id ?? initialSourceAccountId ?? ''
  )
  const [destinationAccountId, setDestinationAccountId] = useState(
    () => transaction?.destination_account_id ?? initialDestinationAccountId ?? ''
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
  const [sourceTouched, setSourceTouched] = useState(isEdit || Boolean(initialSourceAccountId))
  const [categoryTouched, setCategoryTouched] = useState(initialCategoryIsValid)
  const [tagTouched, setTagTouched] = useState(Boolean(initialFormTag))
  const [titleSuggestionDismissedKey, setTitleSuggestionDismissedKey] = useState('')

  const suggestionAmount = isPositiveAmount(amount) ? Number(amount) : null
  const trimmedDescription = description.trim()
  const headerTitle = trimmedDescription || (isEdit ? 'Edit transaction' : 'New transaction')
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

  const sourceAccounts = useMemo(
    () => mergeAccountOptions(accountsData?.source_accounts ?? [], additionalAccounts),
    [accountsData?.source_accounts, additionalAccounts]
  )
  const destinationAccounts = useMemo(
    () => mergeAccountOptions(accountsData?.destination_accounts ?? [], additionalAccounts),
    [accountsData?.destination_accounts, additionalAccounts]
  )
  const selectedSourceAccount = sourceAccounts.find((account) => account.id === sourceAccountId)
  const selectedDestinationAccount = destinationAccounts.find(
    (account) => account.id === destinationAccountId
  )
  const categoryRows = useMemo(
    () => categories.filter((category) => categoryMatchesType(category, type)),
    [categories, type]
  )

  useEffect(() => {
    if (transaction || currencyTouched || !reportingCurrency) return
    setCurrency(reportingCurrency)
  }, [currencyTouched, reportingCurrency, transaction])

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
    !lockSourceAccount &&
      !lockDestinationAccount &&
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
  const formStatus = submitError
    ? {
        role: 'alert' as const,
        message: submitError,
        showRetry: false,
        showAccountsLink: false,
      }
    : accountsError
      ? {
          role: 'alert' as const,
          message: 'Accounts could not be loaded.',
          showRetry: true,
          showAccountsLink: false,
        }
      : hasNoAccounts
        ? {
            role: 'status' as const,
            message: 'Add an account before creating a transaction.',
            showRetry: false,
            showAccountsLink: true,
          }
        : null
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
  const rawSuggestedTitle = suggestion?.suggested_title?.trim() ?? ''
  const suggestedTitle =
    !isPanel &&
    suggestion &&
    titleSuggestionDismissedKey !== suggestionInputKey &&
    rawSuggestedTitle.length >= 2 &&
    rawSuggestedTitle.toLocaleLowerCase() !== trimmedDescription.toLocaleLowerCase() &&
    isActionableConfidence(suggestion.title_confidence ?? 'none')
      ? rawSuggestedTitle
      : ''

  function selectType(nextType: TransactionType) {
    setType(nextType)
    setSourceAccountId('')
    setDestinationAccountId('')
    setReceivedAmount('')
    setReceivedAmountTouched(false)
    setCategoryId('')
    setSubmitError(null)
    setCurrency(reportingCurrency || '')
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
      const initialCurrency = transaction
        ? editableTransactionCurrency(transaction, reportingCurrency)
        : currency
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
        ? await updateTransaction.mutateAsync(
            subscriptionAccountingLocked
              ? {
                  id: transaction.id,
                  description: request.description,
                  category_id: request.category_id,
                  tags: request.tags,
                  exclude_from_budget: transaction.exclude_from_budget ?? false,
                  exclude_from_ei: transaction.exclude_from_ei ?? false,
                }
              : { id: transaction.id, ...request, ...editOnlyPatch }
          )
        : createRequest
          ? await createRequest(request)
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
    <LayoutGroup id="transaction-details-chips">
      <div className="flex w-full flex-nowrap items-center gap-2" aria-label="Transaction details">
        <DetailsChipSlot prefersReducedMotion={prefersReducedMotion}>
          <TypePicker
            value={type}
            onValueChange={selectType}
            disabled={transactionPending || lockType || subscriptionAccountingLocked}
          />
        </DetailsChipSlot>
        <AnimatePresence initial={false} mode="popLayout">
          {type !== 'transfer' ? (
            <DetailsChipSlot
              key="account"
              shrink
              withPresence
              prefersReducedMotion={prefersReducedMotion}
            >
              <AccountPicker
                label="Account"
                value={sourceAccountId}
                accounts={sourceAccounts}
                onValueChange={selectSourceAccount}
                loading={accountsLoading}
                disabled={transactionPending || subscriptionAccountingLocked}
              />
            </DetailsChipSlot>
          ) : null}
          {type !== 'transfer' ? (
            <DetailsChipSlot
              key="category"
              shrink
              withPresence
              prefersReducedMotion={prefersReducedMotion}
            >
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
            </DetailsChipSlot>
          ) : null}
          <DetailsChipSlot key="date" prefersReducedMotion={prefersReducedMotion}>
            <DatePickerChip
              value={date}
              onValueChange={(value) => {
                setDate(value)
                setSubmitError(null)
              }}
              disabled={transactionPending || subscriptionAccountingLocked}
            />
          </DetailsChipSlot>
          {type !== 'transfer' ? (
            <DetailsChipSlot
              key="tag"
              shrink
              withPresence
              prefersReducedMotion={prefersReducedMotion}
            >
              <TagPicker
                value={formTag}
                options={tagOptions}
                onValueChange={(value) => {
                  setTagTouched(true)
                  setFormTag(value)
                }}
                disabled={transactionPending}
              />
            </DetailsChipSlot>
          ) : null}
        </AnimatePresence>
        <DetailsChipSlot className="ml-auto" prefersReducedMotion={prefersReducedMotion}>
          <Button
            type="submit"
            size="sm"
            className="h-7 shrink-0 rounded-full px-3 text-[12px]"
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
        </DetailsChipSlot>
      </div>
    </LayoutGroup>
  )

  const statusPill = formStatus ? (
    <output
      role={formStatus.role}
      data-testid="transaction-form-status"
      className={cn(
        'flex min-w-0 items-center gap-2 rounded-full bg-zinc-100/95 px-3.5 py-2.5 text-[12px] leading-snug text-zinc-600 shadow-[0_8px_24px_-18px_rgba(0,0,0,0.45)] backdrop-blur-[2px]',
        // Dialog: absolutely positioned against DialogContent (fixed), below the card.
        // Stays inside the Radix content subtree so the modal focus trap and
        // body pointer-events lock do not swallow clicks.
        isPanel ? 'mt-3 w-full' : 'absolute inset-x-0 top-full mt-3'
      )}
    >
      <HugeiconsIcon
        icon={Alert02Icon}
        size={14}
        strokeWidth={1.8}
        className="shrink-0 text-zinc-500"
        aria-hidden
      />
      <span className="min-w-0 flex-1 truncate">{formStatus.message}</span>
      {formStatus.showRetry ? (
        <button
          type="button"
          onClick={() => void accountsQuery.refetch()}
          className="shrink-0 font-medium text-zinc-800 underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35"
        >
          Retry
        </button>
      ) : null}
      {formStatus.showAccountsLink ? (
        <Link
          to="/accounts"
          aria-label="Go to accounts"
          onClick={onCancel}
          className="inline-flex size-6 shrink-0 items-center justify-center rounded-full text-zinc-500 transition-colors hover:bg-zinc-200/70 hover:text-zinc-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35"
        >
          <HugeiconsIcon icon={ArrowRight01Icon} size={14} strokeWidth={1.8} aria-hidden />
        </Link>
      ) : null}
    </output>
  ) : null

  return (
    <>
      <form
        onSubmit={(event) => void handleSubmit(event)}
        noValidate
        className={cn(
          'flex min-h-0 flex-1 flex-col text-[16px] font-normal tracking-[-0.01em] [font-family:var(--font-family-sans)]',
          // Dialog host is overflow-visible (so the status pill can sit below the
          // card); the form itself re-clips content to the card radius.
          !isPanel && 'overflow-hidden rounded-[18px]'
        )}
        data-testid={isEdit ? 'transaction-edit-form' : 'transaction-create-form'}
        data-mode={isEdit ? 'edit' : 'create'}
        data-transaction-type={type}
      >
        <header
          className={cn(
            'flex h-14 shrink-0 items-center px-5',
            isPanel ? 'justify-start border-b border-zinc-100' : 'justify-between'
          )}
        >
          <div className="flex min-w-0 items-center gap-1.5 text-[13px] text-zinc-500">
            {isPanel ? (
              <>
                <h2 className="truncate text-[15px] font-medium leading-none tracking-[-0.015em] text-zinc-900">
                  {headerTitle}
                </h2>
                <p className="sr-only">
                  {isEdit
                    ? 'Update this expense, income entry, or transfer.'
                    : 'Add an expense, income entry, or transfer to the ledger.'}
                </p>
              </>
            ) : (
              <>
                <span className="inline-flex h-[26px] items-center gap-1.5 rounded-full border-0 bg-white px-2.5 shadow-[0_0_0_1px_rgba(0,0,0,0.055),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_rgba(0,0,0,0.025)]">
                  <HugeiconsIcon icon={TransactionIcon} size={14} strokeWidth={1.7} aria-hidden />
                  Transactions
                </span>
                <HugeiconsIcon
                  icon={ArrowRight01Icon}
                  size={12}
                  strokeWidth={1.8}
                  className="shrink-0 text-zinc-300"
                  aria-hidden
                />
                {suggestedTitle ? (
                  <>
                    <DialogTitle className="sr-only">{headerTitle}</DialogTitle>
                    <TitleSuggestionPill
                      title={suggestedTitle}
                      disabled={transactionPending}
                      onAccept={() => {
                        setDescription(suggestedTitle)
                        setTitleSuggestionDismissedKey(suggestionInputKey)
                        setSubmitError(null)
                      }}
                      onDismiss={() => setTitleSuggestionDismissedKey(suggestionInputKey)}
                    />
                  </>
                ) : (
                  <DialogTitle className="truncate text-[13px] font-medium leading-none tracking-normal text-zinc-800">
                    {headerTitle}
                  </DialogTitle>
                )}
                <DialogDescription className="sr-only">
                  {isEdit
                    ? 'Update this expense, income entry, or transfer.'
                    : 'Add an expense, income entry, or transfer to the ledger.'}
                </DialogDescription>
              </>
            )}
          </div>
          {isPanel ? null : (
            <button
              type="button"
              onClick={onCancel}
              aria-label={isEdit ? 'Close edit transaction' : 'Close new transaction'}
              disabled={transactionPending}
              className="flex size-8 shrink-0 items-center justify-center rounded-full text-zinc-400 transition-[color,background-color,transform] duration-150 hover:bg-zinc-100 hover:text-zinc-800 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
            </button>
          )}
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
                disabled={transactionPending || subscriptionAccountingLocked}
                crossCurrency={isCrossCurrencyTransfer}
                marketExchangeRate={marketExchangeRate}
                fxRatesLoading={fxRatesLoading}
                canSwap={canSwapTransferAccounts}
                sourceAccountLocked={lockSourceAccount || subscriptionAccountingLocked}
                destinationAccountLocked={lockDestinationAccount || subscriptionAccountingLocked}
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
                currencyPickerPosition="end"
                amount={amount}
                amountInputRef={amountRef}
                amountAriaInvalid={submitAttempted && amountInvalid}
                amountInputClassName="text-[22px] font-light tracking-[-0.02em] [font-family:var(--font-family-sans)] sm:text-[24px]"
                currencyLabelClassName="text-[15px] font-light tracking-[-0.01em] [font-family:var(--font-family-sans)] sm:text-[16px]"
                onCurrencyChange={(value) => {
                  setCurrency(value)
                  setCurrencyTouched(true)
                  setSubmitError(null)
                }}
                onAmountChange={(value) => {
                  updateDecimalInput(value, setAmount)
                  setSubmitError(null)
                }}
                disabled={transactionPending || subscriptionAccountingLocked}
                required
                className={cn(
                  'h-14 shrink-0 rounded-full border-zinc-100 py-0 pl-4 pr-2 shadow-[0_12px_32px_-28px_rgba(24,24,27,0.45)]',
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
                'w-full min-h-16 flex-1 resize-none rounded-[16px] border-0 bg-gradient-to-b from-zinc-50/80 to-white px-3.5 py-3 text-[15px] font-normal leading-[1.5] tracking-[-0.01em] text-zinc-900 outline-none [font-family:var(--font-family-sans)] placeholder:text-zinc-400',
                'transition-[opacity] disabled:opacity-50',
                'focus:from-zinc-50/90 focus:to-white',
                submitAttempted &&
                  descriptionInvalid &&
                  'from-red-50/60 to-white focus:from-red-50/70 focus:to-white',
                type === 'transfer' ? 'mt-4' : 'mt-6'
              )}
            />
          </div>

          <div className="shrink-0 pt-4">
            <div className="mb-3 flex min-h-[26px] flex-wrap items-center gap-1.5 text-[12px]">
              <span
                data-testid="vestry-intelligence-logo"
                data-matching={suggestionsMatching ? 'true' : 'false'}
                className="relative inline-flex size-4 shrink-0 items-center justify-center overflow-visible text-zinc-400"
                aria-hidden
              >
                <HugeiconsIcon
                  icon={BulbChargingIcon}
                  size={16}
                  strokeWidth={1.7}
                  className="text-zinc-400"
                />
                {suggestionsMatching && !prefersReducedMotion ? (
                  <motion.span
                    data-testid="quick-suggestions-bulb-pulse"
                    className="pointer-events-none absolute inset-0 inline-flex items-center justify-center"
                    initial={{ opacity: 0 }}
                    animate={{ opacity: [0, 1, 0] }}
                    transition={{
                      duration: 1.15,
                      ease: 'easeInOut',
                      repeat: Number.POSITIVE_INFINITY,
                    }}
                  >
                    <HugeiconsIcon
                      icon={BulbChargingIcon}
                      size={16}
                      strokeWidth={1.7}
                      className="text-zinc-800 [&_path:first-child]:opacity-0"
                    />
                  </motion.span>
                ) : null}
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
              {suggestionsReady && suggestionsQuery.isError ? (
                <output className="inline-flex items-center gap-1 text-[12px] text-zinc-400">
                  Suggestions unavailable
                  <button
                    type="button"
                    className="rounded-full px-1.5 py-0.5 text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900"
                    onClick={() => void suggestionsQuery.refetch()}
                  >
                    Retry
                  </button>
                </output>
              ) : null}
              {suggestedAccount ? (
                <SuggestionCandidate
                  label={`Use suggested account: ${suggestedAccount.name}`}
                  onSelect={() => selectSourceAccount(suggestedAccount.id)}
                  disabled={transactionPending || subscriptionAccountingLocked}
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
                  <HugeiconsIcon icon={Layers01Icon} size={14} strokeWidth={1.7} aria-hidden />
                  <span className="truncate">
                    {suggestedCategory.full_path || suggestedCategory.name}
                  </span>
                </SuggestionCandidate>
              ) : null}
              {suggestedTag ? (
                <SuggestionCandidate
                  label={`Use suggested ledger tag: ${shortBusinessTagLabel(suggestedTag)}`}
                  onSelect={() => {
                    setTagTouched(true)
                    setFormTag(suggestedTag)
                  }}
                  disabled={transactionPending}
                >
                  <HugeiconsIcon icon={HashtagIcon} size={14} strokeWidth={1.7} aria-hidden />
                  <span className="truncate">{shortBusinessTagLabel(suggestedTag)}</span>
                </SuggestionCandidate>
              ) : null}
            </div>
            {chipRow}
          </div>
        </div>
      </form>
      {statusPill}
    </>
  )
}
