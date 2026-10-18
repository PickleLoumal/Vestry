import { formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { AccountVestrySelectionOption } from '@/components/accounts/AccountVestrySelectionOption'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import type { AccountOption } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuSearchInput,
} from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ComponentProps, memo, useCallback, useMemo, useState } from 'react'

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

const AccountIdentityRow = memo(function AccountIdentityRow({ account, selected, disabled, onSelectAccount }: {
  account: AccountOption
  selected: boolean
  disabled: boolean
  onSelectAccount: (account: AccountOption) => void
}) {
  const select = useCallback(() => onSelectAccount(account), [onSelectAccount, account])
  return <AccountVestrySelectionOption account={account} className="mx-0 w-full" disabled={disabled}
    title={disabled ? 'Already selected as source' : undefined} selected={selected} onSelect={select} />
})

export function AccountIdentityMenuContent({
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
  const searchIndex = useMemo(() => searchable ? accounts.map((account) => ({ account,
    text: [account.name, account.currency_code, account.card_last4, account.card_network]
      .filter(Boolean).join(' ').toLocaleLowerCase(),
  })) : [], [accounts, searchable])
  const filteredAccounts = useMemo(() => searchable && normalizedSearch
    ? searchIndex.filter(({text}) => text.includes(normalizedSearch)).map(({account}) => account)
    : accounts, [accounts, searchable, normalizedSearch, searchIndex])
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
      className={cn('w-[210px] overflow-visible pt-1 pb-1', className)}
    >
      {() => (
        <>
          <div className="flex max-h-72 flex-col">
            {searchable && (
              <VestrySelectionMenuSearchInput
                value={search}
                placeholder="Search accounts…"
                aria-label="Search accounts"
                onChange={(event) => {
                  setSearch(event.target.value)
                }}
              />
            )}
            <div
              data-testid={listTestId}
              className="-mx-3 min-h-0 flex-1 touch-pan-y overflow-y-auto overscroll-contain px-1 scrollbar-hide"
            >
              {filteredAccounts.length === 0 ? (
                <p className="px-0.5 py-1.5 text-center text-[12px] text-subtle">{emptyMessage}</p>
              ) : (
                filteredAccounts.map((account) => (
                  <AccountIdentityRow key={account.id} account={account} disabled={account.id === disabledAccountId}
                    selected={account.id === value} onSelectAccount={onSelect} />
                ))
              )}
            </div>
          </div>
        </>
      )}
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
            'h-10 w-full justify-start gap-2 rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] border-border bg-background px-3 text-[13px] font-normal shadow-none transition-[border-color,background-color,box-shadow] hover:bg-surface-soft focus-visible:border-subtle focus-visible:ring-2 focus-visible:ring-border',
            className
          )}
        >
          {selected ? (
            <span className="flex min-w-0 flex-1 items-center gap-1.5 text-left">
              <AccountCardThumbnail account={selected} width={20} />
              <span className="min-w-0 truncate text-left text-foreground">{selected.name}</span>
              {selectedMaskedLast4 ? (
                <span className="shrink-0 text-[11px] tabular-nums text-subtle">
                  {selectedMaskedLast4}
                </span>
              ) : null}
            </span>
          ) : (
            <span className="truncate text-subtle">
              {placeholder}
            </span>
          )}
          <HugeiconsIcon
            icon={ArrowDown01Icon}
            size={12}
            strokeWidth={1.6}
            className="ml-auto shrink-0 text-subtle"
            aria-hidden
          />
        </Button>
      </PopoverTrigger>
      <AccountIdentityMenuContent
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
