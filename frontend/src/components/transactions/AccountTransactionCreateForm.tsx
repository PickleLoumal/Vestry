import { VestryIcon } from '@/components/icons/VestryIcon'
import { toastIcons } from '@/components/ui/toast-icons'
import { formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { AccountIdentityMenuContent } from '@/components/accounts/AccountIdentityPicker'
import { Shimmer } from '@/components/ai-elements/shimmer'
import { AnimatedAmountInput } from '@/components/common/AnimatedAmountInput'
import { AttributeChip } from '@/components/common/AttributeChip'
import { ConfidenceMeter } from '@/components/common/ConfidenceMeter'
import { CurrencyAmountInput } from '@/components/common/CurrencyAmountInput'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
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
import { Popover, PopoverTrigger, usePopoverOpenState, type PopoverControlProps } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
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
  transactionRequiresBudgetTag,
} from '@/shared/businessTags'
import currencyCodes from '@/shared/currency-codes.json'
import {
  Alert02Icon,
  BulbChargingIcon,
  Cancel01Icon,
  HashtagIcon,
  Layers01Icon,
  Tick02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQueryClient } from '@tanstack/react-query'
import {
  AnimatePresence,
  LayoutGroup,
  motion,
  useAnimationControls,
  useReducedMotion,
} from 'framer-motion'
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
import { Link, useNavigate } from 'react-router'
import { toast } from 'sonner'
import { TRANSACTION_DESCRIPTION_CLASS, TransactionFormLayout } from './TransactionFormLayout'

import {
  invalidateLedgerDerivedQueries,
  undoCreatedTransaction,
  undoUpdatedTransaction,
  useTransactionAccounts,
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

function updateDecimalInput(value: string, update: (next: string) => void) {
  const normalized = value.replace(/[\uFF0E，]/g, '.')
  if (normalized === '' || /^\d*\.?\d*$/.test(normalized)) update(normalized)
}

// These labels describe calendar dates, so UTC construction/formatting avoids
// dependence on the device's timezone while sharing the ICU formatters.
const chipDateFormat = new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric' })
const chipDateYearFormat = new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric', year: 'numeric' })
const menuDateFormat = new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', weekday: 'short', month: 'short', day: 'numeric' })

function formatDateChipLabel(value: string, timeZone: string): string {
  const todayKey = getLocalDateKey(new Date(), timeZone)
  if (value === todayKey) return 'Today'
  const [year, month, day] = value.split('-').map(Number)
  if (!year || !month || !day) return 'Date'
  const formatter = year === Number(todayKey.slice(0, 4)) ? chipDateFormat : chipDateYearFormat
  return formatter.format(new Date(Date.UTC(year, month - 1, day)))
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
  return menuDateFormat.format(new Date(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate())))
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
        // Keep icon and text baselines from changing the slot's height.
        'flex items-center',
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

const ACCOUNT_MASK_CLASS = 'shrink-0 font-light tracking-[0.035em] text-subtle/75 tabular-nums'

const SUGGESTION_PILL_LAYOUT =
  'inline-flex h-[26px] max-w-[18rem] shrink-0 items-center gap-1.5 rounded-full border border-dashed border-border-strong bg-background px-2.5'

function SuggestionSkeleton({ label, width }: { label: string; width: string }) {
  return (
    <div aria-label={label} className={cn(SUGGESTION_PILL_LAYOUT, width)}>
      <Skeleton className="size-3.5 shrink-0 rounded-full" />
      <Skeleton className="h-2 flex-1 rounded-full" />
      <Skeleton className="h-2.5 w-3 shrink-0 rounded-sm" />
    </div>
  )
}

function SuggestionCandidate({
  confidence,
  label,
  onSelect,
  disabled,
  children,
}: {
  confidence?: string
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
      className={cn(
        SUGGESTION_PILL_LAYOUT,
        "relative text-[12px] font-normal text-secondary-text transition-[color,background-color,border-color,transform] duration-150 ease-out after:absolute after:-inset-y-[7px] after:inset-x-0 after:content-[''] hover:border-subtle hover:bg-surface-soft/70 hover:text-foreground active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-subtle/35 focus-visible:ring-offset-1 disabled:cursor-not-allowed disabled:opacity-50"
      )}
    >
      {children}
      <ConfidenceMeter
        level={confidence === 'high' || confidence === 'medium' ? confidence : 'low'}
        percent={0}
        showPercent={false}
        title={`${confidence ?? 'Unrated'} confidence`}
        aria-label={`${confidence ?? 'Unrated'} confidence`}
      />
    </button>
  )
}

function TitleSuggestionPill({
  confidence,
  title,
  disabled,
  onAccept,
  onDismiss,
}: {
  confidence?: string
  title: string
  disabled?: boolean
  onAccept: () => void
  onDismiss: () => void
}) {
  return (
    <span
      data-testid="transaction-title-suggestion"
      className="inline-flex h-[26px] min-w-0 max-w-[16rem] items-center gap-1 rounded-full border border-dashed border-border-strong bg-background pl-2.5 pr-1 text-[12px] font-medium text-strong"
    >
      <span className="min-w-0 truncate">{title}</span>
      <ConfidenceMeter
        level={confidence === 'high' || confidence === 'medium' ? confidence : 'low'}
        percent={0}
        showPercent={false}
        title={`${confidence ?? 'Unrated'} confidence`}
        aria-label={`${confidence ?? 'Unrated'} confidence`}
      />
      <span className="ml-0.5 flex shrink-0 items-center">
        <button
          type="button"
          aria-label={`Use suggested title: ${title}`}
          title={`Use suggested title: ${title}`}
          disabled={disabled}
          onClick={onAccept}
          className="grid size-5 place-items-center rounded-full text-subtle transition-[background-color,color,transform] hover:bg-muted hover:text-foreground active:scale-[0.94] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-subtle/35 disabled:pointer-events-none disabled:opacity-40"
        >
          <HugeiconsIcon icon={Tick02Icon} size={12} strokeWidth={2} aria-hidden />
        </button>
        <button
          type="button"
          aria-label="Dismiss suggested title"
          title="Dismiss suggested title"
          disabled={disabled}
          onClick={onDismiss}
          className="grid size-5 place-items-center rounded-full text-subtle transition-[background-color,color,transform] hover:bg-muted hover:text-foreground active:scale-[0.94] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-subtle/35 disabled:pointer-events-none disabled:opacity-40"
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
  previousValue,
  options,
  onValueChange,
  disabled,
  fullWidth = false,
  tone,
}: {
  label: string
  menuAriaLabel?: string
  value: T
  options: TransactionActionPickerOption<T>[]
  onValueChange: (value: T) => void
  disabled?: boolean
  previousValue?: string
  fullWidth?: boolean
  tone?: ComponentProps<typeof Button>['tone']
}) {
  const [open, setOpen] = useState(false)
  const selected = options.find((option) => option.value === value) ?? options[0]

  if (!selected) return null

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        {tone ? (
          <Button
            type="button"
            tone={tone}
            aria-label={`${label}: ${selected.label}`}
            disabled={disabled}
            className={cn(
              'transaction-action-button h-[26px] gap-1.5 rounded-full border-0 px-2.5 text-[12px] font-medium',
              open ? 'min-w-max max-w-none' : 'min-w-0 max-w-[min(10.5rem,100%)]',
              fullWidth && 'w-full'
            )}
          >
            <HugeiconsIcon
              icon={selected.icon}
              size={14}
              strokeWidth={1.7}
              className="size-3.5"
              aria-hidden
            />
            {previousValue ? (
              <del
                title={previousValue}
                className="min-w-0 truncate text-subtle decoration-disabled"
              >
                {previousValue}
              </del>
            ) : null}
            {selected.label}
          </Button>
        ) : (
          <AttributeChip
            icon={selected.icon}
            label={label}
            previousValue={previousValue}
            value={selected.label}
            className={fullWidth ? 'w-full min-w-0 max-w-none' : undefined}
            open={open}
            disabled={disabled}
          />
        )}
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align="start"
        side="bottom"
        sideOffset={8}
        aria-label={menuAriaLabel ?? `Choose ${label.toLowerCase()}`}
        className={cn(
          'z-[60] w-[220px] overflow-hidden pt-1 pb-1',
          fullWidth && 'w-[var(--radix-popover-trigger-width)]'
        )}
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMoveCapture={(event) => event.stopPropagation()}
      >
        {() => (
          <>
            {options.map((option) => (
              <VestrySelectionMenuOption
                key={option.value}
                icon={
                  <HugeiconsIcon
                    icon={option.icon}
                    size={15}
                    strokeWidth={1.7}
                    className="text-muted-foreground"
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
          </>
        )}
      </VestrySelectionMenuContent>
    </Popover>
  )
}

export function TypePicker({
  value,
  previousValue,
  onValueChange,
  disabled,
}: {
  value: TransactionType
  onValueChange: (value: TransactionType) => void
  disabled?: boolean
  previousValue?: string
}) {
  const options = (Object.keys(TYPE_META) as TransactionType[]).map((type) => ({
    value: type,
    ...TYPE_META[type],
  }))

  return (
    <TransactionActionPicker
      label="Type"
      menuAriaLabel="Choose transaction type"
      tone={value === 'income' ? 'green' : value === 'expense' ? 'red' : 'dark'}
      previousValue={previousValue}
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
  previousValue,
  accounts,
  onValueChange,
  disabledAccountId,
  disabled,
  loading,
  placeholder = label,
  readOnly = false,
  invalid = false,
  trigger,
  defaultOpen = false,
  open: controlledOpen,
  onOpenChange,
  motion,
  closeOnSelect = true,
}: {
  label: string
  value: string
  accounts: AccountOption[]
  onValueChange: (value: string) => void
  disabledAccountId?: string
  disabled?: boolean
  previousValue?: string
  loading?: boolean
  placeholder?: string
  readOnly?: boolean
  invalid?: boolean
  trigger?: ReactElement
  closeOnSelect?: boolean
} & PopoverControlProps) {
  const [open, setOpen] = usePopoverOpenState({ open: controlledOpen, defaultOpen, onOpenChange })
  const selected = accounts.find((account) => account.id === value)

  return (
    <Popover
      open={readOnly ? false : open}
      motion={motion}
      onOpenChange={(nextOpen) => {
        if (!readOnly) {
          setOpen(nextOpen)
        }
      }}
    >
      <PopoverTrigger asChild>
        {trigger ?? <AccountPickerTrigger
          previousValue={previousValue}
          account={selected ?? null}
          label={label}
          placeholder={loading ? 'Loading accounts…' : placeholder}
          open={open}
          aria-invalid={invalid}
          disabled={disabled || loading || readOnly}
          className={readOnly ? 'pointer-events-none cursor-default opacity-100' : undefined}
        />}
      </PopoverTrigger>
      <AccountIdentityMenuContent
        value={value}
        accounts={accounts}
        disabledAccountId={disabledAccountId}
        className="z-[60]"
        listTestId="account-picker-list"
        onSelect={(account) => {
          onValueChange(account.id)
          if (closeOnSelect) setOpen(false)
        }}
      />
    </Popover>
  )
}

type AccountPickerTriggerProps = Omit<
  ButtonHTMLAttributes<HTMLButtonElement>,
  'children' | 'value'
> & {
  account: AccountOption | null
  previousValue?: string
  label?: string
  placeholder?: string
  open?: boolean
}

function AccountPillIdentity({
  account,
  expanded = false,
  previousValue,
}: { account: AccountOption; expanded?: boolean; previousValue?: string }) {
  const maskedLast4 = formatMaskedCardLast4(account.card_last4)
  return (
    <>
      <AccountCardThumbnail account={account} width={20} />
      {previousValue ? (
        <del title={previousValue} className="min-w-0 truncate text-subtle decoration-disabled">
          {previousValue}
        </del>
      ) : null}
      <span
        className={cn(
          'text-left font-medium text-strong',
          expanded ? 'whitespace-nowrap' : 'min-w-0 truncate'
        )}
      >
        {account.name}
      </span>
      {maskedLast4 ? <span className={ACCOUNT_MASK_CLASS}>{maskedLast4}</span> : null}
    </>
  )
}

export const AccountPickerTrigger = forwardRef<HTMLButtonElement, AccountPickerTriggerProps>(
  (
    {
      account,
      previousValue,
      label = 'Account',
      placeholder = 'Choose an account',
      open = false,
      disabled,
      className,
      ...buttonProps
    },
    ref
  ) => {
    return (
      <AttributeChip
        ref={ref}
        icon="wallet_horizontal_unified_stroke"
        label={placeholder}
        value={account?.name}
        previousValue={previousValue}
        open={open}
        disabled={disabled}
        className={className}
        {...buttonProps}
        aria-label={`${label}: ${account?.name || `Choose ${label.toLowerCase()}`}`}
      >
        {account ? (
          <AccountPillIdentity account={account} expanded={open} previousValue={previousValue} />
        ) : null}
      </AttributeChip>
    )
  }
)
AccountPickerTrigger.displayName = 'AccountPickerTrigger'

function TransferMoneyPanel({
  amount,
  amountInputRef,
  amountInvalid,
  sourceInvalid,
  destinationInvalid,
  receivedAmount,
  receivedAmountInvalid,
  sourceCurrency,
  destinationCurrency,
  disabled,
  crossCurrency,
  marketExchangeRate,
  fxRatesLoading,
  onAmountChange,
  onReceivedAmountChange,
  sourceAccounts,
  destinationAccounts,
  sourceAccountId,
  destinationAccountId,
  accountsLoading,
  sourceAccountLocked,
  destinationAccountLocked,
  onSourceAccountChange,
  onDestinationAccountChange,
  onSwap,
  canSwap,
}: {
  amount: string
  amountInputRef: ComponentProps<'input'>['ref']
  amountInvalid: boolean
  sourceInvalid: boolean
  destinationInvalid: boolean
  receivedAmount: string
  receivedAmountInvalid: boolean
  sourceCurrency: string
  destinationCurrency: string
  disabled: boolean
  crossCurrency: boolean
  marketExchangeRate: number | null
  fxRatesLoading: boolean
  onAmountChange: (value: string) => void
  onReceivedAmountChange: (value: string) => void
  sourceAccounts: AccountOption[]
  destinationAccounts: AccountOption[]
  sourceAccountId: string
  destinationAccountId: string
  accountsLoading: boolean
  sourceAccountLocked: boolean
  destinationAccountLocked: boolean
  onSourceAccountChange: (value: string) => void
  onDestinationAccountChange: (value: string) => void
  onSwap: () => void
  canSwap: boolean
}) {
  const exchangeRateLabel = crossCurrency
    ? marketExchangeRate !== null
      ? `1 ${sourceCurrency} = ${new Intl.NumberFormat('en-US', {
          maximumFractionDigits: 4,
        }).format(marketExchangeRate)} ${destinationCurrency}`
      : fxRatesLoading
        ? 'Loading rate…'
        : 'Rate unavailable'
    : null
  const changeReceivedAmount = crossCurrency ? onReceivedAmountChange : onAmountChange

  return (
    <div data-testid="transfer-money-panel" className="bg-background">
      <section className="px-4 py-6">
        <AnimatedAmountInput
          field
          align="center"
          inputId="new-transaction-amount"
          sign="−"
          raw={amount}
          currency={sourceCurrency}
          inputRef={amountInputRef}
          ariaLabel="Amount"
          invalid={amountInvalid}
          onChange={onAmountChange}
          onClear={() => onAmountChange('')}
          disabled={disabled}
          required
          className="h-14 w-full"
        />
      </section>
      <div
        data-testid="transfer-money-divider"
        className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2 px-4"
      >
        <div className="flex min-w-0 items-center justify-end gap-1.5 text-[12px] font-normal text-muted-foreground">
          <AccountPicker
            invalid={sourceInvalid}
            label="From account"
            placeholder="Account"
            value={sourceAccountId}
            accounts={sourceAccounts}
            onValueChange={onSourceAccountChange}
            disabledAccountId={destinationAccountId || undefined}
            loading={accountsLoading}
            disabled={disabled}
            readOnly={sourceAccountLocked}
          />
        </div>
        <button
          type="button"
          aria-label="Swap source and destination accounts"
          title="Swap source and destination accounts"
          disabled={disabled || !canSwap}
          onClick={onSwap}
          className="relative inline-flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-full border-0 bg-muted px-2.5 text-[11px] font-normal tabular-nums text-muted-foreground transition-[color,background-color,transform] duration-150 after:absolute after:-inset-y-1.5 after:inset-x-0 after:content-[''] hover:bg-surface-pressed hover:text-foreground active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-subtle/35 disabled:cursor-default disabled:text-disabled disabled:opacity-100"
        >
          <HugeiconsIcon
            icon={ArrowLeftRightIcon}
            size={13}
            strokeWidth={1.5}
            className="text-subtle"
            aria-hidden
          />
          {exchangeRateLabel ? <span>{exchangeRateLabel}</span> : null}
        </button>
        <div className="flex min-w-0 items-center gap-1.5 text-[12px] font-normal text-muted-foreground">
          <AccountPicker
            invalid={destinationInvalid}
            label="To account"
            placeholder="Account"
            value={destinationAccountId}
            accounts={destinationAccounts}
            onValueChange={onDestinationAccountChange}
            disabledAccountId={sourceAccountId || undefined}
            loading={accountsLoading}
            disabled={disabled || !sourceAccountId}
            readOnly={destinationAccountLocked}
          />
        </div>
      </div>
      <section className="px-4 py-6">
        <AnimatedAmountInput
          field
          align="center"
          inputId="new-transaction-received-amount"
          sign="+"
          raw={crossCurrency ? receivedAmount : amount}
          currency={destinationCurrency || '—'}
          ariaLabel="Received amount"
          invalid={receivedAmountInvalid}
          onChange={changeReceivedAmount}
          onClear={() => changeReceivedAmount('')}
          disabled={disabled || !destinationAccountId}
          className="h-14 w-full"
        />
      </section>
    </div>
  )
}

export function TagPicker({
  value,
  previousValue,
  options,
  onValueChange,
  disabled,
  invalid = false,
  trigger,
  defaultOpen = false,
  open: controlledOpen,
  onOpenChange,
  motion,
  closeOnSelect = true,
}: {
  value: string
  options: string[]
  onValueChange: (value: string) => void
  disabled?: boolean
  previousValue?: string
  invalid?: boolean
  trigger?: ReactElement
  closeOnSelect?: boolean
} & PopoverControlProps) {
  const [open, setOpen] = usePopoverOpenState({ open: controlledOpen, defaultOpen, onOpenChange })
  const [search, setSearch] = useState('')
  const displayValue = value ? shortBusinessTagLabel(value) : value
  const normalizedSearch = search.trim().toLowerCase()
  const tagChoices = options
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
      motion={motion}
      onOpenChange={(nextOpen) => {
        setOpen(nextOpen)
        if (!nextOpen && !motion) setSearch('')
      }}
    >
      <PopoverTrigger asChild>
        {trigger ?? <AttributeChip
          icon="ui_tag"
          label="Ledger tag"
          previousValue={previousValue}
          value={displayValue}
          open={open}
          aria-invalid={invalid}
          disabled={disabled}
        />}
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align="start"
        side="bottom"
        sideOffset={8}
        className="z-[60] w-[200px] overflow-hidden pt-1 pb-1"
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMoveCapture={(event) => event.stopPropagation()}
      >
        {() => (
          <>
            <input
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search ledger tags…"
              aria-label="Search ledger tags"
              className="h-8 w-full shrink-0 border-0 bg-transparent px-0.5 text-[13px] tracking-[-0.01em] text-foreground outline-none placeholder:text-subtle focus-visible:outline-none"
            />
            <div className="mb-1 h-px shrink-0 bg-surface-pressed/80" aria-hidden />
            {filteredTags.length === 0 ? (
              <p className="px-0.5 py-3 text-[12px] text-subtle">No tags found.</p>
            ) : (
              filteredTags.map((tag) => {
                const optionLabel = tag ? shortBusinessTagLabel(tag) : 'No tag'
                return (
                  <VestrySelectionMenuOption
                    key={tag || '__none__'}
                    icon={
                      <VestryIcon name="ui_tag" size={18} />
                    }
                    label={optionLabel}
                    selected={tag === value}
                    onSelect={() => {
                      onValueChange(tag)
                      if (closeOnSelect) setOpen(false)
                    }}
                  />
                )
              })
            )}
          </>
        )}
      </VestrySelectionMenuContent>
    </Popover>
  )
}

export function DatePickerChip({
  value,
  previousValue,
  onValueChange,
  disabled,
  trigger,
}: {
  value: string
  onValueChange: (value: string) => void
  disabled?: boolean
  previousValue?: string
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
    { label: 'Today', value: todayKey, icon: 'calendar' as const },
    { label: 'Yesterday', value: getRelativeLocalDateKey(-1, timezone), icon: 'ui_calendar_move_left' as const },
    { label: 'Tomorrow', value: getRelativeLocalDateKey(1, timezone), icon: 'ui_calendar_move' as const },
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
      icon="calendar"
      label="Date"
      previousValue={previousValue}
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
          {() => (
            <>
              <VestrySelectionMenuOption
                icon={
                  <VestryIcon name="calendar" size={18} />
                }
                label={<span className="font-medium text-foreground">Custom…</span>}
                selected={false}
                showCheck={false}
                onSelect={openCustomPicker}
              />
              {dateShortcuts.map((shortcut) => (
                <VestrySelectionMenuOption
                  key={shortcut.label}
                  icon={
                    <VestryIcon name={shortcut.icon} size={18} />
                  }
                  label={shortcut.label}
                  value={formatDateMenuLabel(shortcut.value)}
                  selected={shortcut.value === value}
                  onSelect={() => selectShortcut(shortcut.value)}
                />
              ))}
            </>
          )}
        </VestrySelectionMenuContent>
      </Popover>

      <Dialog open={customOpen} onOpenChange={setCustomOpen}>
        <DialogContent
          className="max-h-[calc(100vh-2rem)] max-w-[56rem] gap-0 overflow-y-auto rounded-[22px] p-0 tracking-[-0.01em] [font-family:var(--font-family-sans)]"
          overlayClassName="bg-zinc-950/30 backdrop-blur-[1px]"
        >
          <div className="flex items-center justify-between border-b border-border-soft px-6 py-5">
            <DialogTitle className="text-[18px] font-medium tracking-[-0.02em] text-foreground">
              Set transaction date
            </DialogTitle>
            <DialogClose asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label="Close custom date picker"
                className="rounded-full text-muted-foreground hover:bg-muted hover:text-foreground"
              >
                <HugeiconsIcon icon={Cancel01Icon} size={18} strokeWidth={1.7} aria-hidden />
              </Button>
            </DialogClose>
          </div>

          <div className="px-6 pb-6 pt-5 sm:px-8 sm:pb-7">
            <DialogDescription className="text-[14px] text-muted-foreground">
              <span className="font-medium text-strong">Transaction date</span>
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
                'mt-4 h-11 w-full rounded-xl border bg-background px-3 text-[13px] tabular-nums text-strong outline-none focus-visible:ring-2',
                draftIsInvalid
                  ? 'border-red-edge focus-visible:ring-red-edge/35'
                  : 'border-border focus-visible:ring-subtle/35'
              )}
            />
            <p
              id="custom-transaction-date-hint"
              className={cn('mt-2 text-[11px]', draftIsInvalid ? 'text-red-ink' : 'text-subtle')}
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
                  caption_label: 'select-none text-[15px] font-medium text-strong',
                  table: 'w-full border-collapse',
                  weekday: 'flex-1 select-none text-[12px] font-normal text-subtle',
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
                className="rounded-full bg-inverse px-4 text-inverse-foreground hover:bg-inverse"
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
  const navigate = useNavigate()
  const queryClient = useQueryClient()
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
  const initialCategory = categories.find((category) => category.id === startingCategoryId)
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
  const submitShake = useAnimationControls()
  function reportSubmitError(message: string) {
    setSubmitError(message)
    if (!prefersReducedMotion) {
      submitShake.stop()
      submitShake.set({ x: 0 })
      void submitShake.start({
        x: [0, -5, 5, -4, 4, -2, 2, 0],
        transition: { duration: 0.36, ease: 'easeInOut' },
      })
    }
  }

  const [submitAttempted, setSubmitAttempted] = useState(false)
  const submittingRef = useRef(false)
  const amountRef = useRef<HTMLInputElement>(null)
  const [categoryTouched, setCategoryTouched] = useState(initialCategoryIsValid)
  const [tagTouched, setTagTouched] = useState(Boolean(initialFormTag))
  const [titleSuggestionDismissedKey, setTitleSuggestionDismissedKey] = useState('')
  const [requestedSuggestionInputKey, setRequestedSuggestionInputKey] = useState('')

  const suggestionAmount = isPositiveAmount(amount) ? Number(amount) : null
  const trimmedDescription = description.trim()
  const headerTitle = trimmedDescription || (isEdit ? 'Edit transaction' : 'New transaction')
  const suggestionInputKey =
    type !== 'transfer' && trimmedDescription.length > 0
      ? JSON.stringify([type, suggestionAmount, trimmedDescription])
      : ''
  const suggestionsReady =
    suggestionInputKey !== '' && suggestionInputKey === requestedSuggestionInputKey

  const accountsQuery = useTransactionAccounts()
  const suggestionsQuery = useBookkeepingSuggestions({
    query: trimmedDescription,
    amount: suggestionAmount,
    type,
    enabled: false,
  })
  const suggestionsMatching = suggestionsReady && suggestionsQuery.isFetching
  const requestSuggestions = () => {
    if (!suggestionInputKey || suggestionsQuery.isFetching) return
    setRequestedSuggestionInputKey(suggestionInputKey)
    setTitleSuggestionDismissedKey('')
    void suggestionsQuery.refetch({ cancelRefetch: false })
  }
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
      (category) => category.id === transaction.category_id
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
  const sourceInvalid = !selectedSourceAccount
  const categoryInvalid =
    type !== 'transfer' && !categoryRows.some((category) => category.id === categoryId)
  const tagInvalid = transactionRequiresBudgetTag(type) && !formTag.trim()
  const destinationInvalid =
    type === 'transfer' && (!selectedDestinationAccount || destinationAccountId === sourceAccountId)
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
  const suggestion = suggestionsReady ? suggestionsQuery.data : undefined
  const rankedAccount = suggestion?.top_accounts[0]
  const rankedCategory = suggestion?.top_categories[0]
  const suggestedAccount =
    rankedAccount && rankedAccount.id !== sourceAccountId
      ? sourceAccounts.find((account) => account.id === rankedAccount.id)
      : undefined
  const suggestedCategory =
    rankedCategory && rankedCategory.id !== categoryId
      ? categoryRows.find((category) => category.id === rankedCategory.id)
      : undefined
  const suggestedTag = suggestion
    ? (suggestion.suggested_tags
        .map((tag) => longBusinessTagLabel(tag.trim()))
        .find((tag) => tagOptions.includes(tag) && tag !== formTag) ?? '')
    : ''
  const rawSuggestedTitle = suggestion?.suggested_title?.trim() ?? ''
  const suggestedTitle =
    !isPanel &&
    suggestion &&
    titleSuggestionDismissedKey !== suggestionInputKey &&
    rawSuggestedTitle.length > 0 &&
    rawSuggestedTitle.toLocaleLowerCase() !== trimmedDescription.toLocaleLowerCase()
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
    setCategoryTouched(false)
    setTagTouched(false)
    if (nextType === 'transfer') setFormTag('')
  }

  function selectSourceAccount(nextAccountId: string) {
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
    if (categoryInvalid) return 'Choose a category.'
    if (tagInvalid) return 'Choose a ledger tag.'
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
      reportSubmitError(invalidMessage)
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
      const updateRequest = transaction
        ? subscriptionAccountingLocked
          ? {
              id: transaction.id,
              description: request.description,
              category_id: request.category_id,
              tags: request.tags,
              exclude_from_budget: transaction.exclude_from_budget ?? false,
              exclude_from_ei: transaction.exclude_from_ei ?? false,
            }
          : { id: transaction.id, ...request, ...editOnlyPatch }
        : null
      const result = updateRequest
        ? await updateTransaction.mutateAsync(updateRequest)
        : createRequest
          ? await createRequest(request)
          : await createTransaction.mutateAsync(request)

      if (!result.success) {
        reportSubmitError(
          result.message ||
            (transaction
              ? 'The transaction could not be updated.'
              : 'The transaction could not be added.')
        )
        return
      }

      const created = !transaction ? result.transaction : null
      const createdId = created?.id
      const createdRevision = created?.journal_entry_id
      const updatedId = transaction && result.transaction?.id
      const updatedRevision = transaction && result.transaction?.journal_entry_id
      const beforeUpdate = transaction
        ? {
            ...transaction,
            amount: initialAmount,
            currency: initialCurrency,
          }
        : null
      const updateFields =
        updateRequest && beforeUpdate
          ? Object.keys(updateRequest).filter(
              (field) =>
                field !== 'id' &&
                field in beforeUpdate &&
                JSON.stringify(updateRequest[field as keyof typeof updateRequest]) !==
                  JSON.stringify(beforeUpdate[field as keyof typeof beforeUpdate])
            )
          : []
      const canUndoUpdate = Boolean(
        updatedId &&
          updatedRevision &&
          updateRequest &&
          beforeUpdate &&
          updateFields.length > 0 &&
          Object.keys(updateRequest).every((field) => field === 'id' || field in beforeUpdate)
      )
      const viewId = result.transaction?.id ?? transaction?.id
      const undo =
        createdId && createdRevision
          ? () => undoCreatedTransaction(createdId, createdRevision)
          : canUndoUpdate && updatedId && updatedRevision && beforeUpdate
            ? () => undoUpdatedTransaction(updatedId, updatedRevision, beforeUpdate, updateFields)
            : null
      let undoing = false
      const toastId = toast.success(transaction ? 'Transaction updated' : 'Transaction added', {
        icon: transaction ? toastIcons.edit : toastIcons.addTransaction,
        description: description.trim(),
        action: (
          <Button
            size="xs"
            className={undo ? undefined : 'ml-auto'}
            onClick={() => {
              toast.dismiss(toastId)
              navigate(
                viewId
                  ? `/transactions?transaction_id=${encodeURIComponent(viewId)}`
                  : '/transactions'
              )
            }}
          >
            View
          </Button>
        ),
        cancel: undo ? (
          <Button
            size="xs"
            variant="outline"
            className="ml-auto"
            onClick={() => {
              if (undoing) return
              undoing = true
              void undo()
                .then(() => {
                  toast.dismiss(toastId)
                  void invalidateLedgerDerivedQueries(queryClient).catch(() => {
                    toast.warning('Undo succeeded; reload to refresh the ledger.')
                  })
                  toast.success(
                    transaction ? 'Transaction update undone' : 'Transaction addition undone',
                    { icon: toastIcons.undo }
                  )
                })
                .catch((error) => {
                  toast.dismiss(toastId)
                  toast.error('Could not undo', {
                    description: error instanceof Error ? error.message : 'Please try again.',
                  })
                })
            }}
          >
            Undo
          </Button>
        ) : undefined,
        duration: 5_000,
      })
      onCreated()
    } catch (error) {
      reportSubmitError(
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
        <AnimatePresence initial={false} mode="popLayout">
          {type !== 'transfer' ? (
            <DetailsChipSlot
              key="currency"
              withPresence
              prefersReducedMotion={prefersReducedMotion}
            >
              <CurrencyPicker
                id="new-transaction-currency"
                value={currency}
                currencyCodes={currencyOptions}
                userCurrencyCodes={userCurrencyCodes}
                variant="pill"
                disabled={transactionPending || subscriptionAccountingLocked}
                onValueChange={(value) => {
                  setCurrency(value)
                  setCurrencyTouched(true)
                  setSubmitError(null)
                }}
              />
            </DetailsChipSlot>
          ) : null}
          {type !== 'transfer' ? (
            <DetailsChipSlot
              key="account"
              shrink
              withPresence
              prefersReducedMotion={prefersReducedMotion}
            >
              <AccountPicker
                label="Account"
                invalid={submitAttempted && sourceInvalid}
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
                invalid={submitAttempted && categoryInvalid}
                allowClear={false}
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
                invalid={submitAttempted && tagInvalid}
                value={formTag}
                options={transactionRequiresBudgetTag(type) ? tagOptions : ['', ...tagOptions]}
                onValueChange={(value) => {
                  setTagTouched(true)
                  setFormTag(value)
                  setSubmitError(null)
                }}
                disabled={transactionPending}
              />
            </DetailsChipSlot>
          ) : null}
        </AnimatePresence>
        <DetailsChipSlot className="ml-auto" prefersReducedMotion={prefersReducedMotion}>
          <motion.div animate={submitShake} className="flex">
            <Button
              type="submit"
              size="sm"
              className="h-7 shrink-0 rounded-full px-3 text-[12px]"
              disabled={transactionPending || accountsLoading || accountsError || hasNoAccounts}
              aria-busy={transactionPending}
            >
              {transactionPending ? <Spinner data-icon="inline-start" aria-hidden /> : null}
              {isEdit ? 'Save changes' : 'Add transaction'}
            </Button>
          </motion.div>
        </DetailsChipSlot>
      </div>
    </LayoutGroup>
  )

  const statusPill = formStatus ? (
    <output
      role={formStatus.role}
      data-testid="transaction-form-status"
      className={cn(
        'flex min-w-0 items-center gap-2 rounded-full px-3.5 py-2.5 text-[12px] leading-snug text-secondary-text shadow-[0_8px_24px_-18px_rgba(0,0,0,calc(0.45*var(--shadow-strength)))] backdrop-blur-[2px]',
        // Dialog: absolutely positioned against DialogContent (fixed), below the card.
        // Stays inside the Radix content subtree so the modal focus trap and
        // body pointer-events lock do not swallow clicks.
        formStatus.role === 'alert'
          ? 'bg-gradient-to-r from-red-soft/95 via-red-soft/95 to-background/95'
          : 'bg-muted/95',
        isPanel ? 'mt-3 w-full' : 'absolute inset-x-0 top-full mt-3'
      )}
    >
      <HugeiconsIcon
        icon={Alert02Icon}
        size={14}
        strokeWidth={1.8}
        className={cn('shrink-0', formStatus.role === 'alert' ? 'text-red-ink' : 'text-muted-foreground')}
        aria-hidden
      />
      <span className="min-w-0 flex-1 truncate">{formStatus.message}</span>
      {formStatus.showRetry ? (
        <button
          type="button"
          onClick={() => void accountsQuery.refetch()}
          className="shrink-0 font-medium text-strong underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-subtle/35"
        >
          Retry
        </button>
      ) : null}
      {formStatus.showAccountsLink ? (
        <Link
          to="/accounts"
          aria-label="Go to accounts"
          onClick={onCancel}
          className="inline-flex size-6 shrink-0 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-surface-pressed/70 hover:text-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-subtle/35"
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
          'flex min-h-0 flex-1 flex-col',
          // Dialog host is overflow-visible (so the status pill can sit below the
          // card); the form itself re-clips content to the card radius.
          !isPanel && 'overflow-hidden rounded-[inherit] [corner-shape:inherit]'
        )}
        data-testid={isEdit ? 'transaction-edit-form' : 'transaction-create-form'}
        data-mode={isEdit ? 'edit' : 'create'}
        data-transaction-type={type}
      >
        <TransactionFormLayout
          panel={isPanel}
          header={
            <>
              <div className="flex min-w-0 items-center gap-1.5 text-[13px] text-muted-foreground">
                <TypePicker
                  value={type}
                  onValueChange={selectType}
                  disabled={transactionPending || lockType || subscriptionAccountingLocked}
                />
                {isPanel ? (
                  <>
                    <h2 className="truncate text-[15px] font-medium leading-normal tracking-[-0.015em] text-foreground">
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
                    <HugeiconsIcon
                      icon={ArrowRight01Icon}
                      size={12}
                      strokeWidth={1.8}
                      className="shrink-0 text-disabled"
                      aria-hidden
                    />
                    {suggestedTitle ? (
                      <>
                        <DialogTitle className="sr-only">{headerTitle}</DialogTitle>
                        <TitleSuggestionPill
                          title={suggestedTitle}
                          confidence={suggestion?.title_confidence}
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
                      <DialogTitle className="truncate text-[13px] font-medium leading-normal tracking-normal text-strong">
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
                  className="flex size-8 shrink-0 items-center justify-center rounded-full text-subtle transition-[color,background-color,transform] duration-150 hover:bg-muted hover:text-strong active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-subtle/35 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
                </button>
              )}
            </>
          }
          footer={
            <>
              <div className="mb-3 flex min-h-[26px] flex-wrap items-center gap-1.5 text-[12px]">
                <button
                  type="button"
                  onClick={requestSuggestions}
                  disabled={
                    !suggestionInputKey || suggestionsQuery.isFetching || transactionPending
                  }
                  aria-busy={suggestionsMatching}
                  className="inline-flex items-center gap-1.5 rounded-md text-muted-foreground hover:text-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <span
                    data-testid="vestry-intelligence-logo"
                    data-matching={suggestionsMatching ? 'true' : 'false'}
                    className="relative inline-flex size-4 shrink-0 items-center justify-center overflow-visible text-subtle"
                    aria-hidden
                  >
                    <HugeiconsIcon
                      icon={BulbChargingIcon}
                      size={16}
                      strokeWidth={1.7}
                      className="text-subtle"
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
                          className="text-strong [&_path:first-child]:opacity-0"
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
                    <span className="text-[13px] font-normal text-muted-foreground">Quick suggestions</span>
                  )}
                </button>
                {suggestionsReady && suggestionsQuery.isError ? (
                  <output className="inline-flex items-center gap-1 text-[12px] text-subtle">
                    Suggestions unavailable
                    <button
                      type="button"
                      className="rounded-full px-1.5 py-0.5 text-secondary-text hover:bg-muted hover:text-foreground"
                      onClick={requestSuggestions}
                    >
                      Retry
                    </button>
                  </output>
                ) : null}
                {suggestedAccount ? (
                  <SuggestionCandidate
                    confidence={suggestion?.top_account_confidence}
                    label={`Use suggested account: ${suggestedAccount.name}`}
                    onSelect={() => selectSourceAccount(suggestedAccount.id)}
                    disabled={transactionPending || subscriptionAccountingLocked}
                  >
                    <AccountPillIdentity account={suggestedAccount} />
                  </SuggestionCandidate>
                ) : null}
                {suggestionsMatching && !rankedAccount && !sourceAccountId ? (
                  <SuggestionSkeleton label="Matching account" width="w-[208px]" />
                ) : null}
                {suggestedCategory ? (
                  <SuggestionCandidate
                    confidence={suggestion?.top_category_confidence}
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
                {suggestionsMatching && !rankedCategory && !categoryId ? (
                  <SuggestionSkeleton label="Matching category" width="w-[104px]" />
                ) : null}
                {suggestedTag ? (
                  <SuggestionCandidate
                    confidence={suggestion?.tag_confidence}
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
                {suggestionsMatching && !suggestion?.suggested_tags?.length && !formTag ? (
                  <SuggestionSkeleton label="Matching ledger tag" width="w-[76px]" />
                ) : null}
              </div>
              {chipRow}
            </>
          }
        >
          {type === 'transfer' ? (
            <TransferMoneyPanel
              sourceInvalid={submitAttempted && sourceInvalid}
              destinationInvalid={submitAttempted && destinationInvalid}
              sourceAccounts={sourceAccounts}
              destinationAccounts={destinationAccounts}
              sourceAccountId={sourceAccountId}
              destinationAccountId={destinationAccountId}
              accountsLoading={accountsLoading}
              canSwap={canSwapTransferAccounts}
              sourceAccountLocked={lockSourceAccount || subscriptionAccountingLocked}
              destinationAccountLocked={lockDestinationAccount || subscriptionAccountingLocked}
              onSourceAccountChange={selectSourceAccount}
              onDestinationAccountChange={selectDestinationAccount}
              onSwap={swapTransferAccounts}
              amount={amount}
              amountInputRef={amountRef}
              amountInvalid={submitAttempted && amountInvalid}
              receivedAmount={receivedAmount}
              receivedAmountInvalid={submitAttempted && receivedAmountInvalid}
              sourceCurrency={sourceCurrency}
              destinationCurrency={destinationCurrency}
              disabled={transactionPending || subscriptionAccountingLocked}
              crossCurrency={isCrossCurrencyTransfer}
              marketExchangeRate={marketExchangeRate}
              fxRatesLoading={fxRatesLoading}
              onAmountChange={(value) => {
                updateDecimalInput(value, setAmount)
                setSubmitError(null)
              }}
              onReceivedAmountChange={(value) => {
                updateDecimalInput(value, setReceivedAmount)
                setReceivedAmountTouched(true)
                setSubmitError(null)
              }}
            />
          ) : (
            <CurrencyAmountInput
              id="new-transaction"
              sign={type === 'income' ? '+' : '−'}
              currency={currency}
              amount={amount}
              amountInputRef={amountRef}
              amountAriaInvalid={submitAttempted && amountInvalid}
              onAmountChange={(value) => {
                updateDecimalInput(value, setAmount)
                setSubmitError(null)
              }}
              disabled={transactionPending || subscriptionAccountingLocked}
              required
              className={cn(
                'shrink-0',
                submitAttempted && amountInvalid && 'border-red-edge focus-within:border-red-edge'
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
              TRANSACTION_DESCRIPTION_CLASS,
              'transition-[opacity] disabled:opacity-50',
              'focus:from-surface-soft/90 focus:to-background',
              submitAttempted &&
                descriptionInvalid &&
                'from-red-soft/60 to-background focus:from-red-soft/70 focus:to-background',
              type === 'transfer' ? 'mt-4' : 'mt-6'
            )}
          />
        </TransactionFormLayout>
      </form>
      {statusPill}
    </>
  )
}
