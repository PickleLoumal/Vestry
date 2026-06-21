import { cn } from '@/lib/utils'
import { formatCellValue } from './formatters'

const MONEY_VALUE_RE = /^([+\-−]?)([\d,]+)(\.\d+)?(?:\s+(\S+))?$/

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

export function moneyDisplayString(amount: number, currency: string, sign = ''): string {
  return `${sign}${formatCellValue('amount', Math.abs(amount))} ${currency}`
}

export function MoneyParts({
  amount,
  currency,
  sign = '',
  className,
  integerClassName,
  minorClassName,
  currencyClassName,
  lineThrough = false,
  lineThroughClassName,
}: {
  amount: number
  currency: string
  sign?: string
  className?: string
  integerClassName?: string
  minorClassName?: string
  currencyClassName?: string
  lineThrough?: boolean
  lineThroughClassName?: string
}) {
  return (
    <MoneyDisplayParts
      value={moneyDisplayString(amount, currency, sign)}
      className={className}
      integerClassName={integerClassName}
      minorClassName={minorClassName}
      currencyClassName={currencyClassName}
      lineThrough={lineThrough}
      lineThroughClassName={lineThroughClassName}
    />
  )
}

export function MoneyDisplayParts({
  value,
  className,
  integerClassName,
  minorClassName,
  currencyClassName,
  lineThrough = false,
  lineThroughClassName,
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
}) {
  if (!value) return <>—</>

  const parts = splitMoneyDisplayValue(value)
  if (!parts) return <>{value}</>

  const minorClasses = cn('text-[0.78em] leading-none tracking-normal text-current', minorClassName)
  const currencyClasses = cn(minorClasses, 'font-normal', currencyClassName)

  return (
    <span
      className={cn('whitespace-nowrap tabular-nums', lineThrough && 'relative', className)}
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
