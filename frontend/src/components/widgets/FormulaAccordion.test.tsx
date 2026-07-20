import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { FormulaAccordion } from './FormulaAccordion'

describe('FormulaAccordion', () => {
  it('reveals named attribution formulas on demand', () => {
    render(<FormulaAccordion formulas={{ runway_math: '120000 / 10000 = 12' }} />)

    expect(screen.queryByText('Runway Math')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Calculation Transparency/i }))

    expect(screen.getByText('Runway Math')).toBeInTheDocument()
    expect(screen.getByLabelText('Runway Math: 120000 / 10000 = 12')).toBeInTheDocument()
  })
})
