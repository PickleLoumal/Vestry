import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MessageTimestamp, formatMessageTimestamp } from '../MessageTimestamp'

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

afterEach(() => vi.useRealTimers())

describe('message timestamps', () => {
  it.each([
    ['2026-10-15T16:05:00Z', '00:05'],
    ['2026-10-16T07:35:00Z', '15:35'],
    ['2026-10-15T15:59:00Z', 'Yesterday 23:59'],
    ['2026-10-14T07:35:00Z', 'Wednesday 15:35'],
    ['2026-10-01T07:35:00Z', 'Oct 1 15:35'],
    ['2025-10-01T07:35:00Z', 'Oct 1, 2025 15:35'],
  ])('formats %s using the profile calendar date and 24-hour time', (instant, expected) => {
    expect(formatMessageTimestamp(new Date(instant), 'Asia/Hong_Kong', '2026-10-16')).toBe(expected)
  })

  it('compares calendar dates across a daylight-saving boundary', () => {
    expect(
      formatMessageTimestamp(new Date('2026-03-08T05:30:00Z'), 'America/New_York', '2026-03-09')
    ).toBe('Yesterday 00:30')
  })

  it('updates today to yesterday at the profile timezone midnight', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-10-15T15:59:59Z'))
    render(<MessageTimestamp timestamp="2026-10-15T07:35:00Z" />)
    expect(screen.getByText('15:35')).toHaveAttribute('datetime', '2026-10-15T07:35:00.000Z')
    act(() => vi.advanceTimersByTime(1000))
    expect(screen.getByText('Yesterday 15:35')).toBeInTheDocument()
  })

  it('omits missing or legacy time-only values rather than inventing a date', () => {
    const { container } = render(<MessageTimestamp timestamp="10:35:00" />)
    expect(container).toBeEmptyDOMElement()
  })
})
