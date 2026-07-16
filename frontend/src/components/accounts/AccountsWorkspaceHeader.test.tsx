import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { AccountsWorkspaceHeader } from './AccountsWorkspaceHeader'

describe('AccountsWorkspaceHeader', () => {
  it('provides a shared Electron drag region while keeping actions interactive', () => {
    const { container } = render(
      <MemoryRouter>
        <AccountsWorkspaceHeader
          breadcrumbs={[{ label: 'Settings' }, { label: 'Categories' }]}
          actions={<button type="button">Create category</button>}
        />
      </MemoryRouter>
    )

    const header = container.querySelector('[data-electron-drag-region]')
    expect(header).toHaveClass('electron-drag-region')
    expect(screen.getByRole('button', { name: 'Create category' })).toBeInTheDocument()
  })
})
