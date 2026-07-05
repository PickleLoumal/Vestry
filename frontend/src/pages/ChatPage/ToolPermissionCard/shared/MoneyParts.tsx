import {
  MoneyDisplayParts,
  type MoneyDisplayPartsValue,
  normalizeMoneyCurrency,
  splitMoneyDisplayValue,
} from '@/components/common/MoneyParts'
import { formatCellValue } from './formatters'

// Re-exported so existing `../shared/MoneyParts` imports keep working; the
// primitives now live in the shared common layer.
export { MoneyDisplayParts, splitMoneyDisplayValue }
export type { MoneyDisplayPartsValue }

export function moneyDisplayString(amount: number, currency: string, sign = ''): string {
  return `${sign}${formatCellValue('amount', Math.abs(amount))} ${normalizeMoneyCurrency(currency)}`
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
