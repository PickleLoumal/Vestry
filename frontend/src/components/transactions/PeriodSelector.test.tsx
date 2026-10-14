import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { PeriodSelector, formatTimezoneLabel } from './PeriodSelector'

describe('PeriodSelector', () => {
  it('exposes the rolling-calendar variant and the configured timezone', async () => {
    render(
      <PeriodSelector
        value="mtd"
        onChange={vi.fn()}
        onCustomRequest={vi.fn()}
        startDate="2026-07-01"
        endDate="2026-07-20"
        timezone="Asia/Hong_Kong"
      />
    )

    const selector = screen.getByRole('group', { name: 'Date range' })
    expect(selector).toHaveClass('vestry-period-selector')
    expect(selector).toHaveClass('vestry-period-selector--rolling-calendar')
    expect(selector).toHaveAttribute('data-period-variant', 'rolling-calendar')

    fireEvent.pointerEnter(screen.getByRole('button', { name: 'Time zone: Hong Kong · UTC+8' }))
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Hong Kong · UTC+8')
  })

  it('formats daylight-saving offsets for the supplied date', () => {
    expect(formatTimezoneLabel('America/New_York', new Date('2026-01-15T12:00:00Z'))).toBe(
      'New York · UTC-5'
    )
    expect(formatTimezoneLabel('America/New_York', new Date('2026-07-15T12:00:00Z'))).toBe(
      'New York · UTC-4'
    )
  })
})
