import { formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { AccountNetworkMark } from '@/components/accounts/AccountNetworkMark'
import { MoneyParts } from '@/components/common/MoneyParts'
import { DashedAddPill, MetaFilledPill } from '@/components/transactions/review-detail'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import type { ReactNode } from 'react'
import { useMemo, useState } from 'react'

export type AccountAssignmentLedgerAccount = {
  id: string
  name: string
  card_last4?: string | null
  card_network?: string | null
  currency_code?: string | null
  current_balance?: number | null
}

export type AccountAssignmentPickOption = {
  id: string
  name: string
  path?: string | null
  type?: string | null
  proposal_key?: string | null
}

/**
 * CSV / Account-detail account pill: white MetaFilled shell with network logo,
 * name, masked last4, and chevron — or dashed add when empty.
 */
export function AccountAssignmentPicker({
  label,
  ariaLabel,
  disabled,
  filled = false,
  leading,
  meta,
  accounts,
  proposedOptions = [],
  disabledAccountId,
  onSelect,
}: {
  label: string
  ariaLabel?: string
  disabled?: boolean
  /** When true, render the solid editable pill (value set) instead of dashed add. */
  filled?: boolean
  leading?: ReactNode
  /** Masked card last4 (•••• 1234) when ledger meta is available. */
  meta?: string | null
  accounts: AccountAssignmentLedgerAccount[] | null
  proposedOptions?: AccountAssignmentPickOption[]
  /** Ledger id that cannot be picked (e.g. already the other transfer leg). */
  disabledAccountId?: string | null
  onSelect: (option: AccountAssignmentPickOption) => void
}) {
  const [open, setOpen] = useState(false)
  const loading = accounts === null
  const ledger = accounts ?? []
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
        {filled ? (
          <MetaFilledPill
            label={label}
            leading={leading}
            meta={meta}
            aria-label={ariaLabel ?? label}
            disabled={disabled}
          />
        ) : (
          <DashedAddPill label={label} aria-label={ariaLabel ?? label} disabled={disabled} />
        )}
      </PopoverTrigger>
      <PopoverContent
        side="bottom"
        align="start"
        sideOffset={8}
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMoveCapture={(event) => event.stopPropagation()}
        className="w-[min(17rem,calc(100vw-2rem))] overflow-hidden rounded-[14px] border border-zinc-100 bg-white p-0 shadow-[0_24px_65px_-34px_rgba(24,24,27,0.48)]"
      >
        <Command>
          <CommandInput
            placeholder="Search accounts…"
            showIcon={false}
            className="h-9 text-[12px]"
          />
          <CommandList className="max-h-52 touch-pan-y overscroll-contain p-1">
            <CommandEmpty className="py-6 text-center text-[12px] text-zinc-400">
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
                    className="min-h-8 rounded-lg px-2.5 py-1 text-left data-[selected=true]:bg-zinc-100"
                  >
                    <AccountNetworkMark account={account} muted />
                    <span className="flex min-w-0 flex-1 items-baseline justify-start gap-1.5 text-left">
                      <span className="truncate text-left text-[12px] font-medium text-zinc-900">
                        {account.name}
                      </span>
                      {maskedLast4 ? (
                        <span className="shrink-0 text-[11px] tabular-nums text-zinc-400">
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
                        options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                        className="ml-auto shrink-0 text-[12px] text-zinc-500"
                        integerClassName="font-medium text-zinc-700"
                        minorClassName="text-zinc-400"
                        currencyClassName="text-zinc-400"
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
                  className="min-h-8 rounded-lg px-2.5 py-1 text-left data-[selected=true]:bg-zinc-100"
                >
                  <AccountNetworkMark account={null} muted />
                  <span className="min-w-0 flex-1 truncate text-left text-[12px] font-medium text-zinc-900">
                    {option.name}
                  </span>
                  <span className="ml-auto shrink-0 rounded-full border border-dashed border-zinc-300 px-1.5 py-px text-[10px] text-zinc-500">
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
