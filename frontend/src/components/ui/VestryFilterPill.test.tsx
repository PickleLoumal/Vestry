import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { VestryFilterPill } from './VestryFilterPill'

describe('VestryFilterPill', () => {
  it('exposes the canonical semantic class, count, and selected state', () => {
    render(<VestryFilterPill label="Active" count={12} selected />)

    const pill = screen.getByRole('button', { name: 'Active 12' })
    expect(pill).toHaveClass('vestry-filter-pill')
    expect(pill).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('12')).toBeInTheDocument()
  })
})
