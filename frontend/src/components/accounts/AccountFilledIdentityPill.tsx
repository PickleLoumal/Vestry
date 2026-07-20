import type { AccountAssignmentLedgerAccount } from '@/components/accounts/AccountAssignmentPicker'
import { formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { AccountNetworkMark } from '@/components/accounts/AccountNetworkMark'
import { MetaStaticPill } from '@/components/transactions/review-detail'

/**
 * Read-only cousin of `AccountAssignmentPicker`'s filled trigger:
 * network logo + name + masked last4, white Meta shell, no chevron.
 */
export function AccountFilledIdentityPill({
  account,
  name,
  className,
}: {
  account?: AccountAssignmentLedgerAccount | null
  name?: string | null
  className?: string
}) {
  const label = (account?.name ?? name)?.trim()
  if (!label) return null

  return (
    <MetaStaticPill
      testId="account-filled-identity-pill"
      label={label}
      leading={<AccountNetworkMark account={account ?? { name: label }} />}
      meta={formatMaskedCardLast4(account?.card_last4)}
      className={className}
    />
  )
}
