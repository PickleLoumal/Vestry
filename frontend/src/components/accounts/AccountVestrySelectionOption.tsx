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
 * card thumbnail · name · optional check.
 */
export function AccountVestrySelectionOption({
  account,
  onSelect,
  ...optionProps
}: {
  account: AccountVestrySelectionAccount
  onSelect: () => void
} & OptionButtonProps) {
  return (
    <VestrySelectionMenuOption
      icon={
        <AccountCardThumbnail
          account={{ ...account, card_network: account.card_network ?? null }}
          width={20}
        />
      }
      label={account.name}
      onSelect={onSelect}
      {...optionProps}
    />
  )
}
