import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { StatementStatusIcon } from './StatementStatusIcon'

describe('StatementStatusIcon', () => {
  it('uses the fact emphasis color for a completed ring while preserving the check color', () => {
    const { container } = render(<StatementStatusIcon progressPercent={100} status="paid" />)

    const ring = container.querySelector('circle')
    const check = container.querySelector('path')

    expect(ring).toHaveClass('text-emerald-400')
    expect(check).toHaveClass('text-zinc-600')
  })
})
