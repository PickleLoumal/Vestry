import { formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { AccountNetworkMark } from '@/components/accounts/AccountNetworkMark'
import { AccountPreviewCard } from '@/components/accounts/AccountPreviewCard'
import { AccountVestrySelectionOption } from '@/components/accounts/AccountVestrySelectionOption'
import { useAccountPreview } from '@/components/accounts/accountPreviewApi'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import type { AccountOption } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuCascade,
  VestrySelectionMenuContent,
  VestrySelectionMenuSearchInput,
} from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { HugeiconsIcon } from '@hugeicons/react'
import {
  type ComponentProps,
  type MouseEvent,
  useCallback,
  useEffect,
  useRef,
  useState,
} from 'react'

type PreviewTarget = {
  account: AccountOption
  top: number
}

export function uniqueRealAssetAccounts(
  groups: Array<AccountOption[] | undefined>,
  excludedAccountIds: Iterable<string> = []
): AccountOption[] {
  const excluded = new Set(excludedAccountIds)
  const byId = new Map<string, AccountOption>()
  for (const account of groups.flatMap((group) => group ?? [])) {
    if (account.type === 'asset' && !excluded.has(account.id)) byId.set(account.id, account)
  }
  return [...byId.values()].sort((a, b) => a.name.localeCompare(b.name))
}

export function AccountIdentityMenuContent({
  open,
  value,
  accounts,
  onSelect,
  disabledAccountId,
  emptyMessage = 'No accounts found.',
  className,
  listTestId,
  searchable = false,
  onCloseAutoFocus,
}: {
  open: boolean
  value: string
  accounts: AccountOption[]
  onSelect: (account: AccountOption) => void
  disabledAccountId?: string
  emptyMessage?: string
  className?: string
  listTestId?: string
  searchable?: boolean
  onCloseAutoFocus?: ComponentProps<typeof VestrySelectionMenuContent>['onCloseAutoFocus']
}) {
  const [search, setSearch] = useState('')
  const normalizedSearch = search.trim().toLocaleLowerCase()
  const filteredAccounts =
    searchable && normalizedSearch
      ? accounts.filter((account) =>
          [account.name, account.currency_code, account.card_last4, account.card_network]
            .filter(Boolean)
            .join(' ')
            .toLocaleLowerCase()
            .includes(normalizedSearch)
        )
      : accounts
  const [previewTarget, setPreviewTarget] = useState<PreviewTarget | null>(null)
  const menuBodyRef = useRef<HTMLDivElement | null>(null)
  const previewCloseTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const previewQuery = useAccountPreview(previewTarget?.account.id ?? '', open && !!previewTarget)

  const cancelPreviewClose = useCallback(() => {
    if (previewCloseTimerRef.current !== null) {
      clearTimeout(previewCloseTimerRef.current)
      previewCloseTimerRef.current = null
    }
  }, [])

  const schedulePreviewClose = useCallback(() => {
    cancelPreviewClose()
    previewCloseTimerRef.current = setTimeout(() => {
      previewCloseTimerRef.current = null
      setPreviewTarget(null)
    }, 140)
  }, [cancelPreviewClose])

  const showPreview = useCallback(
    (account: AccountOption, row: HTMLButtonElement) => {
      cancelPreviewClose()
      const bodyRect = menuBodyRef.current?.getBoundingClientRect()
      const rowRect = row.getBoundingClientRect()
      setPreviewTarget({
        account,
        top: bodyRect ? rowRect.top - bodyRect.top : row.offsetTop,
      })
    },
    [cancelPreviewClose]
  )

  useEffect(() => {
    if (!open) {
      cancelPreviewClose()
      setPreviewTarget(null)
    }
  }, [cancelPreviewClose, open])

  useEffect(() => () => cancelPreviewClose(), [cancelPreviewClose])

  return (
    <VestrySelectionMenuContent
      align="start"
      side="bottom"
      sideOffset={8}
      onCloseAutoFocus={(event) => {
        // Keep the filtered list stable throughout the menu's exit animation.
        setSearch('')
        onCloseAutoFocus?.(event)
      }}
      onWheelCapture={(event) => event.stopPropagation()}
      onTouchMoveCapture={(event) => event.stopPropagation()}
      onMouseEnter={cancelPreviewClose}
      onMouseLeave={schedulePreviewClose}
      className={cn('w-[210px] overflow-visible pt-1 pb-1', className)}
    >
      <div ref={menuBodyRef} className="relative flex max-h-72 flex-col">
        {searchable && (
          <VestrySelectionMenuSearchInput
            value={search}
            placeholder="Search accounts…"
            aria-label="Search accounts"
            onChange={(event) => {
              setSearch(event.target.value)
              cancelPreviewClose()
              setPreviewTarget(null)
            }}
          />
        )}
        <div
          data-testid={listTestId}
          className="-mx-3 min-h-0 flex-1 touch-pan-y overflow-y-auto overscroll-contain px-1 scrollbar-hide"
          onScroll={() => setPreviewTarget(null)}
        >
          {filteredAccounts.length === 0 ? (
            <p className="px-0.5 py-1.5 text-center text-[12px] text-zinc-400">{emptyMessage}</p>
          ) : (
            filteredAccounts.map((account) => {
              const accountDisabled = account.id === disabledAccountId
              return (
                <AccountVestrySelectionOption
                  key={account.id}
                  account={account}
                  className="mx-0 w-full"
                  disabled={accountDisabled}
                  title={accountDisabled ? 'Already selected as source' : undefined}
                  selected={account.id === value}
                  active={previewTarget?.account.id === account.id}
                  onMouseEnter={(event: MouseEvent<HTMLButtonElement>) =>
                    showPreview(account, event.currentTarget)
                  }
                  onSelect={() => onSelect(account)}
                />
              )
            })
          )}
        </div>
        {previewTarget ? (
          <VestrySelectionMenuCascade
            side="right"
            style={{ top: previewTarget.top }}
            className="w-[280px] pt-1 pb-1"
            aria-label={`${previewTarget.account.name} preview`}
            onMouseEnter={cancelPreviewClose}
            onMouseLeave={schedulePreviewClose}
          >
            <AccountPreviewCard
              preview={previewQuery.data}
              labelSnapshot={previewTarget.account.name}
              unavailable={previewQuery.isError && !previewQuery.data}
              unavailableDescription="Account preview is temporarily unavailable."
              pending={previewQuery.isFetching && !previewQuery.data}
            />
          </VestrySelectionMenuCascade>
        ) : null}
      </div>
    </VestrySelectionMenuContent>
  )
}

export function AccountIdentityPicker({
  id,
  label,
  value,
  accounts,
  onValueChange,
  placeholder = 'Choose an account',
  emptyMessage = 'No real asset accounts found.',
  disabled = false,
  loading = false,
  ariaInvalid = false,
  className,
  contentClassName,
}: {
  id: string
  label: string
  value: string
  accounts: AccountOption[]
  onValueChange: (value: string) => void
  placeholder?: string
  emptyMessage?: string
  disabled?: boolean
  loading?: boolean
  ariaInvalid?: boolean
  className?: string
  contentClassName?: string
}) {
  const [open, setOpen] = useState(false)
  const selected = accounts.find((account) => account.id === value) ?? null
  const selectedMaskedLast4 = formatMaskedCardLast4(selected?.card_last4)

  return (
    <Popover
      open={open}
      onOpenChange={(nextOpen) => {
        setOpen(nextOpen)
      }}
    >
      <PopoverTrigger asChild>
        <Button
          id={id}
          type="button"
          variant="outline"
          // biome-ignore lint/a11y/useSemanticElements: Vestry account selection follows the ARIA combobox-button pattern.
          role="combobox"
          aria-label={label}
          aria-invalid={ariaInvalid || undefined}
          aria-expanded={open}
          disabled={disabled || loading}
          className={cn(
            'h-10 w-full justify-start gap-2 rounded-lg border-zinc-200 bg-white px-3 text-[13px] font-normal shadow-none transition-[border-color,background-color,box-shadow] hover:bg-zinc-50 focus-visible:border-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-200',
            className
          )}
        >
          {selected ? (
            <span className="flex min-w-0 flex-1 items-center gap-1.5 text-left">
              <AccountNetworkMark account={selected} />
              <span className="min-w-0 truncate text-left text-zinc-900">{selected.name}</span>
              {selectedMaskedLast4 ? (
                <span className="shrink-0 text-[11px] tabular-nums text-zinc-400">
                  {selectedMaskedLast4}
                </span>
              ) : null}
            </span>
          ) : (
            <span className="truncate text-zinc-400">
              {loading ? 'Loading accounts…' : placeholder}
            </span>
          )}
          <HugeiconsIcon
            icon={ArrowDown01Icon}
            size={12}
            strokeWidth={1.6}
            className="ml-auto shrink-0 text-zinc-400"
            aria-hidden
          />
        </Button>
      </PopoverTrigger>
      <AccountIdentityMenuContent
        open={open}
        value={value}
        accounts={accounts}
        emptyMessage={emptyMessage}
        className={contentClassName}
        onSelect={(account) => {
          onValueChange(account.id)
          setOpen(false)
        }}
      />
    </Popover>
  )
}
