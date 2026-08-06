import { cn } from '@/lib/utils'
import type { CSSProperties, ReactNode } from 'react'
import { AccountNetworkMark } from './AccountNetworkMark'
import { CardNetworkLogo } from './CardNetworkLogo'
import { resolveCardNetwork } from './cardNetwork'

export type VestryAccountPillSize = 'xs' | 'sm' | 'inline'
export type VestryAccountPillVariant = 'masked' | 'account'

const SIZE_CLASS: Record<VestryAccountPillSize, string> = {
  xs: 'text-zinc-900',
  sm: 'text-zinc-900',
  inline: 'text-zinc-900',
}

export const VESTRY_ACCOUNT_PILL_SCALE_FROM_SM: Record<VestryAccountPillSize, number> = {
  xs: 10 / 12,
  sm: 1,
  inline: 13 / 12,
}

export const VESTRY_ACCOUNT_PILL_ICON_SIZE: Record<VestryAccountPillSize, number> = {
  xs: 11,
  sm: 14,
  inline: 15,
}

export const VESTRY_ACCOUNT_PILL_SM_METRICS = {
  fontSize: 12,
  lineHeight: 16,
  fontWeight: 500,
  gap: 4.5,
  paddingBlock: 2,
  paddingInlineStart: 7,
  paddingInlineEnd: 8,
  logoPaintedHeight: 9.5,
} as const

export function vestryAccountPillStyle(
  size: VestryAccountPillSize,
  {
    selection = false,
    compactTrailing = false,
  }: { selection?: boolean; compactTrailing?: boolean } = {}
): CSSProperties {
  const scale = VESTRY_ACCOUNT_PILL_SCALE_FROM_SM[size]
  const selectionEndPadding = VESTRY_ACCOUNT_PILL_SM_METRICS.paddingInlineStart - 2
  const compactTrailingEndPadding = VESTRY_ACCOUNT_PILL_SM_METRICS.paddingInlineStart - 4

  return {
    height: 'auto',
    fontSize: VESTRY_ACCOUNT_PILL_SM_METRICS.fontSize * scale,
    lineHeight: `${VESTRY_ACCOUNT_PILL_SM_METRICS.lineHeight * scale}px`,
    fontWeight: VESTRY_ACCOUNT_PILL_SM_METRICS.fontWeight,
    gap: VESTRY_ACCOUNT_PILL_SM_METRICS.gap * scale,
    paddingBlock: VESTRY_ACCOUNT_PILL_SM_METRICS.paddingBlock * scale,
    paddingInlineStart: VESTRY_ACCOUNT_PILL_SM_METRICS.paddingInlineStart * scale,
    paddingInlineEnd:
      (compactTrailing
        ? compactTrailingEndPadding
        : selection
          ? selectionEndPadding
          : VESTRY_ACCOUNT_PILL_SM_METRICS.paddingInlineEnd) * scale,
  }
}

export function vestryAccountLogoPaintedHeight(size: VestryAccountPillSize): number {
  return VESTRY_ACCOUNT_PILL_SM_METRICS.logoPaintedHeight * VESTRY_ACCOUNT_PILL_SCALE_FROM_SM[size]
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
  style,
  logoClassName,
  logoPaintedHeight,
  textClassName,
  last4ClassName,
  compactLast4 = false,
  trailing,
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
  style?: CSSProperties
  logoClassName?: string
  /** Visible brand-artwork height; normalizes differing source SVG viewBoxes centrally. */
  logoPaintedHeight?: number
  textClassName?: string
  last4ClassName?: string
  /** Drop the decorative mask when the pill is rendered in a constrained table cell. */
  compactLast4?: boolean
  /** Optional control affordance rendered after the account identity, such as a selection chevron. */
  trailing?: ReactNode
  fallbackToText?: boolean
}) {
  const accountLabel = (accountName?.trim() || value?.trim() || '').trim()
  const resolvedNetwork = resolveCardNetwork(network, accountLabel)
  const resolvedLogoPaintedHeight = logoPaintedHeight ?? vestryAccountLogoPaintedHeight(size)
  const resolvedStyle = { ...vestryAccountPillStyle(size), ...style }

  if (variant === 'account') {
    const maskedLast4 = formatMaskedCardLast4(cardLast4)
    if (!accountLabel && !maskedLast4) return null

    return (
      <span
        data-slot="vestry-account-pill"
        style={resolvedStyle}
        className={cn(
          'inline-flex min-w-0 max-w-full items-center overflow-hidden rounded-full border border-zinc-200/70 bg-white',
          SIZE_CLASS[size],
          interactive && 'transition-colors group-hover:border-zinc-300 group-hover:bg-zinc-50',
          muted &&
            'border-zinc-200/50 bg-zinc-50 text-zinc-400 group-hover:border-zinc-200/50 group-hover:bg-zinc-50',
          className
        )}
      >
        <AccountNetworkMark
          account={{ name: accountLabel || null, card_network: network }}
          iconSize={VESTRY_ACCOUNT_PILL_ICON_SIZE[size]}
          paintedHeight={resolvedLogoPaintedHeight}
          className={cn(muted && 'opacity-45 grayscale', logoClassName)}
        />
        {accountLabel ? (
          <span className={cn('min-w-0 max-w-[16rem] flex-1 truncate', textClassName)}>
            {accountLabel}
          </span>
        ) : null}
        {maskedLast4 ? (
          <span
            className={cn(
              'shrink-0 font-normal tracking-[0.025em] text-zinc-400 tabular-nums',
              last4ClassName
            )}
          >
            {compactLast4 ? maskedLast4.slice(-4) : maskedLast4}
          </span>
        ) : null}
        {trailing ? <span className="inline-flex shrink-0 items-center">{trailing}</span> : null}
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
      style={resolvedStyle}
      className={cn(
        'inline-flex min-w-0 max-w-full items-center overflow-hidden rounded-full border border-zinc-200/70 bg-white',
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
          paintedHeight={resolvedLogoPaintedHeight}
          className={cn(muted && 'opacity-45 grayscale', logoClassName)}
        />
      ) : null}
      <span className={cn(textClassName, last4ClassName)}>{displayValue}</span>
      {trailing ? <span className="inline-flex shrink-0 items-center">{trailing}</span> : null}
    </span>
  )
}
