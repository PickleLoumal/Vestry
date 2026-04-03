import { cn } from '@/lib/utils'
import emvChipUrl from '@/assets/cards/emv-chip.png'
import mastercardSymbolUrl from '@/assets/cards/mastercard-symbol.svg'
import visaLogoUrl from '@/assets/cards/visa-logo.svg'

export type CardNetwork = 'visa' | 'mastercard' | 'generic'

interface CreditCardVisualProps {
  balance: number
  currencyCode: string
  network?: CardNetwork
  className?: string
}

/** Fallback when `card_network` is missing (older API) or unknown. */
export function inferCardNetwork(name: string): CardNetwork {
  const normalized = name.toLowerCase()
  if (normalized.includes('visa')) return 'visa'
  if (normalized.includes('mastercard') || normalized.includes('master')) return 'mastercard'
  return 'generic'
}

/** Prefer persisted `account.card_network`; fall back to name heuristics. */
export function resolveCardNetwork(
  fromApi: string | null | undefined,
  name: string
): CardNetwork {
  if (fromApi === 'visa' || fromApi === 'mastercard' || fromApi === 'generic') {
    return fromApi
  }
  return inferCardNetwork(name)
}

function CardChip() {
  return (
    <img
      src={emvChipUrl}
      alt=""
      width={82}
      height={50}
      draggable={false}
      className="h-[30px] w-auto select-none"
    />
  )
}

function VisaLogo() {
  return (
    <img
      src={visaLogoUrl}
      alt=""
      width={72}
      height={24}
      draggable={false}
      className="h-[22px] w-auto select-none opacity-95"
    />
  )
}

function MastercardLogo() {
  return (
    <img
      src={mastercardSymbolUrl}
      alt=""
      width={152}
      height={108}
      draggable={false}
      className="h-full w-auto max-w-none shrink-0 select-none object-contain object-right opacity-95"
    />
  )
}

function GenericNetworkMark() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      className="h-[22px] w-[34px] text-white/85"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
    >
      <rect x="2.25" y="5" width="19.5" height="14" rx="2.25" />
      <path d="M2.25 10.25h19.5" />
    </svg>
  )
}

export function CreditCardVisual({
  balance,
  currencyCode,
  network = 'generic',
  className,
}: CreditCardVisualProps) {
  const formattedBalance = new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: currencyCode,
  }).format(balance)

  return (
    <div
      className={cn(
        'relative w-full overflow-hidden rounded-[10px] bg-black p-6 text-white shadow-xl',
        // ISO 7810 ID-1 width:height ≈ 85.60 : 53.98 (~1.586)
        'aspect-[85.6/53.98]',
        className
      )}
    >
      {/* Chip */}
      <div className="absolute left-6 top-[45%] -translate-y-1/2 opacity-95">
        <CardChip />
      </div>

      {/* Balance */}
      <div className="absolute bottom-6 left-6 space-y-1">
        <div className="text-xs text-white/60">Current balance</div>
        <div className="text-2xl font-semibold tracking-tight">
          {formattedBalance}
        </div>
      </div>

      {/* Network Logo */}
      <div className="absolute bottom-6 right-6 flex h-8 items-center justify-end">
        {network === 'visa' && <VisaLogo />}
        {network === 'mastercard' && <MastercardLogo />}
        {network === 'generic' && <GenericNetworkMark />}
      </div>
    </div>
  )
}
