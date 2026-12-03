import { fixedDecimalText } from '@/lib/decimal'
import { type ClassValue, clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export type FormatCurrencyOptions = {
  minimumFractionDigits?: number
  maximumFractionDigits?: number
}

export function normalizeMoneyValue(value: number, maximumFractionDigits: number): number {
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
    const trimmed = fixedDecimalText(amount)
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

// Currency text and MoneyParts share the same amount-first presentation.
export const formatCurrency = moneyDisplayString

export function parseLedgerAmount(
  str: string,
  reportingCurrency: string
): { amount: number; currency: string } {
  if (!str) return { amount: 0, currency: reportingCurrency }

  // Match numbers with optional commas, decimals, and negative sign
  // Examples: "90,000.00 HKD", "-1,234.56 USD", "1234 CNY"
  const match = str.match(/([-]?[\d,]+\.?\d*)\s+([A-Z]{3})/)
  if (match) {
    // Remove commas before parsing
    const numStr = match[1].replace(/,/g, '')
    return { amount: Number.parseFloat(numStr), currency: match[2] }
  }

  // Fallback: try to extract any number
  const numMatch = str.match(/([-]?[\d,]+\.?\d*)/)
  if (numMatch) {
    const numStr = numMatch[1].replace(/,/g, '')
    return { amount: Number.parseFloat(numStr), currency: reportingCurrency }
  }

  return { amount: 0, currency: reportingCurrency }
}

export function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}
