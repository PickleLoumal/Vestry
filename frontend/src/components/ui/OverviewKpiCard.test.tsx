import { Cash01Icon } from '@hugeicons/core-free-icons'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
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
      '[--vestry-type-money-weight:400]',
      '[--vestry-type-small-weight:400]'
    )
    expect(card).toHaveClass(
      'shadow-[0_0_0_1px_rgba(0,0,0,0.035),0_1px_2px_-1px_rgba(0,0,0,0.035),0_6px_16px_-12px_rgba(0,0,0,0.16)]'
    )
    expect(screen.getByText('Cash').closest('.vestry-type-small')).toHaveClass(
      'vestry-type-small',
      'quant-overview-title'
    )
    expect(screen.getByText('Cash').parentElement?.querySelector('svg')).toHaveClass(
      'size-[13px]',
      'text-zinc-400'
    )
  })

  it('keeps change information on the right side of the primary value row', () => {
    render(<OverviewKpiValueRow value="12,500.00 HKD" change="+5.0%" />)

    expect(screen.getByText('+5.0%')).toHaveClass('ml-auto', 'shrink-0', 'whitespace-nowrap')
  })
})
