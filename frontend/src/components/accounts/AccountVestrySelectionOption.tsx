import { formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { AccountNetworkMark } from '@/components/accounts/AccountNetworkMark'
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
 * network mark · name · masked last4 · optional check.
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
      icon={<AccountNetworkMark account={account} muted />}
      label={account.name}
      value={maskedLast4 || undefined}
      onSelect={onSelect}
      {...optionProps}
    />
  )
}
