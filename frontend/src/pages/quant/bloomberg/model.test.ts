import { describe, expect, it } from 'vitest'
import {
  buildTerminalSparklinePath,
  formatMarketQuoteForTerminal,
  formatTerminalMoney,
  terminalToneForDelta,
} from './model'

describe('Bloomberg overview model helpers', () => {
  it('formats currency into terminal-friendly major and fractional parts', () => {
    expect(formatTerminalMoney(58345.55829, 'HKD')).toEqual({
      compact: 'HK$58,345.56',
      major: 'HK$58,345',
      fraction: '.56',
    })

    expect(formatTerminalMoney(-42, 'USD')).toEqual({
      compact: '-US$42.00',
      major: '-US$42',
      fraction: '.00',
    })
  })

  it('maps deltas to sentiment tones with optional inverted favorability', () => {
    expect(terminalToneForDelta(12)).toBe('positive')
    expect(terminalToneForDelta(-12)).toBe('negative')
    expect(terminalToneForDelta(0)).toBe('flat')
    expect(terminalToneForDelta(12, false)).toBe('negative')
    expect(terminalToneForDelta(-12, false)).toBe('positive')
  })

  it('builds a normalized SVG path for terminal sparklines', () => {
    expect(buildTerminalSparklinePath([10, 20, 15], 100, 50)).toBe('M2 48 L50 2 L98 25')
    expect(buildTerminalSparklinePath([5, 5, 5], 100, 50)).toBe('M2 25 L50 25 L98 25')
    expect(buildTerminalSparklinePath([], 100, 50)).toBe('')
  })

  it('formats market quotes without assuming optional price exists', () => {
    expect(
      formatMarketQuoteForTerminal({
        symbol: 'DXY',
        label: 'USD Index',
        change_percent: -0.12,
        trend: 'down',
      })
    ).toEqual({
      symbol: 'DXY',
      label: 'USD Index',
      priceLabel: '—',
      change: -0.12,
      changeLabel: '-0.12%',
      trend: 'down',
    })

    expect(
      formatMarketQuoteForTerminal({
        symbol: 'BTC',
        label: 'Bitcoin',
        price: 64250.123,
        change_percent: null,
      })
    ).toEqual({
      symbol: 'BTC',
      label: 'Bitcoin',
      priceLabel: '64,250.12',
      change: 0,
      changeLabel: '+0.00%',
      trend: 'flat',
    })
  })
})
