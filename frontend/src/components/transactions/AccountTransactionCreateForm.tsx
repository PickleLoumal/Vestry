import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { Shimmer } from '@/components/ai-elements/shimmer'
import { VestryLogo } from '@/components/brand/VestryLogo'
import { VestryThinkingLogo } from '@/components/brand/VestryThinkingLogo'
import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { CurrencyAmountInput } from '@/components/common/CurrencyAmountInput'
import { Button } from '@/components/ui/Button'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Spinner } from '@/components/ui/spinner'
import type { CategoryRecord } from '@/features/categories/types'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { cn, formatCurrency } from '@/lib/utils'
import currencyCodes from '@/shared/currency-codes.json'
import {
  ArrowDownLeft01Icon,
  ArrowLeftRightIcon,
  ArrowRight01Icon,
  ArrowUpRight01Icon,
  Calendar03Icon,
  Cancel01Icon,
  InvoiceIcon,
  Layers02Icon,
  Tag01Icon,
  Tick02Icon,
  Wallet01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ButtonHTMLAttributes, ComponentProps, FormEvent, ReactNode } from 'react'
import { forwardRef, useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'

import { useAccountsForType, useBookkeepingSuggestions, useCreateTransaction } from './api'
import type { AccountOption, TransactionType } from './types'
import {
  BUSINESS_TAG_FALLBACK,
  resolveBusinessTagOptions,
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
      <PopoverContent align="start" sideOffset={8} className={POPOVER_CLASS}>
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
                    <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-zinc-100 text-zinc-600">
                      <HugeiconsIcon icon={option.icon} size={15} strokeWidth={1.7} aria-hidden />
                    </span>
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
      </PopoverContent>
    </Popover>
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
}: {
  label: string
  value: string
  accounts: AccountOption[]
  onValueChange: (value: string) => void
  disabledAccountId?: string
  disabled?: boolean
  loading?: boolean
}) {
  const [open, setOpen] = useState(false)
  const selected = accounts.find((account) => account.id === value)

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <AttributeChip
          icon={Wallet01Icon}
          label={loading ? 'Loading accounts…' : label}
          value={selected?.name}
          open={open}
          disabled={disabled || loading}
        >
          {selected ? (
            <AccountCardPill
              accountName={selected.name}
              cardLast4={selected.card_last4}
              network={selected.card_network}
              variant="account"
              size="sm"
              className="max-w-[18rem] border-0 bg-transparent p-0"
              textClassName="max-w-[11rem]"
            />
          ) : null}
        </AttributeChip>
      </PopoverTrigger>
      <PopoverContent align="start" sideOffset={8} className={POPOVER_CLASS}>
        <Command>
          <CommandInput
            placeholder={`Search ${label.toLowerCase()}…`}
            className="h-11 text-[13px]"
          />
          <CommandList className="max-h-72 p-1.5">
            <CommandEmpty className="py-8 text-[12px] text-zinc-400">
              No accounts found.
            </CommandEmpty>
            <CommandGroup className="p-0">
              {accounts.map((account) => {
                const accountDisabled = account.id === disabledAccountId
                return (
                  <CommandItem
                    key={account.id}
                    value={`${account.name} ${account.currency_code} ${account.card_last4 ?? ''}`}
                    disabled={accountDisabled}
                    onSelect={() => {
                      onValueChange(account.id)
                      setOpen(false)
                    }}
                    className="min-h-11 rounded-xl px-3 py-2 data-[selected='true']:bg-zinc-50"
                  >
                    <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-zinc-100 text-zinc-500">
                      <HugeiconsIcon icon={Wallet01Icon} size={14} strokeWidth={1.7} aria-hidden />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13px] font-medium text-zinc-900">
                        {account.name}
                      </span>
                      <span className="block truncate text-[11px] text-zinc-400">
                        {accountDisabled
                          ? 'Already selected as source'
                          : formatCurrency(account.current_balance, account.currency_code, {
                              minimumFractionDigits: 2,
                              maximumFractionDigits: 2,
                            })}
                      </span>
                    </span>
                    <span className="shrink-0 text-[10px] font-medium text-zinc-400">
                      {account.currency_code}
                    </span>
                    {account.id === value ? (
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
              })}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}

type CategoryGroup = { id: string; label: string; items: CategoryRecord[] }

function buildCategoryGroups(categories: CategoryRecord[]): CategoryGroup[] {
  const categoryById = new Map(categories.map((category) => [category.id, category]))
  const groups = new Map<string, CategoryGroup>()

  for (const category of categories) {
    if (!category.is_leaf) continue
    const parent = category.parent_id ? categoryById.get(category.parent_id) : null
    const groupId = parent?.id ?? '__root__'
    const group = groups.get(groupId) ?? {
      id: groupId,
      label: parent?.full_path || parent?.name || 'Categories',
      items: [],
    }
    group.items.push(category)
    groups.set(groupId, group)
  }

  return Array.from(groups.values())
    .map((group) => ({
      ...group,
      items: group.items.sort((a, b) =>
        (a.full_path || a.name).localeCompare(b.full_path || b.name, 'zh-Hans')
      ),
    }))
    .sort((a, b) => a.label.localeCompare(b.label, 'zh-Hans'))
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
  const selected = categories.find((category) => category.is_leaf && category.id === value)
  const groups = useMemo(() => buildCategoryGroups(categories), [categories])

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <AttributeChip
          icon={Layers02Icon}
          label="Category"
          value={selected?.full_path || selected?.name}
          open={open}
          disabled={disabled}
        />
      </PopoverTrigger>
      <PopoverContent align="start" sideOffset={8} className={POPOVER_CLASS}>
        <Command>
          <CommandInput placeholder="Search categories…" className="h-11 text-[13px]" />
          <CommandList className="max-h-80 p-1.5">
            <CommandEmpty className="py-8 text-[12px] text-zinc-400">
              No leaf categories found.
            </CommandEmpty>
            <CommandGroup className="p-0">
              <CommandItem
                value="No category"
                onSelect={() => {
                  onValueChange('')
                  setOpen(false)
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
            </CommandGroup>
            {groups.map((group) => (
              <CommandGroup
                key={group.id}
                heading={group.label}
                className="mt-1 p-0 [&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:pt-2.5 [&_[cmdk-group-heading]]:text-[10px] [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-zinc-400"
              >
                {group.items.map((category) => (
                  <CommandItem
                    key={category.id}
                    value={`${category.full_path || category.name} ${category.name}`}
                    onSelect={() => {
                      onValueChange(category.id)
                      setOpen(false)
                    }}
                    className="min-h-10 rounded-xl px-3 py-2 data-[selected='true']:bg-zinc-50"
                  >
                    <CategoryTreeMarker color={category.color || '#A1A1AA'} group={false} />
                    <span className="min-w-0 flex-1 truncate text-[13px] text-zinc-800">
                      {category.full_path || category.name}
                    </span>
                    {category.id === value ? (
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
            ))}
          </CommandList>
        </Command>
      </PopoverContent>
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
      <PopoverContent align="start" sideOffset={8} className={POPOVER_CLASS}>
        <Command>
          <CommandInput placeholder="Search ledger tags…" className="h-11 text-[13px]" />
          <CommandList className="max-h-72 p-1.5">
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
      </PopoverContent>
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

  return (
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
      <PopoverContent align="start" sideOffset={8} className={cn(POPOVER_CLASS, 'w-72 p-3')}>
        <label
          htmlFor="new-transaction-date"
          className="block text-[11px] font-medium text-zinc-500"
        >
          Transaction date
        </label>
        <input
          id="new-transaction-date"
          type="date"
          value={value}
          onChange={(event) => {
            onValueChange(event.target.value)
            setOpen(false)
          }}
          className="mt-2 h-9 w-full rounded-lg border border-zinc-200 bg-white px-2.5 text-[13px] tabular-nums text-zinc-800 outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35"
        />
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="mt-2 w-full justify-start font-normal text-zinc-500"
          onClick={() => {
            onValueChange(getLocalDateKey())
            setOpen(false)
          }}
        >
          Today
        </Button>
      </PopoverContent>
    </Popover>
  )
}

export interface AccountTransactionCreateFormProps {
  categories: CategoryRecord[]
  initialCategoryId?: string | null
  initialTag?: string | null
  onCancel: () => void
  onCreated: () => void
  onSubmittingChange?: (isSubmitting: boolean) => void
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: the form owns the conditional expense, income, transfer, and FX draft states.
export function AccountTransactionCreateForm({
  categories,
  initialCategoryId,
  initialTag,
  onCancel,
  onCreated,
  onSubmittingChange,
}: AccountTransactionCreateFormProps) {
  const initialCategory = categories.find(
    (category) => category.id === initialCategoryId && category.is_leaf
  )
  const initialType: TransactionType =
    initialCategory?.type === 'income' || initialCategory?.type === 'expense'
      ? initialCategory.type
      : 'expense'
  const initialCategoryIsValid =
    initialCategory != null && categoryMatchesType(initialCategory, initialType)

  const [type, setType] = useState<TransactionType>(initialType)
  const [amount, setAmount] = useState('')
  const [currency, setCurrency] = useState('HKD')
  const [currencyTouched, setCurrencyTouched] = useState(false)
  const [description, setDescription] = useState('')
  const [date, setDate] = useState(getLocalDateKey())
  const [sourceAccountId, setSourceAccountId] = useState('')
  const [destinationAccountId, setDestinationAccountId] = useState('')
  const [categoryId, setCategoryId] = useState(
    initialCategoryIsValid ? (initialCategoryId ?? '') : ''
  )
  const [formTag, setFormTag] = useState(normalizeInitialTag(initialTag))
  const [receivedAmount, setReceivedAmount] = useState('')
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [submitAttempted, setSubmitAttempted] = useState(false)
  const submittingRef = useRef(false)
  const amountRef = useRef<HTMLInputElement>(null)
  const [sourceTouched, setSourceTouched] = useState(false)
  const [categoryTouched, setCategoryTouched] = useState(initialCategoryIsValid)
  const [tagTouched, setTagTouched] = useState(Boolean(normalizeInitialTag(initialTag)))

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
      ? (suggestion.suggested_tags[0]?.trim() ?? '')
      : ''

  function selectType(nextType: TransactionType) {
    setType(nextType)
    setSourceAccountId('')
    setDestinationAccountId('')
    setReceivedAmount('')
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
    setSubmitError(null)
    if (account?.currency_code && (type === 'transfer' || !currencyTouched)) {
      setCurrency(account.currency_code.toUpperCase())
    }
  }

  function selectDestinationAccount(nextAccountId: string) {
    setDestinationAccountId(nextAccountId)
    setReceivedAmount('')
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
      const result = await createTransaction.mutateAsync({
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
        ...(type === 'transfer' ? { destination_account_id: destinationAccountId } : {}),
        category_id: type === 'transfer' ? null : categoryId || null,
        tags: type !== 'transfer' && formTag ? [formTag] : [],
      })

      if (!result.success) {
        setSubmitError(result.message || 'The transaction could not be added.')
        return
      }

      toast.success('Transaction added', {
        description: description.trim(),
      })
      onCreated()
    } catch (error) {
      setSubmitError(error instanceof Error ? error.message : 'The transaction could not be added.')
    } finally {
      submittingRef.current = false
      onSubmittingChange?.(false)
    }
  }

  const chipRow: ReactNode = (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-3" aria-label="Transaction details">
      <TypePicker value={type} onValueChange={selectType} disabled={createTransaction.isPending} />
      <AccountPicker
        label={type === 'transfer' ? 'From account' : 'Account'}
        value={sourceAccountId}
        accounts={sourceAccounts}
        onValueChange={selectSourceAccount}
        loading={accountsLoading}
        disabled={createTransaction.isPending}
      />
      {type === 'transfer' ? (
        <AccountPicker
          label="To account"
          value={destinationAccountId}
          accounts={destinationAccounts}
          onValueChange={selectDestinationAccount}
          disabledAccountId={sourceAccountId || undefined}
          loading={accountsLoading}
          disabled={createTransaction.isPending || !sourceAccountId}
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
          disabled={createTransaction.isPending}
        />
      ) : null}
      <DatePickerChip
        value={date}
        onValueChange={(value) => {
          setDate(value)
          setSubmitError(null)
        }}
        disabled={createTransaction.isPending}
      />
      {type !== 'transfer' ? (
        <TagPicker
          value={formTag}
          options={tagOptions}
          onValueChange={(value) => {
            setTagTouched(true)
            setFormTag(value)
          }}
          disabled={createTransaction.isPending}
        />
      ) : null}
    </div>
  )

  return (
    <form
      onSubmit={(event) => void handleSubmit(event)}
      noValidate
      className="flex min-h-0 flex-1 flex-col text-[16px] font-normal tracking-[-0.01em] [font-family:var(--font-family-sans)]"
      data-testid="transaction-create-form"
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
            New transaction
          </DialogTitle>
          <DialogDescription className="sr-only">
            Add an expense, income entry, or transfer to the ledger.
          </DialogDescription>
        </div>
        <button
          type="button"
          onClick={onCancel}
          aria-label="Close new transaction"
          disabled={createTransaction.isPending}
          className="flex size-8 shrink-0 items-center justify-center rounded-lg text-zinc-400 transition-[color,background-color,transform] duration-150 hover:bg-zinc-100 hover:text-zinc-800 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
        </button>
      </header>

      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-6 pb-3 sm:px-8 sm:pb-4">
        <div className="pt-3">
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
            currencyDisabled={type === 'transfer'}
            disabled={createTransaction.isPending}
            required
            className={cn(
              'h-[4.5rem] rounded-[20px] border-zinc-100 shadow-[0_20px_55px_-38px_rgba(24,24,27,0.5)]',
              submitAttempted && amountInvalid && 'border-red-300 focus-within:border-red-300'
            )}
          />
          <input
            aria-label="Description"
            aria-invalid={submitAttempted && descriptionInvalid}
            value={description}
            onChange={(event) => {
              setDescription(event.target.value)
              setSubmitError(null)
            }}
            placeholder="What is this transaction for?"
            maxLength={500}
            disabled={createTransaction.isPending}
            className="mt-6 w-full border-0 bg-transparent p-0 text-[15px] font-normal leading-[1.5] tracking-[-0.01em] text-zinc-900 outline-none [font-family:var(--font-family-sans)] placeholder:text-zinc-300 disabled:opacity-50"
          />

          {isCrossCurrencyTransfer ? (
            <div className="mt-5 border-t border-zinc-100 pt-4">
              <div className="flex items-end gap-3">
                <label
                  htmlFor="new-transaction-received-amount"
                  className="min-w-0 flex-1 text-[12px] text-zinc-500"
                >
                  Destination receives
                  <span className="mt-1 block truncate text-[11px] text-zinc-400">
                    Actual amount credited to {selectedDestinationAccount?.name}
                  </span>
                </label>
                <div
                  className={cn(
                    'flex items-baseline gap-1 border-b border-zinc-200 pb-1 focus-within:border-zinc-500',
                    submitAttempted && receivedAmountInvalid && 'border-red-400'
                  )}
                >
                  <input
                    id="new-transaction-received-amount"
                    aria-label="Received amount"
                    aria-invalid={submitAttempted && receivedAmountInvalid}
                    inputMode="decimal"
                    value={receivedAmount}
                    onChange={(event) => {
                      updateDecimalInput(event.target.value, setReceivedAmount)
                      setSubmitError(null)
                    }}
                    placeholder="0.00"
                    disabled={createTransaction.isPending}
                    className="w-28 border-0 bg-transparent p-0 text-right text-[20px] font-normal tabular-nums tracking-[-0.01em] text-zinc-900 outline-none [font-family:var(--font-family-sans)] placeholder:text-zinc-300"
                  />
                  <span className="text-[12px] font-medium text-zinc-400">
                    {destinationCurrency}
                  </span>
                </div>
              </div>
            </div>
          ) : null}
        </div>

        <div className="mt-auto pt-12">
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
                disabled={createTransaction.isPending}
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
                disabled={createTransaction.isPending}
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
                disabled={createTransaction.isPending}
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

      <footer className="flex min-h-16 shrink-0 flex-wrap items-center justify-end gap-3 bg-white px-5 py-3 sm:px-6">
        {submitError ? (
          <p role="alert" className="mr-auto min-w-0 truncate text-[12px] text-red-600">
            {submitError}
          </p>
        ) : null}
        <Button
          type="submit"
          size="sm"
          className="h-8 shrink-0 px-3.5"
          disabled={
            createTransaction.isPending || accountsLoading || accountsError || hasNoAccounts
          }
          aria-busy={createTransaction.isPending}
        >
          {createTransaction.isPending ? (
            <>
              <Spinner data-icon="inline-start" />
              Adding…
            </>
          ) : (
            'Add transaction'
          )}
        </Button>
      </footer>
    </form>
  )
}
