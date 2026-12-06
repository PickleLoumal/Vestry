import type { FormatCurrencyOptions } from '@/lib/utils'

const minorUnitsByCurrency = new Map<string, number>()

export function currencyMinorUnits(currency: string): number {
  const code = currency.trim().toUpperCase()
  const cached = minorUnitsByCurrency.get(code)
  if (cached !== undefined) return cached
  try {
    const digits = new Intl.NumberFormat('en', { style: 'currency', currency: code })
      .resolvedOptions().maximumFractionDigits ?? 2
    minorUnitsByCurrency.set(code, digits)
    return digits
  } catch {
    return 2
  }
}

export function currencyInputStep(currency: string): string {
  const digits = currencyMinorUnits(currency)
  return digits === 0 ? '1' : `0.${'0'.repeat(digits - 1)}1`
}

export function currencyQuantum(currency: string): number {
  return 10 ** -currencyMinorUnits(currency)
}

export function currencyTolerance(currency: string): number {
  return currencyQuantum(currency) / 2
}

export function currencyMoneyOptions(currency: string): FormatCurrencyOptions {
  const digits = currencyMinorUnits(currency)
  return {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }
}

export function currencyAmountInputToWire(raw: string, currency: string): string | null {
  const normalized = raw.trim().replace(/,/g, '').replace(/\s/g, '')
  if (!normalized) return null
  const match = /^-?(?:\d+(?:\.(\d*))?|\.(\d+))$/.exec(normalized)
  if (!match) return null
  const fractional = match[1] ?? match[2] ?? ''
  if (fractional.length > currencyMinorUnits(currency)) return null
  const numeric = Number(normalized)
  if (!Number.isFinite(numeric)) return null
  if (normalized.startsWith('.')) return `0${normalized}`
  if (normalized.startsWith('-.')) return normalized.replace('-.', '-0.')
  return normalized
}

/** Group only the integer part, preserving incomplete drafts and decimal precision. */
export function groupCurrencyAmountInput(raw: string): string {
  const ungrouped = raw.replace(/,/g, '')
  if (!/^-?\d*(?:\.\d*)?$/.test(ungrouped)) return raw
  const [integer, fraction] = ungrouped.split('.')
  const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return fraction === undefined ? grouped : `${grouped}.${fraction}`
}

export function formatCurrencyAmountForWire(amount: number, currency: string): string {
  if (!Number.isFinite(amount)) throw new Error('Amount must be finite')
  return amount.toFixed(currencyMinorUnits(currency))
}
