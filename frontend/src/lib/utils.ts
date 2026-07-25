import { type ClassValue, clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export type FormatCurrencyOptions = {
  minimumFractionDigits?: number
  maximumFractionDigits?: number
}

function normalizeCurrencyDisplayValue(value: number, maximumFractionDigits: number): number {
  if (Object.is(value, -0) || value === 0) {
    return 0
  }

  const zeroDisplayThreshold = 0.5 / 10 ** maximumFractionDigits
  return Math.abs(value) < zeroDisplayThreshold ? 0 : value
}

export function formatCurrency(
  num: number,
  currency: string,
  options?: FormatCurrencyOptions
): string {
  const minFD = options?.minimumFractionDigits ?? 0
  const maxFD = options?.maximumFractionDigits ?? minFD
  const normalizedValue = normalizeCurrencyDisplayValue(num, maxFD)
  return new Intl.NumberFormat('en-HK', {
    style: 'currency',
    currency,
    minimumFractionDigits: minFD,
    maximumFractionDigits: maxFD,
  }).format(normalizedValue)
}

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
