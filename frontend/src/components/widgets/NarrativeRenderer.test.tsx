import { fireEvent, render, screen } from '@testing-library/react'
import type { ComponentType } from 'react'
import { describe, expect, it, vi } from 'vitest'

import * as widgets from './index'

const buildFact = () => ({
  id: 'fact_0001',
  source: 'quant' as const,
  kind: 'metric' as const,
  label: 'Runway',
  display_value: 'USD 100',
  query_timestamp: '2026-03-23T00:00:00Z',
  fact_scope: 'user_financial' as const,
})

const buildParts = () => [
  { type: 'text' as const, text: 'Your runway is ' },
  { type: 'ref' as const, fact_id: 'fact_0001' },
  { type: 'text' as const, text: ' after this purchase.' },
]

describe('Analysis widgets', () => {
  it('renders FactSpan using display_value and preserves fact_id', () => {
    const FactSpan = (widgets as { FactSpan?: ComponentType<Record<string, unknown>> }).FactSpan

    expect(FactSpan).toBeTypeOf('function')

    const handleSelect = vi.fn()

    render(<FactSpan fact={buildFact()} onSelect={handleSelect} />)

    const factButton = screen.getByRole('button', { name: 'USD 100' })
    expect(factButton).toHaveAttribute('data-fact-id', 'fact_0001')

    fireEvent.click(factButton)

    expect(handleSelect).toHaveBeenCalledWith('fact_0001')
  })

  it('renders flat analysis parts and maps ref parts to FactSpan', () => {
    const AnalysisRenderer = (
      widgets as { AnalysisRenderer?: ComponentType<Record<string, unknown>> }
    ).AnalysisRenderer

    expect(AnalysisRenderer).toBeTypeOf('function')

    const handleSelect = vi.fn()

    render(
      <AnalysisRenderer
        parts={buildParts()}
        facts={[buildFact()]}
        onFactSelect={handleSelect}
      />
    )

    expect(screen.getByText(/Your runway is/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'USD 100' })).toBeInTheDocument()
    expect(screen.getByText(/after this purchase\./)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'USD 100' }))

    expect(handleSelect).toHaveBeenCalledWith('fact_0001')
  })
})
