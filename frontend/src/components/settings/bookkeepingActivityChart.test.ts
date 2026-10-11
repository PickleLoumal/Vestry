import { describe, expect, it } from 'vitest'
import { bookkeepingActivityChart, dailyActivityLevels } from './bookkeepingActivityChart'

const data = {
  start_date: '2026-03-07',
  end_date: '2026-03-16',
  timezone: 'America/New_York',
  days: [
    { date: '2026-03-07', count: 2 },
    { date: '2026-03-08', count: 3 },
    { date: '2026-03-09', count: 4 },
    { date: '2026-03-16', count: 1 },
    { date: '2026-03-17', count: 100 },
  ],
}

describe('bookkeeping activity aggregation', () => {
  it('preserves date keys through DST, fills missing days and excludes future data', () => {
    const chart = bookkeepingActivityChart(data, 'daily')
    expect(chart.columns).toBe(3)
    expect(chart.dates[0]).toBe('2026-03-01')
    expect(chart.counts[6]).toBe(2)
    expect(chart.counts[7]).toBe(3)
    expect(chart.counts[8]).toBe(4)
    expect(chart.total).toBe(10)
    expect(chart.counts[16]).toBe(0)
  })
  it('uses the nonzero 95th percentile so an outlier does not flatten other days', () => {
    const levels = dailyActivityLevels([0, ...Array.from({ length: 20 }, () => 10), 10000])
    expect(levels[0]).toBe(0)
    expect(levels.slice(1)).toEqual(Array.from({ length: 21 }, () => 4))
    expect(dailyActivityLevels([0, 0])).toEqual([0, 0])
  })
  it('aggregates weeks and fills bars from the bottom while accumulating only once', () => {
    const weekly = bookkeepingActivityChart(data, 'weekly')
    expect(weekly.values).toEqual([2, 7, 1])
    expect(weekly.levels.slice(0, 7)).toEqual([0, 0, 0, 0, 0, 4, 4])
    expect(weekly.levels.slice(7, 14)).toEqual([4, 4, 4, 4, 4, 4, 4])
    const cumulative = bookkeepingActivityChart(data, 'cumulative')
    expect(cumulative.values).toEqual([2, 9, 10])
    expect(cumulative.total).toBe(10)
  })
  it('keeps both boundary days of a full year rather than truncating to 52 weeks', () => {
    const chart = bookkeepingActivityChart(
      {
        ...data,
        start_date: '2025-10-12',
        end_date: '2026-10-11',
        days: [
          { date: '2025-10-12', count: 1 },
          { date: '2026-10-11', count: 1 },
        ],
      },
      'daily'
    )
    expect(chart.columns).toBe(53)
    expect(chart.counts[0]).toBe(1)
    expect(chart.counts[364]).toBe(1)
    expect(chart.months).toHaveLength(12)
  })
})
