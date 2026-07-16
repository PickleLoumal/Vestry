import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { CompactTabs } from './compact-tabs'

describe('CompactTabs', () => {
  it('renders the shared options and reports selection changes', async () => {
    const onValueChange = vi.fn()
    const user = userEvent.setup()

    render(
      <CompactTabs
        value="active"
        onValueChange={onValueChange}
        ariaLabel="Filter plans"
        options={[
          { value: 'active', label: 'Active' },
          { value: 'all', label: 'All' },
        ]}
      />
    )

    expect(screen.getByRole('tablist', { name: 'Filter plans' })).toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: 'All' }))
    expect(onValueChange).toHaveBeenCalledWith('all')
  })

  it('can switch without animation', () => {
    render(
      <CompactTabs
        value="active"
        onValueChange={vi.fn()}
        ariaLabel="Instant filters"
        animated={false}
        options={[{ value: 'active', label: 'Active' }]}
      />
    )

    expect(screen.getByRole('tab', { name: 'Active' })).toHaveClass('transition-none')
  })
})
