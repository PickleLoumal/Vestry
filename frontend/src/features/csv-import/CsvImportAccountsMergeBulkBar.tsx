import { formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { AccountNetworkMark } from '@/components/accounts/AccountNetworkMark'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { Cancel01Icon, GitMergeIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'
import type { CsvImportCardNetwork } from './types'

export interface CsvImportMergeAccountOption {
  id: string
  name: string
  card_network?: CsvImportCardNetwork | null
  card_last4?: string | null
}

export function CsvImportAccountsMergeBulkBar({
  selectedAccounts,
  disabled,
  onMerge,
  onClear,
}: {
  selectedAccounts: CsvImportMergeAccountOption[]
  disabled?: boolean
  onMerge: (targetSourceValue: string) => void
  onClear: () => void
}) {
  const [menuOpen, setMenuOpen] = useState(false)

  if (selectedAccounts.length === 0) return null

  const canMerge = selectedAccounts.length > 1 && !disabled

  return (
    <div
      className="flex items-center gap-1 rounded-full bg-white/95 p-1.5 pl-4 shadow-[0_1px_2px_rgba(0,0,0,0.06),0_10px_30px_-12px_rgba(0,0,0,0.22)] backdrop-blur-xl"
      data-csv-account-selection-toolbar
    >
      <span className="mr-1 whitespace-nowrap text-[12px] font-medium text-zinc-700">
        {selectedAccounts.length} selected
      </span>

      <Popover open={menuOpen} onOpenChange={(open) => setMenuOpen(canMerge ? open : false)}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            size="sm"
            disabled={!canMerge}
            className="h-7 rounded-full border-transparent bg-[#8745FF] px-2.5 text-[12px] text-white shadow-none hover:bg-[#7635F0]"
          >
            <HugeiconsIcon icon={GitMergeIcon} size={12} strokeWidth={1.7} aria-hidden />
            Merge
          </Button>
        </PopoverTrigger>
        <VestrySelectionMenuContent
          side="top"
          align="center"
          sideOffset={10}
          className="w-[260px] pt-1 pb-1"
          aria-label="Choose the CSV account to keep"
        >
          {selectedAccounts.map((account) => (
            <VestrySelectionMenuOption
              key={account.id}
              icon={<AccountNetworkMark account={account} muted />}
              label={account.name}
              value={formatMaskedCardLast4(account.card_last4) || undefined}
              selected={false}
              showCheck={false}
              disabled={disabled}
              onSelect={() => {
                setMenuOpen(false)
                onMerge(account.id)
              }}
            />
          ))}
        </VestrySelectionMenuContent>
      </Popover>

      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        disabled={disabled}
        onClick={onClear}
        className="size-7 rounded-full text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
        aria-label="Clear CSV account selection"
      >
        <HugeiconsIcon icon={Cancel01Icon} size={13} strokeWidth={1.8} aria-hidden />
      </Button>
    </div>
  )
}
