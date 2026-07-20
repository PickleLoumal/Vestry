import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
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

  it('renders an intermediate state breadcrumb as an accessible text button', () => {
    const onClick = vi.fn()
    render(
      <MemoryRouter>
        <AccountsWorkspaceHeader
          breadcrumbs={[{ label: 'CSV imports', onClick }, { label: 'statement.csv' }]}
        />
      </MemoryRouter>
    )

    const breadcrumbButton = screen.getByRole('button', { name: 'CSV imports' })
    expect(breadcrumbButton).toHaveClass('electron-no-drag')
    expect(breadcrumbButton.querySelector('svg')).toBeNull()
    fireEvent.click(breadcrumbButton)
    expect(onClick).toHaveBeenCalledOnce()
    expect(screen.getByText('statement.csv')).toBeInTheDocument()
  })
})
