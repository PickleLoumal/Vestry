import type { FormatCurrencyOptions } from '@/lib/utils'

export function goalCurrencyFractionDigits(currency: string): number {
  try {
    return (
      new Intl.NumberFormat('en', {
        style: 'currency',
        currency: currency.trim().toUpperCase(),
      }).resolvedOptions().maximumFractionDigits ?? 2
    )
  } catch {
    return 2
  }
}

export function goalMoneyOptions(currency: string): FormatCurrencyOptions {
  const digits = goalCurrencyFractionDigits(currency)
  return { minimumFractionDigits: 0, maximumFractionDigits: digits }
}
