export const INSTALLMENT_TENOR_OPTIONS = [3, 6, 12, 24] as const

export type InstallmentFeeMode = 'none' | 'fee_total' | 'fee_per_period'

type FeeAllocationInput = {
  feeMode: InstallmentFeeMode
  installmentsTotal: number
  feeTotal: string
  feePerPeriod: string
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

function roundToCents(value: number): number {
  return Math.round(value * 100) / 100
}

export function deriveFeeAllocationPreview({
  feeMode,
  installmentsTotal,
  feeTotal,
  feePerPeriod,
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
    const derivedFeePerPeriod = roundToCents(parseMoney(feePerPeriod))
    const derivedFeeTotal = roundToCents(derivedFeePerPeriod * installmentsTotal)
    return {
      derivedFeePerPeriod,
      derivedFeeTotal,
      lastPeriodFee: derivedFeePerPeriod,
      remainder: 0,
    }
  }

  const derivedFeeTotal = roundToCents(parseMoney(feeTotal))
  const derivedFeePerPeriod = Math.floor((derivedFeeTotal / installmentsTotal) * 100) / 100
  const lastPeriodFee = roundToCents(
    derivedFeeTotal - roundToCents(derivedFeePerPeriod * (installmentsTotal - 1))
  )
  const remainder = roundToCents(lastPeriodFee - derivedFeePerPeriod)

  return {
    derivedFeePerPeriod,
    derivedFeeTotal,
    lastPeriodFee,
    remainder,
  }
}
