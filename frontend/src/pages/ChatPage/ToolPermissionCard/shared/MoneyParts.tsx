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
}: {
  amount: number
  currency: string
  sign?: string
  className?: string
  integerClassName?: string
  minorClassName?: string
  currencyClassName?: string
}) {
  return (
    <MoneyDisplayParts
      value={moneyDisplayString(amount, currency, sign)}
      className={className}
      integerClassName={integerClassName}
      minorClassName={minorClassName}
      currencyClassName={currencyClassName}
    />
  )
}

export function MoneyDisplayParts({
  value,
  className,
  integerClassName,
  minorClassName,
  currencyClassName,
}: {
  value: string | null | undefined
  className?: string
  integerClassName?: string
  minorClassName?: string
  currencyClassName?: string
}) {
  if (!value) return <>—</>

  const parts = splitMoneyDisplayValue(value)
  if (!parts) return <>{value}</>

  const minorClasses = cn('text-[0.78em] leading-none tracking-normal text-current', minorClassName)
  const currencyClasses = cn(minorClasses, 'font-normal', currencyClassName)

  return (
    <span className={cn('whitespace-nowrap tabular-nums', className)} aria-label={value.trim()}>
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
    </span>
  )
}
