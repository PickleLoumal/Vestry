import { describe, expect, it } from 'vitest'

import { formatDueDistance } from './CreditCardRepaymentDialog'

describe('formatDueDistance', () => {
  const today = new Date(2026, 6, 19)

  it.each([
    ['2026-07-19', 'Today'],
    ['2026-07-20', 'Tomorrow'],
    ['2026-07-24', 'In 5 days'],
    ['2026-08-09', 'In 3 weeks'],
    ['2026-07-18', 'Overdue by 1 day'],
    ['2026-07-08', 'Overdue by 11 days'],
    ['2026-06-28', 'Overdue by 3 weeks'],
  ])('formats %s as %s', (dueDate, expected) => {
    expect(formatDueDistance(dueDate, today)).toBe(expected)
  })

  it('falls back when the due date is invalid', () => {
    expect(formatDueDistance('2026-02-30', today)).toBe('Date unavailable')
  })
})
