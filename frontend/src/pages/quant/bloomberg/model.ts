export type TerminalTone = 'positive' | 'negative' | 'flat'

export type TerminalMoneyParts = {
  compact: string
  major: string
  fraction: string
}

export type TerminalMarketQuoteInput = {
  symbol: string
  label: string
  price?: number | null
  change_percent?: number | null
  trend?: string
}

export type TerminalMarketQuote = {
  symbol: string
  label: string
  priceLabel: string
  change: number
  changeLabel: string
  trend: string
}

export function formatTerminalMoney(amount: number, currency = 'HKD'): TerminalMoneyParts {
  const normalized = Object.is(amount, -0) ? 0 : amount
  const formatted = new Intl.NumberFormat('en-HK', {
    style: 'currency',
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(normalized)

  const dotIndex = formatted.lastIndexOf('.')
  if (dotIndex === -1) {
    return { compact: formatted, major: formatted, fraction: '' }
  }

  return {
    compact: formatted,
    major: formatted.slice(0, dotIndex),
    fraction: formatted.slice(dotIndex),
  }
}

export function terminalToneForDelta(
  delta: number | null | undefined,
  favorableWhenPositive = true
): TerminalTone {
  if (delta == null || !Number.isFinite(delta) || Math.abs(delta) < 1e-9) return 'flat'
  const positive = delta > 0
  const favorable = favorableWhenPositive ? positive : !positive
  return favorable ? 'positive' : 'negative'
}

export function formatMarketQuoteForTerminal(quote: TerminalMarketQuoteInput): TerminalMarketQuote {
  const price =
    typeof quote.price === 'number' && Number.isFinite(quote.price) ? quote.price : null
  const change =
    typeof quote.change_percent === 'number' && Number.isFinite(quote.change_percent)
      ? quote.change_percent
      : 0
  const trend = quote.trend ?? (change > 0 ? 'up' : change < 0 ? 'down' : 'flat')

  return {
    symbol: quote.symbol,
    label: quote.label,
    priceLabel:
      price == null
        ? '—'
        : new Intl.NumberFormat('en-HK', {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
          }).format(price),
    change,
    changeLabel: `${change >= 0 ? '+' : ''}${change.toFixed(2)}%`,
    trend,
  }
}

export function buildTerminalSparklinePath(
  values: number[],
  width: number,
  height: number,
  padding = 2
): string {
  if (values.length === 0 || width <= 0 || height <= 0) return ''

  const min = Math.min(...values)
  const max = Math.max(...values)
  const range = max - min
  const innerWidth = Math.max(0, width - padding * 2)
  const innerHeight = Math.max(0, height - padding * 2)
  const step = values.length === 1 ? 0 : innerWidth / (values.length - 1)

  return values
    .map((value, index) => {
      const x = Math.round(padding + step * index)
      const y =
        range === 0
          ? Math.round(height / 2)
          : Math.round(padding + (1 - (value - min) / range) * innerHeight)
      return `${index === 0 ? 'M' : 'L'}${x} ${y}`
    })
    .join(' ')
}
