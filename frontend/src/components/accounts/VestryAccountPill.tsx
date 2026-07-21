import { cn } from '@/lib/utils'
import { AccountNetworkMark } from './AccountNetworkMark'
import { CardNetworkLogo } from './CardNetworkLogo'
import { resolveCardNetwork } from './cardNetwork'

export type VestryAccountPillSize = 'xs' | 'sm' | 'inline'
export type VestryAccountPillVariant = 'masked' | 'account'

const SIZE_CLASS: Record<VestryAccountPillSize, string> = {
  xs: 'gap-1 px-1.5 py-px text-[10px] font-normal leading-none text-muted-foreground',
  sm: 'gap-1.5 px-2 py-0.5 text-xs font-medium text-zinc-900',
  inline: 'h-6 gap-1.5 px-2.5 text-[13px] font-normal leading-none text-zinc-900',
}

const defaultLogoClassName = (size: VestryAccountPillSize, network: string): string => {
  if (size === 'xs') {
    if (network === 'visa') return 'h-1.5 shrink-0'
    if (network === 'amex' || network === 'jcb') return 'h-2.5 shrink-0'
    if (network === 'unionpay') return 'h-2 shrink-0'
    return 'h-2.5 shrink-0'
  }
  if (size === 'inline') return 'size-[15px] shrink-0'
  if (network === 'visa') return 'h-2.5 shrink-0'
  if (network === 'amex' || network === 'jcb') return 'h-4 shrink-0'
  if (network === 'unionpay') return 'h-3 shrink-0'
  return 'h-3.5 shrink-0'
}

export function formatMaskedCardLast4(last4: string | null | undefined): string | null {
  const digits = last4?.replace(/\D/g, '').slice(-4) ?? ''
  return digits.length === 4 ? `•••• ${digits}` : null
}

export function formatAccountCardPillLabel({
  value,
  cardLast4,
}: {
  value?: string | null
  cardLast4?: string | null
}): string | null {
  const maskedLast4 = formatMaskedCardLast4(cardLast4)
  if (maskedLast4) return maskedLast4

  const raw = value?.trim()
  if (!raw) return null

  const last4 = raw.match(/(\d{4})\D*$/)?.[1]
  return last4 ? `•••• ${last4}` : raw
}

/**
 * Canonical Vestry account identity pill.
 *
 * Owns the network mark, account label, masked last four, and the compact
 * geometry used by inline mentions and ledger surfaces. Interactive consumers
 * provide the outer button while this component keeps the visible pill state
 * consistent.
 */
export function VestryAccountPill({
  value,
  cardLast4,
  network,
  accountName,
  size = 'sm',
  variant = 'masked',
  interactive = false,
  muted = false,
  className,
  logoClassName,
  textClassName,
  fallbackToText = true,
}: {
  value?: string | null
  cardLast4?: string | null
  network?: string | null
  accountName?: string | null
  size?: VestryAccountPillSize
  variant?: VestryAccountPillVariant
  interactive?: boolean
  muted?: boolean
  className?: string
  logoClassName?: string
  textClassName?: string
  fallbackToText?: boolean
}) {
  const accountLabel = (accountName?.trim() || value?.trim() || '').trim()
  const resolvedNetwork = resolveCardNetwork(network, accountLabel)

  if (variant === 'account') {
    const maskedLast4 = formatMaskedCardLast4(cardLast4)
    if (!accountLabel && !maskedLast4) return null

    return (
      <span
        data-slot="vestry-account-pill"
        className={cn(
          'inline-flex min-w-0 items-center rounded-full border border-zinc-200/70 bg-white',
          SIZE_CLASS[size],
          interactive && 'transition-colors group-hover:border-zinc-300 group-hover:bg-zinc-50',
          muted &&
            'border-zinc-200/50 bg-zinc-50 text-zinc-400 group-hover:border-zinc-200/50 group-hover:bg-zinc-50',
          className
        )}
      >
        <AccountNetworkMark
          account={{ name: accountLabel || null, card_network: network }}
          iconSize={size === 'xs' ? 11 : size === 'inline' ? 15 : 14}
          className={cn(
            resolvedNetwork !== 'generic' ? defaultLogoClassName(size, resolvedNetwork) : undefined,
            muted && 'opacity-45 grayscale',
            logoClassName
          )}
        />
        {accountLabel ? (
          <span className={cn('min-w-0 max-w-[16rem] truncate', textClassName)}>
            {accountLabel}
          </span>
        ) : null}
        {maskedLast4 ? <span className="shrink-0 text-zinc-400">{maskedLast4}</span> : null}
      </span>
    )
  }

  const displayValue = formatAccountCardPillLabel({ value, cardLast4 })
  if (!displayValue) return null

  if (resolvedNetwork === 'generic' && fallbackToText) {
    return <>{displayValue}</>
  }

  return (
    <span
      data-slot="vestry-account-pill"
      className={cn(
        'inline-flex items-center rounded-full border border-zinc-200/70 bg-white',
        SIZE_CLASS[size],
        interactive && 'transition-colors group-hover:border-zinc-300 group-hover:bg-zinc-50',
        muted &&
          'border-zinc-200/50 bg-zinc-50 text-zinc-400 group-hover:border-zinc-200/50 group-hover:bg-zinc-50',
        className
      )}
    >
      {resolvedNetwork !== 'generic' ? (
        <CardNetworkLogo
          network={resolvedNetwork}
          tone="brand"
          className={cn(
            defaultLogoClassName(size, resolvedNetwork),
            muted && 'opacity-45 grayscale',
            logoClassName
          )}
        />
      ) : null}
      <span className={textClassName}>{displayValue}</span>
    </span>
  )
}
