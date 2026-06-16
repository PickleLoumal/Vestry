import mastercardSymbolUrl from '@/assets/cards/mastercard-symbol.svg'
import unionpayLogoUrl from '@/assets/cards/unionpay-logo.svg'
import unionpayMonochromeLogoUrl from '@/assets/cards/unionpay-monochrome-logo.png'
import visaLogoUrl from '@/assets/cards/visa-logo.svg'
import { cn } from '@/lib/utils'
import type { CardNetwork } from './cardNetwork'

type CardNetworkLogoSurface = 'light' | 'dark'
type CardNetworkLogoTone = 'brand' | 'silver'

interface CardNetworkLogoProps {
  network: CardNetwork
  surface?: CardNetworkLogoSurface
  tone?: CardNetworkLogoTone
  className?: string
}

export function CardNetworkLogo({
  network,
  surface = 'light',
  tone = 'brand',
  className,
}: CardNetworkLogoProps) {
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
        src={tone === 'silver' ? unionpayMonochromeLogoUrl : unionpayLogoUrl}
        alt=""
        draggable={false}
        aria-hidden
        data-card-network={network}
        data-card-logo-tone={tone}
        className={cn(
          'w-auto select-none',
          tone === 'silver' ? 'opacity-90' : 'opacity-95',
          className ?? 'h-7'
        )}
      />
    )
  }

  return null
}
