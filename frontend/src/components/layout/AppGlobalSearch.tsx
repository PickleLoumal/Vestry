import { NavigationIcon } from '@/components/icons/NavigationIcon'
import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { MoneyParts } from '@/components/common/MoneyParts'
import { InstallmentProgressRing } from '@/components/installments/InstallmentProgressRing'
import { buildSettingsSections } from '@/components/layout/settingsNavigation'
import { TransactionEditorDialog } from '@/components/transactions/TransactionEditorDialog'
import type { TransactionResponse } from '@/components/transactions/types'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandShortcut,
} from '@/components/ui/command'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { vestrySelectionMenuShellClassName } from '@/components/ui/vestry-selection-menu'
import { useCategories } from '@/features/categories/hooks'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { cn } from '@/lib/utils'
import { customFetch } from '@/shared/api'
import { useGetAllAccountsTransactionsAccountsAllGet } from '@/shared/api/generated/endpoints/transactions/transactions'
import type {
  GlobalSearchItem,
  GlobalSearchResponse,
  MarketDataResponse,
} from '@/shared/api/generated/model'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import {
  BookOpen02Icon,
  Calendar03Icon,
  CreditCardChangeIcon,
  PencilEdit02Icon,
  RepeatIcon,
  Search01Icon,
  Settings02Icon,
  Target02Icon,
  TransactionIcon,
  WalletCardsIcon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import { useQuery } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'

type GlobalSearchEntity = GlobalSearchItem['entity'] | 'setting'
type AppSearchItem = Omit<GlobalSearchItem, 'entity'> & { entity: GlobalSearchEntity }
type AppSearchGroup = {
  entity: GlobalSearchEntity
  items: AppSearchItem[]
}
type InstallmentSearchProgress = NonNullable<GlobalSearchItem['installment_progress']>

const COMMAND_GROUP_CLASS_NAME =
  'mt-1.5 overflow-visible px-0 py-0 first:mt-0 [&_[cmdk-group-heading]]:px-0 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:text-[13px] [&_[cmdk-group-heading]]:font-normal [&_[cmdk-group-heading]]:leading-4 [&_[cmdk-group-heading]]:tracking-[-0.01em] [&_[cmdk-group-heading]]:text-subtle'
const COMMAND_ITEM_CLASS_NAME =
  '-mx-2 h-8 w-[calc(100%+1rem)] gap-2 rounded-[10px] px-2 py-0 text-[13px] font-normal tracking-[-0.01em] text-foreground data-[selected=true]:bg-muted/90 data-[selected=true]:text-foreground'
const COMMAND_SHORTCUT_CLASS_NAME =
  'ml-auto rounded-md bg-surface-pressed px-1.5 py-0.5 font-sans text-[11px] leading-4 tracking-normal text-muted-foreground'

const ENTITY_PRESENTATION = new Map<
  GlobalSearchEntity,
  { label: string; icon: typeof Search01Icon }
>([
  ['chat_session', { label: 'Chats', icon: WorkflowCircle06Icon }],
  ['transaction', { label: 'Transactions', icon: TransactionIcon }],
  ['account', { label: 'Accounts', icon: WalletCardsIcon }],
  ['goal', { label: 'Goals', icon: Target02Icon }],
  ['subscription', { label: 'Subscriptions', icon: Calendar03Icon }],
  ['installment', { label: 'Installments', icon: CreditCardChangeIcon }],
  ['memory', { label: 'Memory', icon: BookOpen02Icon }],
  ['setting', { label: 'Settings', icon: Settings02Icon }],
])

function InstallmentSearchMeta({ progress }: { progress: InstallmentSearchProgress }) {
  const moneyOptions = currencyMoneyOptions(progress.currency)
  return (
    <span
      className="flex max-w-[64%] shrink-0 items-center gap-1 overflow-hidden text-[11px] tracking-[-0.01em] text-muted-foreground tabular-nums"
      aria-label={`${progress.paid_amount} ${progress.currency} paid, ${progress.remaining_amount} ${progress.currency} remaining`}
    >
      <MoneyParts
        amount={progress.paid_amount}
        currency={null}
        options={moneyOptions}
        className="shrink-0"
      />
      <span aria-hidden>/</span>
      <MoneyParts
        amount={progress.remaining_amount}
        currency={progress.currency}
        options={moneyOptions}
        className="min-w-0 truncate"
      />
    </span>
  )
}

function useDebouncedValue(value: string, delayMs: number) {
  const [debouncedValue, setDebouncedValue] = useState(value)

  useEffect(() => {
    const timeout = window.setTimeout(() => setDebouncedValue(value), delayMs)
    return () => window.clearTimeout(timeout)
  }, [delayMs, value])

  return debouncedValue
}

function destinationFor(item: AppSearchItem): string | null {
  switch (item.entity) {
    case 'chat_session':
      return `/chat?session=${encodeURIComponent(item.id)}`
    case 'subscription':
      return `/subscriptions/${encodeURIComponent(item.id)}`
    case 'account':
      return `/accounts/${encodeURIComponent(item.id)}`
    case 'transaction':
      return null
    case 'goal':
      return '/goals'
    case 'installment':
      return '/installments'
    case 'memory':
      return `/memory?topic=${encodeURIComponent(item.id)}`
    case 'setting':
      return item.id
  }
}

function settingsSearchItems(query: string, showDesktopSettings: boolean): AppSearchItem[] {
  const normalizedQuery = query.trim().toLocaleLowerCase()
  if (!normalizedQuery) return []

  return buildSettingsSections(showDesktopSettings)
    .flatMap((section) =>
      section.items.map((item) => {
        const normalizedTitle = item.text.toLocaleLowerCase()
        const searchText = [
          item.text,
          section.title,
          'settings',
          item.href,
          ...(item.keywords ?? []),
        ]
          .join(' ')
          .toLocaleLowerCase()
        const score =
          normalizedTitle === normalizedQuery
            ? 3
            : normalizedTitle.startsWith(normalizedQuery)
              ? 2
              : 1

        return {
          entity: 'setting' as const,
          id: item.href,
          title: item.text,
          score,
          searchText,
        }
      })
    )
    .filter((item) => item.searchText.includes(normalizedQuery))
    .sort((left, right) => right.score - left.score || left.title.localeCompare(right.title))
    .slice(0, 3)
    .map(({ searchText: SearchText, ...item }) => item)
}

async function fetchGlobalSearch(query: string, signal: AbortSignal) {
  const params = new URLSearchParams()
  if (query) params.set('q', query)
  params.set('limit_per_entity', '3')
  return customFetch<GlobalSearchResponse>(
    `/search/global?${params.toString()}`,
    { method: 'GET' },
    signal
  )
}

export interface AppGlobalSearchProps {
  marketData?: MarketDataResponse | null
  marketLoading?: boolean
  collapsed?: boolean
  triggerAppearance?: 'field' | 'icon'
  onDialogOpenChange?: (open: boolean) => void
}

export function AppGlobalSearch({
  marketData,
  marketLoading = false,
  collapsed = false,
  triggerAppearance = 'field',
  onDialogOpenChange,
}: AppGlobalSearchProps) {
  const navigate = useNavigate()
  const { me } = useUserAuth()
  const inputRef = useRef<HTMLInputElement>(null)
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [createTransactionOpen, setCreateTransactionOpen] = useState(false)
  const [selectedTransactionId, setSelectedTransactionId] = useState<string | null>(null)
  const debouncedQuery = useDebouncedValue(query.trim(), 180)
  const categoriesQuery = useCategories()
  const accountsQuery = useGetAllAccountsTransactionsAccountsAllGet({ query: { enabled: open } })
  const accountsById = useMemo(
    () => new Map((accountsQuery.data?.accounts ?? []).map((account) => [account.id, account])),
    [accountsQuery.data?.accounts]
  )
  const searchQuery = useQuery({
    queryKey: ['global-search', me?.id, debouncedQuery],
    queryFn: ({ signal }) => fetchGlobalSearch(debouncedQuery, signal),
    enabled: open,
  })
  const transactionQuery = useQuery({
    queryKey: ['transactions', 'detail', selectedTransactionId],
    queryFn: ({ signal }) => {
      if (!selectedTransactionId) throw new Error('Transaction id is required.')
      return customFetch<TransactionResponse>(
        `/transactions/${encodeURIComponent(selectedTransactionId)}`,
        { method: 'GET' },
        signal
      )
    },
    enabled: selectedTransactionId !== null,
    staleTime: 30_000,
  })

  useEffect(() => {
    if (!open) return
    const frame = window.requestAnimationFrame(() => inputRef.current?.focus())
    return () => window.cancelAnimationFrame(frame)
  }, [open])

  useEffect(() => {
    if (!selectedTransactionId || (!transactionQuery.isError && !categoriesQuery.isError)) {
      return
    }
    toast.error('Unable to open transaction.')
    setSelectedTransactionId(null)
  }, [categoriesQuery.isError, selectedTransactionId, transactionQuery.isError])

  const groups = useMemo<AppSearchGroup[]>(() => {
    if (query.trim() !== debouncedQuery) return []
    const remoteGroups: AppSearchGroup[] = searchQuery.data?.groups ?? []
    const settingItems = settingsSearchItems(
      debouncedQuery,
      typeof window !== 'undefined' && Boolean(window.vestryDesktop)
    )
    return settingItems.length
      ? [...remoteGroups, { entity: 'setting', items: settingItems }]
      : remoteGroups
  }, [query, debouncedQuery, searchQuery.data?.groups])

  const handleOpenChange = useCallback(
    (nextOpen: boolean) => {
      setOpen(nextOpen)
      onDialogOpenChange?.(nextOpen)
      if (!nextOpen) setQuery('')
    },
    [onDialogOpenChange]
  )

  const handleSelect = (item: AppSearchItem) => {
    if (item.entity === 'transaction') {
      handleOpenChange(false)
      setSelectedTransactionId(item.id)
      return
    }
    const destination = destinationFor(item)
    if (destination) navigate(destination)
    handleOpenChange(false)
  }

  const handleCreateTransaction = useCallback(() => {
    handleOpenChange(false)
    setSelectedTransactionId(null)
    setCreateTransactionOpen(true)
  }, [handleOpenChange])

  const handleCreateChat = useCallback(() => {
    handleOpenChange(false)
    navigate('/chat?new=1')
  }, [handleOpenChange, navigate])

  useEffect(() => {
    const handleKeyDown = (event: globalThis.KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || event.altKey || event.shiftKey || event.repeat) {
        return
      }

      switch (event.key.toLowerCase()) {
        case 'k':
          event.preventDefault()
          setOpen((current) => {
            const nextOpen = !current
            onDialogOpenChange?.(nextOpen)
            if (!nextOpen) setQuery('')
            return nextOpen
          })
          break
        case 't':
          event.preventDefault()
          handleCreateTransaction()
          break
        case 'n':
          event.preventDefault()
          handleCreateChat()
          break
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [handleCreateChat, handleCreateTransaction, onDialogOpenChange])

  return (
    <>
      <button
        type="button"
        onClick={() => handleOpenChange(true)}
        className={cn(
          'electron-no-drag pointer-events-auto flex items-center text-left text-[13px] tracking-[-0.01em] transition-colors duration-150 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong',
          triggerAppearance === 'icon'
            ? 'sidebar-icon-button'
            : 'h-8 gap-2 rounded-full border border-border/80 bg-background text-subtle shadow-[0_1px_2px_rgba(0,0,0,calc(0.04*var(--shadow-strength)))] hover:text-secondary-text',
          triggerAppearance === 'field' && (collapsed ? 'w-8 justify-center px-0' : 'w-full px-3')
        )}
        aria-label="Search Vestry"
        aria-keyshortcuts="Meta+K Control+K"
        title="Search Vestry · ⌘K"
      >
        <NavigationIcon icon={Search01Icon} size={16} style={{ scale: 1 }} strokeWidth={1.6} aria-hidden />
        {collapsed || triggerAppearance === 'icon' ? null : (
          <>
            <span className="min-w-0 flex-1 truncate">Search Vestry</span>
            <kbd className="rounded-md bg-muted px-1.5 py-0.5 font-sans text-[11px] leading-4 text-subtle">
              ⌘K
            </kbd>
          </>
        )}
      </button>

      <Dialog open={open} onOpenChange={handleOpenChange}>
        <DialogContent
          aria-describedby={undefined}
          showClose={false}
          overlayClassName="bg-zinc-900/15 backdrop-blur-[1px]"
          className={cn(
            'top-[42%] block max-h-[min(66vh,600px)] w-[calc(100%-2rem)] max-w-[600px] gap-0 p-0',
            vestrySelectionMenuShellClassName,
            'p-0'
          )}
        >
          <DialogTitle className="sr-only">Search Vestry</DialogTitle>
          <Command
            shouldFilter={false}
            loop
            className="rounded-none bg-background [&_[cmdk-input-wrapper]]:border-0"
          >
            <CommandInput
              ref={inputRef}
              showIcon={false}
              value={query}
              onValueChange={setQuery}
              placeholder="Search Vestry"
              className="h-10 py-0 text-[13px] tracking-[-0.01em] placeholder:text-subtle"
            />
            <CommandList className="max-h-[min(56vh,520px)] px-3 pb-1 pt-1">
              {query.trim() ? null : (
                <CommandGroup heading="Suggested" className={COMMAND_GROUP_CLASS_NAME}>
                  <CommandItem
                    value="suggested:add-transaction"
                    onSelect={handleCreateTransaction}
                    className={COMMAND_ITEM_CLASS_NAME}
                    aria-keyshortcuts="Meta+T Control+T"
                  >
                    <NavigationIcon
                      icon={TransactionIcon}
                      size={14}
                      strokeWidth={1.7}
                      className="shrink-0 text-muted-foreground"
                      aria-hidden
                    />
                    <span className="min-w-0 flex-1 truncate">New transaction</span>
                    <CommandShortcut className={COMMAND_SHORTCUT_CLASS_NAME}>⌘T</CommandShortcut>
                  </CommandItem>
                  <CommandItem
                    value="suggested:new-chat"
                    onSelect={handleCreateChat}
                    className={COMMAND_ITEM_CLASS_NAME}
                    aria-keyshortcuts="Meta+N Control+N"
                  >
                    <NavigationIcon
                      icon={PencilEdit02Icon}
                      size={14}
                      strokeWidth={1.7}
                      className="shrink-0 text-muted-foreground"
                      aria-hidden
                    />
                    <span className="min-w-0 flex-1 truncate">New chat</span>
                    <CommandShortcut className={COMMAND_SHORTCUT_CLASS_NAME}>⌘N</CommandShortcut>
                  </CommandItem>
                </CommandGroup>
              )}
              <CommandEmpty className="flex h-16 items-center justify-center py-0 text-[13px] tracking-[-0.01em] text-subtle">
                {searchQuery.isError
                  ? 'Search is unavailable.'
                  : query.trim() !== debouncedQuery || searchQuery.isFetching
                    ? 'Searching…'
                    : 'No results found.'}
              </CommandEmpty>
              {searchQuery.data?.unavailable_entities?.includes('memory') && (
                <output className="block px-0 py-2 text-[12px] text-subtle">
                  Memory search is unavailable.
                </output>
              )}
              {groups.map((group) => {
                const presentation = ENTITY_PRESENTATION.get(group.entity)
                if (!presentation) return null
                return (
                  <CommandGroup
                    key={group.entity}
                    heading={presentation.label}
                    className={COMMAND_GROUP_CLASS_NAME}
                  >
                    {group.items.map((item) => {
                      const installmentProgress = item.installment_progress
                      return (
                        <CommandItem
                          key={`${item.entity}:${item.id}`}
                          value={`${item.entity}:${item.id}`}
                          onSelect={() => handleSelect(item)}
                          className={COMMAND_ITEM_CLASS_NAME}
                        >
                          {item.entity === 'account' ? (
                            <AccountCardThumbnail
                              account={
                                accountsById.get(item.id) ?? {
                                  id: item.id,
                                  name: item.title,
                                  card_network: null,
                                }
                              }
                              width={20}
                            />
                          ) : installmentProgress ? (
                            <InstallmentProgressRing
                              current={installmentProgress.installments_paid}
                              total={installmentProgress.installments_total}
                            />
                          ) : (
                            <NavigationIcon
                              icon={presentation.icon}
                              size={14}
                              strokeWidth={1.7}
                              className="shrink-0 text-muted-foreground"
                              aria-hidden
                            />
                          )}
                          <span className="min-w-0 flex-1 truncate">{item.title}</span>
                          {installmentProgress ? (
                            <InstallmentSearchMeta progress={installmentProgress} />
                          ) : item.amount != null || item.subtitle ? (
                            <span className="flex max-w-[56%] shrink-0 items-center gap-1.5 overflow-hidden text-[12px] tracking-[-0.01em] text-subtle">
                              {item.amount != null && item.currency ? (
                                <MoneyParts
                                  amount={item.amount}
                                  currency={item.currency}
                                  options={currencyMoneyOptions(item.currency)}
                                  className="shrink-0"
                                />
                              ) : null}
                              {item.amount != null && item.currency && item.subtitle ? (
                                <span aria-hidden>·</span>
                              ) : null}
                              {item.subtitle ? (
                                <span className="flex min-w-0 items-center gap-1">
                                  {item.entity === 'subscription' ? (
                                    <NavigationIcon
                                      icon={RepeatIcon}
                                      size={8}
                                      strokeWidth={1.5}
                                      className="size-2 shrink-0"
                                      aria-hidden
                                    />
                                  ) : null}
                                  <span className="min-w-0 truncate">{item.subtitle}</span>
                                </span>
                              ) : null}
                            </span>
                          ) : null}
                        </CommandItem>
                      )
                    })}
                  </CommandGroup>
                )
              })}
            </CommandList>
          </Command>
        </DialogContent>
      </Dialog>

      <TransactionEditorDialog
        open={
          createTransactionOpen ||
          (selectedTransactionId !== null &&
            transactionQuery.data?.id === selectedTransactionId &&
            categoriesQuery.data !== undefined)
        }
        transaction={
          createTransactionOpen
            ? null
            : transactionQuery.data?.id === selectedTransactionId
              ? transactionQuery.data
              : null
        }
        categories={categoriesQuery.data?.items ?? []}
        fxRates={marketData?.fx_rates}
        fxRatesLoading={marketLoading}
        onOpenChange={(nextOpen) => {
          if (!nextOpen) {
            setCreateTransactionOpen(false)
            setSelectedTransactionId(null)
          }
        }}
      />
    </>
  )
}
