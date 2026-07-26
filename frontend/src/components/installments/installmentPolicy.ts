export { currencyInputStep, currencyMinorUnits } from '@/shared/currencyMoney'

/** UI choices only. Monetary derivation belongs to the backend lifecycle. */
export const INSTALLMENT_TENOR_OPTIONS = [3, 6, 12, 24] as const
