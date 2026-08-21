import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'

import { PluginMentionPill } from '../PluginMentionPill'

describe('PluginMentionPill', () => {
  it('uses a compact icon and inherits the surrounding composer typography', () => {
    const { container } = render(
      <MemoryRouter>
        <PluginMentionPill mention={{ type: 'plugin', id: 'goal', label_snapshot: 'Goal' }} />
      </MemoryRouter>
    )

    const mention = screen.getByRole('button', { name: 'Plugin Goal' })
    expect(mention).toHaveClass('h-5')
    expect(mention).toHaveStyle({ font: 'inherit' })
    expect(container.querySelector('img')).toHaveClass('size-4')
  })
})
