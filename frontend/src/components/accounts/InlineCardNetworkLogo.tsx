import amex from '@/assets/cards/amex-logo.svg'
import jcb from '@/assets/cards/jcb-emblem-color.png'
import mastercard from '@/assets/cards/mastercard-symbol.svg'
import unionpay from '@/assets/cards/unionpay-logo.svg'
import visa from '@/assets/cards/visa-logo.svg'
import type { CardNetwork } from './cardNetwork'

// Alpha bounds measured from the source artwork, rasterized at 1400px wide
// for SVGs (native resolution for JCB). Exclude transparent artwork padding
// so 1cap describes the visible mark, rather than its source canvas.
const artwork = {
  visa: { src: visa, width: 1400, height: 467, bounds: [8, 6, 1380, 446] },
  mastercard: { src: mastercard, width: 1400, height: 993, bounds: [164, 165, 1071, 662] },
  amex: { src: amex, width: 1400, height: 1400, bounds: [114, 326, 1172, 750] },
  unionpay: { src: unionpay, width: 1400, height: 875, bounds: [0, 0, 1398, 875] },
  jcb: { src: jcb, width: 1183, height: 888, bounds: [0, 0, 1183, 888] },
} as const

/** Brand artwork sized to the adjacent text's cap height, without avatar frames. */
export function InlineCardNetworkLogo({ network }: { network: Exclude<CardNetwork, 'generic'> }) {
  const mark = artwork[network]
  return (
    <svg
      viewBox={mark.bounds.join(' ')}
      width={mark.bounds[2]}
      height={mark.bounds[3]}
      aria-hidden
      focusable="false"
      data-card-network={network}
      className={`h-[1cap] w-auto shrink-0 overflow-hidden ${network === 'visa' ? 'dark:brightness-0 dark:invert' : ''}`}
    >
      <image href={mark.src} width={mark.width} height={mark.height} />
    </svg>
  )
}
