import { formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import {
  VestryAccountPill,
  type VestryAccountPillSize,
  vestryAccountPillStyle,
} from '@/components/accounts/VestryAccountPill'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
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
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo, useState } from 'react'

export type AccountAssignmentLedgerAccount = {
  id: string
  name: string
  card_last4?: string | null
  card_network?: string | null
  currency_code?: string | null
  current_balance?: number | null
}

export type AccountAssignmentIdentity = Pick<
  AccountAssignmentLedgerAccount,
  'name' | 'card_last4' | 'card_network'
> & { id?: string }

export type AccountAssignmentPickOption = {
  id: string
  name: string
  path?: string | null
  type?: string | null
  proposal_key?: string | null
}

/**
 * CSV / Account-detail account pill: outlined shell with card thumbnail,
 * name, masked last4, and chevron — or dashed add when empty.
 */
export function AccountAssignmentPicker({
  label,
  ariaLabel,
  disabled,
  filled = false,
  account,
  size = 'sm',
  compact = false,
  accounts,
  proposedOptions = [],
  disabledAccountId,
  onSelect,
}: {
  label: string
  ariaLabel?: string
  disabled?: boolean
  /** When true, render the selected account identity instead of the dashed empty state. */
  filled?: boolean
  account?: AccountAssignmentIdentity | null
  size?: VestryAccountPillSize
  /** Compact identity treatment for split account columns such as transfer rows. */
  compact?: boolean
  accounts: AccountAssignmentLedgerAccount[] | null
  proposedOptions?: AccountAssignmentPickOption[]
  /** Ledger id that cannot be picked (e.g. already the other transfer leg). */
  disabledAccountId?: string | null
  onSelect: (option: AccountAssignmentPickOption) => void
}) {
  const [open, setOpen] = useState(false)
  const resolvedSize = compact ? 'xs' : size
  const loading = accounts === null
  const ledger = accounts ?? []
  const selectedAccount =
    account ?? ledger.find((candidate) => candidate.name.trim() === label.trim()) ?? null
  const ledgerNames = useMemo(
    () => new Set(ledger.map((account) => account.name.toLocaleLowerCase())),
    [ledger]
  )
  const proposals = useMemo(
    () =>
      proposedOptions.filter(
        (option) => !ledgerNames.has(`${option.path ?? option.name}`.toLocaleLowerCase())
      ),
    [ledgerNames, proposedOptions]
  )

  const pick = (option: AccountAssignmentPickOption) => {
    setOpen(false)
    onSelect(option)
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={ariaLabel ?? label}
          disabled={disabled}
          className="group inline-flex min-w-0 max-w-full overflow-visible rounded-full border-0 bg-transparent p-0 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <VestryAccountPill
            value={label}
            accountName={label}
            cardLast4={filled ? selectedAccount?.card_last4 : null}
            network={filled ? selectedAccount?.card_network : 'generic'}
            leading={filled ? (
              <AccountCardThumbnail
                account={{
                  id: selectedAccount?.id ?? '',
                  name: selectedAccount?.name ?? label,
                  card_network: selectedAccount?.card_network ?? null,
                }}
                width={20}
              />
            ) : undefined}
            variant="account"
            size={resolvedSize}
            compactLast4={compact}
            style={vestryAccountPillStyle(resolvedSize, { selection: true })}
            interactive
            className={cn('overflow-visible border-border/70 bg-transparent', !filled && 'border-dashed text-muted-foreground')}
            trailing={
              <HugeiconsIcon
                icon={ArrowDown01Icon}
                size={10}
                strokeWidth={1.8}
                className="shrink-0 text-subtle"
                aria-hidden
              />
            }
          />
        </button>
      </PopoverTrigger>
      <PopoverContent
        side="bottom"
        align="start"
        sideOffset={8}
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMoveCapture={(event) => event.stopPropagation()}
        className="w-[min(17rem,calc(100vw-2rem))] overflow-hidden rounded-[14px] border border-border-soft bg-background p-0 shadow-[0_24px_65px_-34px_rgba(24,24,27,calc(0.48*var(--shadow-strength)))]"
      >
        <Command>
          <CommandInput
            placeholder="Search accounts…"
            showIcon={false}
            className="h-9 text-[12px]"
          />
          <CommandList className="max-h-52 touch-pan-y overscroll-contain p-1">
            <CommandEmpty className="py-6 text-center text-[12px] text-subtle">
              {loading ? 'Loading accounts…' : 'No accounts found.'}
            </CommandEmpty>
            <CommandGroup className="p-0">
              {ledger.map((account) => {
                const accountDisabled = account.id === disabledAccountId
                const maskedLast4 = formatMaskedCardLast4(account.card_last4)
                return (
                  <CommandItem
                    key={account.id}
                    value={`${account.name} ${account.currency_code ?? ''} ${account.card_last4 ?? ''}`}
                    disabled={accountDisabled}
                    onSelect={() => pick({ id: account.id, name: account.name })}
                    title={accountDisabled ? 'Already used by the other side' : undefined}
                    className="min-h-8 rounded-lg px-2.5 py-1 text-left data-[selected=true]:bg-muted"
                  >
                    <AccountCardThumbnail
                      account={{ ...account, card_network: account.card_network ?? null }}
                      width={20}
                    />
                    <span className="flex min-w-0 flex-1 items-baseline justify-start gap-1.5 text-left">
                      <span className="truncate text-left text-[12px] font-medium text-foreground">
                        {account.name}
                      </span>
                      {maskedLast4 ? (
                        <span className="shrink-0 text-[11px] tabular-nums text-subtle">
                          {maskedLast4}
                        </span>
                      ) : null}
                    </span>
                    {account.current_balance !== null &&
                    account.current_balance !== undefined &&
                    account.currency_code ? (
                      <MoneyParts
                        amount={account.current_balance}
                        currency={account.currency_code}
                        options={currencyMoneyOptions(account.currency_code)}
                        className="ml-auto shrink-0 text-[12px] text-muted-foreground"
                        integerClassName="font-medium text-strong"
                        minorClassName="text-subtle"
                        currencyClassName="text-subtle"
                      />
                    ) : null}
                  </CommandItem>
                )
              })}
              {proposals.map((option) => (
                <CommandItem
                  key={option.id}
                  value={`${option.name} ${option.path ?? ''}`}
                  onSelect={() => pick(option)}
                  className="min-h-8 rounded-lg px-2.5 py-1 text-left data-[selected=true]:bg-muted"
                >
                  <AccountCardThumbnail
                    account={{ id: option.id, name: option.name, card_network: null }}
                    width={20}
                  />
                  <span className="min-w-0 flex-1 truncate text-left text-[12px] font-medium text-foreground">
                    {option.name}
                  </span>
                  <span className="ml-auto shrink-0 rounded-full border border-dashed border-border-strong px-1.5 py-px text-[10px] text-muted-foreground">
                    New
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}
