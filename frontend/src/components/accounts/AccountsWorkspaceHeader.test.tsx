import { BookOpen02Icon } from '@hugeicons/core-free-icons'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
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

// Explicit page-level icons must use the same artwork as the sidebar/tab metadata.
it('migrates explicit Memory and inferred Overview icons to original colored SVGs', () => {
  const { container, rerender } = render(
    <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Memory', icon: BookOpen02Icon }]} />
  )
  const memory = container.querySelector('[data-vestry-icon="ui_book_open"]') as HTMLElement
  expect(memory).not.toBeNull()
  expect(memory).toHaveAttribute('data-vestry-icon', 'ui_book_open')
  expect(memory.style.mask).toBe('')
  rerender(<AccountsWorkspaceHeader breadcrumbs={[{ label: 'Overview' }]} />)
  expect(container.querySelector('[data-vestry-icon="housing"]')).not.toBeNull()
})
