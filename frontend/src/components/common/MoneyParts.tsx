import { type FormatCurrencyOptions, cn } from '@/lib/utils'
import NumberFlow from '@number-flow/react'
import { MoneyPrivacy, type MoneyPrivacyMode } from './MoneyPrivacy'

// Shared by the account-detail headline and the animated repayment amount.
export const ACCOUNT_BALANCE_TYPOGRAPHY = 'font-sans font-normal tracking-tight tabular-nums'

const MONEY_VALUE_RE = /^([+\-−]?)([\d,]+)(\.\d+)?(?:\s+(\S+))?$/

/**
 * Matches static MoneyDisplayParts fraction typography via NumberFlow shadow
 * parts. Font-size only — never override line-height here: NumberFlow computes
 * digit-roll offsets from its own `--number-flow-char-height`. Currency is a
 * sibling span (not `suffix`) so color/weight match the static path.
 *
 * Do not put `[font-weight:inherit]` on the root: when callers pass
 * `vestry-type-money` on this element, inherit would override the money-role
 * weight/tracking (300 / −0.02em). Digits inherit those from the root; fraction
 * and currency keep `tracking-normal` at 0.78em so the unit does not stretch.
 */
const MONEY_FLOW_ROOT = 'whitespace-nowrap tabular-nums'

const MONEY_FLOW_FRACTION_PARTS =
  // NumberFlow is a custom element — inherit weight/tracking from the money root.
  '[font-weight:inherit] [letter-spacing:inherit] ' +
  '[&::part(fraction)]:text-[0.78em] [&::part(fraction)]:tracking-normal ' +
  '[&::part(decimal)]:text-[0.78em] [&::part(decimal)]:tracking-normal'

const MONEY_PARTS_MINOR = 'text-[0.78em] leading-none tracking-normal text-current'

export type MoneyDisplayPartsValue = {
  sign: string
  integer: string
  fraction: string | null
  currency: string | null
}

export function splitMoneyDisplayValue(value: string): MoneyDisplayPartsValue | null {
  const match = value.trim().match(MONEY_VALUE_RE)
  if (!match) return null
  const [, sign, integer, fraction, currency] = match
  return {
    sign,
    integer,
    fraction: fraction ?? null,
    currency: currency ?? null,
  }
}

function normalizeMoneyValue(value: number, maximumFractionDigits: number): number {
  if (Object.is(value, -0) || value === 0) return 0
  const zeroDisplayThreshold = 0.5 / 10 ** maximumFractionDigits
  return Math.abs(value) < zeroDisplayThreshold ? 0 : value
}

export function normalizeMoneyCurrency(currency: string | null | undefined): string {
  const value = currency?.trim() ?? ''
  if (!value) return value

  const upper = value.toUpperCase()
  const compact = upper.replace(/\s+/g, '').replace('＄', '$').replace('￥', '¥')

  if (compact === 'HK$' || compact === 'HKD$') return 'HKD'
  if (compact === 'US$' || compact === 'USD$' || compact === '$') return 'USD'
  if (compact === 'CN¥' || compact === 'CNY¥' || compact === 'RMB' || compact === 'RMB¥') {
    return 'CNY'
  }
  if (compact === '¥') return 'CNY'

  return upper
}

// Intl.NumberFormat construction is expensive (locale data lookup); the
// journal renders hundreds of MoneyParts per frame, so reuse per digit config.
const numberFormatCache = new Map<string, Intl.NumberFormat>()

function getMoneyNumberFormat(minFD: number, maxFD: number): Intl.NumberFormat {
  const key = `${minFD}:${maxFD}`
  let format = numberFormatCache.get(key)
  if (!format) {
    format = new Intl.NumberFormat('en-HK', {
      minimumFractionDigits: minFD,
      maximumFractionDigits: maxFD,
    })
    numberFormatCache.set(key, format)
  }
  return format
}

export function moneyDisplayString(
  amount: number | string,
  currency: string | null | undefined,
  options?: FormatCurrencyOptions,
  sign = ''
): string {
  const minFD = options?.minimumFractionDigits ?? 0
  const maxFD = options?.maximumFractionDigits ?? minFD
  if (typeof amount === 'string') {
    const trimmed = amount.trim()
    const match = trimmed.match(/^([+\-−]?)(\d+)(?:\.(\d+))?$/)
    const normalizedCurrency = normalizeMoneyCurrency(currency)
    if (!match) return normalizedCurrency ? `${trimmed} ${normalizedCurrency}` : trimmed
    const [, sourceSign, integer, sourceFraction = ''] = match
    const integerWithGrouping = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
    const fraction = sourceFraction.padEnd(minFD, '0')
    const value = `${sign || sourceSign}${integerWithGrouping}${fraction ? `.${fraction}` : ''}`
    return normalizedCurrency ? `${value} ${normalizedCurrency}` : value
  }
  const value = normalizeMoneyValue(sign ? Math.abs(amount) : amount, maxFD)
  const number = getMoneyNumberFormat(minFD, maxFD).format(value)
  const normalizedCurrency = normalizeMoneyCurrency(currency)
  return normalizedCurrency ? `${sign}${number} ${normalizedCurrency}` : `${sign}${number}`
}

export function MoneyDisplayParts({
  value,
  className,
  integerClassName,
  minorClassName,
  currencyClassName,
  lineThrough = false,
  lineThroughClassName,
  privacyMode,
}: {
  value: string | null | undefined
  className?: string
  integerClassName?: string
  minorClassName?: string
  currencyClassName?: string
  /**
   * Renders a single geometry strike line spanning the whole value. Use this
   * instead of CSS `line-through`: a struck-through money value mixes font
   * sizes (the currency unit is `0.78em`), and native `text-decoration`
   * positions the line per text-run font metrics, producing a visibly stepped
   * line. A centered overlay stays straight regardless of unit size.
   */
  lineThrough?: boolean
  lineThroughClassName?: string
  privacyMode?: MoneyPrivacyMode
}) {
  if (!value) return <>—</>

  const parts = splitMoneyDisplayValue(value)
  if (!parts) return <>{value}</>

  const minorClasses = cn(MONEY_PARTS_MINOR, minorClassName)
  const currencyClasses = cn(minorClasses, currencyClassName)

  if (privacyMode)
    return (
      <MoneyPrivacy
        parts={parts}
        mode={privacyMode}
        className={cn(MONEY_FLOW_ROOT, className)}
        integerClassName={integerClassName}
        minorClassName={minorClasses}
        currencyClassName={currencyClasses}
      />
    )

  return (
    <span
      className={cn(MONEY_FLOW_ROOT, lineThrough && 'relative', className)}
      aria-label={value.trim()}
    >
      <span className={integerClassName}>
        {parts.sign}
        {parts.integer}
      </span>
      {parts.fraction ? <span className={minorClasses}>{parts.fraction}</span> : null}
      {parts.currency ? (
        <>
          {' '}
          <span className={currencyClasses}>{parts.currency}</span>
        </>
      ) : null}
      {lineThrough ? (
        <span
          aria-hidden
          className={cn(
            'pointer-events-none absolute inset-x-0 top-1/2 h-px -translate-y-1/2 bg-zinc-300',
            lineThroughClassName
          )}
        />
      ) : null}
    </span>
  )
}

export function MoneyParts({
  amount,
  currency,
  sign = '',
  options,
  className,
  integerClassName,
  minorClassName,
  currencyClassName,
  lineThrough = false,
  lineThroughClassName,
  animated = false,
  privacyMode,
}: {
  amount: number | string
  currency: string | null | undefined
  sign?: string
  options?: FormatCurrencyOptions
  className?: string
  integerClassName?: string
  minorClassName?: string
  currencyClassName?: string
  lineThrough?: boolean
  lineThroughClassName?: string
  /**
   * Digit-roll animation via NumberFlow, keeping MoneyParts typography
   * (smaller decimals; currency rendered as a matching sibling span).
   * Ignored when `lineThrough` is set.
   */
  animated?: boolean
  /** Source-restored digit-to-dot privacy transition, retaining MoneyParts formatting. */
  privacyMode?: MoneyPrivacyMode
}) {
  if (animated && !privacyMode && !lineThrough && typeof amount === 'number') {
    const minFD = options?.minimumFractionDigits ?? 0
    const maxFD = options?.maximumFractionDigits ?? minFD
    const value = normalizeMoneyValue(sign ? Math.abs(amount) : amount, maxFD)
    const code = normalizeMoneyCurrency(currency)
    const label = moneyDisplayString(amount, currency, options, sign)

    return (
      <span className={cn(MONEY_FLOW_ROOT, className)} aria-label={label.trim()}>
        <NumberFlow
          value={value}
          locales="en-HK"
          format={{
            minimumFractionDigits: minFD,
            maximumFractionDigits: maxFD,
          }}
          prefix={sign}
          className={cn('tabular-nums', MONEY_FLOW_FRACTION_PARTS, integerClassName)}
        />{' '}
        <span className={cn(MONEY_PARTS_MINOR, currencyClassName)}>{code}</span>
      </span>
    )
  }

  return (
    <MoneyDisplayParts
      value={moneyDisplayString(amount, currency, options, sign)}
      className={className}
      integerClassName={integerClassName}
      minorClassName={minorClassName}
      currencyClassName={currencyClassName}
      lineThrough={lineThrough}
      lineThroughClassName={lineThroughClassName}
      privacyMode={privacyMode}
    />
  )
}
