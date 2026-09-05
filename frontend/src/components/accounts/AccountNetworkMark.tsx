import amexLogo from '@/assets/accounts/amex-circle.svg'
import mastercardLogo from '@/assets/accounts/mastercard-circle.svg'
import unionpayLogo from '@/assets/accounts/unionpay-mark.svg'
import visaLogo from '@/assets/accounts/visa-circle.svg'
import jcbLogo from '@/assets/cards/jcb-emblem-color.png'
import { resolveCardNetwork } from '@/components/accounts/cardNetwork'
import { cn } from '@/lib/utils'
import { CreditCardIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

export type AccountNetworkMarkAccount = {
  name?: string | null
  card_network?: string | null
} | null

// Account avatars, not the wordmarks printed on physical card faces. Square
// reference assets already include their artwork inset and brand background.
const ACCOUNT_NETWORK_ARTWORK = {
  visa: { src: visaLogo },
  mastercard: { src: mastercardLogo },
  amex: { src: amexLogo },
  unionpay: { src: unionpayLogo, background: '#E5E5E5', inset: 1 / 6 },
  jcb: { src: jcbLogo, background: '#E5E5E5', inset: 1 / 6 },
} satisfies Record<string, { src: string; background?: string; inset?: number }>

/** Card-network mark for account picker triggers and list rows. */
export function AccountNetworkMark({
  account,
  muted = false,
  iconSize = 15,
  className,
}: {
  account: AccountNetworkMarkAccount
  /** Soften the generic card mark in dropdown lists; pills keep full contrast. */
  muted?: boolean
  /** Shared diameter for circular brands and size for the generic card. */
  iconSize?: number | string
  className?: string
}) {
  const network = resolveCardNetwork(account?.card_network, account?.name ?? '')
  if (!account || network === 'generic') {
    return (
      <HugeiconsIcon
        icon={CreditCardIcon}
        size={iconSize}
        strokeWidth={1.7}
        className={cn('shrink-0', muted ? 'text-zinc-300' : 'text-zinc-700', className)}
        aria-hidden
      />
    )
  }
  const artwork: { src: string; background?: string; inset?: number } =
    ACCOUNT_NETWORK_ARTWORK[network]
  return (
    <img
      src={artwork.src}
      alt=""
      aria-hidden
      draggable={false}
      data-card-network={network}
      data-account-network-avatar=""
      className={cn('shrink-0 select-none rounded-full object-contain', className)}
      style={{
        width: iconSize,
        height: iconSize,
        boxSizing: 'border-box',
        backgroundColor: artwork.background,
        padding:
          typeof iconSize === 'number'
            ? iconSize * (artwork.inset ?? 0)
            : `calc(${iconSize} * ${artwork.inset ?? 0})`,
      }}
    />
  )
}
