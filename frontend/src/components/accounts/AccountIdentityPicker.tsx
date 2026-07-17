import { formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { CardNetworkLogo } from '@/components/accounts/CardNetworkLogo'
import { resolveCardNetwork } from '@/components/accounts/cardNetwork'
import { MoneyParts } from '@/components/common/MoneyParts'
import type { AccountOption } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { cn } from '@/lib/utils'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import {
  Tick02Icon,
  Wallet01Icon,
} from '@hugeicons/core-free-icons'
import {
  ArrowDown01Icon,
} from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'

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

function AccountIdentityMark({
  account,
  compact = false,
}: { account: AccountOption; compact?: boolean }) {
  const network = resolveCardNetwork(account.card_network, account.name)
  if (network === 'generic') {
    return (
      <HugeiconsIcon
        icon={Wallet01Icon}
        size={compact ? 13 : 16}
        strokeWidth={1.7}
        className="shrink-0 text-zinc-400"
        aria-hidden
      />
    )
  }
  return (
    <CardNetworkLogo
      network={network}
      tone="brand"
      className={cn('shrink-0 object-contain', compact ? 'size-3.5' : 'size-4')}
    />
  )
}

function AccountIdentity({
  account,
  compact = false,
}: { account: AccountOption; compact?: boolean }) {
  const last4 = formatMaskedCardLast4(account.card_last4)
  return (
    <span className="flex min-w-0 flex-1 items-center gap-1.5 text-left">
      <AccountIdentityMark account={account} compact={compact} />
      <span className="min-w-0 truncate text-left font-medium text-zinc-900">{account.name}</span>
      {last4 ? (
        <span className="shrink-0 text-[11px] tabular-nums text-zinc-400">{last4}</span>
      ) : null}
    </span>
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
  className,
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
  className?: string
}) {
  const [open, setOpen] = useState(false)
  const selected = accounts.find((account) => account.id === value) ?? null

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          id={id}
          type="button"
          variant="outline"
          // biome-ignore lint/a11y/useSemanticElements: shadcn command combobox uses a button trigger with a searchable popover.
          role="combobox"
          aria-label={label}
          aria-expanded={open}
          disabled={disabled || loading}
          className={cn(
            'h-10 w-full justify-start gap-3 rounded-lg border-zinc-200 bg-white px-3 text-[13px] font-normal shadow-none transition-[border-color,background-color,box-shadow] hover:bg-zinc-50 focus-visible:border-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-200',
            className
          )}
        >
          {selected ? (
            <>
              <AccountIdentity account={selected} compact />
              <MoneyParts
                amount={selected.current_balance}
                currency={selected.currency_code}
                options={currencyMoneyOptions(selected.currency_code)}
                className="ml-auto shrink-0 text-[12px] text-zinc-500"
                integerClassName="font-medium text-zinc-700"
                minorClassName="text-zinc-400"
                currencyClassName="text-zinc-400"
              />
            </>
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
      <PopoverContent
        align="start"
        sideOffset={8}
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMoveCapture={(event) => event.stopPropagation()}
        className="w-[min(24rem,calc(100vw-2rem))] rounded-2xl border border-zinc-100 bg-white p-2 font-sans shadow-[0_24px_70px_-38px_rgba(24,24,27,0.5)]"
      >
        <Command>
          <CommandInput
            placeholder={`Search ${label.toLowerCase()}…`}
            className="h-10 text-[13px]"
          />
          <CommandList className="max-h-72 touch-pan-y overscroll-contain p-1">
            <CommandEmpty className="py-8 text-[12px] text-zinc-400">{emptyMessage}</CommandEmpty>
            <CommandGroup className="p-0">
              {accounts.map((account) => (
                <CommandItem
                  key={account.id}
                  value={`${account.name} ${account.currency_code} ${account.card_last4 ?? ''}`}
                  onSelect={() => {
                    onValueChange(account.id)
                    setOpen(false)
                  }}
                  className="min-h-11 rounded-xl px-3 py-2 text-left data-[selected='true']:bg-zinc-50"
                >
                  <AccountIdentity account={account} />
                  <MoneyParts
                    amount={account.current_balance}
                    currency={account.currency_code}
                    options={currencyMoneyOptions(account.currency_code)}
                    className="ml-auto shrink-0 text-[12px] text-zinc-500"
                    integerClassName="font-medium text-zinc-700"
                    minorClassName="text-zinc-400"
                    currencyClassName="text-zinc-400"
                  />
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
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}
