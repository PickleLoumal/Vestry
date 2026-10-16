import { MoneyParts } from './MoneyParts'

const compactAmount = new Intl.NumberFormat('en-US', {
  notation: 'compact',
  maximumFractionDigits: 1,
})

export function CompactMoney({
  amount,
  currency,
  sign = '',
}: {
  amount: number
  currency: string
  sign?: string
}) {
  return <MoneyParts amount={`${sign}${compactAmount.format(amount)}`} currency={currency} />
}
