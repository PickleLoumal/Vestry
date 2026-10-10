import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  formatLongLocalDateKey,
  getLocalDateKey,
  getLocalMonthKey,
  msUntilNextLocalDate,
  useLocalDateKey,
} from '../useLocalDateKey'

describe('useLocalDateKey', () => {
  const timezone = 'Asia/Hong_Kong'
  afterEach(() => {
    vi.useRealTimers()
  })

  it('formats local date and month keys without UTC drift', () => {
    const date = new Date(2026, 6, 4, 1, 5, 0)

    expect(getLocalDateKey(date, timezone)).toBe('2026-07-04')
    expect(getLocalMonthKey(date, timezone)).toBe('2026-07')
    expect(formatLongLocalDateKey('2026-07-04')).toBe('Saturday, July 4, 2026')
  })

  it('schedules the next rollover just after local midnight', () => {
    const date = new Date(2026, 6, 3, 23, 59, 50)

    expect(msUntilNextLocalDate(date, timezone)).toBe(10_000)
  })

  it('updates when the local calendar day rolls over', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date(2026, 6, 3, 23, 59, 50))

    const { result } = renderHook(() => useLocalDateKey(timezone))

    expect(result.current).toBe('2026-07-03')

    act(() => {
      vi.advanceTimersByTime(11_000)
    })

    expect(result.current).toBe('2026-07-04')
  })

  it('resyncs after a sleeping tab resumes on a new date', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date(2026, 6, 3, 20, 0, 0))

    const { result } = renderHook(() => useLocalDateKey(timezone))

    expect(result.current).toBe('2026-07-03')

    vi.setSystemTime(new Date(2026, 6, 4, 8, 0, 0))
    act(() => {
      window.dispatchEvent(new Event('focus'))
    })

    expect(result.current).toBe('2026-07-04')
  })
})


it('keeps formatter caches separate across zones, DST and midnight', () => {
  const before = new Date('2026-03-08T06:59:59Z')
  const after = new Date('2026-03-08T07:00:01Z')
  expect(getLocalDateKey(before, 'America/New_York')).toBe('2026-03-08')
  expect(getLocalDateKey(after, 'America/New_York')).toBe('2026-03-08')
  expect(getLocalDateKey(new Date('2026-03-08T04:59:59Z'), 'America/New_York')).toBe('2026-03-07')
  expect(getLocalDateKey(new Date('2026-03-08T04:59:59Z'), 'Asia/Hong_Kong')).toBe('2026-03-08')
  expect(msUntilNextLocalDate(new Date('2026-03-08T05:00:00Z'), 'America/New_York')).toBe(23 * 3_600_000)
})
