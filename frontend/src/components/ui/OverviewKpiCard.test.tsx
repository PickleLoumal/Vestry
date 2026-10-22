import { Cash01Icon } from '@hugeicons/core-free-icons'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from './overviewCardSurface'
import { OverviewKpiCard, OverviewKpiValueRow } from './OverviewKpiCard'

describe('OverviewKpiCard', () => {
  it('applies the canonical Overview KPI surface and typography', () => {
    render(
      <OverviewKpiCard label="Cash" titleIcon={Cash01Icon}>
        <span>12,500.00 HKD</span>
      </OverviewKpiCard>
    )

    const card = screen.getByText('Cash').closest('.rounded-\\[18px\\]')
    expect(card).toHaveClass(
      'h-full',
      'font-normal',
      '[--vestry-type-money-weight:var(--font-weight-normal)]',
      '[--vestry-type-small-weight:var(--font-weight-normal)]'
    )
    expect(card).toHaveClass(OVERVIEW_OUTER_CARD_SHADOW_CLASS)
    expect(screen.getByText('Cash').closest('.vestry-type-small')).toHaveClass(
      'vestry-type-small',
      'quant-overview-title'
    )
    const icon = screen
      .getByText('Cash')
      .parentElement?.querySelector('[data-vestry-icon]') as HTMLElement
    expect(icon).toHaveAttribute('data-vestry-icon', 'fin_cash_bundle')
    expect(icon).toHaveAttribute('data-vestry-icon', 'fin_cash_bundle')
    expect(icon.style.mask).toBe('')
  })

  it('keeps change information on the right side of the primary value row', () => {
    render(<OverviewKpiValueRow value="12,500.00 HKD" change="+5.0%" />)

    expect(screen.getByText('+5.0%')).toHaveClass('ml-auto', 'shrink-0', 'whitespace-nowrap')
  })
})
