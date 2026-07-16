import {
  currencyInputStep,
  currencyMinorUnits,
  currencyQuantum,
} from '@/shared/currencyMoney'

export { currencyInputStep, currencyMinorUnits, currencyQuantum }

export const INSTALLMENT_TENOR_OPTIONS = [3, 6, 12, 24] as const

export type InstallmentFeeMode = 'none' | 'fee_total' | 'fee_per_period'

export type InstallmentFrequency = 'weekly' | 'monthly' | 'yearly'

type FeeAllocationInput = {
  feeMode: InstallmentFeeMode
  installmentsTotal: number
  feeTotal: string
  feePerPeriod: string
  currency?: string
}

type FeeAllocationPreview = {
  derivedFeePerPeriod: number
  derivedFeeTotal: number
  lastPeriodFee: number
  remainder: number
}

function parseMoney(value: string): number {
  const parsed = Number.parseFloat(value.trim())
  return Number.isFinite(parsed) ? parsed : 0
}

export function roundCurrencyAmount(value: number, currency: string): number {
  const factor = 10 ** currencyMinorUnits(currency)
  return Math.round((value + Number.EPSILON) * factor) / factor
}

function floorCurrencyAmount(value: number, currency: string): number {
  const factor = 10 ** currencyMinorUnits(currency)
  return Math.floor((value + Number.EPSILON) * factor) / factor
}

function daysInMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate()
}

export function advanceInstallmentDateISO(
  anchorISO: string,
  frequency: InstallmentFrequency,
  periods: number
): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(anchorISO)
  if (!match || !Number.isInteger(periods) || periods < 0) return anchorISO
  const anchorYear = Number(match[1])
  const anchorMonth = Number(match[2])
  const anchorDay = Number(match[3])
  if (frequency === 'weekly') {
    const date = new Date(Date.UTC(anchorYear, anchorMonth - 1, anchorDay + periods * 7))
    return date.toISOString().slice(0, 10)
  }

  const monthOffset = periods * (frequency === 'yearly' ? 12 : 1)
  const monthIndex = anchorMonth - 1 + monthOffset
  const year = anchorYear + Math.floor(monthIndex / 12)
  const month = (((monthIndex % 12) + 12) % 12) + 1
  const anchorIsMonthEnd = anchorDay === daysInMonth(anchorYear, anchorMonth)
  const day = anchorIsMonthEnd
    ? daysInMonth(year, month)
    : Math.min(anchorDay, daysInMonth(year, month))
  return `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
}

export function deriveFeeAllocationPreview({
  feeMode,
  installmentsTotal,
  feeTotal,
  feePerPeriod,
  currency = 'HKD',
}: FeeAllocationInput): FeeAllocationPreview {
  if (!Number.isInteger(installmentsTotal) || installmentsTotal <= 0 || feeMode === 'none') {
    return {
      derivedFeePerPeriod: 0,
      derivedFeeTotal: 0,
      lastPeriodFee: 0,
      remainder: 0,
    }
  }

  if (feeMode === 'fee_per_period') {
    const derivedFeePerPeriod = roundCurrencyAmount(parseMoney(feePerPeriod), currency)
    const derivedFeeTotal = roundCurrencyAmount(derivedFeePerPeriod * installmentsTotal, currency)
    return {
      derivedFeePerPeriod,
      derivedFeeTotal,
      lastPeriodFee: derivedFeePerPeriod,
      remainder: 0,
    }
  }

  const derivedFeeTotal = roundCurrencyAmount(parseMoney(feeTotal), currency)
  const derivedFeePerPeriod = floorCurrencyAmount(derivedFeeTotal / installmentsTotal, currency)
  const lastPeriodFee = roundCurrencyAmount(
    derivedFeeTotal - roundCurrencyAmount(derivedFeePerPeriod * (installmentsTotal - 1), currency),
    currency
  )
  const remainder = roundCurrencyAmount(lastPeriodFee - derivedFeePerPeriod, currency)

  return {
    derivedFeePerPeriod,
    derivedFeeTotal,
    lastPeriodFee,
    remainder,
  }
}
