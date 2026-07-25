import { CardNetworkLogo } from '@/components/accounts/CardNetworkLogo'
import { resolveCardNetwork } from '@/components/accounts/cardNetwork'
import { cn } from '@/lib/utils'
import { WalletCardsIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

export type AccountNetworkMarkAccount = {
  name?: string | null
  card_network?: string | null
} | null

/** Card-network mark for account picker triggers and list rows. */
export function AccountNetworkMark({
  account,
  muted = false,
  iconSize = 15,
  className,
  paintedHeight,
}: {
  account: AccountNetworkMarkAccount
  /** Soften the system wallet mark in dropdown lists; pills keep full contrast. */
  muted?: boolean
  /** Pixel size for the generic wallet icon (brand logos use `className` height). */
  iconSize?: number
  className?: string
  /** Normalize brand artwork to this visible height instead of its source canvas height. */
  paintedHeight?: number
}) {
  const network = resolveCardNetwork(account?.card_network, account?.name ?? '')
  if (!account || network === 'generic') {
    return (
      <HugeiconsIcon
        icon={WalletCardsIcon}
        size={iconSize}
        strokeWidth={1.7}
        className={cn('shrink-0', muted ? 'text-zinc-300' : 'text-zinc-700', className)}
        aria-hidden
      />
    )
  }
  return (
    <CardNetworkLogo
      network={network}
      tone="brand"
      paintedHeight={paintedHeight}
      className={cn('shrink-0 object-contain', className ?? 'size-4')}
    />
  )
}
