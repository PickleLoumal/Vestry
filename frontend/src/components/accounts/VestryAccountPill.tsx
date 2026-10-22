import { cn } from '@/lib/utils'
import type { CSSProperties, ReactNode } from 'react'
import { AccountNetworkMark } from './AccountNetworkMark'
import { resolveCardNetwork } from './cardNetwork'

export type VestryAccountPillSize = 'xs' | 'sm' | 'inline'
export type VestryAccountPillVariant = 'masked' | 'account'

const SIZE_CLASS: Record<VestryAccountPillSize, string> = {
  xs: 'text-foreground',
  sm: 'text-foreground',
  inline: 'text-foreground',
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
    // Scale the complete original 27⅓px pill to a compact 24px height.
    // Zoom participates in layout and scales artwork, border and shadow too.
    zoom: size === 'inline' ? 24 / (16 * (13 / 12) + 8 + 2) : undefined,
    fontSize: VESTRY_ACCOUNT_PILL_SM_METRICS.fontSize * scale,
    lineHeight: `${VESTRY_ACCOUNT_PILL_SM_METRICS.lineHeight * scale}px`,
    fontWeight: `calc(${VESTRY_ACCOUNT_PILL_SM_METRICS.fontWeight} + var(--vestry-font-weight-offset, 0))`,
    gap: VESTRY_ACCOUNT_PILL_SM_METRICS.gap * scale,
    paddingBlock: size === 'inline' ? 4 : VESTRY_ACCOUNT_PILL_SM_METRICS.paddingBlock * scale,
    boxShadow:
      size === 'inline'
        ? '0 1px 2px rgba(0, 0, 0, 0.04), 0 2px 6px rgba(0, 0, 0, 0.05)'
        : undefined,
    paddingInlineStart: VESTRY_ACCOUNT_PILL_SM_METRICS.paddingInlineStart * scale,
    paddingInlineEnd:
      (compactTrailing
        ? compactTrailingEndPadding
        : selection
          ? selectionEndPadding
          : VESTRY_ACCOUNT_PILL_SM_METRICS.paddingInlineEnd) * scale,
  }
}

export function formatMaskedCardLast4(last4: string | null | undefined): string | null {
  const digits = last4?.replace(/\D/g, '').slice(-4) ?? ''
  return digits.length === 4 ? `•••• ${digits}` : null
}

function AccountPillValue({ value, size }: { value: string; size: VestryAccountPillSize }) {
  if (size !== 'inline' || !value.startsWith('•••• ')) return <>{value}</>
  return (
    <span
      data-slot="account-mask-value"
      className="ms-[0.2em] inline-flex items-center gap-[0.25em] align-middle leading-none"
    >
      <svg
        data-slot="account-mask-dots"
        aria-hidden="true"
        focusable="false"
        viewBox="0 0 31 20"
        preserveAspectRatio="xMidYMid meet"
        className="block shrink-0"
        style={{ width: '1.55em', height: '1em' }}
        fill="currentColor"
      >
        {[2, 11, 20, 29].map((cx) => (
          <circle key={cx} cx={cx} cy="10" r="2" />
        ))}
      </svg>
      <span className="sr-only">{'•••• '}</span>
      <span data-slot="account-last4" className="leading-none">
        {value.slice(5)}
      </span>
    </span>
  )
}

export function VestryAccountLast4({
  cardLast4,
  size = 'sm',
  compact = false,
  className,
}: {
  cardLast4?: string | null
  size?: VestryAccountPillSize
  compact?: boolean
  className?: string
}) {
  const maskedLast4 = formatMaskedCardLast4(cardLast4)
  if (!maskedLast4) return null
  const scale = VESTRY_ACCOUNT_PILL_SCALE_FROM_SM[size]
  return (
    <span
      className={cn('shrink-0 text-subtle', className)}
      style={{
        // Match the transaction list's font-sans even inside an Inter composer.
        // Own these metrics so compact chat typography cannot reset the tail.
        fontFamily: 'var(--font-sans)',
        fontSize: VESTRY_ACCOUNT_PILL_SM_METRICS.fontSize * scale,
        lineHeight: `${VESTRY_ACCOUNT_PILL_SM_METRICS.lineHeight * scale}px`,
        fontWeight: 'var(--font-weight-normal)',
        letterSpacing: '0.025em',
        fontVariantNumeric: 'tabular-nums',
        fontFeatureSettings: '"lnum", "tnum"',
      }}
    >
      <AccountPillValue value={compact ? maskedLast4.slice(-4) : maskedLast4} size={size} />
    </span>
  )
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
  textClassName,
  last4ClassName,
  compactLast4 = false,
  leading,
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
  textClassName?: string
  last4ClassName?: string
  /** Drop the decorative mask when the pill is rendered in a constrained table cell. */
  compactLast4?: boolean
  /** Optional account preview replacing the network mark. */
  leading?: ReactNode
  /** Optional control affordance rendered after the account identity, such as a selection chevron. */
  trailing?: ReactNode
  fallbackToText?: boolean
}) {
  const accountLabel = (accountName?.trim() || value?.trim() || '').trim()
  const resolvedNetwork = resolveCardNetwork(network, accountLabel)
  const resolvedStyle = { ...vestryAccountPillStyle(size), ...style }

  if (variant === 'account') {
    const maskedLast4 = formatMaskedCardLast4(cardLast4)
    if (!accountLabel && !maskedLast4) return null

    return (
      <span
        data-slot="vestry-account-pill"
        style={resolvedStyle}
        className={cn(
          'inline-flex min-w-0 max-w-full items-center overflow-hidden rounded-full border border-border/70 bg-background',
          SIZE_CLASS[size],
          interactive && 'transition-colors group-hover:border-border-strong group-hover:bg-surface-soft',
          muted &&
            'border-border/50 bg-surface-soft text-subtle group-hover:border-border/50 group-hover:bg-surface-soft',
          className
        )}
      >
        {leading ?? (
          <AccountNetworkMark
            account={{ name: accountLabel || null, card_network: network }}
            iconSize={VESTRY_ACCOUNT_PILL_ICON_SIZE[size]}
            className={cn(muted && 'opacity-45 grayscale', logoClassName)}
          />
        )}
        {accountLabel ? (
          <span className={cn('min-w-0 max-w-[16rem] flex-1 truncate', textClassName)}>
            {accountLabel}
          </span>
        ) : null}
        <VestryAccountLast4
          cardLast4={cardLast4}
          size={size}
          compact={compactLast4}
          className={last4ClassName}
        />
        {trailing ? <span className="inline-flex shrink-0 items-center">{trailing}</span> : null}
      </span>
    )
  }

  const displayValue = formatAccountCardPillLabel({ value, cardLast4 })
  if (!displayValue) return null

  if (resolvedNetwork === 'generic' && fallbackToText && leading == null) {
    return <>{displayValue}</>
  }

  return (
    <span
      data-slot="vestry-account-pill"
      style={resolvedStyle}
      className={cn(
        'inline-flex min-w-0 max-w-full items-center overflow-hidden rounded-full border border-border/70 bg-background',
        SIZE_CLASS[size],
        interactive && 'transition-colors group-hover:border-border-strong group-hover:bg-surface-soft',
        muted &&
          'border-border/50 bg-surface-soft text-subtle group-hover:border-border/50 group-hover:bg-surface-soft',
        className
      )}
    >
      {leading ??
        (resolvedNetwork !== 'generic' ? (
          <AccountNetworkMark
            account={{ name: accountLabel || null, card_network: resolvedNetwork }}
            iconSize={VESTRY_ACCOUNT_PILL_ICON_SIZE[size]}
            className={cn(muted && 'opacity-45 grayscale', logoClassName)}
          />
        ) : null)}
      <span className={cn(textClassName, last4ClassName)}>
        <AccountPillValue value={displayValue} size={size} />
      </span>
      {trailing ? <span className="inline-flex shrink-0 items-center">{trailing}</span> : null}
    </span>
  )
}
