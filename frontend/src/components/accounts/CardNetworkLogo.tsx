import amexLogoUrl from '@/assets/cards/amex-logo.svg'
import jcbLogoUrl from '@/assets/cards/jcb-emblem-color.png'
import mastercardSymbolUrl from '@/assets/cards/mastercard-symbol.svg'
import unionpayLogoUrl from '@/assets/cards/unionpay-logo.svg'
import unionpayMonochromeLogoUrl from '@/assets/cards/unionpay-monochrome-logo.png'
import visaLogoUrl from '@/assets/cards/visa-logo.svg'
import { cn } from '@/lib/utils'
import type { CardNetwork } from './cardNetwork'

type CardNetworkLogoSurface = 'light' | 'dark'
type CardNetworkLogoTone = 'brand' | 'silver' | 'mono'

interface CardNetworkLogoProps {
  network: CardNetwork
  surface?: CardNetworkLogoSurface
  tone?: CardNetworkLogoTone
  className?: string
}

type CardNetworkLogoPresentation = {
  src: string
  defaultHeightClassName: string
  opacityClassName: string
  invertOnDark: boolean
}

function getCardNetworkLogoPresentation(
  network: Exclude<CardNetwork, 'generic'>,
  tone: CardNetworkLogoTone
): CardNetworkLogoPresentation {
  switch (network) {
    case 'visa':
      return {
        src: visaLogoUrl,
        defaultHeightClassName: 'h-4',
        opacityClassName: 'opacity-90',
        invertOnDark: true,
      }
    case 'mastercard':
      return {
        src: mastercardSymbolUrl,
        defaultHeightClassName: 'h-7',
        opacityClassName: 'opacity-90',
        invertOnDark: false,
      }
    case 'amex':
      return {
        src: amexLogoUrl,
        defaultHeightClassName: 'h-7',
        opacityClassName: 'opacity-90',
        invertOnDark: true,
      }
    case 'unionpay':
      return {
        src: tone === 'silver' ? unionpayMonochromeLogoUrl : unionpayLogoUrl,
        defaultHeightClassName: 'h-7',
        opacityClassName: tone === 'silver' ? 'opacity-90' : 'opacity-95',
        invertOnDark: false,
      }
    case 'jcb':
      return {
        src: jcbLogoUrl,
        defaultHeightClassName: 'h-7',
        opacityClassName: 'opacity-90',
        invertOnDark: false,
      }
  }
}

export function CardNetworkLogo({
  network,
  surface = 'light',
  tone = 'brand',
  className,
}: CardNetworkLogoProps) {
  if (network === 'generic') return null

  const presentation = getCardNetworkLogoPresentation(network, tone)
  return (
    <img
      src={presentation.src}
      alt=""
      draggable={false}
      aria-hidden
      data-card-network={network}
      data-card-logo-tone={network === 'unionpay' || tone === 'mono' ? tone : undefined}
      className={cn(
        'w-auto select-none',
        presentation.opacityClassName,
        tone === 'mono' && 'grayscale',
        surface === 'dark' && presentation.invertOnDark && 'brightness-0 invert',
        className ?? presentation.defaultHeightClassName
      )}
    />
  )
}
