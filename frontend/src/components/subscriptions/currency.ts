import type { MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import offlineFx from '@/shared/fx-display-fallback.json'

const HUB_CURRENCY = 'HKD'

export interface ConvertedMoneySummary {
  amount: number
  convertedCount: number
  missingCurrencies: string[]
  sourceCurrencies: string[]
  targetCurrency: string
  totalCount: number
}

export function normalizeCurrencyCode(currency: string | null | undefined): string {
  return (currency ?? '').trim().toUpperCase()
}

function parseFxLabel(label: string): { from: string; to: string } | null {
  const [from, to] = label.split('/').map(normalizeCurrencyCode)
  if (!from || !to) return null
  return { from, to }
}

function buildRateMap(fxRates: MarketQuote[] | undefined): Map<string, number> {
  const rates = new Map<string, number>()

  for (const quote of fxRates ?? []) {
    if (typeof quote.price !== 'number' || !Number.isFinite(quote.price) || quote.price <= 0) {
      continue
    }

    const pair = parseFxLabel(quote.label)
    if (!pair) continue

    rates.set(`${pair.from}:${pair.to}`, quote.price)
    rates.set(`${pair.to}:${pair.from}`, 1 / quote.price)
  }

  return rates
}

export function convertMoneyAmount(
  amount: number,
  sourceCurrency: string,
  targetCurrency: string,
  fxRates: MarketQuote[] | undefined
): number | null {
  const source = normalizeCurrencyCode(sourceCurrency)
  const target = normalizeCurrencyCode(targetCurrency)
  if (!source || !target) return null
  if (source === target) return amount

  const rates = buildRateMap(fxRates)
  const direct = rates.get(`${source}:${target}`)
  if (direct !== undefined) return amount * direct

  const viaHubFrom = rates.get(`${source}:${HUB_CURRENCY}`)
  const viaHubTo = rates.get(`${HUB_CURRENCY}:${target}`)
  if (viaHubFrom !== undefined && viaHubTo !== undefined) {
    return amount * viaHubFrom * viaHubTo
  }

  return null
}

/** Display estimates can use a bundled reference rate while live quotes load. */
export function convertDisplayMoneyAmount(
  amount: number,
  sourceCurrency: string,
  targetCurrency: string,
  fxRates: MarketQuote[] | undefined
): number | null {
  const live = convertMoneyAmount(amount, sourceCurrency, targetCurrency, fxRates)
  if (live !== null) return live
  const rates: Readonly<Record<string, number>> = offlineFx.rates
  const source = rates[normalizeCurrencyCode(sourceCurrency)]
  const target = rates[normalizeCurrencyCode(targetCurrency)]
  return source && target ? (amount * target) / source : null
}

export function summarizeConvertedMoney<T>(
  items: T[],
  targetCurrency: string,
  fxRates: MarketQuote[] | undefined,
  getAmount: (item: T) => number,
  getCurrency: (item: T) => string
): ConvertedMoneySummary {
  let amount = 0
  let convertedCount = 0
  const missingCurrencies = new Set<string>()
  const sourceCurrencies = new Set<string>()
  const normalizedTarget = normalizeCurrencyCode(targetCurrency) || HUB_CURRENCY

  for (const item of items) {
    const sourceCurrency = normalizeCurrencyCode(getCurrency(item))
    if (sourceCurrency) sourceCurrencies.add(sourceCurrency)

    const converted = convertDisplayMoneyAmount(
      getAmount(item),
      sourceCurrency,
      normalizedTarget,
      fxRates
    )
    if (converted === null) {
      if (sourceCurrency) missingCurrencies.add(sourceCurrency)
      continue
    }

    amount += converted
    convertedCount += 1
  }

  return {
    amount,
    convertedCount,
    missingCurrencies: Array.from(missingCurrencies).sort(),
    sourceCurrencies: Array.from(sourceCurrencies).sort(),
    targetCurrency: normalizedTarget,
    totalCount: items.length,
  }
}

function getPeriodFactor(frequency: string, period: 'monthly' | 'yearly'): number {
  if (period === 'monthly') {
    if (frequency === 'weekly') return 52 / 12
    if (frequency === 'quarterly') return 1 / 3
    if (frequency === 'yearly') return 1 / 12
    return 1
  }

  if (frequency === 'weekly') return 52
  if (frequency === 'quarterly') return 4
  if (frequency === 'yearly') return 1
  return 12
}

export function summarizeConvertedSubscriptionPeriod(
  subscriptions: SubscriptionResponse[],
  targetCurrency: string,
  fxRates: MarketQuote[] | undefined,
  period: 'monthly' | 'yearly'
): ConvertedMoneySummary {
  return summarizeConvertedMoney(
    subscriptions,
    targetCurrency,
    fxRates,
    (subscription) =>
      subscription.amount * getPeriodFactor(subscription.schedule.frequency, period),
    (subscription) => subscription.currency
  )
}
