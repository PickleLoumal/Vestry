// Utility functions for ChatPage
import { getActiveProfileTimezone } from '@/shared/profileTimezone'

export const getTimeCode = () =>
  new Date().toLocaleTimeString('en-US', {
    timeZone: getActiveProfileTimezone(),
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })

export const FinancialValue = ({
  value,
  className = '',
  currency = 'HK$ ',
  showCurrency = true,
}: {
  value: number | null | undefined
  className?: string
  currency?: string
  showCurrency?: boolean
}) => {
  if (value === null || value === undefined) return <span className={className}>— —</span>

  const isNegative = value < 0
  const absValue = Math.abs(value)
  const formatted = Math.floor(absValue).toLocaleString(undefined, {
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  })

  // Swiss typography: currency symbol muted, number emphasized
  return (
    <span className={`${className} tabular-nums`}>
      {isNegative && '-'}
      {showCurrency && <span className="text-zinc-400 font-normal">{currency}</span>}
      {formatted}
    </span>
  )
}
