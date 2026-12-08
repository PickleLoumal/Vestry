import type { ToolActivityDetails } from './types'
import { workStatusLabels } from './workActivity'

const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}

export function marketActivityLabel(name: string | undefined, args: unknown, output: unknown,
  status: ToolActivityDetails['status'] | 'cancelled', authored?: string) {
  const tool = name?.split('.').pop()
  if (tool !== 'market_quote_history' && tool !== 'market_fx_rates' && tool !== 'market_macro_indicators') return
  const result = record(output)
  const request = { ...record(args), ...result, ...record(record(result.query_scope).arguments) }
  const labels = workStatusLabels().market
  let target: string
  if (tool === 'market_fx_rates') {
    const pair = [request.base_currency, request.quote_currency].filter(Boolean).join(' → ')
    target = [labels.fx, pair].filter(Boolean).join(' · ')
  } else if (tool === 'market_quote_history') {
    const tickers = Array.isArray(request.tickers) ? request.tickers :
      Array.isArray(result.ticker_values) ? result.ticker_values.map(row => record(row).ticker) : []
    target = [labels.quotes, tickers.filter(Boolean).join(', '), request.period].filter(Boolean).join(' · ')
  } else {
    target = [labels.macro, request.as_of].filter(Boolean).join(' · ')
  }
  if (status === 'unknown') return authored ?? target
  if (status === 'error' || status === 'cancelled') return (authored ?? target) + ' · ' + labels[status]
  if (result.availability === 'unavailable' || result.availability === 'partial') return (authored ?? target) + ' · ' + labels[result.availability]
  return authored || [status === 'inProgress' ? labels.reading : labels.read, target].join(' ')
}
