import { cn } from '@/lib/utils'
import { AccountNetworkMark } from './AccountNetworkMark'
import { CardNetworkLogo } from './CardNetworkLogo'
import { resolveCardNetwork } from './cardNetwork'

type AccountCardPillSize = 'xs' | 'sm'
type AccountCardPillVariant = 'masked' | 'account'

const SIZE_CLASS: Record<AccountCardPillSize, string> = {
  xs: 'gap-1 px-1.5 py-px text-[10px] font-normal leading-none text-muted-foreground',
  sm: 'gap-1.5 px-2 py-0.5 text-xs font-medium text-zinc-900',
}

const defaultLogoClassName = (size: AccountCardPillSize, network: string): string => {
  if (size === 'xs') {
    if (network === 'visa') return 'h-1.5 shrink-0'
    if (network === 'amex' || network === 'jcb') return 'h-2.5 shrink-0'
    if (network === 'unionpay') return 'h-2 shrink-0'
    return 'h-2.5 shrink-0'
  }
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

export function AccountCardPill({
  value,
  cardLast4,
  network,
  accountName,
  size = 'sm',
  variant = 'masked',
  className,
  logoClassName,
  textClassName,
  fallbackToText = true,
}: {
  value?: string | null
  cardLast4?: string | null
  network?: string | null
  accountName?: string | null
  size?: AccountCardPillSize
  variant?: AccountCardPillVariant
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
        className={cn(
          'inline-flex min-w-0 items-center rounded-full border border-zinc-200/70 bg-white',
          SIZE_CLASS[size],
          className
        )}
      >
        {/* Always show a leading mark — issuer logo or wallet icon (never text-only). */}
        <AccountNetworkMark
          account={{ name: accountLabel || null, card_network: network }}
          iconSize={size === 'xs' ? 11 : 14}
          className={cn(
            resolvedNetwork !== 'generic'
              ? defaultLogoClassName(size, resolvedNetwork)
              : undefined,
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
      className={cn(
        'inline-flex items-center rounded-full border border-zinc-200/70 bg-white',
        SIZE_CLASS[size],
        className
      )}
    >
      {resolvedNetwork !== 'generic' ? (
        <CardNetworkLogo
          network={resolvedNetwork}
          tone="brand"
          className={cn(defaultLogoClassName(size, resolvedNetwork), logoClassName)}
        />
      ) : null}
      <span className={textClassName}>{displayValue}</span>
    </span>
  )
}
