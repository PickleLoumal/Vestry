import type { FormatCurrencyOptions } from '@/lib/utils'
import { currencyMinorUnits } from '@/shared/currencyMoney'

export { currencyMinorUnits as goalCurrencyFractionDigits } from '@/shared/currencyMoney'

export function goalMoneyOptions(currency: string): FormatCurrencyOptions {
  const digits = currencyMinorUnits(currency)
  return { minimumFractionDigits: 0, maximumFractionDigits: digits }
}
