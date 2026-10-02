import { formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { VestrySelectionMenuOption } from '@/components/ui/vestry-selection-menu'
import type { ComponentProps } from 'react'

export type AccountVestrySelectionAccount = {
  id: string
  name: string
  card_last4?: string | null
  card_network?: string | null
}

type OptionButtonProps = Omit<
  ComponentProps<typeof VestrySelectionMenuOption>,
  'icon' | 'label' | 'value' | 'onSelect'
>

/**
 * Left-icon Vestry selection row for accounts — same variant as @-mention account picks:
 * card thumbnail · name · masked last4 · optional check.
 */
export function AccountVestrySelectionOption({
  account,
  onSelect,
  ...optionProps
}: {
  account: AccountVestrySelectionAccount
  onSelect: () => void
} & OptionButtonProps) {
  const maskedLast4 = formatMaskedCardLast4(account.card_last4)

  return (
    <VestrySelectionMenuOption
      icon={
        <AccountCardThumbnail
          account={{ ...account, card_network: account.card_network ?? null }}
          width={20}
        />
      }
      label={account.name}
      value={maskedLast4 ? (
        <span className="inline-flex items-center gap-1 align-middle leading-none">
          <span className="sr-only">•••• </span>
          <span data-slot="account-mask-dots" className="inline-flex items-center gap-[0.22em]" aria-hidden>
            {[0, 1, 2, 3].map((dot) => (
              <span key={dot} className="size-[0.18em] shrink-0 rounded-full bg-current" />
            ))}
          </span>
          <span>{maskedLast4.slice(5)}</span>
        </span>
      ) : undefined}
      onSelect={onSelect}
      {...optionProps}
    />
  )
}
