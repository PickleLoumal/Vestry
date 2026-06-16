import mastercardSymbolUrl from '@/assets/cards/mastercard-symbol.svg'
import unionpayLogoUrl from '@/assets/cards/unionpay-logo.svg'
import visaLogoUrl from '@/assets/cards/visa-logo.svg'
import { cn } from '@/lib/utils'
import type { CardNetwork } from './cardNetwork'

type CardNetworkLogoSurface = 'light' | 'dark'

interface CardNetworkLogoProps {
  network: CardNetwork
  surface?: CardNetworkLogoSurface
  className?: string
}

export function CardNetworkLogo({ network, surface = 'light', className }: CardNetworkLogoProps) {
  if (network === 'visa') {
    return (
      <img
        src={visaLogoUrl}
        alt=""
        draggable={false}
        aria-hidden
        data-card-network={network}
        className={cn(
          'w-auto select-none opacity-90',
          surface === 'dark' && 'brightness-0 invert',
          className ?? 'h-4'
        )}
      />
    )
  }

  if (network === 'mastercard') {
    return (
      <img
        src={mastercardSymbolUrl}
        alt=""
        draggable={false}
        aria-hidden
        data-card-network={network}
        className={cn('w-auto select-none opacity-90', className ?? 'h-7')}
      />
    )
  }

  if (network === 'unionpay') {
    return (
      <img
        src={unionpayLogoUrl}
        alt=""
        draggable={false}
        aria-hidden
        data-card-network={network}
        className={cn('w-auto select-none opacity-95', className ?? 'h-7')}
      />
    )
  }

  return null
}
